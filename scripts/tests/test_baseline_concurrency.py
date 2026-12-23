"""Exercise the baseline race parent with stand-in workers instead of Odoo."""

import importlib.util
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

PROBE = Path(__file__).resolve().parents[1] / "probes" / "baseline_concurrency.py"
# Follows the marker protocol of baseline_concurrency.worker: ready, go, a first
# result, the winner's held commit and one result file per worker.
WORKER = """\
import json, os, sys, time
from pathlib import Path
directory, name, behaviour = Path(sys.argv[1]), sys.argv[2], sys.argv[3]


def wait(marker):
    deadline = time.monotonic() + 30
    while not (directory / marker).exists():
        if time.monotonic() >= deadline:
            sys.exit(3)
        time.sleep(0.01)


def result(**values):
    values.update(pid=os.getpid(), backend=os.getpid())
    (directory / (name + ".json")).write_text(json.dumps(values))


(directory / (name + ".ready")).touch()
wait(name + ".go")
if behaviour == "crash":
    sys.stderr.write("Traceback (most recent call last):\\n")
    sys.stderr.write("RuntimeError: synthetic " + name + " failure\\n")
    sys.exit(1)
if name == "winner":
    (directory / "winner.observed").touch()
    (directory / "winner.mutated").touch()
    wait("winner.commit")
    held = (directory / "loser.observed").exists()
    result(retries=0, first_conflict=None, outcome="applied", held=held)
else:
    overlapped = not (directory / "winner.json").exists()
    (directory / "loser.observed").touch()
    wait("winner.json")
    result(
        retries=1,
        first_conflict="ConcurrencyError",
        outcome="applied",
        overlapped=overlapped,
    )
"""


def load_probe():
    """Import the probe with inert stand-ins for its Odoo-only imports."""

    def module(name, **attributes):
        stub = types.ModuleType(name)
        stub.__dict__.update(attributes)
        return stub

    def error(name):
        return type(name, (Exception,), {})

    exceptions = {
        name: error(name)
        for name in ("AccessError", "ConcurrencyError", "ValidationError")
    }
    stubs = {
        "psycopg2": module("psycopg2"),
        "psycopg2.errors": module(
            "psycopg2.errors", SerializationFailure=error("SerializationFailure")
        ),
        "odoo": module("odoo", Command=None),
        "odoo.exceptions": module("odoo.exceptions", **exceptions),
        "odoo.addons": module("odoo.addons"),
        "odoo.addons.mail": module("odoo.addons.mail"),
        "odoo.addons.mail.tests": module("odoo.addons.mail.tests"),
        "odoo.addons.mail.tests.common": module(
            "odoo.addons.mail.tests.common", mail_new_test_user=None
        ),
    }
    spec = importlib.util.spec_from_file_location("baseline_probe_under_test", PROBE)
    probe = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, stubs):
        spec.loader.exec_module(probe)
    return probe


class BaselineRaceTest(unittest.TestCase):
    """The real _race barrier, driven by stand-in workers."""

    def setUp(self):
        super().setUp()
        temporary = tempfile.TemporaryDirectory(prefix="baseline race-")
        self.addCleanup(temporary.cleanup)
        self.root = temporary.name
        self.probe = load_probe()
        self.processes = []

    def race(self, behaviour, ordering="overlap"):
        """Run the probe's _race with stand-in workers; return its result."""

        def launch(env, directory, name, revision, uid, action, portal=None):
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    WORKER,
                    str(directory),
                    name,
                    behaviour.get(name, "normal"),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.processes.append(process)
            return process

        def directory(**options):
            # The probe's race directory, under this test's own TMPDIR.
            return tempfile.TemporaryDirectory(prefix=options["prefix"], dir=self.root)

        local_tempfile = types.SimpleNamespace(TemporaryDirectory=directory)
        with mock.patch.multiple(self.probe, _launch=launch, tempfile=local_tempfile):
            return self.probe._race(
                None, None, None, ("successor", "successor"), ordering=ordering
            )

    def assert_reaped(self):
        self.assertEqual(len(self.processes), 2)
        for process in self.processes:
            self.assertIsNotNone(process.poll())

    def test_overlap_holds_the_winner_commit_until_the_loser_result(self):
        winner, loser = self.race({})["workers"]
        self.assertTrue(loser["overlapped"])
        self.assertTrue(winner["held"])
        self.assertEqual((winner["outcome"], loser["outcome"]), ("applied", "applied"))
        self.assertEqual(loser["retries"], 1)
        self.assert_reaped()

    def test_committed_ordering_lets_the_winner_exit_first(self):
        winner, loser = self.race({}, ordering="committed")["workers"]
        self.assertFalse(loser["overlapped"])
        self.assertEqual(loser["retries"], 1)
        self.assert_reaped()

    def test_unexpected_worker_error_surfaces_its_own_stderr(self):
        # Each worker fails where the parent awaits its next marker.
        awaited = {"loser": "loser.observed", "winner": "winner.mutated"}
        for name, marker in awaited.items():
            with self.subTest(name):
                self.processes = []
                started = time.monotonic()
                with self.assertRaises(AssertionError) as raised:
                    self.race({name: "crash"})
                message = str(raised.exception)
                self.assertIn(f"{name} worker exited 1 before {marker}", message)
                self.assertIn(f"RuntimeError: synthetic {name} failure", message)
                self.assertNotIn("Missing baseline race rendezvous", message)
                # Reported at once, not after the 30s rendezvous deadline.
                self.assertLess(time.monotonic() - started, 20)
                self.assert_reaped()


if __name__ == "__main__":
    unittest.main()
