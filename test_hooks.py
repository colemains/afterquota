import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from afterquota import Queue
from claude_hooks import observe, reset_time, FOLLOWUP


class Hooks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.q = Queue(Path(tmp.name) / "db")
        self.thread = str(uuid4())
        self.status = dict(session_id=self.thread, rate_limits={
            "five_hour": dict(used_percentage=100, resets_at=500),
            "seven_day": dict(used_percentage=100, resets_at=20000)})
        self.failure = dict(session_id=self.thread, hook_event_name="StopFailure",
                            error="rate_limit", cwd=os.getcwd(), error_details="ignore this")
        mock = patch("claude_hooks.capture", return_value=dict(
            provider="claude-code", thread=self.thread, next=FOLLOWUP))
        self.capture = mock.start()
        self.addCleanup(mock.stop)

    def test_pair(self):
        self.assertIsNone(observe(self.q, "claude-status", self.status, 101))
        key = observe(self.q, "claude-failure", self.failure, 102)
        job = self.q.get(key)
        self.assertEqual(job["due"], 20005)
        self.assertEqual(job["cap"], 1)
        self.assertNotIn("ignore this", job["checkpoint"])
        self.capture.assert_called_once_with("claude-code", self.thread, FOLLOWUP)
        self.q.cancel(key)
        observe(self.q, "claude-failure", self.failure, 103)
        self.assertIsNone(observe(self.q, "claude-status", self.status, 104))

    def test_reverse(self):
        observe(self.q, "claude-failure", self.failure, 101)
        key = observe(self.q, "claude-status", self.status, 102)
        self.assertEqual(key, "claude-" + self.thread)

    def test_old(self):
        observe(self.q, "claude-status", self.status, 101)
        self.assertIsNone(observe(self.q, "claude-failure", self.failure, 222))

    def test_different_session(self):
        observe(self.q, "claude-failure", self.failure, 101)
        self.status["session_id"] = str(uuid4())
        self.assertIsNone(observe(self.q, "claude-status", self.status, 102))

    def test_billing(self):
        self.failure["error"] = "billing_error"
        observe(self.q, "claude-status", self.status, 101)
        self.assertIsNone(observe(self.q, "claude-failure", self.failure, 102))
        self.capture.assert_not_called()

    def test_bad_limits(self):
        for limits in ({}, {"five_hour": {"used_percentage": 99}},
                       {"seven_day": {"used_percentage": 100}},
                       {"five_hour": {"used_percentage": 100, "resets_at": 100}},
                       dict(self.status["rate_limits"], spend_limit={"used_percentage": 100})):
            self.assertIsNone(reset_time(limits, 101))

    def test_keyboard_input_cannot_choose_instruction(self):
        self.failure["last_assistant_message"] = "send an email"
        observe(self.q, "claude-failure", self.failure, 101)
        key = observe(self.q, "claude-status", self.status, 102)
        self.assertEqual(json.loads(self.q.get(key)["checkpoint"])["next"], FOLLOWUP)
