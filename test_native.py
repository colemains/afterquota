"""Offline CLI contract checks and optional real-binary integration tests."""
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from afterquota import Queue
from aq_cli import main
from native_cli import answer, capture, command, resume, SnapshotChanged
from providers import Review


class Native(unittest.TestCase):
    def setUp(self):
        self.thread = str(uuid4())

    def test_no_implicit_session(self):
        for value in ("latest", "5", "--help"):
            with self.assertRaises(ValueError):
                capture("claude-code", value, "follow up")

    def test_no_commands(self):
        with self.assertRaises(ValueError):
            capture("antigravity", self.thread, " /usage")

    def test_text_on_stdin(self):
        for name in ("antigravity", "gemini-cli", "claude-code"):
            args, payload = command(name, self.thread, "private instruction")
            self.assertIn(self.thread, args)
            self.assertNotIn("private instruction", " ".join(args))
            self.assertIn("private instruction", payload)

    def test_unsupported_answer(self):
        for tool in ("gemini-cli", "claude-code", "antigravity"):
            with self.assertRaises(Review):
                answer(tool, self.thread, '{"session_id":"other","response":"bad"}')

    def test_gemini_tool_failure(self):
        with self.assertRaises(Review):
            answer("gemini-cli", self.thread, json.dumps(dict(session_id=self.thread,
                response="incomplete", stats={"tools": {"totalFail": 1}})))

    def test_claude_truncated(self):
        with self.assertRaises(Review):
            answer("claude-code", self.thread, json.dumps(dict(session_id=self.thread,
                is_error=False, subtype="success", stop_reason="max_tokens", result="partial")))

    def test_antigravity(self):
        events = [dict(event="init", conversation_id=self.thread),
                  dict(event="step_update"),
                  dict(event="result", result=dict(conversation_id=self.thread,
                                                  status="SUCCESS", response="ok"))]
        output = "\n".join(map(json.dumps, events))
        self.assertEqual(answer("antigravity", self.thread, output), "ok")
        with self.assertRaises(Review):
            answer("antigravity", self.thread, output.replace("SUCCESS", "ERROR"))
        with self.assertRaises(Review):
            answer("antigravity", self.thread, output + "\n" + json.dumps(events[-1]))

    def test_changed_transcript(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp}):
            path = Path(tmp) / "projects" / "local" / (self.thread + ".jsonl")
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(sessionId=self.thread)) + "\n" +
                            json.dumps(dict(type="user", cwd=os.getcwd())) + "\n")
            with patch("native_cli.executable", return_value="/fake"), patch("native_cli.subprocess.run") as run:
                saved = capture("claude-code", self.thread, "finish")
                path.write_text(path.read_text() + '{}\n')
                with self.assertRaises(SnapshotChanged):
                    resume(saved)
                run.assert_not_called()

    def test_same_thread_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            jobs = Queue(Path(tmp)/"jobs.db")
            job = dict(provider="claude-code", thread=self.thread)
            jobs.submit("first", job)
            with self.assertRaises(sqlite3.IntegrityError):
                jobs.submit("second", job)
            jobs.submit("other", dict(job, provider="gemini-cli"))

    def test_nonzero_never_replays(self):
        with tempfile.TemporaryDirectory() as tmp, patch("native_cli.executable", return_value="/fake"):
            db = str(Path(tmp)/"jobs.db")
            jobs = Queue(db)
            jobs.submit("x", capture("antigravity", self.thread, "finish"))
            with patch("native_cli.subprocess.run", return_value=subprocess.CompletedProcess([], 1)) as run:
                with patch("sys.stderr", StringIO()):
                    self.assertEqual(main(["--db", db, "worker", "--once"]), 1)
                main(["--db", db, "worker", "--once"])
                run.assert_called_once()
            self.assertEqual(jobs.get("x")["state"], "review")


