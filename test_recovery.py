"""Exercise a synthetic account and HTTP 429 through the installed Codex app server."""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from http.server import HTTPServer

from afterquota import Queue
from codex_session import connect, recovery, resume, SessionChanged, UsageUnconfirmed
from providers import Review
from test_session import limits, LocalModel


class Recovery(unittest.TestCase):
    def test_only_confirmed_failure(self):
        with patch("codex_session.connect") as connect_mock:
            rpc = connect_mock.return_value.__enter__.return_value
            rpc.call.return_value = limits()
            with self.assertRaises(UsageUnconfirmed):
                recovery("thread", ".")
            with patch("codex_session.time.time", return_value=100):
                for status in ("completed", "failed", "inProgress"):
                    rpc.call.side_effect = [limits(100), {"data": [{"id": "last", "status": status}]}]
                    with self.assertRaises(SessionChanged):
                        recovery("thread", ".")
            self.assertFalse(any(c.args[0] == "turn/start" for c in rpc.call.call_args_list))

    def test_recheck_failure_before_resuming(self):
        failed = {"id": "last", "status": "failed", "error": {"codexErrorInfo": "usageLimitExceeded"}}
        with patch("codex_session.connect") as connect_mock:
            rpc = connect_mock.return_value.__enter__.return_value
            rpc.call.side_effect = [limits(100), {"data": [failed]},
                                    {"thread": {"id": "t", "cwd": os.getcwd()}},
                                    limits(), {"data": [{"id": "last", "status": "completed"}]}]
            with patch("codex_session.time.time", return_value=100):
                saved, due = recovery("t", ".")
            self.assertEqual(due, 505)
            with self.assertRaises(SessionChanged):
                resume(saved)
            self.assertFalse(any(c.args[0] == "turn/start" for c in rpc.call.call_args_list))


class UsageServer(LocalModel):
    def do_GET(self):
        if not self.path.endswith("/usage"):
            return self.send_error(404)
        full = self.server.full
        window = dict(used_percent=100 if full else 0, limit_window_seconds=18000,
                      reset_after_seconds=10, reset_at=self.server.reset)
        self.reply(200, dict(plan_type="plus", account_id="test", user_id="test",
                             email="test@example.invalid", rate_limit=dict(
                                 allowed=not full, limit_reached=full, primary_window=window)))

    def reply(self, code, body):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_POST(self):
        if not self.path.endswith("/responses"):
            return self.send_error(404)
        if self.server.full:
            self.rfile.read(int(self.headers["Content-Length"]))
            self.server.refusals += 1
            return self.reply(429, {"error": {"type": "usage_limit_reached",
                              "message": "Usage limit reached", "plan_type": "plus",
                              "resets_at": self.server.reset, "resets_in_seconds": 10}})
        super().do_POST()


def local_profile(home, port):
    base = f"http://127.0.0.1:{port}"
    (home / "config.toml").write_text(
        f'chatgpt_base_url = "{base}/backend-api"\ncli_auth_credentials_store = "file"\n'
        'model = "mock"\nmodel_provider = "localtest"\nproject_doc_max_bytes = 0\n'
        '[model_providers.localtest]\nname = "Local test"\n'
        f'base_url = "{base}/v1"\nwire_api = "responses"\n')
    payload = {"https://api.openai.com/auth": {"chatgpt_account_id": "test",
               "chatgpt_plan_type": "plus", "chatgpt_user_id": "test"}, "exp": int(time.time()) + 3600}
    dummy = "e30." + base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=") + ".test"
    (home / "auth.json").write_text(json.dumps(dict(auth_mode="chatgpt", tokens=dict(
        id_token=dummy, access_token=dummy, refresh_token="dummy", account_id="test"),
        last_refresh=datetime.now(timezone.utc).isoformat())))


@unittest.skipUnless(os.getenv("AFTERQUOTA_TEST_CODEX") == "1" and shutil.which("codex"),
                     "Requires a compatible installed Codex CLI")
class RealCLI(unittest.TestCase):
    def test_http_limit_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), UsageServer) as server:
            local_profile(Path(tmp), server.server_port)
            server.requests, server.full, server.refusals = [], False, 0
            server.reset = int(time.time()) + 60
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with patch.dict(os.environ, dict(PATH=os.environ["PATH"], HOME=tmp,
                                                 CODEX_HOME=tmp), clear=True):
                    self.exercise(tmp, server)
            finally:
                server.shutdown()

    def exercise(self, tmp, server):
        with connect(tmp, timeout=40) as rpc:
            thread = rpc.call("thread/start", {"cwd": tmp, "sandbox": "read-only",
                              "approvalPolicy": "on-request"})["thread"]["id"]

            def ask(text):
                turn = rpc.call("turn/start", {"threadId": thread,
                                "input": [{"type": "text", "text": text}]})["turn"]["id"]
                return rpc.wait(thread, turn)

            self.assertEqual(ask("Write a draft"), "Draft one")
            server.full = True
            with self.assertRaises(Review):
                ask("Improve the draft")
        from project_watch import detect
        with connect(tmp, timeout=40) as reader:
            match = detect(reader, tmp, server.reset - 70)
        self.assertIsNotNone(match)
        self.assertEqual(match[0], thread)
        saved, due = recovery(thread, tmp)
        self.assertEqual(match[1], saved["anchor"])
        self.assertEqual(due, server.reset + 5)
        jobs = Queue(Path(tmp) / "jobs.db")
        jobs.submit("retry", saved, due=due)
        self.assertIsNone(jobs.tick(lambda *_: self.fail("early request")))
        self.assertEqual(server.refusals, 1)
        server.full = False
        # Advance only the local scheduler clock for this deterministic test.
        jobs = Queue(jobs.path, lambda: due)
        self.assertEqual(jobs.tick(lambda _, data: resume(data))["answer"], "Draft two")
        self.assertIn(b"Draft one", server.requests[-1])
        self.assertIn(b"Continue the unfinished response", server.requests[-1])
        self.assertIsNone(jobs.tick(lambda *_: self.fail("duplicate request")))
        self.assertEqual(len(server.requests), 2)
