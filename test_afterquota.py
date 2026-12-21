import sqlite3
import tempfile
import unittest
from afterquota import Blocked, Queue, check_windows


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 100
        self.open = lambda: Queue(tmp.name + "/jobs.db", lambda: self.now)
        self.q = self.open()
        self.q.submit("a", {"next": 3}, cap=2)

    def blocked(self, *_):
        raise Blocked(200, 604900)

    def test_restart(self):
        self.assertEqual(self.q.tick(self.blocked)["due"], 604900)
        other = self.open()
        self.now = 200
        self.assertIsNone(other.tick(self.fail))
        self.now = 604900
        self.assertEqual(other.tick(lambda k, c: str(c["next"]))["answer"], "3")
        self.assertIsNone(self.q.tick(self.fail))

    def test_claim(self):
        def step(*_):
            self.assertIsNone(self.open().tick(self.fail))
            return "ok"
        self.assertEqual(self.q.tick(step)["state"], "done")

    def test_cap(self):
        self.q.tick(self.blocked)
        self.now = 604900
        def again(*_):
            raise Blocked(700000)
        self.assertEqual(self.q.tick(again)["state"], "review")

    def test_cancel(self):
        self.assertTrue(self.q.cancel("a"))
        self.assertIsNone(self.q.tick(self.fail))

    def test_duplicate(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.q.submit("a", {})

    def test_unknown_outcome(self):
        with self.assertRaises(ZeroDivisionError):
            self.q.tick(lambda *_: 1/0)
        self.assertEqual(self.q.get("a")["state"], "review")

    def test_windows(self):
        with self.assertRaises(Blocked) as caught:
            check_windows({"primary": dict(usedPercent=100, resetsAt=200),
                           "secondary": dict(usedPercent=100, resetsAt=604900)})
        self.assertEqual(caught.exception.until, 604900)
        check_windows({"primary": dict(usedPercent=50)})

    def test_missing_reset(self):
        with self.assertRaises(ValueError):
            check_windows({"primary": dict(usedPercent=100)})

    def test_stale(self):
        self.now = 604901
        self.assertEqual(self.q.tick(self.blocked)["state"], "review")

    def test_codex(self):
        from codex_adapter import codex_step
        calls = []

        def call(method, params):
            calls.append((method, params))
            if method == "account/rateLimits/read":
                return {"rateLimits": {"primary": {
                    "usedPercent": 100 if self.now < 200 else 0, "resetsAt": 200}}}
            return {"turn": {"id": "t"}}

        self.q.cancel("a")
        self.q.submit("b", {"thread": "abc", "next": "outline"})
        step = codex_step(call, lambda thread, turn: thread + turn)
        self.assertEqual(self.q.tick(step)["state"], "waiting")
        self.assertEqual(len(calls), 1)
        self.now = 200
        self.assertEqual(self.q.tick(step)["answer"], "abct")
        self.assertEqual([m for m, p in calls[-2:]], ["thread/resume", "turn/start"])
        self.assertEqual(calls[-1][1]["input"][0]["text"], "outline")
