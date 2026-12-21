"""One explicit, quota-aware follow-up on a saved local Codex thread."""
from collections import deque
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

from afterquota import check_windows
from providers import Review


class SessionChanged(Review):
    """Account, folder, or latest saved turn differs from the queued snapshot."""


class UsageUnconfirmed(Review):
    """The server did not authorize ordinary usage."""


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
    proc = subprocess.Popen(["codex", "app-server", "--listen", "stdio://"],
                            cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    try:
        rpc = RPC(proc, timeout)
        rpc.call("initialize", {"clientInfo": {"name": "afterquota", "version": "1.0.0rc4"}})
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
    if not account:
        raise UsageUnconfirmed("Missing account ID")
    return hashlib.sha256(account.encode()).hexdigest()


def latest(rpc, thread):
    turns = rpc.call("thread/turns/list", {"threadId": thread, "limit": 1,
                     "sortDirection": "desc", "itemsView": "notLoaded"})["data"]
    if not turns or not turns[0].get("id"):
        raise SessionChanged("No saved turn")
    turn = turns[0]
    limited = turn["status"] == "failed" and (
        turn.get("error") or {}).get("codexErrorInfo") == "usageLimitExceeded"
    if turn["status"] != "completed" and not limited:
        raise SessionChanged("Review the last turn first")
    return turn["id"]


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
        limits = rpc.call("account/rateLimits/read", {})
        if identity(limits) != saved["account"]:
            raise SessionChanged
        check_windows(limits["rateLimits"])
        if limits.get("ordinaryUsageAllowed") is not True:
            raise UsageUnconfirmed
        if latest(rpc, thread) != saved["anchor"]:
            raise SessionChanged
        info = rpc.call("thread/resume", {"threadId": thread, "excludeTurns": True,
                        "sandbox": "read-only", "approvalPolicy": "on-request"})["thread"]
        if (info["id"] != thread or not os.path.samefile(info["cwd"], saved["cwd"])
                or latest(rpc, thread) != saved["anchor"]):
            raise SessionChanged
        result = rpc.call("turn/start", {
            "threadId": thread, "approvalPolicy": "on-request",
            "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
            "input": [{"type": "text", "text": saved["next"]}]})
        return rpc.wait(thread, result["turn"]["id"])
