"""Local Tk desktop. No web server, telemetry or remote assets."""
from contextlib import closing
from datetime import datetime
import json
import sqlite3
from queue import SimpleQueue
from threading import Thread

from pathlib import Path
import native_cli
from project_watch import detect, prepare
from codex_session import connect, identity, quota_probe, recovery, QuotaAccessDenied, SessionChanged, UsageUnconfirmed
import time
from uuid import uuid4

from aq_runtime import active, providers, start, stop_flag
from aq_startup import startup
from chat_sdk import KEYS

NAVY, TEAL, LIGHT, INK, MUTED = "#10232f", "#09695d", "#f1f5f6", "#152b39", "#496473"


def provider_check(name):
    if name == "codex":
        status = next(quota_probe())
        return "Quota available" if status["status"] == "available" else "Waiting for reset"
    if name == "claude-code":
        native_cli.claude_check()
    elif name == "antigravity":
        native_cli.google_check()
    else:
        raise ValueError("Unsupported provider")
    return "Signed in"


def overview(queue):
    with closing(sqlite3.connect(queue.path)) as db:
        rows = db.execute("""SELECT id,checkpoint,state,due,attempts FROM jobs
            ORDER BY CASE state WHEN 'running' THEN 0 WHEN 'waiting' THEN 1
            WHEN 'review' THEN 2 ELSE 3 END, due, rowid DESC""")
        for key, checkpoint, state, due, attempts in rows:
            saved = json.loads(checkpoint)
            name = saved.get("provider", "custom") if isinstance(saved, dict) else "custom"
            when = "—"
            if state == "waiting":
                when = datetime.fromtimestamp(due).strftime("%b %d · %H:%M:%S") if due > time.time() else "Ready"
            yield key, name, state, when, attempts


