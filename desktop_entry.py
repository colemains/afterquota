"""Portable desktop entry point. No arguments opens the dashboard."""
import multiprocessing
import sys
import tempfile
from pathlib import Path


def check():
    """Exercise the installed GUI and its actual worker in a disposable queue."""
    import time
    import tkinter as tk
    from afterquota import Queue
    from aq_desktop import Dashboard
    from aq_runtime import active, providers, start, stop_flag
    from aq_startup import startup

    with tempfile.TemporaryDirectory(prefix="AfterQuota check ") as directory:
        queue = Queue(Path(directory) / "test.db")
        root = tk.Tk()
        try:
            ui = Dashboard(root, queue)
            root.update()
            recovery_window = ui.recover()
            root.update()
            assert recovery_window.winfo_exists()
            recovery_window.destroy()
            settings = ui.settings()
            root.update()
            assert settings.winfo_exists() and ui.watch_token is None
            settings.destroy()
            ui.demo()
            ui.refresh()
            root.update()
            assert len(ui.rows) == 1
            assert all("Install " not in state for _, state in providers())
            startup(queue.path)  # Status only. Do not modify login settings.
            if not start(queue):
                raise RuntimeError("Unexpected active worker")
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                root.update()
                if queue.get(ui.rows[0][0])["state"] == "done":
                    break
                time.sleep(.15)
            else:
                raise RuntimeError("The packaged worker did not finish the demo")
        finally:
            stop_flag(queue, True)
            root.destroy()
            deadline = time.monotonic() + 15
            while active(queue) and time.monotonic() < deadline:
                time.sleep(.2)
            if active(queue):
                raise RuntimeError("The worker did not exit")
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    from aq_cli import entry

    if sys.argv[1:] == ["--check-desktop"]:
        try:
            sys.exit(check())
        except Exception:
            import traceback
            traceback.print_exc()
            sys.exit(1)
    if len(sys.argv) == 1:
        sys.argv.append("desktop")
    sys.exit(entry())
