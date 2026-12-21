import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from afterquota import Queue
from cli_paths import windows_client
from codex_session import SessionChanged
from project_watch import arm, detect, watch


class Discovery(TestCase):
    def test_winget_without_path(self):
        with TemporaryDirectory() as folder:
            package = Path(folder) / "Microsoft/WinGet/Packages/OpenAI.Codex_Microsoft.Winget.Source_8wekyb3d8bbwe"
            package.mkdir(parents=True)
            (package / "codex-command-runner.exe").touch()
            self.assertIsNone(windows_client("codex", folder, folder, "AMD64", ""))
            for machine, name in [("AMD64", "x86_64"), ("ARM64", "aarch64")]:
                binary = package / f"codex-{name}-pc-windows-msvc.exe"
                binary.touch()
                self.assertEqual(windows_client("codex", folder, folder, machine, ""), str(binary))

    def test_claude_native(self):
        with TemporaryDirectory() as folder:
            binary = Path(folder) / ".local/bin/claude.exe"
            binary.parent.mkdir(parents=True)
            binary.touch()
            self.assertEqual(windows_client("claude", None, folder, "", ""), str(binary))


class Detection(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = str(Path(tmp.name).resolve())
        self.q = Queue(Path(self.folder) / "db", lambda: 500)
        self.rpc = Mock()
        self.item = dict(id="chosen", updatedAt=201, cwd=self.folder)
        self.turn = dict(id="last", status="failed", completedAt=201,
                         error={"codexErrorInfo": "usageLimitExceeded"})
        self.saved = dict(provider="codex", thread="chosen", anchor="last", account="a")

    def test_old_and_other_folder(self):
        self.rpc.call.return_value = {"data": [dict(self.item, cwd=os.getcwd()),
                                               dict(self.item, updatedAt=99)]}
        self.assertIsNone(detect(self.rpc, self.folder, 200))
        self.rpc.call.assert_called_once()

    def test_ignore_unrelated_and_older_errors(self):
        for turn in (dict(self.turn, completedAt=199), dict(self.turn, status="completed"),
                     dict(self.turn, error={"codexErrorInfo": "other"}), dict(self.turn, completedAt=None)):
            self.rpc.call.side_effect = [{"data": [self.item]}, {"data": [turn]}]
            self.assertIsNone(detect(self.rpc, self.folder, 200))

    def test_ambiguous(self):
        self.rpc.call.side_effect = [{"data": [self.item, dict(self.item, id="second")]},
                                     {"data": [self.turn]}, {"data": [self.turn]}]
        with self.assertRaises(SessionChanged):
            detect(self.rpc, self.folder, 200)

    def test_switches(self):
        with patch("project_watch.recovery", return_value=(self.saved, 500)):
            for account, turn in [("b", "last"), ("a", "changed")]:
                with self.assertRaises(SessionChanged):
                    arm(self.q, self.folder, account, ("chosen", turn))
        self.assertEqual(self.q.execute("SELECT count(*) AS n FROM jobs")["n"], 0)

    def test_only_own_job(self):
        self.q.submit("other", {"provider": "demo"})
        report = Mock()
        with patch("project_watch.connect") as conn, patch("project_watch.detect",
                return_value=("chosen", "last")), patch("project_watch.identity", return_value="a"), patch(
                "project_watch.recovery", return_value=(self.saved, 500)), patch(
                "project_watch.resume", return_value="done") as send, patch("project_watch.time.sleep"):
            self.assertEqual(watch(self.q, 1, report), 0)
        send.assert_called_once_with(self.saved)
        self.assertEqual(self.q.get("other")["attempts"], 0)
        self.assertEqual(report.call_args.args[0]["state"], "done")