class Dashboard:
    def __init__(self, root, queue):
        import tkinter as tk
        from tkinter import ttk, messagebox
        self.tk, self.ttk, self.dialog = tk, ttk, messagebox
        self.root, self.queue = root, queue
        root.title("AfterQuota")
        root.geometry("990x640")
        root.minsize(810, 530)
        root.configure(bg=LIGHT)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Treeview", rowheight=34, font=("TkDefaultFont", 10),
                        background="white", fieldbackground="white", foreground=INK, borderwidth=0)
        style.configure("Treeview.Heading", font=("TkDefaultFont", 10, "bold"),
                        background="#deeaec", foreground=INK, padding=8, relief="flat")
        style.map("Treeview", background=[("selected", "#c8eee6")], foreground=[("selected", INK)])
        bar = tk.Frame(root, bg=NAVY, padx=24, pady=15)
        bar.pack(fill="x")
        self.label(bar, "AfterQuota", 19, "white", True).pack(side="left")
        self.worker_btn = self.button(bar, "Start worker", self.worker)
        self.worker_btn.pack(side="right")
        self.status = self.label(bar, "", 10, "#86ead7", True)
        self.status.pack(side="right", padx=16)
        body = tk.Frame(root, bg=LIGHT, padx=24, pady=20)
        body.pack(fill="both", expand=True)
        top = tk.Frame(body, bg=LIGHT)
        top.pack(fill="x")
        self.label(top, "Queue", 17, INK, True).pack(side="left")
        self.button(top, "Recover Codex", self.recover).pack(side="right", padx=(8, 0))
        self.button(top, "New API request", self.compose).pack(side="right")
        self.button(top, "Try demo", self.demo, True).pack(side="right", padx=8)
        self.button(top, "Providers & startup", self.settings, True).pack(side="right")
        watchbar = tk.Frame(body, bg=LIGHT)
        watchbar.pack(fill="x", pady=(8, 2))
        self.watch_token = None
        self.watch_btn = self.button(watchbar, "Watch Codex", self.watch_project, True)
        self.watch_btn.pack(side="left")
        self.watch_note = self.label(watchbar, "Opt in to one automatic recovery in a trusted project.", 10, MUTED)
        self.watch_note.configure(wraplength=585, justify="left")
        self.watch_note.pack(side="left", padx=10)
        self.counts = self.label(body, "", 10, MUTED)
        self.counts.pack(anchor="w", pady=(4, 14))
        frame = tk.Frame(body, bg="white")
        frame.pack(fill="both", expand=True)
        cols = ["Job", "Provider", "State", "Next attempt · local", "Attempts"]
        self.grid = ttk.Treeview(frame, columns=cols, show="headings", selectmode="browse")
        for col, width in zip(cols, [200, 130, 100, 177, 84]):
            self.grid.heading(col, text=col, anchor="w")
            self.grid.column(col, width=width, minwidth=65, anchor="w")
        scroll = ttk.Scrollbar(frame, command=self.grid.yview)
        scroll.pack(side="right", fill="y")
        self.grid.configure(yscrollcommand=scroll.set)
        self.grid.pack(fill="both", expand=True)
        for state, color in [("review", "#9a421c"), ("done", TEAL), ("running", "#164f9b")]:
            self.grid.tag_configure(state, foreground=color)
        self.grid.bind("<<TreeviewSelect>>", self.controls)
        self.grid.bind("<Double-1>", lambda event: self.result())
        footer = tk.Frame(body, bg=LIGHT)
        footer.pack(fill="x", pady=(14, 0))
        self.view = self.button(footer, "View result", self.result)
        self.view.pack(side="right")
        self.cancel_btn = self.button(footer, "Cancel job", self.cancel, True)
        self.cancel_btn.pack(side="right", padx=8)
        self.note = self.label(footer, "", 10, MUTED)
        self.note.configure(wraplength=460, justify="left")
        self.note.pack(side="left")
        self.rows = None
        self.refresh()

    def label(self, parent, text, size, color, bold=False):
        return self.tk.Label(parent, text=text, bg=parent["bg"], fg=color,
                             font=("TkDefaultFont", size, "bold" if bold else "normal"))

    def button(self, parent, text, command, pale=False):
        return self.tk.Button(parent, text=text, command=command, relief="flat",
                              bg="#dce9eb" if pale else TEAL, fg=INK if pale else "white",
                              padx=12, pady=7, font=("TkDefaultFont", 10, "bold"))

    def selected(self):
        ids = self.grid.selection()
        return self.rows[int(ids[0])] if ids else None

    def controls(self, event=None):
        row = self.selected()
        state = row[2] if row else None
        self.view.configure(state="normal" if state == "done" else "disabled")
        self.cancel_btn.configure(state="normal" if state == "waiting" else "disabled")
        self.note.configure(text={
            "review": "Check the original session before submitting again.",
            "running": "An interrupted job stays here until you reconcile it.",
            "waiting": "Only waiting jobs can be cancelled."
        }.get(state, "Closing this window leaves the worker running."))

    def refresh(self):
        try:
            running = active(self.queue)
            stopping = running and stop_flag(self.queue)
            self.status.configure(text="Stopping…" if stopping else "Worker running" if running else "Worker stopped")
            self.worker_btn.configure(text="Stop worker" if running else "Start worker",
                                      state="disabled" if stopping else "normal")
            rows = list(overview(self.queue))
            if rows != self.rows:
                old = self.selected()
                self.grid.delete(*self.grid.get_children())
                self.rows = rows
                for i, row in enumerate(rows):
                    self.grid.insert("", "end", iid=str(i), values=row, tags=(row[2],))
                    if old and old[0] == row[0]:
                        self.grid.selection_set(str(i))
                summary = [f"{sum(row[2] == name for row in rows)} {name}"
                           for name in ("waiting", "running", "review", "done")]
                self.counts.configure(text="     /     ".join(summary))
                self.controls()
        except sqlite3.Error:
            self.status.configure(text="Queue unavailable")
        finally:
            self.root.after(1000, self.refresh)

    def worker(self):
        if active(self.queue):
            stop_flag(self.queue, True)
        else:
            self.start_worker()

    def start_worker(self):
        if self.dialog.askyesno("Start worker", "Process all due jobs in this queue? Provider charges may apply."):
            try:
                start(self.queue)
            except (RuntimeError, OSError) as error:
                self.dialog.showerror("Worker", str(error))

    def demo(self):
        self.queue.submit("demo-" + uuid4().hex[:8], {"provider": "demo", "reset": time.time()+5})

    def cancel(self):
        row = self.selected()
        if row and row[2] == "waiting" and self.dialog.askyesno("Cancel job", f"Cancel {row[0]}?"):
            self.queue.cancel(row[0])

    def window(self, title):
        win = self.tk.Toplevel(self.root)
        win.title(title)
        win.configure(bg=LIGHT, padx=20, pady=18)
        win.transient(self.root)
        return win

    def result(self):
        row = self.selected()
        if row and row[2] == "done":
            win = self.window("Result · " + row[0])
            from tkinter.scrolledtext import ScrolledText
            text = ScrolledText(win, wrap="word", width=75, height=24)
            text.pack(fill="both", expand=True)
            text.insert("1.0", self.queue.get(row[0])["answer"])
            text.configure(state="disabled")

    def background(self, task, finished):
        """Run CLI calls off the Tk thread. Only the Tk thread touches widgets."""
        results = SimpleQueue()

        def run():
            try:
                results.put((task(), None))
            except Exception as exc:
                results.put((None, exc))

        def poll():
            if results.empty():
                self.root.after(120, poll)
            else:
                finished(*results.get())

        Thread(target=run, daemon=True).start()
        self.root.after(120, poll)

    def settings(self):
        win = self.window("Providers & startup")
        self.label(win, "Local conversations", 15, INK, True).grid(row=0, columnspan=4, sticky="w")
        inventory = dict(providers())
        modes = [
            ("codex", "OpenAI Codex", "Watch one project"),
            ("claude-code", "Claude Code", "Project hooks"),
            ("antigravity", "Google Antigravity", "Scheduled only"),
            ("gemini-cli", "Gemini CLI", "Scheduled only")]
        self.label(win, "Checks use your local CLI. No model prompts are sent.", 10, MUTED).grid(
            row=1, columnspan=4, sticky="w", pady=(3, 10))

        def check(name, status, button):
            status.configure(text="Checking…", fg=MUTED)
            button.configure(state="disabled")
            def finish(value, error):
                if not win.winfo_exists():
                    return
                button.configure(state="normal")
                if error:
                    status.configure(text="Check failed", fg="#9a421c")
                    message = "Check your local CLI and account access."
                    if isinstance(error, (native_cli.GoogleCheckFailed, native_cli.ClaudeCheckFailed)):
                        message = str(error)
                    elif isinstance(error, QuotaAccessDenied):
                        message = "Codex denied usage access. Check codex login status."
                    self.dialog.showerror("Provider check", message, parent=win)
                else:
                    status.configure(text=value, fg=TEAL)
            self.background(lambda: provider_check(name), finish)

        for i, (name, title, mode) in enumerate(modes, 2):
            self.label(win, title, 11, INK, True).grid(row=i, column=0, sticky="w", pady=7)
            status = self.label(win, inventory[name], 10, MUTED)
            status.grid(row=i, column=1, padx=15, sticky="w")
            self.label(win, mode, 10, MUTED).grid(row=i, column=2, padx=10, sticky="w")
            if name != "gemini-cli":
                button = self.button(win, "Check", None, True)
                button.configure(command=lambda n=name, s=status, b=button: check(n, s, b))
                button.grid(row=i, column=3, pady=2, sticky="ew")
        self.label(win, "API clients", 13, INK, True).grid(row=6, columnspan=4, sticky="w", pady=(16, 4))
        for i, (name, title) in enumerate([("openai", "OpenAI"), ("claude", "Anthropic"),
                                             ("gemini", "Google Gemini")], 7):
            self.label(win, title, 10, INK).grid(row=i, column=0, sticky="w")
            self.label(win, inventory[name], 10, MUTED).grid(row=i, column=1, columnspan=3, sticky="w", padx=15)
        self.label(win, "API keys are separate from CLI sign-in.", 10, MUTED).grid(
            row=10, columnspan=4, sticky="w", pady=10)

        def toggle():
            if self.dialog.askyesno("Login startup", "Change startup for this user? Enabling runs queued jobs at future sign-ins."):
                try:
                    startup(self.queue.path, "disable" if state == "enabled" else "enable")
                    win.destroy()
                    self.settings()
                except (OSError, ImportError):
                    self.dialog.showerror("Startup", "Unable to update the sign-in entry.")
        try:
            state = startup(self.queue.path)
        except (OSError, ImportError):
            state = "unavailable"
        if state in ("enabled", "disabled"):
            self.button(win, ("Disable" if state == "enabled" else "Enable") + " worker at sign-in",
                        toggle).grid(row=11, columnspan=4, sticky="ew")
        else:
            self.label(win, "Login startup · " + state, 11, MUTED).grid(row=11, columnspan=4)
        return win

    def watch_project(self):
        from tkinter import filedialog
        if self.watch_token is not None:
            self.end_watch("Detection stopped. Existing queued jobs are unchanged.")
            return
        folder = filedialog.askdirectory(title="Trusted Codex project", mustexist=True)
        if not folder:
            return
        path = Path(folder).resolve()
        if path in (Path.home().resolve(), path.parent):
            self.dialog.showerror("Choose a project", "Choose a specific folder below your home or drive root.")
            return
        if not self.dialog.askyesno("Watch one project",
                f"{path}\n\nWatch for the next Codex usage-limit failure for eight hours? "
                "Allow one text follow-up after reset. This uses account quota. "
                "Keep the dashboard open for detection. A running worker is required to send queued jobs."):
            return
        if not active(self.queue):
            self.start_worker()
            if not active(self.queue):
                self.watch_note.configure(text="Start the worker before watching.")
                return
        token = self.watch_token = object()
        self.watch_btn.configure(text="Stop watching")
        self.watch_note.configure(text="Checking Codex account…")

        def begin():
            with connect(str(path), timeout=45) as rpc:
                return identity(rpc.call("account/rateLimits/read", {}))

        def ready(account, error):
            if token is not self.watch_token:
                return
            if error:
                self.end_watch("Cannot read Codex usage. Check Providers & startup.")
                return
            since = int(time.time()) + 1
            end = since + 8 * 3600
            self.watch_note.configure(text=f"Watching {path.name} until {datetime.fromtimestamp(end):%H:%M} · Keep dashboard open")

            def scan():
                with connect(str(path), timeout=45) as rpc:
                    match = detect(rpc, str(path), since)
                if match:
                    return prepare(str(path), account, match)

            def complete(result, error):
                if token is not self.watch_token:
                    return
                if time.time() >= end:
                    self.end_watch("Watch expired. No recovery queued.")
                elif error:
                    self.end_watch("Watch stopped. Check quota and thread activity before manual recovery.")
                elif result:
                    try:
                        self.queue.submit(result[0], result[1], due=result[2])
                    except sqlite3.Error:
                        self.end_watch("Could not queue this turn. Check for an existing job.")
                        return
                    self.end_watch("Recovery queued. Keep a worker running until completion.")
                else:
                    later()

            def tick():
                if token is self.watch_token:
                    if time.time() >= end:
                        self.end_watch("Watch expired. No recovery queued.")
                    else:
                        self.background(scan, complete)

            def later():
                remaining = end - time.time()
                if remaining <= 0:
                    self.end_watch("Watch ended without a confirmed interruption.")
                else:
                    self.root.after(max(1, int(min(60, remaining)*1000)), tick)
            later()
        self.background(begin, ready)

    def end_watch(self, message):
        self.watch_token = None
        self.watch_btn.configure(text="Watch Codex")
        self.watch_note.configure(text=message)

    def recover(self):
        from tkinter import filedialog
        win = self.window("Recover a Codex thread")
        self.label(win, "Codex thread ID", 11, INK, True).pack(anchor="w")
        field = self.ttk.Entry(win, width=56)
        field.pack(fill="x", pady=6)
        field.focus_set()
        note = self.label(win, "Choose the original trusted project folder to check the last turn "
                          "and your account limit. No message is sent during this check.", 10, MUTED)
        note.configure(wraplength=410, justify="left")
        note.pack(anchor="w", pady=8)
        results = SimpleQueue()

        def check(thread, folder):
            try:
                results.put(recovery(thread, folder))
            except QuotaAccessDenied:
                results.put("Codex denied quota access. Check the signed-in CLI account.")
            except SessionChanged:
                results.put("Check the folder and thread. The last turn must have failed at a usage limit.")
            except UsageUnconfirmed:
                results.put("No confirmed future quota reset. Check usage in Codex.")
            except (OSError, EOFError):
                results.put("Check your native Codex installation, project folder and PATH.")
            except Exception:
                results.put("Could not verify the thread and quota. Nothing was scheduled.")

        def poll():
            if not win.winfo_exists():
                return
            if results.empty():
                win.after(100, poll)
                return
            result = results.get()
            button.configure(state="normal")
            field.configure(state="normal")
            if isinstance(result, str):
                note.configure(text=result)
                return
            saved, due = result
            when = datetime.fromtimestamp(due).strftime("%Y-%m-%d %H:%M:%S")
            note.configure(text="Check complete. Choose the folder again to recheck.")
            if not self.dialog.askyesno("Schedule one follow-up",
                    f"Thread {saved['thread']}\nEarliest attempt: {when} local time.\n\n"
                    "Send one text continuation when usage is available? This uses account quota. "
                    "An active worker will pick it up automatically.", parent=win):
                return
            try:
                self.queue.submit("codex-" + uuid4().hex[:12], saved, due=due)
            except sqlite3.IntegrityError:
                note.configure(text="This thread already has a pending job.")
                return
            win.destroy()
            if not active(self.queue):
                self.worker()

        def choose():
            thread = field.get().strip()
            if not thread:
                note.configure(text="Enter the saved Codex thread ID first.")
                return
            folder = filedialog.askdirectory(parent=win, title="Original trusted Codex project", mustexist=True)
            if folder:
                button.configure(state="disabled")
                field.configure(state="disabled")
                note.configure(text="Checking the local thread and account quota…")
                Thread(target=check, args=(thread, folder), daemon=True).start()
                win.after(100, poll)

        button = self.button(win, "Choose folder and check", choose)
        button.pack(anchor="e", pady=8)
        return win

    def compose(self):
        win = self.window("New API request")
        fields = []
        for title in ["Provider", "Model ID", "Local time · YYYY-MM-DD HH:MM (blank for now)", "Prompt"]:
            self.label(win, title, 10, INK, True).pack(anchor="w", pady=(8, 3))
            if title == "Provider":
                field = self.ttk.Combobox(win, values=list(KEYS), state="readonly")
                field.current(0)
            elif title == "Prompt":
                field = self.tk.Text(win, height=9, width=56, wrap="word")
            else:
                field = self.ttk.Entry(win)
            field.pack(fill="x")
            fields.append(field)
        provider, model, date, prompt = fields
        def submit():
            name, model_id, body = provider.get(), model.get().strip(), prompt.get("1.0", "end-1c")
            try:
                due = datetime.strptime(date.get().strip(), "%Y-%m-%d %H:%M").timestamp() if date.get().strip() else 0
                if not model_id or not body.strip() or (due and due <= time.time()):
                    raise ValueError
            except (ValueError, OverflowError, OSError):
                return self.dialog.showerror("Check request", "Enter a model, prompt and valid future time or leave time blank.")
            if not self.dialog.askyesno("Queue request", f"Send to {name} ({model_id}) when due? API charges may apply."):
                return
            self.queue.submit(name + "-" + uuid4().hex[:8], dict(provider=name, model=model_id,
                              messages=[{"role": "user", "content": body}]), due=due)
            win.destroy()
        self.button(win, "Queue request", submit).pack(anchor="e", pady=12)


def open_dashboard(queue):
    import tkinter as tk
    try:
        root = tk.Tk()
    except tk.TclError:
        print("A graphical session is required. Use afterquota list in a terminal.")
        return 1
    Dashboard(root, queue)
    root.mainloop()
    return 0
