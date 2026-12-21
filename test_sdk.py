"""Run the real client libraries against a loopback server with dummy keys."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from threading import Thread
from unittest import TestCase, mock

from afterquota import Blocked
from chat_sdk import complete, client_for, KEYS
from demo_api import errors


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        code, data = self.server.reply
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        if code == 429 and self.server.provider != "gemini":
            self.send_header("Retry-After", "2")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


class SDKTests(TestCase):
    def check(self, provider, success):
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.provider = provider
            server.calls = []
            server.reply = 429, {"error": {**errors[provider], "message": "slow"}}
            Thread(target=server.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}"
            env = {KEYS[provider]: "dummy", "NO_PROXY": "*",
                   "OPENAI_BASE_URL": url, "ANTHROPIC_BASE_URL": url,
                   "GOOGLE_GEMINI_BASE_URL": url}
            history = [{"role": r, "content": t} for r, t in zip(
                ("user", "assistant", "user"), ("start", "draft", "continue"))]
            try:
                with mock.patch.dict(os.environ, env, clear=True), client_for(provider) as client:
                    with self.assertRaises(Blocked):
                        complete(client, provider, "test-model", history)
                    self.assertEqual(len(server.calls), 1)
                    server.reply = 200, success
                    self.assertEqual(complete(client, provider, "test-model", history), "ok")
                    self.assertEqual(len(server.calls), 2)
                    self.assertIn("draft", json.dumps(server.calls[1]))
            finally:
                server.shutdown()

    def test_openai(self):
        self.check("openai", {"id": "test", "object": "chat.completion", "created": 1,
            "model": "test-model", "choices": [{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": "ok"}}]})

    def test_claude(self):
        self.check("claude", {"id": "test", "type": "message", "role": "assistant",
            "model": "test-model", "stop_reason": "end_turn",
            "usage": {"input_tokens": 1, "output_tokens": 1},
            "content": [{"type": "text", "text": "ok"}]})

    def test_gemini(self):
        self.check("gemini", {"candidates": [{"finishReason": "STOP",
            "content": {"role": "model", "parts": [{"text": "ok"}]}}]})
