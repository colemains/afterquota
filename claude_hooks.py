"""Pair a Claude Code status-line snapshot and StopFailure without parsing prose."""
import json
import math
from pathlib import Path
import sqlite3
import time
from uuid import UUID

from native_cli import capture

FOLLOWUP = ("Continue the unfinished text response from the preceding request. "
            "Do not repeat completed work, invoke tools or perform external actions. "
            "If the task needs tools or is unclear, explain what needs human review.")


def reset_time(limits, now):
    if not isinstance(limits, dict):
        return None
    spend = limits.get("spend_limit") or {}
    if spend.get("used_percentage", 0) >= 100:
        return None
    resets = []
    for name in ("five_hour", "seven_day"):
        window = limits.get(name)
        if window is None:
            continue
        used = window.get("used_percentage")
        if type(used) not in (int, float) or not math.isfinite(used) or used < 0:
            return None
        if used >= 100:
            reset = window.get("resets_at")
            if type(reset) is not int or not now < reset <= now + 8 * 86400:
                return None
            resets.append(reset)
    return max(resets, default=None)


def observe(queue, source, data, now=None):
    now = time.time() if now is None else now
    thread = data.get("session_id")
    if not thread or str(UUID(thread)) != thread:
        return None
    queue.execute("""CREATE TABLE IF NOT EXISTS claude_events(
        thread TEXT, source TEXT, stamp REAL, payload TEXT, PRIMARY KEY(thread,source))""")
    queue.execute("DELETE FROM claude_events WHERE stamp < ?", now - 120)
    if source == "claude-status":
        payload = reset_time(data.get("rate_limits"), now)
    elif source == "claude-failure":
        if (data.get("hook_event_name") != "StopFailure" or data.get("error") != "rate_limit"
                or not data.get("cwd") or Path(data["cwd"]).resolve() != Path.cwd()
                or data.get("agent_id")):
            queue.execute("DELETE FROM claude_events WHERE thread=?", thread)
            return None
        payload = capture("claude-code", thread, FOLLOWUP)
    else:
        raise ValueError("Unsupported signal")
    queue.execute("INSERT OR REPLACE INTO claude_events VALUES (?,?,?,?)",
                  thread, source, now, json.dumps(payload))
    pair = queue.execute("""SELECT a.payload AS status,b.payload AS failure
        FROM claude_events a JOIN claude_events b ON a.thread=b.thread
        WHERE a.thread=? AND a.source='claude-status' AND b.source='claude-failure'
        AND a.stamp BETWEEN ? AND ? AND b.stamp BETWEEN ? AND ?""",
        thread, now-120, now, now-120, now)
    if not pair:
        return None
    due = json.loads(pair["status"])
    if not due or due <= now:
        return None
    # One hook-generated follow-up per thread, even if the CLI fails again.
    key = "claude-" + thread
    try:
        queue.submit(key, json.loads(pair["failure"]), due=due + 5, cap=1)
    except sqlite3.IntegrityError:
        return None
    finally:
        queue.execute("DELETE FROM claude_events WHERE thread=?", thread)
    return key
