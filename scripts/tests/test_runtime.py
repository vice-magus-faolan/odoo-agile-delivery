"""Exercise the verifier engine boundary with recording fake engines."""

import fcntl
import hashlib
import itertools
import json
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "scripts" / "lib" / "runtime.sh"
OWNER = "label=odoo-agile-delivery.verify.project=proj"
SURVIVOR = "label=odoo-agile-delivery.verify.project"
PRIOR = "/prior/addons"
PUBLISH = {"-p", "--publish", "--publish-all", "-P"}
RUNBOOK = "docs/runbooks/native-podman-verification.md"
# Teardown's label-filtered inventories of this project, in removal order.
INVENTORIES = [
    f"podman ps -aq --filter {OWNER}",
    f"podman volume ls -q --filter {OWNER}",
    f"podman network ls -q --filter {OWNER}",
]
# The complete Docker Compose teardown of this project, in order.
COMPOSE_OWNER = "label=com.docker.compose.project=proj"
COMPOSE_TEARDOWN = [
    "docker compose -p proj -f compose.oca-document-page.yaml"
    " down --volumes --remove-orphans",
    f"docker container ls -aq --filter {COMPOSE_OWNER}",
    f"docker volume ls -q --filter {COMPOSE_OWNER}",
    f"docker network ls -q --filter {COMPOSE_OWNER}",
]
# A stop sent from this process is only trapped where SIGINT was not ignored
# when the test started, as it is for a background job of a non-interactive shell.
INT_TRAPPABLE = signal.getsignal(signal.SIGINT) is not signal.SIG_IGN
# Records argv and answers from ordered rules: glob, status, output, uses, action.
FAKE_ENGINE = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import fcntl, fnmatch, json, os, signal, sys, time
    name = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    line = " ".join([name, *args])
    store = os.environ.get("FAKE_STORE")
    inherited = store and any(
        os.path.realpath(f"/proc/self/fd/{fd}") == os.path.realpath(store)
        for fd in os.listdir("/proc/self/fd")
    )
    record = {"argv": [name, *args], "lock": bool(inherited), "pid": os.getpid()}
    record["tag"] = os.environ.get("VERIFY_IMAGE_TAG")
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(json.dumps(record) + "\\n")
    state_path = os.environ["FAKE_RULES"] + ".used"
    used = json.load(open(state_path)) if os.path.exists(state_path) else {}
    for index, rule in enumerate(json.load(open(os.environ["FAKE_RULES"]))):
        key = str(index)
        if not fnmatch.fnmatchcase(line, rule["match"]):
            continue
        if rule.get("uses") and used.get(key, 0) >= rule["uses"]:
            continue
        if not os.path.exists(rule.get("needs", "/")):
            continue
        used[key] = used.get(key, 0) + 1
        # Replace the state whole: engines of two runs can overlap.
        update = f"{state_path}.{os.getpid()}"
        json.dump(used, open(update, "w"))
        os.replace(update, state_path)
        if rule.get("iid"):
            with open(args[args.index("--iidfile") + 1], "w") as iid:
                iid.write(rule["iid"])
        if rule.get("probe_lock"):
            probe = os.open(store, os.O_RDONLY)
            try:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = "free"
            except BlockingIOError:
                held = "held"
            os.close(probe)
            with open(os.environ["FAKE_LOG"] + ".lock", "a") as result:
                result.write(held + "\\n")
        if rule.get("signal_group"):
            stop = rule["signal_group"]
            stop = getattr(signal, stop) if isinstance(stop, str) else signal.SIGTERM
            os.killpg(int(os.environ["FAKE_PGID"]), stop)
            time.sleep(0.5)
        if rule.get("kill_parent"):
            os.kill(os.getppid(), signal.SIGKILL)
        if rule.get("touch"):
            open(rule["touch"], "w").close()
        if rule.get("await"):
            deadline = time.monotonic() + 30
            while not os.path.exists(rule["await"]):
                if time.monotonic() > deadline:
                    sys.exit("fake engine: never saw " + rule["await"])
                time.sleep(0.05)
        if rule.get("late"):
            # Take effect only once teardown has ended and released the store.
            probe = os.open(store, os.O_RDONLY)
            fcntl.flock(probe, fcntl.LOCK_EX)
            os.close(probe)
            open(rule["late"], "w").close()
        if rule.get("ignore_term"):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(rule.get("sleep", 0))
        sys.stdout.write(rule.get("out", ""))
        sys.exit(rule.get("rc", 0))
    """
)
PROFILE_DUMP = """\
# Empty arrays are valid profile values; expand them without nounset.
set +u
printf 'PROFILE\\n'
for name in PODMAN_ODOO_DOCKERFILE PODMAN_ODOO_TAG PODMAN_DB_IMAGE \\
    PODMAN_DB_PASSWORD PODMAN_VOLUMES PODMAN_DB_OPTIONS PODMAN_ODOO_OPTIONS; do
    ref="$name[@]"
    printf '%s\\0' "$name" "${!ref}"
    printf '\\1\\0'
done
"""


def removal(kind, resources):
    """Return the expected Podman removal of owned resources of one kind."""
    grace = ["--time", "60"] if kind == "container" else []
    return " ".join(["podman", kind, "rm", "-f", *grace, resources])


def alive(pid):
    """Return whether PID is a live (not zombie) process."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state != "Z"


class EngineCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        # A space in every fixture path covers checkouts and TMPDIR with spaces.
        temporary = tempfile.TemporaryDirectory(prefix="verify runtime-")
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for engine in ("podman", "docker"):
            path = self.bin / engine
            path.write_text(FAKE_ENGINE)
            path.chmod(stat.S_IRWXU)
        self.log = self.tmp / "engine.log"
        self.rules = self.tmp / "rules.json"
        self.store = self.tmp / "rootless store"
        self.store.mkdir()
        self.scratch = self.tmp / "tmp dir"
        self.scratch.mkdir()

    def host(self):
        return [
            {"match": "podman --version", "out": "podman version 4.3.1\n"},
            {"match": "podman unshare true"},
            {
                "match": "podman info *",
                "out": f"true false false v1 cgroupfs |{self.store}|\n",
            },
        ]

    def harness(
        self,
        body,
        runtime="podman",
        profile="podman_profile_verify",
        rules=(),
        root=ROOT,
        env=None,
    ):
        """Run BODY after the entrypoint prologue; return the completed process."""
        self.rules.write_text(json.dumps([*rules, *self.host()]))
        Path(f"{self.rules}.used").unlink(missing_ok=True)
        prologue = textwrap.dedent(
            f"""\
            set -euo pipefail
            ROOT=$VERIFY_TEST_ROOT
            cd "$ROOT"
            export FAKE_PGID=$$
            source "$VERIFY_TEST_LIB"
            runtime_select
            VERIFY_PROJECT_NAME=proj
            VERIFY_IMAGE_TAG=tag
            COMPOSE=(docker compose -p proj -f compose.oca-document-page.yaml)
            COMPOSE_RUN_OPTIONS=(--no-deps)
            {profile}
            """
        )
        return self.run_bash(prologue + textwrap.dedent(body), runtime, root, env)

    def run_bash(self, script, runtime, root, env=None, args=()):
        """Run SCRIPT in its own session with the fake engines first on PATH."""
        environment = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "TMPDIR": str(self.scratch),
            "VERIFY_RUNTIME": runtime,
            "VERIFY_TEST_ROOT": str(root),
            "VERIFY_TEST_LIB": str(LIB),
            "FAKE_LOG": str(self.log),
            "FAKE_RULES": str(self.rules),
            "FAKE_STORE": str(self.store),
        }
        for name in (
            "POSTGRES_PASSWORD",
            "CONTAINER_HOST",
            "CONTAINER_CONNECTION",
            "VERIFY_TEARDOWN_SECONDS",
        ):
            environment.pop(name, None)
        environment.update(env or {})
        return subprocess.run(
            ["bash", "-c", script, *args],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            start_new_session=True,
            check=False,
        )

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def commands(self):
        return [" ".join(call["argv"]) for call in self.calls()]

    def profile(self, name, **kwargs):
        output = self.harness(PROFILE_DUMP, profile=name, **kwargs).stdout
        values = {}
        for group in output.split("PROFILE\n", 1)[1].split("\1\0")[:-1]:
            name, *items = group.split("\0")[:-1]
            values[name] = items
        return values

    def assert_no_residue(self):
        """No engine process outlives the run and TMPDIR is left empty."""
        self.assertFalse([call for call in self.calls() if alive(call["pid"])])
        self.assertEqual(list(self.scratch.iterdir()), [])

    @staticmethod
    def owned():
        """Rules listing one owned container, volume and network, once each."""
        return [
            {"match": listing, "out": resource, "uses": 1}
            for listing, resource in zip(
                INVENTORIES, ("c1\n", "v1\n", "n1\n"), strict=True
            )
        ]

    def assert_one_teardown(self):
        """One removal per owned kind, then the final absence checks, once."""
        commands = self.commands()
        for inventory in INVENTORIES:
            self.assertEqual(commands.count(inventory), 2, commands)
        self.assertEqual(
            [command for command in commands if " rm " in command],
            [
                removal("container", "c1"),
                removal("volume", "v1"),
                removal("network", "n1"),
            ],
        )
        self.assertEqual(commands[-3:], INVENTORIES)