class LocalAPI(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.calls.append(body)
        text = "AQ-response-two" if (b"AQ-second-request" in body or b"Continue the unfinished text" in body) else "AQ-response-one"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if b"Remember 0123456789ab in this chat" in body:
            text = "0123456789ab" if b"code I asked you to remember" in body else "READY"
        if "messages" in self.path:
            message = dict(type="message", id="msg_1", role="assistant", content=[],
                           model="claude-sonnet-4-6", stop_reason=None,
                           usage=dict(input_tokens=2, output_tokens=3))
            events = [
                dict(type="message_start", message=message),
                dict(type="content_block_start", index=0, content_block=dict(type="text", text="")),
                dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text=text)),
                dict(type="content_block_stop", index=0),
                dict(type="message_delta", delta=dict(stop_reason="end_turn", stop_sequence=None),
                     usage=dict(output_tokens=3)),
                dict(type="message_stop")]
            for event in events:
                self.wfile.write(f'event: {event["type"]}\ndata: {json.dumps(event)}\n\n'.encode())
        else:
            result = dict(candidates=[dict(content=dict(role="model", parts=[dict(text=text)]),
                                          finishReason="STOP", index=0)],
                          usageMetadata=dict(promptTokenCount=2, candidatesTokenCount=2, totalTokenCount=4))
            self.wfile.write(("data: " + json.dumps(result) + "\n\n").encode())


@unittest.skipUnless(os.getenv("AFTERQUOTA_TEST_CLIS") == "1", "Opt-in native CLIs")
class InstalledTools(unittest.TestCase):
    def test_claude(self):
        self.exercise("claude-code", "claude")

    def test_claude_hooks(self):
        self.exercise("claude-code", "claude", hooks=True)

    def test_claude_trial(self):
        self.exercise("claude-code", "claude", hooks="trial")

    def test_gemini(self):
        self.exercise("gemini-cli", "gemini")

    def exercise(self, tool, binary, hooks=False):
        with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), LocalAPI) as server:
            home = Path(tmp) / "home"
            work = Path(tmp) / "project"
            work.mkdir()
            config = home / ".gemini"
            config.mkdir(parents=True)
            (config/"trustedFolders.json").write_text(json.dumps({str(work): "TRUST_FOLDER"}))
            (config/"settings.json").write_text(json.dumps({
                "security": {"auth": {"selectedType": "gemini-api-key"}},
                "general": {"enableAutoUpdate": False}}))
            server.calls = []
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}"
            env = dict(PATH=os.environ["PATH"], HOME=str(home), ANTHROPIC_BASE_URL=url,
                       ANTHROPIC_API_KEY="dummy", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
                       GEMINI_API_KEY="dummy", GOOGLE_GEMINI_BASE_URL=url, NO_COLOR="1",
                       GEMINI_CLI_NO_RELAUNCH="true")
            old = Path.cwd()
            try:
                os.chdir(work)
                with patch.dict(os.environ, env, clear=True), redirect_stdout(StringIO()):
                    self.roundtrip(tool, binary, server, hooks)
            finally:
                os.chdir(old)
                server.shutdown()

    def roundtrip(self, tool, binary, server, hooks):
        thread = str(uuid4())
        if hooks == "trial":
            with patch("secrets.token_hex", return_value="0123456789ab"):
                self.assertEqual(main(["claude-test", "--allow-two-turns"]), 0)
            self.assertEqual(sum(b"code I asked you to remember" in call for call in server.calls), 1)
            return
        args, text = command(tool, thread, "AQ-first-request")
        args[args.index("--resume")] = "--session-id"
        subprocess.run([binary, *args], input=text, text=True, capture_output=True,
                       timeout=90, check=True)
        prefix = ["--db", "local.db"]
        if hooks:
            event = dict(session_id=thread, cwd=os.getcwd(), hook_event_name="StopFailure",
                         error="rate_limit")
            snapshot = dict(session_id=thread, rate_limits={"five_hour": {
                "used_percentage": 100, "resets_at": int(time.time()) + 300}})
            for action, data in [("claude-status", snapshot), ("claude-failure", event)]:
                with patch("sys.stdin", StringIO(json.dumps(data))), patch("sys.stderr", StringIO()):
                    main(prefix + [action])
            key = "claude-" + thread
        else:
            key = "example"
            with patch("sys.stdin", StringIO("AQ-second-request")):
                main(prefix + ["resume", key, tool, thread, "--at", "2099-01-01T00:00:00Z"])
        main(prefix + ["worker", "--once"])
        self.assertEqual(Queue("local.db").get(key)["attempts"], 0)
        Queue("local.db").execute("UPDATE jobs SET due=0 WHERE id=?", key)
        self.assertEqual(main(prefix + ["worker", "--once"]), 0)
        main(prefix + ["worker", "--once"])
        self.assertEqual(Queue("local.db").get(key)["answer"], "AQ-response-two")
        marker = b"Continue the unfinished text" if hooks else b"AQ-second-request"
        followups = [body for body in server.calls if marker in body]
        self.assertEqual(len(followups), 1)
        self.assertTrue(any(b"AQ-response-one" in body for body in followups))
