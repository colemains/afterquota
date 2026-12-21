"""Local worker coordination and provider inventory. No model calls."""
from contextlib import closing, contextmanager
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
from cli_paths import locate
import sqlite3
import subprocess
import sys
import threading

from chat_sdk import KEYS
from native_cli import TOOLS


def providers():
    for name, package in (("openai", "openai"), ("claude", "anthropic"),
                          ("gemini", "google-genai")):
        try:
            installed = version(package)
        except PackageNotFoundError:
            installed = None
        key = KEYS[name]
        yield name, ("Install " + package if not installed else
                     f"SDK {installed} · key present" if os.getenv(key) else "Set " + key)
    for name, binary in {"codex": "codex", **TOOLS}.items():
        path = locate(binary)
        yield name, ("Not found" if not path else
                     "Use native CLI or WSL" if path.lower().endswith((".cmd", ".bat"))
                     else "CLI found")


@contextmanager
def lease(queue):
    # An OS-released lock on a separate DB never locks the job queue itself.
    path = str(Path(queue.path).resolve()) + ".worker.db"
    with closing(sqlite3.connect(path, timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if "locked" not in str(error):
                raise
            yield False
        else:
            yield True


def active(queue):
    with lease(queue) as free:
        return not free


def stop_flag(queue, value=None):
    queue.execute("CREATE TABLE IF NOT EXISTS control (id INTEGER PRIMARY KEY, stop INTEGER)")
    if value is not None:
        queue.execute("INSERT OR REPLACE INTO control VALUES (1,?)", int(value))
    row = queue.execute("SELECT stop FROM control WHERE id=1")
    return bool(row and row["stop"])


def launch_args(database, platform=None):
    platform = platform or sys.platform
    python = Path(sys.executable).absolute()
    if getattr(sys, "frozen", False):
        return [str(python), "--db", str(Path(database).resolve()), "worker"]
    if platform == "win32" and python.with_name("pythonw.exe").exists():
        python = python.with_name("pythonw.exe")
    return [str(python), "-I", "-m", "aq_cli", "--db", str(Path(database).resolve()), "worker"]


def start(queue):
    if active(queue):
        return False
    options = ({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt"
               else {"start_new_session": True})
    if getattr(sys, "frozen", False):
        options["env"] = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    process = subprocess.Popen(launch_args(queue.path), cwd=Path.home(), stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
    try:
        process.wait(timeout=0.35)
    except subprocess.TimeoutExpired:
        threading.Thread(target=process.wait, daemon=True).start()
        return True
    raise RuntimeError("Worker exited. Install AfterQuota in a virtual environment and run afterquota doctor.")
