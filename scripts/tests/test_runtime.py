"""Exercise the verifier engine boundary with recording fake engines."""

import fcntl
import json
import os
import shutil
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OWNER = "label=odoo-agile-delivery.verify.project=proj"
SURVIVOR = "label=odoo-agile-delivery.verify.project"
PRIOR = "/prior/addons"
PUBLISH = {"-p", "--publish", "--publish-all", "-P"}
# Records argv and answers from ordered rules: glob, status, output, uses, action.
FAKE_ENGINE = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import fnmatch, json, os, signal, sys, time
    name = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    line = " ".join([name, *args])
    lock = os.environ.get("VERIFY_PODMAN_LOCK")
    inherited = lock and any(
        os.path.realpath(f"/proc/self/fd/{fd}") == os.path.realpath(lock)
        for fd in os.listdir("/proc/self/fd")
    )
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(json.dumps({"argv": [name, *args], "lock": bool(inherited)}) + "\\n")
    state_path = os.environ["FAKE_RULES"] + ".used"
    used = json.load(open(state_path)) if os.path.exists(state_path) else {}
    for index, rule in enumerate(json.load(open(os.environ["FAKE_RULES"]))):
        key = str(index)
        if not fnmatch.fnmatchcase(line, rule["match"]):
            continue
        if rule.get("uses") and used.get(key, 0) >= rule["uses"]:
            continue
        used[key] = used.get(key, 0) + 1
        json.dump(used, open(state_path, "w"))
        if rule.get("iid"):
            with open(args[args.index("--iidfile") + 1], "w") as iid:
                iid.write(rule["iid"])
        if rule.get("signal_group"):
            os.killpg(int(os.environ["FAKE_PGID"]), signal.SIGTERM)
            time.sleep(0.5)
        sys.stdout.write(rule.get("out", ""))
        sys.exit(rule.get("rc", 0))
    """
)
HOST = [
    {"match": "podman --version", "out": "podman version 4.3.1\n"},
    {"match": "podman info *", "out": "true v1 cgroupfs\n"},
]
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


class EngineCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        temporary = tempfile.TemporaryDirectory(prefix="verify-runtime-")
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
        self.lock = self.tmp / "verify.lock"

    def harness(
        self, body, runtime="podman", profile="podman_profile_verify", rules=()
    ):
        """Run BODY after the entrypoint prologue; return the completed process."""
        self.rules.write_text(json.dumps([*rules, *HOST]))
        Path(f"{self.rules}.used").unlink(missing_ok=True)
        prologue = textwrap.dedent(
            f"""\
            set -euo pipefail
            ROOT={ROOT}
            export FAKE_PGID=$$
            source "$ROOT/scripts/lib/runtime.sh"
            runtime_select
            VERIFY_PROJECT_NAME=proj
            VERIFY_IMAGE_TAG=tag
            COMPOSE=(docker compose -p proj -f compose.oca-document-page.yaml)
            COMPOSE_RUN_OPTIONS=(--no-deps)
            {profile}
            """
        )
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "VERIFY_RUNTIME": runtime,
            "VERIFY_PODMAN_LOCK": str(self.lock),
            "FAKE_LOG": str(self.log),
            "FAKE_RULES": str(self.rules),
        }
        env.pop("POSTGRES_PASSWORD", None)
        return subprocess.run(
            ["bash", "-c", prologue + textwrap.dedent(body)],
            env=env,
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


class RuntimeSelectionTest(unittest.TestCase):
    """Entry points reject an invalid engine before any other work."""

    def run_entrypoint(self, entrypoint, value, podman=""):
        with tempfile.TemporaryDirectory(prefix="verify-select-") as tmp:
            stub_bin = Path(tmp)
            log = stub_bin / "calls.log"
            for tool in ("docker", "podman", "python3", "chmod", "git"):
                stub = stub_bin / tool
                body = podman if tool == "podman" else ""
                stub.write_text(
                    f'#!/bin/sh\n{body}\necho "{tool} $*" >> "{log}"\nexit 99\n'
                )
                stub.chmod(stat.S_IRWXU)
            env = {**os.environ, "PATH": f"{stub_bin}:{os.environ['PATH']}"}
            env["VERIFY_RUNTIME"] = value
            result = subprocess.run(
                [str(ROOT / "scripts" / entrypoint)],
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            return result, log.read_text() if log.exists() else ""

    def test_invalid_selection_is_rejected_by_both_entrypoints(self):
        for entrypoint in ("verify", "verify-oca-document-page"):
            for value in ("bogus", "", "Docker", "podman-compose"):
                with self.subTest(entrypoint=entrypoint, value=value):
                    result, calls = self.run_entrypoint(entrypoint, value)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("Unsupported VERIFY_RUNTIME", result.stderr)
                    self.assertEqual(calls, "")

    def test_podman_requires_native_rootless_cli(self):
        cases = {
            "shim": 'case "$1" in --version) echo "Docker version 29"; exit 0;; esac',
            "rootful": 'case "$1" in --version) echo "podman version 4.3.1"; exit 0;;'
            ' info) echo "false v2 systemd"; exit 0;; esac',
        }
        for entrypoint in ("verify", "verify-oca-document-page"):
            for name, podman in cases.items():
                with self.subTest(entrypoint=entrypoint, case=name):
                    result, calls = self.run_entrypoint(entrypoint, "podman", podman)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertEqual(calls, "")


class PodmanLifecycleTest(EngineCase):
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

    def test_teardown_preserves_failure_and_reports_leaks(self):
        failed = self.harness("runtime_begin\nexit 7\n")
        self.assertEqual(failed.returncode, 7, failed.stderr)
        leaking = self.harness(
            "runtime_begin\n",
            rules=[{"match": f"podman ps -aq --filter {OWNER}", "out": "c1\n"}],
        )
        self.assertEqual(leaking.returncode, 1, leaking.stderr)
        self.assertIn("container resources remain for proj", leaking.stderr)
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

    def test_overlap_and_survivors_refuse_before_project_creation(self):
        with self.lock.open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            overlap = self.harness("runtime_begin\n")
        self.assertEqual(overlap.returncode, 75, overlap.stderr)
        self.assertIn("refusing to overlap", overlap.stderr)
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
        filter_ = "label=com.docker.compose.project=proj"
        self.assertEqual(
            self.commands()[-3:],
            [
                f"docker container ls -aq --filter {filter_}",
                f"docker volume ls -q --filter {filter_}",
                f"docker network ls -q --filter {filter_}",
            ],
        )
        self.assertIn("Verification teardown complete: proj", result.stderr)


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
        tree = self.tmp / "tree"
        addon = tree / "addon"
        addon.mkdir(parents=True)
        source = addon / "models.py"
        source.write_text("VALUE = 1\n")
        guard = f"runtime_require_public_inputs {tree}\n"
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

    def profile(self, name):
        output = self.harness(PROFILE_DUMP, profile=name).stdout
        values = {}
        for group in output.split("PROFILE\n", 1)[1].split("\1\0")[:-1]:
            name, *items = group.split("\0")[:-1]
            values[name] = items
        return values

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
