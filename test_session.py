"""Run with AFTERQUOTA_TEST_CODEX=1 to include the installed Codex binary."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from afterquota import Queue, Blocked
from codex_session import (RPC, SessionChanged, UsageUnconfirmed, capture, connect,
                           identity, resume)
from providers import Review


def limits(used=0):
    return {"accountId": "test-user", "ordinaryUsageAllowed": used < 100,
            "rateLimits": {"primary": {"usedPercent": used, "resetsAt": 200},
                           "secondary": {"usedPercent": used, "resetsAt": 500}}}


class Guards(unittest.TestCase):
    def setUp(self):
        self.saved = dict(thread="abc", anchor="last", account=identity(limits()),
                          cwd=os.getcwd(), next="Finish the outline")
        patcher = patch("codex_session.connect")
        self.rpc = patcher.start().return_value.__enter__.return_value
        self.addCleanup(patcher.stop)

    def test_duplicate_thread(self):
        with tempfile.TemporaryDirectory() as folder:
            jobs = Queue(Path(folder) / "jobs.db")
            saved = dict(self.saved, provider="codex")
            jobs.submit("first", saved)
            with self.assertRaises(sqlite3.IntegrityError):
                Queue(jobs.path).submit("second", saved)
            self.assertIsNone(jobs.get("second"))
            self.assertTrue(jobs.cancel("first"))
            jobs.submit("second", saved)
            self.assertEqual(jobs.tick(lambda *_: "done")["state"], "done")
            jobs.submit("third", saved)

    def test_account_change(self):
        self.rpc.call.return_value = dict(limits(), accountId="different")
        with self.assertRaises(SessionChanged):
            resume(self.saved)
        self.rpc.call.assert_called_once()

    def test_no_permission(self):
        for allowed in (False, None):
            self.rpc.call.return_value = dict(limits(), ordinaryUsageAllowed=allowed)
            with self.assertRaises(UsageUnconfirmed):
                resume(self.saved)

    def test_two_windows(self):
        self.rpc.call.return_value = limits(100)
        with self.assertRaises(Blocked) as blocked:
            resume(self.saved)
        self.assertEqual(blocked.exception.until, 500)
        self.rpc.call.assert_called_once()

    def test_thread_change_during_resume(self):
        self.rpc.call.side_effect = [
            limits(), {"data": [{"id": "last", "status": "completed"}]},
            {"thread": {"id": "abc", "cwd": os.getcwd()}},
            {"data": [{"id": "new", "status": "completed"}]}]
        with self.assertRaises(SessionChanged):
            resume(self.saved)
        self.assertNotIn("turn/start", [c.args[0] for c in self.rpc.call.call_args_list])

    def test_ambiguous_failure(self):
        self.rpc.call.side_effect = [limits(), {"data": [{"id": "last", "status": "failed"}]}]
        with self.assertRaises(SessionChanged):
            resume(self.saved)

    def test_interactive_request(self):
        import io
        proc = Mock(stdout=io.BytesIO(b'{"method":"item/commandExecution/requestApproval","id":9}\n'))
        with self.assertRaises(Review):
            RPC(proc, 3).receive()
        proc.stdin.write.assert_not_called()

    def test_partial_answer(self):
        import io
        events = [
            {"method": "item/completed", "params": {"threadId": "abc", "turnId": "t",
             "item": {"type": "agentMessage", "text": "partial"}}},
            {"method": "turn/completed", "params": {"threadId": "abc",
             "turn": {"id": "t", "status": "failed"}}}]
        stream = io.BytesIO(b"".join(json.dumps(e).encode()+b"\n" for e in events))
        with self.assertRaises(Review):
            RPC(Mock(stdout=stream), 3).wait("abc", "t")


class LocalModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.requests.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        answer = "Draft one" if len(self.server.requests) == 1 else "Draft two"
        events = [
            {"type": "response.created", "response": {"id": "resp_1"}},
            {"type": "response.output_item.done", "item": {
                "type": "message", "role": "assistant", "phase": "final_answer",
                "id": "msg_1", "content": [{"type": "output_text", "text": answer}]}},
            {"type": "response.completed", "response": {
                "id": "resp_1", "status": "completed", "output": []}}]
        for event in events:
            self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")


@unittest.skipUnless(os.getenv("AFTERQUOTA_TEST_CODEX") == "1" and shutil.which("codex"),
                     "Optional local Codex test")
class RealServer(unittest.TestCase):
    def test_restart_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), LocalModel) as server:
            home = Path(tmp) / "home"
            home.mkdir()
            (home / "config.toml").write_text(
                'model = "mock"\nmodel_provider = "localtest"\nproject_doc_max_bytes = 0\n'
                '[model_providers.localtest]\nname = "Local test"\n'
                f'base_url = "http://127.0.0.1:{server.server_port}/v1"\nwire_api = "responses"\n')
            server.requests = []
            threading.Thread(target=server.serve_forever, daemon=True).start()
            previous = Path.cwd()
            try:
                os.chdir(tmp)
                with patch.dict(os.environ, {"PATH": os.environ["PATH"], "HOME": str(home),
                                            "CODEX_HOME": str(home)}, clear=True):
                    self.exercise(server)
            finally:
                os.chdir(previous)
                server.shutdown()

    def exercise(self, server):
        with connect(os.getcwd(), timeout=30) as rpc:
            info = rpc.call("thread/start", {"cwd": os.getcwd(), "sandbox": "read-only",
                                             "approvalPolicy": "on-request"})
            thread = info["thread"]["id"]
            result = rpc.call("turn/start", {"threadId": thread,
                              "input": [{"type": "text", "text": "Write a draft"}]})
            self.assertEqual(rpc.wait(thread, result["turn"]["id"]), "Draft one")

        now = 100

        @contextmanager
        def simulated_account(cwd, timeout=30):
            with connect(cwd, timeout=timeout) as rpc:
                real_call = rpc.call
                rpc.call = lambda method, params: (limits(100 if now < 500 else 0)
                    if method == "account/rateLimits/read" else real_call(method, params))
                yield rpc

        with patch("codex_session.connect", simulated_account):
            saved = capture(thread, "Improve that draft")
            jobs = Queue("jobs.db", lambda: now)
            jobs.submit("write", saved)
            step = lambda key, checkpoint: resume(checkpoint)
            self.assertEqual(jobs.tick(step)["due"], 500)
            now = 200
            self.assertIsNone(jobs.tick(step))
            self.assertEqual(len(server.requests), 1)
            now = 501
            jobs = Queue("jobs.db", lambda: now)
            self.assertEqual(jobs.tick(step)["answer"], "Draft two")
            self.assertIn(b"Draft one", server.requests[-1])
            self.assertIn(b"Improve that draft", server.requests[-1])
            with self.assertRaises(SessionChanged):
                resume(saved)
            self.assertEqual(len(server.requests), 2)