class RuntimeSelectionTest(unittest.TestCase):
    """Entry points reject an invalid or non-local engine before any other work."""

    def run_entrypoint(self, entrypoint, value, podman="", env=None, extra=None):
        """Run ENTRYPOINT with recording stubs; EXTRA maps more stubs to bodies."""
        tools = {"docker": "", "podman": podman, "python3": "", "chmod": "", "git": ""}
        tools.update(extra or {})
        with tempfile.TemporaryDirectory(prefix="verify select-") as tmp:
            stub_bin = Path(tmp)
            log = shlex.quote(str(stub_bin / "calls.log"))
            for tool, body in tools.items():
                stub = stub_bin / tool
                stub.write_text(
                    f'#!/bin/sh\n{body}\necho "{tool} $*" >> {log}\nexit 99\n'
                )
                stub.chmod(stat.S_IRWXU)
            environment = {**os.environ, "PATH": f"{stub_bin}:{os.environ['PATH']}"}
            for name in ("CONTAINER_HOST", "CONTAINER_CONNECTION"):
                environment.pop(name, None)
            environment.update(env or {})
            environment["VERIFY_RUNTIME"] = value
            result = subprocess.run(
                [str(ROOT / "scripts" / entrypoint)],
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            calls = stub_bin / "calls.log"
            return result, calls.read_text() if calls.exists() else ""

    def test_invalid_selection_is_rejected_by_both_entrypoints(self):
        for entrypoint in ("verify", "verify-oca-document-page"):
            for value in ("bogus", "", "Docker", "podman-compose"):
                with self.subTest(entrypoint=entrypoint, value=value):
                    result, calls = self.run_entrypoint(entrypoint, value)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("Unsupported VERIFY_RUNTIME", result.stderr)
                    self.assertEqual(calls, "")

    def test_podman_requires_local_native_rootless_cli(self):
        version = '--version) echo "podman version 4.3.1"; exit 0;;'
        local = "unshare) exit 0;;"
        cases = {
            "shim": (
                {},
                'case "$1" in --version) echo "Docker version 29"; exit 0;; esac',
            ),
            "remote client": (
                {},
                f'case "$1" in {version} unshare) echo "cannot use command'
                ' with the remote podman client" >&2; exit 125;; esac',
            ),
            "rootful": (
                {},
                f'case "$1" in {version} unshare) echo "please use unshare'
                ' with rootless" >&2; exit 125;; esac',
            ),
            "rootful info": (
                {},
                f'case "$1" in {version} {local}'
                ' info) echo "false false false v2 systemd |/tmp|"; exit 0;; esac',
            ),
            "remote info": (
                {},
                f'case "$1" in {version} {local}'
                ' info) echo "true true false v2 systemd |/tmp|"; exit 0;; esac',
            ),
            "no store": (
                {},
                f'case "$1" in {version} {local}'
                ' info) echo "true false false v2 systemd ||"; exit 0;; esac',
            ),
            "CONTAINER_HOST": ({"CONTAINER_HOST": "ssh://example.invalid"}, ""),
            "CONTAINER_CONNECTION": ({"CONTAINER_CONNECTION": ""}, ""),
        }
        for entrypoint in ("verify", "verify-oca-document-page"):
            for name, (env, podman) in cases.items():
                with self.subTest(entrypoint=entrypoint, case=name):
                    result, calls = self.run_entrypoint(
                        entrypoint, "podman", podman, env
                    )
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertEqual(calls, "")

    def test_teardown_prerequisites_are_checked_before_any_work(self):
        """Both engines refuse unusable teardown tools or deadlines up front."""
        unsupported = 'echo "unrecognized option" >&2; exit 1'
        tool = "Verification teardown requires setsid --wait"
        deadline = "VERIFY_TEARDOWN_SECONDS must be a whole number"
        cases = [
            ({}, {"setsid": unsupported}, tool),
            ({}, {"timeout": unsupported}, tool),
            *(
                ({"VERIFY_TEARDOWN_SECONDS": value}, {}, deadline)
                for value in ("0", "-1", "5s", "1.5", "01", "1000000000")
            ),
        ]
        runs = [
            (entrypoint, runtime, *case)
            for entrypoint in ("verify", "verify-oca-document-page")
            for runtime in ("docker", "podman")
            for case in cases
        ]
        for entrypoint, runtime, env, extra, message in runs:
            with self.subTest(entrypoint=entrypoint, runtime=runtime, env=env, **extra):
                result, calls = self.run_entrypoint(
                    entrypoint, runtime, env=env, extra=extra
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(message, result.stderr)
                # No engine, build, compile or checkout command ran.
                self.assertEqual(calls, "")


class PodmanLifecycleTest(EngineCase):
    def test_remote_or_rootful_engine_is_refused_before_project_state(self):
        cases = {
            "remote client": [{"match": "podman unshare true", "rc": 125}],
            "remote info": [
                {
                    "match": "podman info *",
                    "out": f"true true false v1 cgroupfs |{self.store}|\n",
                }
            ],
            "missing store": [
                {
                    "match": "podman info *",
                    "out": f"true false false v1 cgroupfs |{self.tmp / 'absent'}|\n",
                }
            ],
            "relative store": [
                {"match": "podman info *", "out": "true false false v1 cgroupfs |.|\n"}
            ],
            "unexpected info": [
                {"match": "podman info *", "out": f"true false false {self.store}\n"}
            ],
        }
        for name, rules in cases.items():
            with self.subTest(name):
                self.log.unlink(missing_ok=True)
                result = self.harness("runtime_begin\n", rules=rules)
                self.assertEqual(result.returncode, 2, result.stderr)
                commands = self.commands()
                self.assertEqual(
                    commands[:2], ["podman --version", "podman unshare true"]
                )
                self.assertFalse(
                    [
                        c
                        for c in commands
                        if c.split()[1] not in ("--version", "unshare", "info")
                    ]
                )
        self.log.unlink(missing_ok=True)
        configured = self.harness(
            "runtime_begin\n", env={"CONTAINER_HOST": "ssh://example.invalid"}
        )
        self.assertEqual(configured.returncode, 2, configured.stderr)
        self.assertIn("unset CONTAINER_HOST", configured.stderr)
        self.assertEqual(self.commands(), [])

    def test_owned_teardown_removes_only_project_resources(self):
        result = self.harness(
            "runtime_begin\n",
            rules=[
                {
                    "match": f"podman ps -aq --filter {OWNER}",
                    "out": "c1\nc2\n",
                    "uses": 1,
                },
                {
                    "match": f"podman volume ls -q --filter {OWNER}",
                    "out": "v1\n",
                    "uses": 1,
                },
                {
                    "match": f"podman network ls -q --filter {OWNER}",
                    "out": "n1\n",
                    "uses": 1,
                },
            ],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = self.commands()
        label = "odoo-agile-delivery.verify.project=proj"
        self.assertIn(
            f"podman network create --internal --label {label} proj", commands
        )
        for name in ("postgres-data", "odoo-data"):
            self.assertIn(f"podman volume create --label {label} proj-{name}", commands)
        removals = [command for command in commands if " rm " in command]
        self.assertEqual(
            removals,
            [
                removal("container", "c1 c2"),
                removal("volume", "v1"),
                removal("network", "n1"),
            ],
        )
        self.assertIn("Verification teardown complete: proj", result.stderr)
        self.assertFalse(any(call["lock"] for call in self.calls()))
        self.assert_no_residue()

    def test_teardown_preserves_failure_and_reports_leaks(self):
        failed = self.harness("runtime_begin\nexit 7\n")
        self.assertEqual(failed.returncode, 7, failed.stderr)
        leaking = self.harness(
            "runtime_begin\n",
            rules=[{"match": f"podman ps -aq --filter {OWNER}", "out": "c1\n"}],
        )
        self.assertEqual(leaking.returncode, 1, leaking.stderr)
        self.assertIn("container resources remain for proj", leaking.stderr)
        self.assertIn(RUNBOOK, leaking.stderr)
        unreadable = self.harness(
            "runtime_begin\n",
            rules=[{"match": f"podman network ls -q --filter {OWNER}", "rc": 125}],
        )
        self.assertEqual(unreadable.returncode, 1, unreadable.stderr)
        self.assertIn("network absence query failed", unreadable.stderr)

    def test_failed_container_removal_is_not_hidden_by_empty_inventory(self):
        result = self.harness(
            "runtime_begin\n",
            rules=[
                {"match": f"podman ps -aq --filter {OWNER}", "out": "c1\n", "uses": 1},
                {"match": removal("container", "c1"), "rc": 125},
            ],
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Verification teardown failed", result.stderr)
        self.assertNotIn("resources remain", result.stderr)

    def test_term_during_teardown_is_honored_after_removal(self):
        result = self.harness(
            "runtime_begin\n",
            rules=[
                {"match": f"podman ps -aq --filter {OWNER}", "out": "c1\n", "uses": 1},
                {
                    "match": f"podman volume ls -q --filter {OWNER}",
                    "out": "v1\n",
                    "uses": 1,
                },
                {"match": removal("container", "*"), "signal_group": True},
            ],
        )
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertIn(removal("volume", "v1"), self.commands())
        self.assertIn("Verification teardown complete: proj", result.stderr)
        self.assertIn("Stop signal received during teardown", result.stderr)

    def test_term_during_teardown_inventory_does_not_skip_removal(self):
        for kind, listing in (
            ("container", f"podman ps -aq --filter {OWNER}"),
            ("volume", f"podman volume ls -q --filter {OWNER}"),
            ("network", f"podman network ls -q --filter {OWNER}"),
        ):
            with self.subTest(kind):
                self.log.unlink(missing_ok=True)
                result = self.harness(
                    "runtime_begin\n",
                    rules=[
                        {
                            "match": listing,
                            "out": "r1\n",
                            "uses": 1,
                            "signal_group": True,
                        }
                    ],
                )
                self.assertEqual(result.returncode, 143, result.stderr)
                commands = self.commands()
                self.assertIn(removal(kind, "r1"), commands)
                # Every final absence check still runs after the removal.
                final = [
                    f"podman ps -aq --filter {OWNER}",
                    f"podman volume ls -q --filter {OWNER}",
                    f"podman network ls -q --filter {OWNER}",
                ]
                self.assertEqual(commands[-3:], final)
                self.assertIn("Verification teardown complete: proj", result.stderr)
                self.assertIn("Stop signal received during teardown", result.stderr)
                self.assert_no_residue()

    def stops(self):
        """Two different stops when SIGINT can be trapped here, else two TERMs."""
        if INT_TRAPPABLE:
            return ("SIGTERM", "SIGINT"), 130
        return ("SIGTERM", "SIGTERM"), 143

    def test_repeated_group_stops_during_teardown_run_it_once(self):
        (first, second), status = self.stops()
        result = self.harness(
            "runtime_begin\n",
            rules=[
                *self.owned(),
                {"match": removal("container", "c1"), "signal_group": first},
                {"match": removal("volume", "v1"), "signal_group": second},
            ],
        )
        # The latest stop is honored after one complete teardown.
        self.assertEqual(result.returncode, status, result.stderr)
        self.assert_one_teardown()
        self.assertEqual(result.stderr.count("Verification teardown started"), 1)
        self.assertIn("Verification teardown complete: proj", result.stderr)
        self.assertIn(f"honored after teardown (status {status})", result.stderr)
        self.assert_no_residue()

    def test_stop_during_the_run_starts_teardown_itself(self):
        cases = [("TERM", 143)] + ([("INT", 130)] if INT_TRAPPABLE else [])
        for stop, status in cases:
            with self.subTest(stop):
                self.log.unlink(missing_ok=True)
                result = self.harness(
                    f"runtime_begin\nkill -{stop} $$\necho unreachable\n",
                    rules=[
                        *self.owned(),
                        # A further stop during teardown keeps the first status.
                        {"match": removal("volume", "v1"), "signal_group": True},
                    ],
                )
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertNotIn("unreachable", result.stdout)
                self.assert_one_teardown()
                self.assertIn(f"(status {status})", result.stderr)
                self.assert_no_residue()

    def test_stop_as_the_exit_trap_begins_still_tears_down(self):
        # The stop arrives inside the EXIT trap before teardown is requested.
        result = self.harness(
            "runtime_begin\ntrap 'kill -TERM $$; runtime_on_exit' EXIT\nexit 0\n",
            rules=self.owned(),
        )
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assert_one_teardown()
        self.assertEqual(result.stderr.count("Verification teardown started"), 1)
        self.assertIn("Verification teardown complete: proj", result.stderr)
        self.assert_no_residue()

    def test_stop_during_project_creation_tears_down(self):
        result = self.harness(
            "runtime_begin\necho unreachable\n",
            rules=[
                *self.owned(),
                {"match": "podman network create *", "signal_group": True},
            ],
        )
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertNotIn("unreachable", result.stdout)
        self.assert_one_teardown()
        self.assert_no_residue()

    def test_failure_keeps_precedence_over_a_stop_during_teardown(self):
        result = self.harness(
            "runtime_begin\nexit 7\n",
            rules=[
                *self.owned(),
                {"match": removal("container", "c1"), "signal_group": True},
            ],
        )
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assert_one_teardown()
        self.assertIn("Stop signal received during teardown", result.stderr)

    def test_killed_verifier_is_still_torn_down_under_the_lock(self):
        result = self.harness(
            "runtime_begin\nkill -KILL $$\n",
            rules=[
                *self.owned(),
                {"match": removal("container", "c1"), "probe_lock": True},
            ],
        )
        self.assertEqual(result.returncode, -signal.SIGKILL, result.stderr)
        # The guardian tore down on its own and kept the store lock meanwhile.
        self.assert_one_teardown()
        self.assertEqual(Path(f"{self.log}.lock").read_text(), "held\n")
        self.assertFalse(any(call["lock"] for call in self.calls()))
        self.assert_no_residue()

    def test_create_outliving_a_killed_run_is_refused_by_the_next(self):
        """Known limit: a create in flight at SIGKILL can finish after teardown."""
        late = str(self.tmp / "late network")
        rules = [
            {"match": "podman network create *", "kill_parent": True, "late": late},
            {
                "match": f"podman network ls -q --filter {SURVIVOR}*",
                "out": "late\n",
                "needs": late,
            },
        ]
        killed = self.harness("runtime_begin\n", rules=rules)
        self.assertEqual(killed.returncode, -signal.SIGKILL, killed.stderr)
        # Teardown ended with nothing to remove before the network appeared.
        commands = self.commands()
        self.assertEqual(commands[-3:], INVENTORIES)
        self.assertFalse(any(" rm " in command for command in commands))
        self.assertTrue(Path(late).exists())
        self.assert_no_residue()
        self.log.unlink()
        refused = self.harness("runtime_begin\n", rules=rules)
        self.assertEqual(refused.returncode, 75, refused.stderr)
        self.assertIn(f"{RUNBOOK} (Survivors)", refused.stderr)
        commands = self.commands()
        self.assertFalse(any("create" in command for command in commands))
        self.assertFalse(any(" rm " in command for command in commands))

    def test_lost_guardian_fails_the_run_without_claiming_teardown(self):
        """Known limit: a run whose guardian is killed cannot remove its project."""
        result = self.harness(
            'runtime_begin\nkill -KILL "$VERIFY_GUARD_CHILD"\n', rules=self.owned()
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Verification teardown failed", result.stderr)
        self.assertIn(RUNBOOK, result.stderr)
        self.assertNotIn("teardown complete", result.stderr)
        commands = self.commands()
        self.assertTrue(any("create" in command for command in commands))
        self.assertFalse(any(" rm " in command for command in commands))
        self.assert_no_residue()

    def test_hung_teardown_is_bounded_and_fails(self):
        started = time.monotonic()
        result = self.harness(
            "runtime_begin\n",
            rules=[
                {"match": f"podman ps -aq --filter {OWNER}", "out": "c1\n", "uses": 1},
                {"match": removal("container", "c1"), "sleep": 40},
            ],
            env={"VERIFY_TEARDOWN_SECONDS": "2"},
        )
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("teardown exceeded 2s", result.stderr)
        self.assertIn("Verification teardown failed", result.stderr)
        self.assertIn(RUNBOOK, result.stderr)
        self.assert_no_residue()

    def test_overlap_and_survivors_refuse_before_project_creation(self):
        holder = os.open(self.store, os.O_RDONLY)
        self.addCleanup(os.close, holder)
        fcntl.flock(holder, fcntl.LOCK_EX)
        # Another runtime directory or lock path does not split the store lock.
        elsewhere = {
            "XDG_RUNTIME_DIR": str(self.tmp),
            "VERIFY_PODMAN_LOCK": str(self.tmp / "other.lock"),
        }
        for env in ({}, elsewhere):
            with self.subTest(env=sorted(env)):
                self.log.unlink(missing_ok=True)
                overlap = self.harness("runtime_begin\n", env=env)
                self.assertEqual(overlap.returncode, 75, overlap.stderr)
                self.assertIn("refusing to overlap", overlap.stderr)
                # Refused after the local host check, before any inventory.
                self.assertEqual(self.commands()[-1].split()[1], "info")
        fcntl.flock(holder, fcntl.LOCK_UN)
        for rule in (
            {"match": f"podman volume ls -q --filter {SURVIVOR}", "out": "other\n"},
            {"match": f"podman ps -aq --filter {SURVIVOR}", "rc": 125},
        ):
            with self.subTest(rule=rule["match"]):
                self.log.unlink(missing_ok=True)
                refused = self.harness("runtime_begin\n", rules=[rule])
                self.assertEqual(refused.returncode, 75, refused.stderr)
                commands = self.commands()
                self.assertFalse(any("create" in command for command in commands))
                self.assertFalse(any(" rm " in command for command in commands))

    def recovery_store(self):
        """Resolve the store with the runbook's own Survivors command."""
        runbook = (ROOT / RUNBOOK).read_text().splitlines()
        (command,) = [line for line in runbook if line.startswith("store=$(podman")]
        result = self.harness(
            f"{command}\nprintf 'STORE=%s|\\n' \"$store\"\n",
            rules=[
                {
                    "match": "podman info --format {{.Store.GraphRoot}}|",
                    "out": f"{self.store}|\n",
                }
            ],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.rsplit("STORE=", 1)[1].removesuffix("|\n")

    def test_store_with_trailing_space_is_locked_exactly(self):
        # The exact store ends in a space; its trimmed sibling also exists.
        sibling = self.store
        self.store = Path(f"{sibling} ")
        self.store.mkdir()
        self.assertEqual(self.recovery_store(), str(self.store))
        # A competing recovery on the exact store excludes the verifier.
        holder = os.open(self.recovery_store(), os.O_RDONLY)
        self.addCleanup(os.close, holder)
        fcntl.flock(holder, fcntl.LOCK_EX)
        refused = self.harness("runtime_begin\n")
        self.assertEqual(refused.returncode, 75, refused.stderr)
        self.assertIn("refusing to overlap", refused.stderr)
        self.assertFalse(any("create" in command for command in self.commands()))
        fcntl.flock(holder, fcntl.LOCK_UN)
        # A lock on the trimmed sibling is another store and does not exclude it;
        # while the verifier runs, it holds the exact store against recovery.
        other = os.open(sibling, os.O_RDONLY)
        self.addCleanup(os.close, other)
        fcntl.flock(other, fcntl.LOCK_EX)
        self.log.unlink(missing_ok=True)
        result = self.harness(
            "runtime_begin\n",
            rules=[{"match": "podman network create *", "probe_lock": True}],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(f"{self.log}.lock").read_text(), "held\n")
        self.assert_no_residue()

    def test_survivor_refusal_points_to_the_runbook(self):
        refused = self.harness(
            "runtime_begin\n",
            rules=[{"match": f"podman ps -aq --filter {SURVIVOR}", "out": "other\n"}],
        )
        self.assertEqual(refused.returncode, 75, refused.stderr)
        self.assertIn(f"{RUNBOOK} (Survivors)", refused.stderr)

    def test_bounded_readiness_requires_tcp_query(self):
        running = {"match": "podman inspect *", "out": "running\n"}
        psql = "podman exec --env PGPASSWORD=odoo proj-db psql -h db *"
        ready = self.harness(
            "podman_wait_for_db\n",
            rules=[
                running,
                {"match": "podman exec proj-db pg_isready *", "rc": 2, "uses": 1},
                {"match": psql, "out": "1\n"},
            ],
        )
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertIn("Podman database ready after", ready.stdout)
        never = self.harness(
            "VERIFY_DB_READY_SECONDS=3 podman_wait_for_db\n", rules=[running]
        )
        self.assertEqual(never.returncode, 1, never.stderr)
        self.assertIn("not ready within 3s", never.stderr)
        stopped = self.harness(
            "podman_wait_for_db\n",
            rules=[{"match": "podman inspect *", "out": "exited\n"}],
        )
        self.assertEqual(stopped.returncode, 1, stopped.stderr)
        self.assertIn("stopped before readiness", stopped.stderr)

    def test_readiness_success_after_the_deadline_is_a_timeout(self):
        started = time.monotonic()
        late = self.harness(
            "VERIFY_DB_READY_SECONDS=1 podman_wait_for_db\n",
            rules=[
                {"match": "podman inspect *", "out": "running\n"},
                {
                    "match": "podman exec --env PGPASSWORD=odoo proj-db psql -h db *",
                    "out": "1\n",
                    "sleep": 3,
                },
            ],
        )
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(late.returncode, 1, late.stderr)
        self.assertNotIn("ready after", late.stdout)
        self.assertIn("not ready within 1s", late.stderr)
        self.assert_no_residue()

    def test_stalled_database_logs_do_not_hold_up_teardown(self):
        cases = {
            "stopped before readiness": ("exited", {}),
            # No readiness time is left, and the engine ignores TERM.
            "not ready within 2s": ("running", {"ignore_term": True}),
        }
        for message, (state, stall) in cases.items():
            with self.subTest(message):
                self.log.unlink(missing_ok=True)
                started = time.monotonic()
                result = self.harness(
                    "runtime_begin\nVERIFY_DB_READY_SECONDS=2 podman_wait_for_db\n",
                    rules=[
                        *self.owned(),
                        {"match": "podman inspect *", "out": f"{state}\n"},
                        {"match": "podman logs *", "sleep": 40, **stall},
                    ],
                )
                self.assertLess(time.monotonic() - started, 20)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
                logs = "podman logs --tail 50 proj-db"
                self.assertEqual(self.commands().count(logs), 1)
                self.assert_one_teardown()
                self.assertIn("Verification teardown complete: proj", result.stderr)
                self.assertFalse(any(call["lock"] for call in self.calls()))
                self.assert_no_residue()

    def test_build_runs_by_built_id_from_qualified_base(self):
        cases = {
            "podman_profile_verify": "docker.io/library/odoo:19.0",
            "podman_profile_oca_document_page": "docker.io/library/odoo@sha256:"
            "144175ec0039d52daff1d79f7e51c9281ca3c98b96c830feb49d09764a9f5d7c",
        }
        for profile, base in cases.items():
            with self.subTest(profile):
                self.log.unlink(missing_ok=True)
                result = self.harness(
                    'runtime_build_odoo\nprintf "id=%s\\n" "$RUNTIME_ODOO_IMAGE"\n',
                    profile=profile,
                    rules=[{"match": "podman build *", "iid": "sha256:built"}],
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("id=sha256:built", result.stdout)
                build = self.calls()[-1]["argv"]
                self.assertEqual(build[build.index("--from") + 1], base)
        failed = self.harness(
            "runtime_build_odoo\n", rules=[{"match": "podman build *", "rc": 125}]
        )
        self.assertEqual(failed.returncode, 125, failed.stderr)
        self.assert_no_residue()

    def test_odoo_runs_are_isolated_and_replace_the_addons_mount(self):
        result = self.harness(
            f"""\
            RUNTIME_ODOO_IMAGE=sha256:built
            runtime_odoo --stdin --addons {PRIOR} -- odoo shell -d x
            runtime_odoo -- odoo --stop-after-init
            """
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        shell, plain = (call["argv"] for call in self.calls()[-2:])
        image = shell.index("sha256:built")
        options = shell[:image]
        self.assertEqual(shell[image + 1 :], ["odoo", "shell", "-d", "x"])
        mounts = [options[i + 1] for i, arg in enumerate(options) if arg == "--volume"]
        self.assertEqual(
            [mount for mount in mounts if ":/mnt/extra-addons" in mount],
            [f"{PRIOR}:/mnt/extra-addons:ro"],
        )
        for expected in ("--interactive", "--read-only", "--rm"):
            self.assertIn(expected, options)
        self.assertEqual(options[options.index("--network") + 1], "proj")
        self.assertFalse(PUBLISH & set(options))
        self.assertNotIn("--interactive", plain)
        self.assertIn(f"{ROOT}/addons:/mnt/extra-addons:ro", plain)

    def test_checkout_path_with_spaces_stays_one_argument(self):
        root = self.tmp / "review checkout"
        root.mkdir()
        result = self.harness(
            "RUNTIME_ODOO_IMAGE=sha256:built\nruntime_odoo -- odoo --stop-after-init\n",
            root=root,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.calls()[-1]["argv"]
        for mount in (
            f"{root}/config/odoo.conf:/etc/odoo/odoo.conf:ro",
            f"{root}/scripts/probes:/mnt/probes:ro",
            f"{root}/addons:/mnt/extra-addons:ro",
        ):
            self.assertIn(mount, argv)

    def test_native_password_comes_from_the_exported_environment_only(self):
        root = self.tmp / "checkout"
        root.mkdir()
        marker = self.tmp / "sourced"
        (root / ".env").write_text(
            f"POSTGRES_PASSWORD=from-dotenv\ntouch {shlex.quote(str(marker))}\n"
        )
        default = self.profile("podman_profile_verify", root=root)
        self.assertEqual(default["PODMAN_DB_PASSWORD"], ["odoo"])
        exported = self.profile(
            "podman_profile_verify",
            root=root,
            env={"POSTGRES_PASSWORD": "exported"},
        )
        self.assertEqual(exported["PODMAN_DB_PASSWORD"], ["exported"])
        self.assertFalse(marker.exists())


class DockerLifecycleTest(EngineCase):
    def test_compose_run_arguments_are_unchanged(self):
        result = self.harness(
            f"""\
            runtime_odoo --stdin --addons {PRIOR} -- odoo shell -d x
            runtime_odoo -- odoo --stop-after-init
            runtime_db_exec dropdb -U odoo --if-exists x
            """,
            runtime="docker",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        compose = "docker compose -p proj -f compose.oca-document-page.yaml"
        run = f"{compose} run --rm --no-deps"
        self.assertEqual(
            self.commands(),
            [
                f"{run} -T -v {PRIOR}:/mnt/extra-addons:ro odoo odoo shell -d x",
                f"{run} odoo odoo --stop-after-init",
                f"{compose} exec -T db dropdb -U odoo --if-exists x",
            ],
        )

    def test_term_during_compose_teardown_is_honored_after_removal(self):
        result = self.harness(
            "runtime_begin\n",
            runtime="docker",
            rules=[{"match": "docker compose * down *", "signal_group": True}],
        )
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertEqual(self.commands(), COMPOSE_TEARDOWN)
        self.assertIn("Verification teardown complete: proj", result.stderr)
        self.assertNotIn(RUNBOOK, result.stderr)
        self.assert_no_residue()


class TeardownCodeTest(EngineCase):
    """Teardown code is captured before project creation, or nothing is created."""

    def test_teardown_survives_loss_of_the_library(self):
        losses = {
            "removed": 'unlink -- "$VERIFY_TEST_LIB"',
            "replaced": 'printf "exit 9\\n" > "$VERIFY_TEST_LIB"',
        }
        ends = {"exit 0": 0, "kill -TERM $$": 143, "kill -KILL $$": -signal.SIGKILL}
        # Only this private copy is lost; the Compose files stay in place.
        lib = self.tmp / "private runtime.sh"
        cases = itertools.product(("docker", "podman"), losses, ends)
        for runtime, loss, end in cases:
            with self.subTest(runtime=runtime, loss=loss, end=end):
                self.log.unlink(missing_ok=True)
                shutil.copy(LIB, lib)
                result = self.harness(
                    f"runtime_begin\n{losses[loss]}\n{end}\n",
                    runtime=runtime,
                    rules=self.owned(),
                    env={"VERIFY_TEST_LIB": str(lib)},
                )
                self.assertEqual(result.returncode, ends[end], result.stderr)
                self.assertEqual(lib.exists(), loss == "replaced")
                if runtime == "podman":
                    self.assert_one_teardown()
                else:
                    self.assertEqual(self.commands(), COMPOSE_TEARDOWN)
                self.assertNotIn("Verification teardown failed", result.stderr)
                self.assert_no_residue()

    def test_failed_guardian_startup_creates_nothing(self):
        faults = {
            "exits early": "runtime_guard() { return 1; }",
            "incomplete": "unset -f runtime_teardown",
            "never ready": "runtime_guard() { IFS= read -r _ || true; }",
        }
        cases = [
            *itertools.product(("docker", "podman"), ("exits early", "incomplete")),
            # Waits out the startup bound, which does not depend on the engine.
            ("podman", "never ready"),
        ]
        for runtime, fault in cases:
            with self.subTest(runtime=runtime, fault=fault):
                self.log.unlink(missing_ok=True)
                result = self.harness(
                    f"{faults[fault]}\nruntime_begin\necho unreachable\n",
                    runtime=runtime,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("refusing to start", result.stderr)
                self.assertNotIn("unreachable", result.stdout)
                commands = self.commands()
                if runtime == "docker":
                    self.assertEqual(commands, [])
                self.assertFalse(any("create" in command for command in commands))
                self.assertFalse(any(" rm " in command for command in commands))
                self.assert_no_residue()


class ProjectIdentityTest(EngineCase):
    """Real entrypoints never share a project, even with one basename and PID."""

    def checkout(self):
        """Copy the entrypoints to a minimal checkout and stub their Python steps."""
        root = self.tmp / "Same Checkout"
        for name in ("scripts/lib", "scripts/probes", "config", "addons"):
            (root / name).mkdir(parents=True)
        for name in ("verify", "verify-oca-document-page", "lib/runtime.sh"):
            shutil.copy(ROOT / "scripts" / name, root / "scripts" / name)
        (root / "config" / "odoo.conf").touch()
        stub = self.bin / "python3"
        stub.write_text(
            '#!/bin/sh\ncase "$1" in\n'
            "*/ci_selection.py) printf '%s\\n' full addon addon reason ;;\n"
            "-m) ;;\n"
            f'*) exec {shlex.quote(sys.executable)} "$@" ;;\nesac\n'
        )
        stub.chmod(stat.S_IRWXU)
        return root

    def test_delayed_cleanup_never_targets_a_successor(self):
        root = self.checkout()
        for entrypoint, prefix in (
            ("verify", "odoo-agile-verify"),
            ("verify-oca-document-page", "odoo-agile-oca-verify"),
        ):
            with self.subTest(entrypoint):
                self.log.unlink(missing_ok=True)
                Path(f"{self.rules}.used").unlink(missing_ok=True)
                live = str(self.tmp / f"{entrypoint} successor live")
                cleaned = str(self.tmp / f"{entrypoint} predecessor cleaned")
                build = "docker compose * build odoo"
                rules = [
                    # The first run is killed. Its cleanup waits until the second
                    # run is live, which then outlasts that whole cleanup.
                    {"match": build, "uses": 1, "kill_parent": True},
                    {"match": build, "touch": live, "await": cleaned, "rc": 7},
                    {"match": "docker compose * down *", "await": live},
                    {"match": "docker network ls *", "touch": cleaned},
                ]
                self.rules.write_text(json.dumps(rules))
                # $$ is the same in both subshells, as if the PID were reused.
                result = self.run_bash(
                    '(source "$0")\n(source "$0")\n',
                    "docker",
                    root,
                    args=[str(root / "scripts" / entrypoint)],
                )
                self.assertEqual(result.returncode, 7, result.stderr)
                self.assert_separate_projects(root, prefix)
                self.assert_no_residue()

    def assert_separate_projects(self, root, prefix):
        """Two builds share an image tag; each cleanup names only its own project."""
        commands = self.commands()
        builds = [c for c in self.calls() if c["argv"][-2:] == ["build", "odoo"]]
        first, second = (c["argv"][c["argv"].index("-p") + 1] for c in builds)
        self.assertNotEqual(first, second)
        self.assertEqual(first.rsplit("-", 1)[1], second.rsplit("-", 1)[1])
        tag = hashlib.sha256(str(root).encode()).hexdigest()
        self.assertEqual([c["tag"] for c in builds], [tag, tag])
        self.assertEqual(sum(" down " in command for command in commands), 2)
        for name, call in zip((first, second), builds, strict=True):
            self.assertRegex(name, rf"^{prefix}-same-checkout-\d+-\d+$")
            compose = " ".join(call["argv"][:-2])
            label = f"label=com.docker.compose.project={name}"
            self.assertEqual(
                [command for command in commands if name in command][-4:],
                [
                    f"{compose} down --volumes --remove-orphans",
                    f"docker container ls -aq --filter {label}",
                    f"docker volume ls -q --filter {label}",
                    f"docker network ls -q --filter {label}",
                ],
            )


class HelperTest(EngineCase):
    def test_image_references_are_qualified_like_docker(self):
        cases = {
            "odoo:19.0": "docker.io/library/odoo:19.0",
            "postgres@sha256:ab": "docker.io/library/postgres@sha256:ab",
            "user/repo:1": "docker.io/user/repo:1",
            "ghcr.io/org/repo:1": "ghcr.io/org/repo:1",
            "localhost/image:tag": "localhost/image:tag",
            "registry:5000/image": "registry:5000/image",
        }
        body = "".join(f"runtime_qualify_image '{ref}'\n" for ref in cases)
        result = self.harness(body)
        self.assertEqual(
            result.stdout.splitlines()[-len(cases) :], list(cases.values())
        )

    def test_unreadable_inputs_fail_closed(self):
        tree = self.tmp / "input tree"
        addon = tree / "addon"
        addon.mkdir(parents=True)
        source = addon / "models.py"
        source.write_text("VALUE = 1\n")
        guard = f"runtime_require_public_inputs {shlex.quote(str(tree))}\n"
        for path, mode in ((source, 0o640), (addon, 0o750)):
            with self.subTest(path=path.name):
                # Fixture modes must not depend on the caller umask.
                tree.chmod(0o755)
                addon.chmod(0o755)
                source.chmod(0o644)
                path.chmod(mode)
                result = self.harness(guard)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(str(path), result.stderr)
        addon.chmod(0o755)
        source.chmod(0o644)
        tree.chmod(0o755)
        self.assertEqual(self.harness(guard).returncode, 0)


def compose_available():
    if not shutil.which("docker"):
        return False
    probe = subprocess.run(["docker", "compose", "version"], capture_output=True)
    return probe.returncode == 0


@unittest.skipUnless(
    compose_available(),
    "Docker Compose unavailable; this file contract runs on Docker hosts and CI",
)
class ComposeContractTest(EngineCase):
    """The Podman profiles mirror the Compose services they replace."""

    def compose(self, *files):
        command = ["docker", "compose"]
        for name in files:
            command += ["-f", name]
        output = subprocess.check_output(
            [*command, "config", "--format", "json"],
            cwd=ROOT,
            env={**os.environ, "VERIFY_IMAGE_TAG": "tag", "POSTGRES_PASSWORD": "odoo"},
        )
        return json.loads(output)["services"]

    @staticmethod
    def mounts(options):
        found = set()
        for flag, value in zip(options, options[1:], strict=False):
            if flag == "--volume":
                source, target, *mode = value.split(":")
                found.add((source.removeprefix("proj-"), target, mode == ["ro"]))
            elif flag == "--tmpfs":
                found.add(("tmpfs", value, False))
        return found

    @staticmethod
    def service_mounts(service):
        found = {("tmpfs", path, False) for path in service.get("tmpfs", [])}
        for volume in service.get("volumes", []):
            found.add(
                (volume["source"], volume["target"], bool(volume.get("read_only")))
            )
        return found

    def assert_profile(self, profile, services):
        db, odoo = services["db"], services["odoo"]
        password = profile["PODMAN_DB_PASSWORD"][0]
        self.assertEqual(profile["PODMAN_DB_IMAGE"], [db["image"]])
        self.assertEqual(
            db["environment"],
            {
                "POSTGRES_DB": "postgres",
                "POSTGRES_USER": "odoo",
                "POSTGRES_PASSWORD": password,
            },
        )
        self.assertEqual(
            self.mounts(profile["PODMAN_DB_OPTIONS"]), self.service_mounts(db)
        )
        self.assertEqual(
            odoo["environment"],
            {"HOST": "db", "PORT": "5432", "USER": "odoo", "PASSWORD": password},
        )
        options = profile["PODMAN_ODOO_OPTIONS"]
        expected = self.service_mounts(odoo)
        # runtime_odoo adds the replaceable addons mount to every Odoo run.
        expected.remove((str(ROOT / "addons"), "/mnt/extra-addons", True))
        self.assertEqual(self.mounts(options), expected)
        self.assertEqual("--read-only" in options, bool(odoo.get("read_only")))
        self.assertFalse(PUBLISH & set(options))
        self.assertEqual(
            profile["PODMAN_ODOO_DOCKERFILE"], [odoo["build"]["dockerfile"]]
        )
        self.assertEqual(profile["PODMAN_ODOO_TAG"], [f"localhost/{odoo['image']}"])
        named = {
            mount[0]
            for mount in expected | self.service_mounts(db)
            if not mount[0].startswith(("/", "tmpfs"))
        }
        self.assertEqual(set(profile["PODMAN_VOLUMES"]), named)

    def test_verify_profile_matches_compose(self):
        services = self.compose("compose.yaml", "compose.verify.yaml")
        self.assertTrue(services["odoo"]["read_only"])
        self.assert_profile(self.profile("podman_profile_verify"), services)

    def test_oca_profile_matches_compose(self):
        services = self.compose("compose.oca-document-page.yaml")
        self.assert_profile(self.profile("podman_profile_oca_document_page"), services)
