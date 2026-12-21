"""Offline tests for Google continuity, desktop checks and opt-in monitoring."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import importlib.util
import json
import os
from pathlib import Path
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from aq_cli import main
from aq_desktop import Dashboard, provider_check
from cli_paths import windows_client


def reply(thread, text, step=None):
    events = [{"event": "init", "conversation_id": thread}]
    if step:
        events.append({"event": "step_update", "step_update": step})
    events.append({"event": "result", "result": {"conversation_id": thread,
                   "status": "SUCCESS", "response": text}})
    return CompletedProcess([], 0, "\n".join(map(json.dumps, events)), "private stderr")


class Google(unittest.TestCase):
    def setUp(self):
        self.login = CompletedProcess([], 0, "Signed in as private@example.invalid", "")
        self.thread = str(uuid4())

    def check(self, responses, trial=True):
        log = StringIO()
        command = ["google-test", "--allow-two-turns"] if trial else ["google-check"]
        with patch("native_cli.executable", return_value="/client/agy"), patch(
                "native_cli.subprocess.run", side_effect=responses) as run, patch(
                "secrets.token_hex", return_value="abc123"), patch("time.time", return_value=0), patch(
                "time.sleep"), redirect_stderr(log), redirect_stdout(log):
            rc = main(command)
        self.assertNotIn("private", log.getvalue())
        self.assertNotIn("abc123", log.getvalue())
        self.assertEqual(run.call_count, len(responses))
        return rc, run

    def test_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "agy/bin/agy.exe"
            binary.parent.mkdir(parents=True)
            binary.touch()
            self.assertEqual(windows_client("agy", tmp, tmp, "", ""), str(binary))

    def test_login_only(self):
        rc, run = self.check([self.login], False)
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_args.args[0][1:], ["login", "--status"])

    def test_no_login_no_request(self):
        for status in [CompletedProcess([], 1, "", "not signed in"), CompletedProcess([], 0, "", "")]:
            self.assertEqual(self.check([status])[0], 1)

    def test_two_turns(self):
        rc, run = self.check([self.login, reply(self.thread, "READY"), reply(self.thread, "abc123")])
        self.assertEqual(rc, 0)
        args = run.call_args.args[0]
        self.assertIn("--sandbox", args)
        self.assertEqual(args[args.index("--conversation")+1], self.thread)
        self.assertNotIn("abc123", " ".join(args))

    def test_bad_context(self):
        for result in [reply(str(uuid4()), "abc123"), reply(self.thread, "wrong"),
                       reply(self.thread, "abc123", {"step_type": "tool"}),
                       reply(self.thread, "abc123", {"conversation_id": "other"})]:
            self.assertEqual(self.check([self.login, reply(self.thread, "READY"), result])[0], 1)

    def test_check_buttons(self):
        with patch("native_cli.claude_check"), patch("native_cli.google_check"), patch(
                "aq_desktop.quota_probe", return_value=iter([{"status": "available"}])):
            self.assertEqual(provider_check("codex"), "Quota available")
            for name in ("claude-code", "antigravity"):
                self.assertEqual(provider_check(name), "Signed in")


@unittest.skipUnless(importlib.util.find_spec("tkinter"), "requires Tk")
class Project(unittest.TestCase):
    def test_stop_during_scan(self):
        for action in ("queue", "stop", "expire"):
            ui = Dashboard.__new__(Dashboard)
            ui.watch_token = None
            ui.watch_note, ui.watch_btn, ui.dialog, ui.queue, ui.root = [Mock() for _ in range(5)]
            callbacks = []
            ui.background = lambda task, done: callbacks.append(done)
            with tempfile.TemporaryDirectory() as tmp, patch("tkinter.filedialog.askdirectory",
                    return_value=tmp), patch("aq_desktop.active", return_value=True):
                ui.watch_project()
                callbacks.pop()("account", None)
                ui.root.after.call_args.args[1]()
                if action == "stop":
                    ui.watch_project()
                with patch("time.time", return_value=10**12 if action == "expire" else 1):
                    callbacks.pop()(("job", {"thread": "example"}, 123), None)
                self.assertIsNone(ui.watch_token)
                self.assertEqual(ui.queue.submit.call_count, int(action == "queue"))
