"""Opt-in per-user login entries. No keys or shell commands in the launcher."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys

from aq_runtime import launch_args


def target(platform=None):
    platform = platform or sys.platform
    if platform == "darwin":
        return Path.home() / "Library/LaunchAgents/io.github.colemains.afterquota.plist"
    if platform == "win32":
        from win32com.shell import shell, shellcon
        folder = shell.SHGetFolderPath(0, shellcon.CSIDL_STARTUP, None, 0)
        return Path(folder) / "AfterQuota.lnk"
    if platform.startswith("linux"):
        return Path(os.getenv("XDG_CONFIG_HOME") or Path.home()/".config") / "autostart/afterquota.desktop"
    raise OSError("Unsupported login platform")


def desktop_quote(value):
    if any(c in value for c in "\r\n\0"):
        raise ValueError("Invalid launcher path")
    value = value.replace("%", "%%")
    for c in ('\\', '"', '`', '$'):
        value = value.replace(c, '\\' + c)
    return '"' + value.replace('\\', '\\\\') + '"'


def content(args, platform):
    if platform == "darwin":
        return plistlib.dumps({"Label": "io.github.colemains.afterquota",
                               "ProgramArguments": args, "RunAtLoad": True})
    line = " ".join(map(desktop_quote, args))
    return ("[Desktop Entry]\nType=Application\nName=AfterQuota\n"
            "Comment=Run the local chat queue at login\nTerminal=false\n"
            f"Exec={line}\n").encode()


def matches(path, args):
    if path.is_symlink() or not path.is_file():
        return False
    if sys.platform == "win32":
        from win32com.client import Dispatch
        link = Dispatch("WScript.Shell").CreateShortcut(str(path))
        return (Path(link.TargetPath) == Path(args[0]) and
                link.Arguments == subprocess.list2cmdline(args[1:]))
    return path.read_bytes() == content(args, sys.platform)


def startup(database, action="status"):
    path, args = target(), launch_args(database)
    if path.is_symlink() or path.exists():
        if not matches(path, args):
            return "conflict"
        if action == "disable":
            path.unlink()
            return "disabled"
        return "enabled"
    if action == "enable":
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if sys.platform == "win32":
            from win32com.client import Dispatch
            link = Dispatch("WScript.Shell").CreateShortcut(str(path))
            link.TargetPath = args[0]
            link.Arguments = subprocess.list2cmdline(args[1:])
            link.WorkingDirectory = str(Path.home())
            link.Save()
        else:
            with path.open("xb") as file:
                file.write(content(args, sys.platform))
        return "enabled" if matches(path, args) else "conflict"
    return "disabled"
