"""Scheduled follow-ups for local CLIs. Never infer quota from generated text."""
import hashlib
import json
import os
from pathlib import Path
from cli_paths import locate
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
    path = locate(TOOLS[tool])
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
        for event in events[1:-1]:
            step = event.get("step_update", {})
            if (not isinstance(step, dict) or step.get("conversation_id", thread) != thread
                    or step.get("step_type") in ("tool", "subagent")
                    or step.get("tool_info") or step.get("subagent_info")):
                raise Review("Unexpected activity during a text turn")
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


class ClaudeCheckFailed(Review):
    """Only fixed, non-sensitive messages may be shown to the operator."""


def claude_check():
    """Check local login metadata only. Never print raw account data or CLI errors."""
    try:
        program = executable("claude-code")
    except (Review, OSError):
        raise ClaudeCheckFailed("Native Claude Code executable unavailable. Run afterquota doctor.") from None
    try:
        result = subprocess.run([program, "auth", "status"], stdin=subprocess.DEVNULL,
                                capture_output=True, encoding="utf-8", timeout=20, shell=False)
        status = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        status = None
    if isinstance(status, dict) and status.get("loggedIn") is False:
        raise ClaudeCheckFailed("Claude Code is signed out. Run claude auth login, then afterquota claude-check.")
    if not isinstance(status, dict) or status.get("loggedIn") is not True or result.returncode != 0:
        raise ClaudeCheckFailed("Could not confirm Claude login. Check claude auth status locally.")
    return program


def claude_test():
    """Make two explicitly requested text calls in a temporary project."""
    import secrets
    import tempfile
    import time
    from uuid import uuid4
    from afterquota import Queue

    tool = "claude-code"
    thread = str(uuid4())
    code = secrets.token_hex(6)
    program = claude_check()
    args, prompt = command(tool, thread, f"Remember {code} in this chat. Reply only READY.")
    args[args.index("--resume")] = "--session-id"
    with tempfile.TemporaryDirectory(prefix="AfterQuota-Claude-") as folder:
        result = subprocess.run([program, *args], cwd=folder, input=prompt, encoding="utf-8",
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=180, shell=False)
        if result.returncode:
            raise ClaudeCheckFailed("First Claude call failed. Check access, quota and CLI version. No follow-up sent.")
        try:
            ready = answer(tool, thread, result.stdout).strip()
        except (Review, ValueError, AttributeError, TypeError):
            raise ClaudeCheckFailed("First Claude response incomplete or incompatible. No follow-up sent.") from None
        if ready != "READY":
            raise ClaudeCheckFailed("First Claude reply did not match READY. No follow-up sent.")
        saved = dict(provider=tool, thread=thread, cwd=str(Path(folder).resolve()),
                     home=str(Path.home()), executable=program, anchor=transcript(tool, thread, folder),
                     next="Reply only with the code I asked you to remember.")
        queue = Queue(Path(folder) / "check.db")
        queue.submit("check", saved, due=time.time()+10, cap=1)
        print("First reply confirmed. Waiting ten seconds.", flush=True)
        while True:
            row = queue.tick(lambda _, data: resume(data))
            if row:
                break
            time.sleep(.5)
        if row["answer"].strip() != code or row["attempts"] != 1:
            raise ClaudeCheckFailed("Second reply did not confirm conversation history. No automatic retry.")
        print("PASS Claude Code resumed once with matching context.")
        return 0


class GoogleCheckFailed(Review):
    """Sanitized diagnostic for Antigravity."""


def google_check():
    """Read CLI sign-in status without forwarding identity or login links."""
    try:
        program = executable("antigravity")
        result = subprocess.run([program, "login", "--status"], stdin=subprocess.DEVNULL,
                                capture_output=True, encoding="utf-8", errors="replace",
                                timeout=20, shell=False)
    except (OSError, Review, subprocess.TimeoutExpired):
        raise GoogleCheckFailed("Cannot check Antigravity. Verify agy --version.") from None
    output = (result.stdout + result.stderr).lower()
    if "not signed in" in output or "signed out" in output:
        raise GoogleCheckFailed("Antigravity is signed out. Run agy login and retry the check.")
    if result.returncode or "signed in" not in output:
        raise GoogleCheckFailed("Sign-in unconfirmed. Check agy login --status locally.")
    return program


def google_test():
    """Two explicit sandboxed prompts in a new project with a disposable queue."""
    import secrets
    import tempfile
    import time
    from afterquota import Queue

    program = google_check()
    code = secrets.token_hex(6)
    with tempfile.TemporaryDirectory(prefix="AfterQuota-Google-") as folder:
        def turn(prompt, thread=None):
            args = [program, "--sandbox", "--output-format", "stream-json"]
            if thread:
                args.extend(["--conversation", thread])
            args.extend(["-p", prompt])
            run = subprocess.run(args, cwd=folder, stdin=subprocess.DEVNULL,
                                 capture_output=True, encoding="utf-8", timeout=180)
            if run.returncode:
                stage = "Follow-up" if thread else "First turn"
                raise GoogleCheckFailed(f"{stage} failed. Check quota and sandbox support before retrying.")
            first = next((line for line in run.stdout.splitlines() if line.strip()), "{}")
            actual = str(UUID(json.loads(first)["conversation_id"]))
            if thread and actual != thread:
                raise GoogleCheckFailed("Conversation changed. No automatic retry.")
            return actual, answer("antigravity", actual, run.stdout).strip()

        thread, first = turn(f"Text only. No tools. Remember {code} in this chat. Reply only READY.")
        if first != "READY":
            raise GoogleCheckFailed("Expected READY. No follow-up sent.")
        db = Path(folder) / "check.db"
        Queue(db).submit("google", {"thread": thread}, cap=1, due=time.time()+10)
        print("First reply confirmed. Waiting ten seconds.", flush=True)
        jobs = Queue(db)

        def followup(key, saved):
            return turn("Text only. No tools. Reply only with the code I asked you to remember.",
                        saved["thread"])[1]

        while (row := jobs.tick(followup)) is None:
            time.sleep(.5)
        if row["state"] != "done" or row["attempts"] != 1 or row["answer"] != code:
            raise GoogleCheckFailed("Context match failed. No automatic retry.")
        print("PASS Antigravity resumed the same conversation once with matching context.")
        return 0
