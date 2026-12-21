"""One explicit, quota-aware follow-up on a saved local Codex thread."""
from collections import deque
from contextlib import contextmanager
import hashlib
import json
import math
import re
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time

from afterquota import Blocked, check_windows
from providers import Review


class SessionChanged(Review):
    """Account, folder, or latest saved turn differs from the queued snapshot."""


class UsageUnconfirmed(Review):
    """The server did not authorize ordinary usage."""


class QuotaAccessDenied(Review):
    """The quota endpoint rejected the local credentials."""


class QuotaUnavailable(Review):
    """Temporary failure during a read-only quota check."""


def quota_error(error):
    # Never propagate server text, which may contain account or token data.
    message = str(error.get("message", "")) if isinstance(error, dict) else ""
    if re.search(r"\b(?:401|403|unauthorized|forbidden)\b", message, re.I):
        return QuotaAccessDenied()
    if re.search(r"\b(?:502 Bad Gateway|503 Service Unavailable|504 Gateway Timeout)\b",
                 message, re.I):
        return QuotaUnavailable()
    return UsageUnconfirmed()


class RPC:
    """One short-lived stdio connection. Never auto-approve server requests."""

    def __init__(self, proc, timeout):
        self.proc = proc
        self.deadline = time.monotonic() + timeout
        self.seq = 0
        self.inbox = queue.Queue()
        self.events = deque()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.inbox.put(line)
        finally:
            self.inbox.put(None)

    def send(self, message):
        self.proc.stdin.write(json.dumps(message).encode() + b"\n")
        self.proc.stdin.flush()

    def receive(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        try:
            line = self.inbox.get(timeout=remaining)
        except queue.Empty:
            raise TimeoutError from None
        if line is None:
            raise EOFError("Codex disconnected")
        message = json.loads(line)
        if "method" in message and "id" in message:
            raise Review("Interactive request requires a person")
        return message

    def call(self, method, params):
        self.seq += 1
        self.send({"method": method, "params": params, "id": self.seq})
        while True:
            message = self.receive()
            if message.get("id") == self.seq:
                if "error" in message:
                    if method == "account/rateLimits/read":
                        raise quota_error(message["error"])
                    raise Review("Codex rejected " + method)
                return message["result"]
            if message.get("method") in ("item/completed", "turn/completed"):
                self.events.append(message)

    def wait(self, thread, turn):
        text = None
        while True:
            event = self.events.popleft() if self.events else self.receive()
            params = event.get("params") or {}
            if params.get("threadId") != thread:
                continue
            if event.get("method") == "item/completed" and params.get("turnId") == turn:
                item = params["item"]
                if item["type"] == "agentMessage" and item.get("phase") != "commentary":
                    text = item.get("text")
            if event.get("method") == "turn/completed" and params["turn"]["id"] == turn:
                if params["turn"]["status"] != "completed" or not text or not text.strip():
                    raise Review("Turn did not produce a completed answer")
                return text


@contextmanager
def connect(cwd, timeout=900):
    binary = shutil.which("codex")
    if not binary:
        raise FileNotFoundError("Install Codex CLI on PATH")
    if os.name == "nt" and binary.lower().endswith((".bat", ".cmd")):
        # npm installs a command shim and a separate platform package.
        vendor = Path(binary).parent / "node_modules/@openai/codex"
        choices = list(vendor.glob("node_modules/@openai/codex-win32-*/vendor/*/codex/codex.exe"))
        choices += list(vendor.glob("vendor/*/codex/codex.exe"))
        if len(choices) != 1:
            raise FileNotFoundError("A native Codex executable is required")
        binary = str(choices[0])
    proc = subprocess.Popen([binary, "app-server", "--listen", "stdio://"],
                            cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    try:
        rpc = RPC(proc, timeout)
        rpc.call("initialize", {"clientInfo": {"name": "afterquota", "version": "1.0.0rc6.dev1"}})
        rpc.send({"method": "initialized"})
        yield rpc
    finally:
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


def identity(limits):
    account = limits.get("accountId")
    if not isinstance(account, str) or not account.strip():
        raise UsageUnconfirmed("Missing account ID")
    return hashlib.sha256(account.encode()).hexdigest()


def latest(rpc, thread, *, require_limit=False):
    turns = rpc.call("thread/turns/list", {"threadId": thread, "limit": 1,
                     "sortDirection": "desc", "itemsView": "notLoaded"})["data"]
    if not turns or not turns[0].get("id"):
        raise SessionChanged("No saved turn")
    turn = turns[0]
    limited = turn["status"] == "failed" and (
        turn.get("error") or {}).get("codexErrorInfo") == "usageLimitExceeded"
    if require_limit and not limited:
        raise SessionChanged("The latest turn did not hit a usage limit")
    if turn["status"] != "completed" and not limited:
        raise SessionChanged("Review the last turn first")
    return turn["id"]


def check_usage(limits, account=None):
    if not isinstance(limits, dict):
        raise UsageUnconfirmed
    current = identity(limits)
    if account is not None and current != account:
        raise SessionChanged
    bucket = limits.get("rateLimits")
    if not isinstance(bucket, dict):
        raise UsageUnconfirmed
    for key in ("primary", "secondary"):
        window = bucket.get(key)
        if window is None:
            continue
        used = window.get("usedPercent") if isinstance(window, dict) else None
        if type(used) not in (int, float) or not 0 <= used < math.inf:
            raise UsageUnconfirmed
    try:
        check_windows(bucket)
    except Blocked as pause:
        if pause.until > 253402300799:
            raise UsageUnconfirmed from None
        raise
    except (ValueError, OverflowError):
        raise UsageUnconfirmed from None
    if limits.get("ordinaryUsageAllowed") is not True or bucket.get("spendControlReached") is True:
        raise UsageUnconfirmed


def quota_probe(watch=False):
    """Return a status without reading a thread, redeeming credits or sending a turn."""
    account = None
    for attempt in range(2 if watch else 1):
        with connect(os.getcwd(), timeout=45) as rpc:
            limits = rpc.call("account/rateLimits/read", {})
        try:
            check_usage(limits, account)
        except Blocked as pause:
            now = time.time()
            if pause.until <= now:
                raise UsageUnconfirmed from None
            yield {"status": "waiting", "reset_unix": pause.until}
            if not watch or attempt:
                return
            account = identity(limits)
            while (remaining := pause.until - time.time()) > 0:
                time.sleep(min(remaining, 60))
        else:
            yield {"status": "recovered" if attempt else "available"}
            return


def recovery(thread, folder):
    """Prepare one follow-up only for a confirmed usage-limit failure."""
    instruction = ("Continue the unfinished response from the previous request. "
                   "Do not repeat completed work, invoke tools or take external actions. "
                   "If you need tools or more information, explain what is needed.")
    cwd = str(Path(folder).resolve(strict=True))
    if not thread.strip() or not Path(cwd).is_dir():
        raise ValueError
    with connect(cwd, timeout=45) as rpc:
        limits = rpc.call("account/rateLimits/read", {})
        try:
            check_usage(limits)
        except Blocked as pause:
            due = pause.until
        else:
            raise UsageUnconfirmed("No exhausted window")
        if due <= time.time() or limits["rateLimits"].get("spendControlReached") is True:
            raise UsageUnconfirmed
        anchor = latest(rpc, thread, require_limit=True)
        info = rpc.call("thread/read", {"threadId": thread, "includeTurns": False})["thread"]
        if info["id"] != thread or not os.path.samefile(info["cwd"], cwd):
            raise SessionChanged
    return {"provider": "codex", "thread": thread, "anchor": anchor,
            "account": identity(limits), "cwd": cwd, "next": instruction,
            "require_limit": True}, due + 5


def capture(thread, instruction):
    if not thread.strip() or not instruction.strip():
        raise ValueError("Specify a thread and instruction")
    cwd = str(Path.cwd())
    with connect(cwd, timeout=45) as rpc:
        account = identity(rpc.call("account/rateLimits/read", {}))
        anchor = latest(rpc, thread)
        info = rpc.call("thread/read", {"threadId": thread, "includeTurns": False})["thread"]
        if info["id"] != thread or not os.path.samefile(info["cwd"], cwd):
            raise SessionChanged("Run from the original thread directory")
    return {"provider": "codex", "thread": thread, "anchor": anchor,
            "account": account, "cwd": cwd, "next": instruction}


def resume(saved):
    thread = saved["thread"]
    with connect(saved["cwd"]) as rpc:
        try:
            limits = rpc.call("account/rateLimits/read", {})
        except (QuotaUnavailable, TimeoutError):
            # Only this read is safe to repeat. Never retry a started turn.
            raise Blocked(time.time() + 60) from None
        if not saved.get("account"):
            raise UsageUnconfirmed
        check_usage(limits, saved["account"])
        if latest(rpc, thread, require_limit=saved.get("require_limit", False)) != saved["anchor"]:
            raise SessionChanged
        info = rpc.call("thread/resume", {"threadId": thread, "excludeTurns": True,
                        "sandbox": "read-only", "approvalPolicy": "on-request"})["thread"]
        if (info["id"] != thread or not os.path.samefile(info["cwd"], saved["cwd"])
                or latest(rpc, thread, require_limit=saved.get("require_limit", False)) != saved["anchor"]):
            raise SessionChanged
        result = rpc.call("turn/start", {
            "threadId": thread, "approvalPolicy": "on-request",
            "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
            "input": [{"type": "text", "text": saved["next"]}]})
        return rpc.wait(thread, result["turn"]["id"])
