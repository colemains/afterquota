"""Opt in to one future quota interruption in one local Codex project."""
import hashlib
from pathlib import Path
import time

from codex_session import connect, identity, recovery, resume, SessionChanged, UsageUnconfirmed


def detect(rpc, folder, since):
    matches = []
    page = rpc.call("thread/list", {"cwd": folder, "limit": 50, "archived": False,
                    "sourceKinds": ["cli", "vscode", "appServer"], "sortKey": "updated_at",
                    "sortDirection": "desc"})
    for item in page["data"]:
        if item["updatedAt"] < since or Path(item["cwd"]).resolve() != Path(folder):
            continue
        thread = item["id"]
        turns = rpc.call("thread/turns/list", {"threadId": thread, "limit": 1,
                         "sortDirection": "desc", "itemsView": "notLoaded"})["data"]
        if not turns:
            continue
        turn = turns[0]
        if (turn.get("status") == "failed" and (turn.get("completedAt") or 0) >= since
                and (turn.get("error") or {}).get("codexErrorInfo") == "usageLimitExceeded"):
            matches.append((thread, turn["id"]))
    if len(matches) > 1 or (page.get("nextCursor") and page["data"][-1]["updatedAt"] >= since):
        raise SessionChanged("Ambiguous project activity. Use Recover Codex.")
    return matches[0] if matches else None


def prepare(folder, account, match):
    thread, turn = match
    saved, due = recovery(thread, folder)
    if saved["account"] != account or saved["anchor"] != turn:
        raise SessionChanged("Session changed while checking quota")
    key = "watch-" + hashlib.sha256((thread + ":" + turn).encode()).hexdigest()[:24]
    return key, saved, due


def arm(jobs, folder, account, match):
    key, saved, due = prepare(folder, account, match)
    jobs.submit(key, saved, due=due)
    return key


def watch(jobs, hours, report):
    folder = str(Path.cwd().resolve())
    if Path(folder) in (Path.home().resolve(), Path(folder).parent):
        raise ValueError("Choose a trusted project folder")
    with connect(folder, timeout=45) as rpc:
        account = identity(rpc.call("account/rateLimits/read", {}))
    since = int(time.time()) + 1
    end = since + hours * 3600
    print("Watching for one new Codex usage failure in", folder, flush=True)
    while time.time() < end:
        time.sleep(min(60, max(0, end - time.time())))
        with connect(folder, timeout=45) as rpc:
            match = detect(rpc, folder, since)
        if match:
            try:
                key = arm(jobs, folder, account, match)
            except UsageUnconfirmed:
                print("No confirmed future reset. Check Codex usage.", flush=True)
                return 1
            break
    else:
        print("Watch ended without a confirmed interruption.")
        return 0

    # An ordinary worker can also claim this job. The SQLite claim is atomic.
    try:
        while True:
            row = jobs.get(key)
            report(row)
            if row["state"] != "waiting":
                return 0 if row["state"] == "done" else 1
            while (delay := row["due"] - time.time()) > 0:
                time.sleep(min(delay, 5))
                if jobs.get(key)["state"] != "waiting":
                    break
            jobs.tick(lambda _, saved: resume(saved), only=key)
    except KeyboardInterrupt:
        print("Cancelled waiting job." if jobs.cancel(key) else "Check current job state.")
        return 1
