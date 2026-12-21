"""Scheduled follow-ups for local CLIs. Never infer quota from generated text."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from uuid import UUID

from providers import Review


TOOLS = {"claude-code": "claude", "gemini-cli": "gemini", "antigravity": "agy"}


class SnapshotChanged(Review):
    """A saved session or executable changed during the wait."""


def transcript(tool, thread, cwd):
    if tool == "antigravity":
        return None  # No supported history check for this adapter.
    if tool == "claude-code":
        root = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
        candidates = (root / "projects").glob(f"*/{thread}.jsonl")
    else:
        root = Path(os.environ.get("GEMINI_CLI_HOME", Path.home())) / ".gemini"
        candidates = (root / "tmp").glob(f"*/chats/session-*-{thread[:8]}.jsonl")
    matches = []
    for path in candidates:
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            continue
        digest = hashlib.sha256()
        folder = None
        if tool == "gemini-cli":
            folder = (path.parent.parent / ".project_root").read_text().strip()
        with path.open("rb") as handle:
            first = handle.readline()
            if json.loads(first).get("sessionId") != thread:
                continue
            digest.update(first)
            for line in handle:
                digest.update(line)
                if tool == "claude-code" and line.strip():
                    record = json.loads(line)
                    if record.get("type") == "user" and record.get("cwd"):
                        folder = record["cwd"]
        if folder and Path(folder).resolve() == Path(cwd):
            matches.append(digest.hexdigest())
    if len(matches) != 1:
        raise SnapshotChanged("Expected one local transcript in the original project")
    return matches[0]


def executable(tool):
    path = shutil.which(TOOLS[tool])
    if not path or not os.path.isabs(path):
        raise FileNotFoundError(TOOLS[tool])
    if path.lower().endswith((".bat", ".cmd")):
        raise Review("Use a native executable or WSL")
    return path


def capture(tool, thread, instruction):
    if str(UUID(thread)) != thread or not instruction.strip() or instruction.lstrip().startswith("/"):
        raise ValueError("Expected a canonical UUID and plain text")
    cwd = str(Path.cwd())
    return dict(provider=tool, thread=thread, cwd=cwd, home=str(Path.home()),
                executable=executable(tool), anchor=transcript(tool, thread, cwd),
                next=instruction)


def command(tool, thread, text):
    if tool == "claude-code":
        return ["--restricted", "--tools", "", "--disallowedTools", "mcp__*",
                "--strict-mcp-config", "--output-format", "json", "--resume", thread, "-p"], text
    if tool == "gemini-cli":
        # A nonempty, blank prompt enables headless mode with the text on stdin.
        return ["--approval-mode", "plan", "--output-format", "json",
                "--resume", thread, "--prompt", " "], text
    if tool == "antigravity":
        prompt = json.dumps({"event": "user", "message": {"content": text}}) + "\n"
        return ["--mode", "default", "--sandbox", "--conversation", thread,
                "--input-format", "stream-json", "--output-format", "stream-json"], prompt
    raise Review("Unsupported CLI")


def answer(tool, thread, output):
    if tool == "antigravity":
        events = [json.loads(line) for line in output.splitlines() if line.strip()]
        if (not events or events[0].get("event") != "init"
                or events[0].get("conversation_id") != thread
                or events[-1].get("event") != "result"
                or any(e.get("event") != "step_update" for e in events[1:-1])):
            raise Review("Unexpected event sequence")
        result = events[-1]["result"]
        if result.get("status") != "SUCCESS" or result.get("conversation_id") != thread:
            raise Review("Unconfirmed conversation")
    else:
        result = json.loads(output)
        if result.get("session_id") != thread:
            raise Review("Unexpected session")
        if tool == "claude-code" and (result.get("is_error") is not False
                or result.get("subtype") != "success" or result.get("stop_reason") != "end_turn"
                or result.get("permission_denials")):
            raise Review("Incomplete Claude turn")
        if tool == "gemini-cli" and result.get("stats", {}).get("tools", {}).get("totalFail"):
            raise Review("Gemini tool failure")
    text = result.get("result" if tool == "claude-code" else "response")
    if result.get("error") or not isinstance(text, str) or not text.strip():
        raise Review("Incomplete text")
    return text


def resume(saved):
    tool, thread = saved["provider"], saved["thread"]
    program = executable(tool)
    if (program != saved["executable"] or str(Path.home()) != saved["home"]
            or transcript(tool, thread, saved["cwd"]) != saved["anchor"]):
        raise SnapshotChanged
    args, prompt = command(tool, thread, saved["next"])
    result = subprocess.run([program, *args], cwd=saved["cwd"], input=prompt,
                            encoding="utf-8", stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=900, shell=False)
    if result.returncode:
        raise Review("Inspect the local CLI before resubmitting")
    return answer(tool, thread, result.stdout)
