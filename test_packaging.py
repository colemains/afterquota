"""Check portable worker launch without installing or starting a login service."""
from pathlib import Path
import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

from aq_runtime import launch_args, start


class Portable(TestCase):
    @patch.object(sys, "frozen", True, create=True)
    def test_frozen_command(self):
        db = Path("with spaces") / "queue.db"
        self.assertEqual(launch_args(db), [str(Path(sys.executable).absolute()),
                                           "--db", str(db.resolve()), "worker"])

    @patch.object(sys, "frozen", True, create=True)
    @patch("aq_runtime.active", return_value=False)
    @patch("aq_runtime.subprocess.Popen")
    def test_independent_child(self, popen, active):
        popen.return_value.wait.side_effect = [subprocess.TimeoutExpired("worker", .35), 0]
        queue = type("JobQueue", (), {"path": Path("jobs.db")})()
        self.assertTrue(start(queue))
        self.assertEqual(popen.call_args.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")

    def test_python_still_uses_isolation(self):
        self.assertEqual(launch_args("jobs.db")[1:4], ["-I", "-m", "aq_cli"])
