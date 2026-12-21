"""Unpack a local build and run the executable with isolated data and dummy keys."""
import argparse
import hashlib
from http.server import HTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

from afterquota import Queue
from demo_api import errors
from test_sdk import Handler


def probe(executable, folder, provider, payload):
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.provider = provider
        server.calls = []
        server.reply = 429, {"error": {**errors[provider], "message": "slow"}}
        Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        env = {k: v for k, v in os.environ.items() if k.upper() in (
            "PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "TMPDIR", "LANG", "USER",
            "LOCALAPPDATA", "APPDATA", "DISPLAY", "XAUTHORITY", "USERPROFILE")}
        env.update(HOME=str(folder), NO_PROXY="*", ANTHROPIC_API_KEY="dummy",
                   GEMINI_API_KEY="dummy", OPENAI_API_KEY="dummy", OPENAI_BASE_URL=url,
                   ANTHROPIC_BASE_URL=url, GOOGLE_GEMINI_BASE_URL=url)
        db = folder / (provider + ".db")
        jobs = Queue(db)
        jobs.submit("test", {"provider": provider, "model": "test-model", "messages": [
            {"role": "user", "content": "start"}, {"role": "assistant", "content": "draft"},
            {"role": "user", "content": "continue"}]})
        args = [str(executable), "--db", str(db), "worker", "--once"]
        try:
            subprocess.run(args, check=True, cwd=folder, env=env, timeout=80)
            job = jobs.get("test")
            assert job["state"] == "waiting" and job["attempts"] == len(server.calls) == 1, job
            server.reply = 200, payload
            time.sleep(max(0, job["due"] - time.time()) + .1)
            subprocess.run(args, check=True, cwd=folder, env=env, timeout=80)
            job = jobs.get("test")
            assert job["state"] == "done" and job["answer"] == "ok", job
            assert job["attempts"] == len(server.calls) == 2
            assert "draft" in json.dumps(server.calls[1])
            print(provider, "passed packaged retry and context test", flush=True)
        finally:
            server.shutdown()


def verify(gui):
    archive, = Path("packages").glob("AfterQuota-*")
    archive = archive.resolve()
    with TemporaryDirectory(prefix="Portable AfterQuota ") as directory:
        root = Path(directory)
        if sys.platform == "darwin":
            subprocess.run(["ditto", "-x", "-k", str(archive), str(root)], check=True)
            executable = root / "AfterQuota.app/Contents/MacOS/AfterQuota"
        else:
            shutil.unpack_archive(archive, root)
            executable = root / "AfterQuota" / ("AfterQuota.exe" if os.name == "nt" else "AfterQuota")
        if gui:
            subprocess.run([str(executable), "--check-desktop"], cwd=root, check=True, timeout=90)
            print("Packaged GUI and child worker passed", flush=True)
        probe(executable, root, "openai", {"id": "test", "object": "chat.completion",
              "created": 1, "model": "test-model", "choices": [{"index": 0, "finish_reason": "stop",
              "message": {"role": "assistant", "content": "ok"}}]})
        probe(executable, root, "claude", {"id": "test", "type": "message", "role": "assistant",
              "model": "test-model", "stop_reason": "end_turn", "usage": {"input_tokens": 1,
              "output_tokens": 1}, "content": [{"type": "text", "text": "ok"}]})
        probe(executable, root, "gemini", {"candidates": [{"finishReason": "STOP",
              "content": {"role": "model", "parts": [{"text": "ok"}]}}]})
    with archive.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    line = f"{digest}  {archive.name}"
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(f"Verified SHA-256\n\n    {line}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-gui", action="store_true", help="Local headless diagnostics only")
    verify(not parser.parse_args().no_gui)
