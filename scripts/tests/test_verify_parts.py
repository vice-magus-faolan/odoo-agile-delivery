"""Contract of VERIFY_PART: the CI parts together are exactly one full run."""

import ast
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Record each engine call with a digest of its piped input, but run nothing.
DOCKER = """#!/bin/bash
input=-
if [[ " $* " == *" -T "* ]]; then input=$(sha256sum | cut -d " " -f 1); fi
echo "$input $*" >> "$CALLS"
if [[ -n $FAIL_RUN && " $* " == *" run --rm "* ]]; then
    (( $(grep -c " run --rm " "$CALLS") != FAIL_RUN ))
fi
"""
# The verifier discovers this module, so its own unit step must not recurse.
PYTHON = """#!/bin/bash
if [[ $1 == -m && ( $2 == unittest || $2 == compileall ) ]]; then exit 0; fi
exec "$REAL_PYTHON" "$@"
"""


class Run:
    def __init__(self, stubs, part=None, fail_run="", args=()):
        calls = stubs / "calls"
        calls.write_text("")
        env = dict(
            os.environ,
            PATH=os.pathsep.join([str(stubs), os.environ["PATH"]]),
            CALLS=str(calls),
            FAIL_RUN=str(fail_run),
            REAL_PYTHON=sys.executable,
            VERIFY_RUNTIME="docker",
        )
        env.pop("VERIFY_PART", None)
        if part is not None:
            env["VERIFY_PART"] = part
        result = subprocess.run(
            [str(ROOT / "scripts/verify"), *args],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        self.status = result.returncode
        self.stdout = result.stdout
        self.stderr = result.stderr
        # Database and Odoo work only; the project and prior-source paths vary.
        self.work = [
            re.sub(r"-v \S+/addons:", "-v PRIOR/addons:", line)
            for line in re.sub(
                r"odoo-agile-verify-\S+", "PROJECT", calls.read_text()
            ).splitlines()
            if " run --rm " in line or " exec -T db " in line
        ]
        self.odoo_runs = sum(" run --rm " in line for line in self.work)
        self.prior_sources = re.findall(
            r"^Prior-source install: (\w+)$", self.stdout, re.MULTILINE
        )
        installs = re.findall(r" --init (\S+) --test-enable", "\n".join(self.work))
        # Only the combined registry includes hr_timesheet.
        self.standalone = {name for name in installs if "hr_timesheet" not in name}


class TestVerifyParts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        stubs = tempfile.TemporaryDirectory()
        cls.addClassCleanup(stubs.cleanup)
        cls.stubs = Path(stubs.name)
        for name, text in (("docker", DOCKER), ("python3", PYTHON)):
            stub = cls.stubs / name
            stub.write_text(text)
            stub.chmod(0o755)
        cls.names = Run(cls.stubs, part="").stderr.partition("one of: ")[2].split()
        cls.full = Run(cls.stubs)
        cls.parts = {name: Run(cls.stubs, part=name) for name in cls.names}

    def test_unknown_part_is_refused_before_any_work(self):
        for part in ("", "unknown", "upgrade-", "standalone combined"):
            with self.subTest(part=part):
                run = Run(self.stubs, part=part)
                self.assertEqual(run.status, 2)
                self.assertIn("Unsupported VERIFY_PART", run.stderr)
                self.assertEqual(run.work, [])

    def test_workflow_runs_every_part(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        matrix = re.search(r"^ +part:\n((?: +- \S+\n)+)", workflow, re.MULTILINE)
        self.assertTrue(self.names)
        self.assertEqual(re.findall(r"- (\S+)", matrix.group(1)), self.names)
        self.assertIn("VERIFY_PART: ${{ matrix.part }}", workflow)

    def test_parts_together_repeat_the_full_run(self):
        self.assertEqual(self.full.status, 0, self.full.stderr)
        for name, run in self.parts.items():
            with self.subTest(part=name):
                self.assertEqual(run.status, 0, run.stderr)
                self.assertTrue(run.odoo_runs)
        self.assertEqual(
            [call for run in self.parts.values() for call in run.work],
            self.full.work,
        )
        self.assertEqual(
            [commit for run in self.parts.values() for commit in run.prior_sources],
            self.full.prior_sources,
        )
        self.assertTrue(self.full.prior_sources)

    def test_only_the_full_run_claims_full_verification(self):
        self.assertIn("\nVerification passed.\n", self.full.stdout)
        for name, run in self.parts.items():
            with self.subTest(part=name):
                self.assertNotIn("Verification passed.", run.stdout)
                self.assertIn("this is not a full verification", run.stdout)

    def test_first_and_last_failures_stop_each_part(self):
        for name, passed in self.parts.items():
            for position in (1, passed.odoo_runs):
                with self.subTest(part=name, position=position):
                    run = Run(self.stubs, part=name, fail_run=position)
                    self.assertNotEqual(run.status, 0)
                    self.assertEqual(run.odoo_runs, position)
                    self.assertNotIn("Verification part passed", run.stdout)

    def test_selection_skips_only_standalone_work(self):
        run = Run(self.stubs, args=("--addons", "project_agile_ui"))
        self.assertEqual(run.status, 0, run.stderr)
        self.assertEqual(
            run.work, self.parts["lifecycle"].work + self.parts["combined"].work
        )

    def test_changed_addon_runs_every_standalone_registry_loading_it(self):
        depends = {
            path.parent.name: ast.literal_eval(path.read_text())["depends"]
            for path in ROOT.glob("addons/*/__manifest__.py")
        }
        registries = {}
        for install in self.full.standalone:
            loaded, pending = set(), install.split(",")
            while pending:
                name = pending.pop()
                if name not in loaded:
                    loaded.add(name)
                    pending.extend(depends.get(name, []))
            registries[install] = loaded & depends.keys()
        self.assertEqual(len(registries), 4)
        for addon in set().union(*registries.values()):
            expected = {name for name in registries if addon in registries[name]}
            with self.subTest(addon=addon):
                run = Run(self.stubs, args=("--addons", addon))
                self.assertEqual(run.status, 0, run.stderr)
                self.assertLessEqual(expected, run.standalone)


if __name__ == "__main__":
    unittest.main()
