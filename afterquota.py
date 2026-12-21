"""Persistent, single-host scheduling for quota-blocked chat steps."""
import json
import math
import sqlite3
import time
from contextlib import closing


class Blocked(Exception):
    """Raise only when this step is safe to try again after reset."""

    def __init__(self, *resets):
        if not resets or any(type(t) not in (int, float) or not math.isfinite(t)
                             or t <= 0 for t in resets):
            raise ValueError("Expected Unix timestamps in seconds")
        self.until = max(resets)
        super().__init__(self.until)


def check_windows(bucket):
    """Pass one applicable Codex rateLimits bucket from a fresh read."""
    windows = [bucket.get(k) for k in ("primary", "secondary")]
    if not any(windows):
        raise ValueError("No quota information")
    full = [w.get("resetsAt") for w in windows
            if w is not None and w["usedPercent"] >= 100]
    if full:
        raise Blocked(*full)


class Queue:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = path, clock
        with closing(sqlite3.connect(path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, checkpoint TEXT, state TEXT,
                due REAL, attempts INTEGER, cap INTEGER, answer TEXT)""")

            db.execute("""CREATE TABLE IF NOT EXISTS thread_claims(
                thread TEXT PRIMARY KEY, job TEXT UNIQUE)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS release_thread
                AFTER UPDATE OF state ON jobs
                WHEN NEW.state IN ('done','cancelled','review')
                BEGIN DELETE FROM thread_claims WHERE job=NEW.id; END""")

    def execute(self, sql, *params):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            row = db.execute(sql, params).fetchone()
            return dict(row) if row else None

    def submit(self, key, checkpoint, *, cap=4, due=0):
        if type(cap) is not int or cap < 1 or not isinstance(key, str) or not key:
            raise ValueError("Use a nonempty string ID and a positive attempt cap")
        if not math.isfinite(due) or due < 0:
            raise ValueError("Invalid timestamp")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO jobs VALUES (?,?,'waiting',?,0,?,NULL)",
                       (key, json.dumps(checkpoint), due, cap))
            provider = checkpoint.get("provider") if isinstance(checkpoint, dict) else None
            if provider in ("codex", "claude-code", "gemini-cli", "antigravity"):
                thread = checkpoint["thread"]
                claim = thread if provider == "codex" else f"{provider}:{thread}"
                db.execute("INSERT INTO thread_claims VALUES (?,?)", (claim, key))

    def get(self, key):
        return self.execute("SELECT * FROM jobs WHERE id=?", key)

    def cancel(self, key):
        return bool(self.execute("""UPDATE jobs SET state='cancelled'
            WHERE id=? AND state='waiting' RETURNING id""", key))

    def tick(self, step, *, only=None):
        """Atomically claim at most one due step. Return None when idle."""
        job = self.execute("""UPDATE jobs SET state='running', attempts=attempts+1
            WHERE id=(SELECT id FROM jobs WHERE state='waiting' AND due<=?
            AND (? IS NULL OR id=?) ORDER BY due,rowid LIMIT 1) RETURNING *""",
            self.clock(), only, only)
        if not job:
            return None
        key = job["id"]
        try:
            answer = step(key, json.loads(job["checkpoint"]))
            if not isinstance(answer, str):
                raise TypeError("Step must return text")
        except Blocked as pause:
            retry = job["attempts"] < job["cap"] and pause.until > self.clock()
            return self.execute("""UPDATE jobs SET state=?, due=? WHERE id=?
                RETURNING *""", "waiting" if retry else "review", pause.until, key)
        except Exception:
            self.execute("UPDATE jobs SET state='review' WHERE id=?", key)
            raise
        return self.execute("""UPDATE jobs SET state='done', answer=? WHERE id=?
            RETURNING *""", answer, key)

    def run(self, step, *, poll=5):
        """Serve continuously. Only local SQLite is polled while waiting."""
        while True:
            if self.tick(step) is None:
                time.sleep(poll)
