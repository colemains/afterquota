"""AfterQuota command line and local worker."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import native_cli
from aq_runtime import active, lease, providers, stop_flag
from aq_startup import startup
from afterquota import Queue, Blocked
from codex_session import (QuotaAccessDenied, QuotaUnavailable, SessionChanged,
                           capture, quota_probe, resume)
from providers import Review
from chat_sdk import chat_step, validate, KEYS


def timestamp(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise argparse.ArgumentTypeError("Include a timezone, e.g. 2030-01-01T12:00:00Z")
    return stamp.timestamp()


def dispatch(key, saved):
    if saved.get("provider") == "demo":
        if saved["reset"] > time.time():
            raise Blocked(saved["reset"])
        return "Resumed the saved step."
    if saved.get("provider") == "codex":
        return resume(saved)
    if saved.get("provider") in native_cli.TOOLS:
        return native_cli.resume(saved)
    return chat_step(key, saved)


def report(row):
    wake = (datetime.fromtimestamp(row["due"], timezone.utc).isoformat()
            if row["state"] == "waiting" and row["due"] else None)
    print(json.dumps(dict(id=row["id"], state=row["state"], attempts=row["attempts"],
                          wake=wake)), flush=True)


def worker(queue, once):
    with lease(queue) as acquired:
        if not acquired:
            print("A worker already owns this queue.", file=sys.stderr)
            return 1
        stop_flag(queue, False)
        return serve(queue, once)


def serve(queue, once):
    def guarded(key, saved):
        try:
            return dispatch(key, saved)
        except Blocked:
            raise
        except Exception as error:
            print(json.dumps({"id": key, "review": type(error).__name__}),
                  file=sys.stderr, flush=True)
            raise

    while not stop_flag(queue):
        try:
            row = queue.tick(guarded)
        except (sqlite3.Error, KeyboardInterrupt):
            raise
        except Exception:
            if once:
                return 1
            continue
        if row:
            report(row)
        if once:
            return int(bool(row and row["state"] == "review"))
        if not row:
            time.sleep(1)


def codex_check(watch):
    try:
        for result in quota_probe(watch):
            print(json.dumps(result), flush=True)
        return 0 if result["status"] != "waiting" else 2
    except QuotaAccessDenied:
        status = "access_denied"
    except (QuotaUnavailable, TimeoutError):
        status = "temporarily_unavailable"
    except SessionChanged:
        status = "account_changed"
    except (EOFError, OSError):
        status = "local_server_unavailable"
    except (Review, KeyError, ValueError, TypeError):
        status = "unconfirmed"
    print(json.dumps({"status": status}), flush=True)
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="afterquota")
    parser.add_argument("--db", type=Path, default=Path.home()/".afterquota"/"queue.db")
    commands = parser.add_subparsers(dest="action", required=True)
    submit = commands.add_parser("submit", help="Read a prompt or JSON history from stdin")
    submit.add_argument("id")
    submit.add_argument("provider", choices=KEYS)
    submit.add_argument("model")
    submit.add_argument("--at", type=timestamp, default=0)
    submit.add_argument("--history", action="store_true")
    submit.add_argument("--cap", type=int, default=4)
    watch = commands.add_parser("codex-watch", help="Resume one new limit failure in this trusted folder")
    watch.add_argument("--hours", type=int, choices=range(1, 25), default=8, metavar="1-24")
    watch.add_argument("--allow-followup", action="store_true", required=True,
                       help="Allow one automatic text turn after reset. Uses account quota.")
    commands.add_parser("google-check", help="Check Antigravity sign-in without sending prompts")
    google = commands.add_parser("google-test", help="Test Antigravity conversation continuity")
    google.add_argument("--allow-two-turns", action="store_true", required=True,
                        help="Send two live Google prompts. Charges may apply.")
    commands.add_parser("claude-check", help="Check Claude Code login without sending prompts")
    trial = commands.add_parser("claude-test", help="Test Claude Code conversation continuity")
    trial.add_argument("--allow-two-turns", action="store_true", required=True,
                       help="Send two live Claude Code prompts. Charges may apply.")
    probe = commands.add_parser("codex-check", help="Check quota without opening a thread")
    probe.add_argument("--watch", action="store_true", help="Recheck once after an observed reset")
    codex = commands.add_parser("codex", help="Queue a follow-up on a saved local thread")
    codex.add_argument("id")
    codex.add_argument("thread")
    codex.add_argument("--at", type=timestamp, default=0)
    native = commands.add_parser("resume", help="Schedule one local CLI follow-up")
    native.add_argument("id")
    native.add_argument("tool", choices=native_cli.TOOLS)
    native.add_argument("thread")
    native.add_argument("--at", required=True, type=timestamp)
    commands.add_parser("claude-status", help="Read a Claude Code status line from stdin")
    commands.add_parser("claude-failure", help="Read a Claude Code StopFailure hook from stdin")
    commands.add_parser("demo").add_argument("id")
    commands.add_parser("worker").add_argument("--once", action="store_true")
    commands.add_parser("list")
    commands.add_parser("doctor", help="Show local provider and worker availability")
    commands.add_parser("desktop", help="Open the local queue dashboard")
    commands.add_parser("stop", help="Ask the worker to exit after its current step")
    commands.add_parser("startup").add_argument("mode", choices=("enable", "disable", "status"))
    for name in ("result", "cancel"):
        commands.add_parser(name).add_argument("id")
    args = parser.parse_args(argv)
    if args.action in ("google-check", "google-test"):
        try:
            if args.action == "google-check":
                native_cli.google_check()
                print("Antigravity reports signed in. No prompts sent.")
                return 0
            return native_cli.google_test()
        except native_cli.GoogleCheckFailed as error:
            print(str(error), file=sys.stderr)
        except (Review, ValueError, OSError, TypeError, AttributeError, KeyError, subprocess.TimeoutExpired):
            print("Unable to verify the Google session. Inspect it before retrying.", file=sys.stderr)
        return 1
    if args.action in ("claude-check", "claude-test"):
        try:
            if args.action == "claude-check":
                native_cli.claude_check()
                print("Claude Code reports signed in. No prompts sent.")
                return 0
            return native_cli.claude_test()
        except native_cli.ClaudeCheckFailed as error:
            print(str(error), file=sys.stderr)
        except native_cli.SnapshotChanged:
            print("Claude session history unavailable or changed. Follow-up stopped.", file=sys.stderr)
        except (Review, ValueError, OSError, TypeError, AttributeError, KeyError, EOFError):
            print("Claude test could not verify the session. Check the original turn before retrying.", file=sys.stderr)
        except subprocess.TimeoutExpired:
            print("Claude timed out. Check the session before retrying.", file=sys.stderr)
        return 1
    if args.action == "codex-check":
        return codex_check(args.watch)
    args.db.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(os.fdopen(os.open(args.db, os.O_CREAT | os.O_RDWR, 0o600), "rb")):
        pass
    queue = Queue(args.db)
    if args.action == "codex-watch":
        from project_watch import watch
        try:
            return watch(queue, args.hours, report)
        except KeyboardInterrupt:
            print("Watch stopped. Check afterquota list for pending jobs.")
            return 1
        except QuotaAccessDenied:
            print("Codex denied quota access. Check codex login status.", file=sys.stderr)
            return 1
        except SessionChanged:
            print("Session changed or ambiguous. Inspect the project in Codex.", file=sys.stderr)
            return 1
    if args.action == "desktop":
        from aq_desktop import open_dashboard
        return open_dashboard(queue)
    if args.action == "doctor":
        print("Worker", "running" if active(queue) else "stopped")
        print("Login", startup(args.db))
        for name, state in providers():
            print(f"{name:15} {state}")
        return 0
    if args.action == "startup":
        state = startup(args.db, args.mode)
        print("Login", state)
        if state == "conflict":
            print("Existing login entry belongs to another installation or database.")
            return 1
        return 0
    if args.action == "stop":
        if active(queue):
            stop_flag(queue, True)
            print("Stopping after current step")
        else:
            print("Already stopped")
        return 0
    if args.action in ("claude-status", "claude-failure"):
        from claude_hooks import observe
        event = json.load(sys.stdin)
        key = observe(queue, args.action, event)
        if args.action == "claude-status":
            job = queue.get("claude-" + event.get("session_id", ""))
            print("AfterQuota " + (job["state"] if job else "ready"))
        elif key:
            print("Queued " + key, file=sys.stderr)
        return 0
    if args.action == "worker":
        return worker(queue, args.once)
    if args.action == "list":
        with closing(sqlite3.connect(args.db)) as db:
            db.row_factory = sqlite3.Row
            for row in db.execute("SELECT id, state, attempts, due FROM jobs ORDER BY rowid"):
                report(row)
        return 0
    if args.action == "submit":
        messages = json.load(sys.stdin) if args.history else [
            {"role": "user", "content": sys.stdin.read()}]
        validate(messages)
        queue.submit(args.id, dict(provider=args.provider, model=args.model,
                     messages=messages), due=args.at, cap=args.cap)
    elif args.action == "codex":
        saved = capture(args.thread, sys.stdin.read())
        queue.submit(args.id, saved, due=args.at)
    elif args.action == "resume":
        if args.at <= time.time():
            parser.error("--at must specify a future reset with timezone")
        saved = native_cli.capture(args.tool, args.thread, sys.stdin.read())
        queue.submit(args.id, saved, due=args.at, cap=1)
    elif args.action == "demo":
        queue.submit(args.id, {"provider": "demo", "reset": time.time()+3})
    elif args.action == "cancel" and not queue.cancel(args.id):
        parser.error("Only waiting jobs can be cancelled")
    row = queue.get(args.id)
    if not row:
        parser.error("Unknown job")
    if args.action == "result" and row["state"] == "done":
        print(json.dumps(row["answer"], ensure_ascii=True))
    else:
        report(row)
    return 0


def entry():
    try:
        return main()
    except ImportError as error:
        print(f"Missing component {error.name}. Check the desktop setup guide.", file=sys.stderr)
        return 1
    except (Review, EOFError, OSError, KeyError) as error:
        print(f"{type(error).__name__}: check local setup, account and thread.", file=sys.stderr)
        return 1
    except (ValueError, sqlite3.IntegrityError):
        print("Check input, job ID and whether this thread already has a pending job.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(entry())
