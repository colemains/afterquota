"""No test installs a login entry in the user's startup directory."""
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from afterquota import Queue
from aq_desktop import Dashboard, overview
from aq_runtime import active, launch_args, lease, providers, start, stop_flag
from aq_startup import content, startup, target


class Local(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.queue = Queue(self.folder / "jobs here.db")

    def test_lock(self):
        self.assertFalse(active(self.queue))
        with lease(self.queue) as acquired:
            self.assertTrue(acquired)
            self.assertTrue(active(Queue(self.queue.path)))
            self.assertFalse(start(self.queue))
        self.assertFalse(active(self.queue))

    def test_stop(self):
        self.assertFalse(stop_flag(self.queue))
        self.assertTrue(stop_flag(self.queue, True))
        self.assertTrue(stop_flag(Queue(self.queue.path)))
        self.assertFalse(stop_flag(self.queue, False))

    def test_redacted(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "private-key"}):
            self.assertNotIn("private-key", str(list(providers())))
        self.queue.submit("job", {"provider": "demo", "prompt": "private-text"})
        self.queue.tick(lambda *_: "private-answer")
        self.assertNotIn("private", str(list(overview(self.queue))))

    def test_login(self):
        suffix = {"win32": ".lnk", "darwin": ".plist"}.get(sys.platform, ".desktop")
        path = self.folder / ("AfterQuota" + suffix)
        self.assertEqual(target().suffix, suffix)
        with patch("aq_startup.target", return_value=path):
            self.assertEqual(startup(self.queue.path), "disabled")
            self.assertEqual(startup(self.queue.path, "enable"), "enabled")
            self.assertEqual(startup(self.queue.path, "enable"), "enabled")
            self.assertEqual(startup(self.folder/"other.db", "disable"), "conflict")
            self.assertTrue(path.exists())
            self.assertEqual(startup(self.queue.path, "disable"), "disabled")
            self.assertFalse(path.exists())

    def test_login_format(self):
        args = launch_args(self.folder / "test %u $HOME.db")
        self.assertEqual(plistlib.loads(content(args, "darwin"))["ProgramArguments"], args)
        self.assertIn("%%u", content(args, "linux").decode())
        self.assertIn("-I", args)

    @unittest.skipUnless(os.getenv("AFTERQUOTA_TEST_LOGIN") == "1", "Requires installed wheel")
    def test_background(self):
        self.queue.submit("demo", {"provider": "demo", "reset": time.time()+2})
        self.assertTrue(start(self.queue))
        try:
            end = time.monotonic() + 20
            while self.queue.get("demo")["state"] != "done" and time.monotonic() < end:
                time.sleep(.2)
            self.assertEqual(self.queue.get("demo")["state"], "done")
            self.assertTrue(active(self.queue))
        finally:
            stop_flag(self.queue, True)
            end = time.monotonic() + 10
            while active(self.queue) and time.monotonic() < end:
                time.sleep(.2)
        self.assertFalse(active(self.queue))

    @unittest.skipUnless(os.getenv("AFTERQUOTA_TEST_UI") == "1", "Requires graphical display")
    def test_dashboard(self):
        import tkinter as tk
        root = tk.Tk()
        self.addCleanup(root.destroy)
        ui = Dashboard(root, self.queue)
        root.update()
        ui.demo()
        ui.refresh()
        root.update()
        ui.grid.selection_set("0")
        root.update()
        self.assertEqual(ui.selected()[2], "waiting")
        with patch.object(ui.dialog, "askyesno", return_value=True):
            ui.cancel()
        ui.refresh()
        self.assertEqual(ui.rows[0][2], "cancelled")
        win = ui.recover()
        entry = next(w for w in win.winfo_children() if isinstance(w, ui.ttk.Entry))
        entry.insert(0, "thread")
        button = next(w for w in win.winfo_children() if isinstance(w, tk.Button))
        saved = {"provider": "codex", "thread": "thread", "next": "continue"}
        with patch("tkinter.filedialog.askdirectory", return_value=os.getcwd()), patch(
                "aq_desktop.recovery", return_value=(saved, time.time()+300)), patch.object(
                ui.dialog, "askyesno", return_value=True), patch.object(ui, "worker") as worker:
            button.invoke()
            end = time.monotonic() + 5
            while win.winfo_exists() and time.monotonic() < end:
                root.update()
                time.sleep(.02)
            worker.assert_called_once()
        ui.refresh()
        self.assertEqual(ui.rows[0][1:3], ("codex", "waiting"))
        ui.settings()
        ui.compose()
        root.update()
        self.assertEqual(sum(isinstance(w, tk.Toplevel) for w in root.winfo_children()), 2)


@unittest.skipUnless(os.getenv("AFTERQUOTA_TEST_CHROMIUM") == "1", "Requires Playwright Chromium")
class Browser(unittest.TestCase):
    def test_extension(self):
        from playwright.sync_api import sync_playwright
        extension = Path("extension").resolve()
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                tmp, channel="chromium", headless=True, args=[
                    "--disable-background-networking", "--no-proxy-server",
                    "--host-resolver-rules=MAP * ~NOTFOUND",
                    f"--disable-extensions-except={extension}", f"--load-extension={extension}"])
            try:
                context.set_offline(True)
                worker = (context.service_workers or [context.wait_for_event("serviceworker")])[0]
                page = context.new_page()
                page.goto(worker.url.rsplit("/", 1)[0] + "/popup.html")
                page.get_by_text("One scheduled chat", exact=False).wait_for()
                send = "message => chrome.runtime.sendMessage(message)"
                for url in ("https://claude.ai/chat/demo", "https://gemini.google.com/app/demo",
                            "https://chatgpt.com/c/demo"):
                    event = {"type": "schedule", "url": url + "?discard=1",
                             "when": int(time.time()*1000)+120000}
                    reply = page.evaluate(send, event)
                    self.assertEqual(reply["job"]["url"], url)
                    page.reload()
                    page.locator("#cancel").click()
                    page.get_by_text("One scheduled chat", exact=False).wait_for()
                    self.assertFalse(page.evaluate(send, {"type": "read"}).get("job"))
                # Chromium can start extension-created navigations before Playwright
                # installs page routes. Record the requested URL at the API boundary
                # and open a real tab with the packaged, offline popup instead.
                worker.evaluate("""() => {
                    const create = chrome.tabs.create.bind(chrome.tabs);
                    globalThis.requestedTabs = [];
                    chrome.tabs.create = options => {
                        requestedTabs.push(options);
                        return create({...options, url: chrome.runtime.getURL("popup.html#fixture")});
                    };
                }""")
                with context.expect_page(timeout=45000) as opened:
                    event["when"] = int(time.time()*1000)+2000
                    page.evaluate(send, event)
                returned = opened.value
                returned.wait_for_url(page.url + "#fixture")
                self.assertEqual(returned.title(), "AfterQuota")
                self.assertEqual(worker.evaluate("globalThis.requestedTabs"),
                                 [{"url": "https://chatgpt.com/c/demo", "active": False}])
                self.assertFalse(page.evaluate(send, {"type": "read"}).get("job"))
            finally:
                context.close()
