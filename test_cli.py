from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from afterquota import Queue, Blocked
from aq_cli import main, timestamp


class Commands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = str(Path(tmp.name)/"q.db")
        self.q = Queue(self.db)

    def cli(self, *args, data="secret request"):
        self.out = StringIO()
        with redirect_stdout(self.out), redirect_stderr(self.out), patch("sys.stdin", StringIO(data)):
            return main(["--db", self.db, *args])

    def test_scheduled_cancel(self):
        self.cli("submit", "x", "claude", "test", "--at", "2099-02-01T14:00:00-05:00")
        self.cli("worker", "--once")
        self.assertEqual(self.q.get("x")["attempts"], 0)
        self.cli("cancel", "x")
        self.assertEqual(self.q.get("x")["state"], "cancelled")

    def test_timezone(self):
        self.assertEqual(timestamp("2030-01-01T00:00:00Z"),
                         timestamp("2029-12-31T19:00:00-05:00"))

    def test_history(self):
        history = [{"role": "user", "content": "secret request"}]
        self.cli("submit", "x", "gemini", "test", "--history", data=json.dumps(history))
        self.cli("list")
        self.assertNotIn("secret", self.out.getvalue())
        with patch("aq_cli.chat_step", return_value="response") as run:
            self.cli("worker", "--once")
            self.assertEqual(run.call_args.args[1]["messages"], history)
        self.cli("result", "x")
        self.assertEqual(json.loads(self.out.getvalue()), "response")

    def test_error(self):
        self.cli("submit", "x", "openai", "test")
        with patch("aq_cli.chat_step", side_effect=TimeoutError("secret")):
            self.assertEqual(self.cli("worker", "--once"), 1)
        self.assertNotIn("secret", self.out.getvalue())
        self.assertEqual(self.q.get("x")["state"], "review")

    def test_bad_history(self):
        with self.assertRaises(ValueError):
            self.cli("submit", "x", "openai", "test", "--history", data="[]")

    def test_restart(self):
        self.cli("submit", "x", "claude", "test")
        with patch("aq_cli.chat_step", side_effect=Blocked(4000000000)):
            self.cli("worker", "--once")
        self.cli("worker", "--once")
        self.assertEqual(self.q.get("x")["attempts"], 1)
