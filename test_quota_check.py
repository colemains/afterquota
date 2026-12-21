"""Codex quota reads must never start turns or expose the account."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from afterquota import Queue
from aq_cli import main
from codex_session import (RPC, QuotaAccessDenied, QuotaUnavailable,
                           UsageUnconfirmed, check_usage, identity, resume)
from test_session import limits


class QuotaCheck(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "untouched.db"
        self.saved = dict(provider="codex", thread="abc", account=identity(limits()),
                          cwd=self.temp.name, anchor="last", next="finish")
        connect = patch("codex_session.connect")
        self.rpc = connect.start().return_value.__enter__.return_value
        self.addCleanup(connect.stop)

    def probe(self, *responses):
        self.rpc.call.side_effect = responses
        output = io.StringIO()
        now = [100]

        def sleep(seconds):
            self.assertGreater(seconds, 0)
            now[0] += seconds

        with patch("codex_session.time.time", lambda: now[0]), patch(
                "codex_session.time.sleep", sleep), redirect_stdout(output):
            code = main(["--db", str(self.path), "codex-check", "--watch"])
        self.assertFalse(self.path.exists())
        for call in self.rpc.call.call_args_list:
            self.assertEqual(call.args, ("account/rateLimits/read", {}))
        self.assertEqual(self.rpc.call.call_count, len(responses))
        self.assertEqual(now[0], 500 if len(responses) == 2 else 100)
        return code, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_observed_recovery(self):
        self.assertEqual(self.probe(limits(100), limits()), (0, [
            {"status": "waiting", "reset_unix": 500}, {"status": "recovered"}]))

    def test_no_claim_when_already_available(self):
        self.assertEqual(self.probe(limits()), (0, [{"status": "available"}]))

    def test_changed_account(self):
        code, rows = self.probe(limits(100), dict(limits(), accountId="other"))
        self.assertEqual((code, rows[-1]), (1, {"status": "account_changed"}))

    def test_still_waiting(self):
        later = limits(100)
        later["rateLimits"]["primary"]["resetsAt"] = 900
        code, rows = self.probe(limits(100), later)
        self.assertEqual((code, rows[-1]), (2, {"status": "waiting", "reset_unix": 900}))

    def test_access_denied_and_redaction(self):
        proc = Mock(stdout=io.BytesIO(
            b'{"id":1,"error":{"message":"401 Unauthorized private-details"}}\n'))
        with self.assertRaises(QuotaAccessDenied) as err:
            RPC(proc, 3).call("account/rateLimits/read", {})
        self.assertEqual(self.probe(err.exception), (1, [{"status": "access_denied"}]))
        self.assertNotIn("private-details", str(err.exception))

    def test_unconfirmed(self):
        for value in (None, False, -1, float("nan"), "0"):
            data = limits()
            data["rateLimits"]["primary"]["usedPercent"] = value
            with self.assertRaises(UsageUnconfirmed):
                check_usage(data)
        data = limits()
        data["rateLimits"]["spendControlReached"] = True
        self.assertEqual(self.probe(data), (1, [{"status": "unconfirmed"}]))

    def test_bounded_read_retries(self):
        self.rpc.call.side_effect = [TimeoutError(), QuotaUnavailable()]
        jobs = Queue(self.path, lambda: 100)
        jobs.submit("one", self.saved, cap=2)
        with patch("codex_session.time.time", return_value=100):
            self.assertEqual(jobs.tick(lambda _, s: resume(s))["due"], 160)
        self.assertIsNone(jobs.tick(lambda _, s: resume(s)))
        jobs = Queue(self.path, lambda: 160)
        with patch("codex_session.time.time", return_value=160):
            self.assertEqual(jobs.tick(lambda _, s: resume(s))["state"], "review")
        self.assertEqual(self.rpc.call.call_count, 2)

    def test_turn_timeout_never_replayed(self):
        latest = {"data": [{"id": "last", "status": "completed"}]}
        self.rpc.call.side_effect = [limits(), latest, {"thread": {
            "id": "abc", "cwd": self.temp.name}}, latest, TimeoutError()]
        jobs = Queue(self.path)
        jobs.submit("one", self.saved)
        with self.assertRaises(TimeoutError):
            jobs.tick(lambda _, s: resume(s))
        self.assertEqual(self.rpc.call.call_args.args[0], "turn/start")
        self.assertEqual(jobs.get("one")["state"], "review")
        self.assertIsNone(jobs.tick(lambda _, s: resume(s)))
