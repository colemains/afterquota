"""Resolve native clients for both the dashboard and the worker."""
import os
from pathlib import Path
import shutil


def windows_client(name, local, home, machine, path):
    # Never search the current project implicitly or invoke a batch shim.
    if name not in ("codex", "claude", "agy"):
        return None
    exe = name + ".exe"
    candidates = []
    if local:
        if name == "agy":
            candidates.append(Path(local) / "agy/bin/agy.exe")
        root = Path(local) / "Microsoft/WinGet"
        candidates.append(root / "Links" / exe)
        if name == "codex":
            package = root / "Packages/OpenAI.Codex_Microsoft.Winget.Source_8wekyb3d8bbwe"
            arch = "aarch64" if machine.lower() in ("arm64", "aarch64") else "x86_64"
            candidates.append(package / f"codex-{arch}-pc-windows-msvc.exe")
    candidates.append(Path(home) / ".local/bin" / exe)
    folders = [Path(item.strip('"')) for item in path.split(os.pathsep) if item]
    folders = [p for p in folders if p.is_absolute() and p != Path.cwd()]
    candidates.extend(p / exe for p in folders)
    if name == "codex":
        for folder in folders:
            vendor = folder / "node_modules/@openai/codex"
            if (folder / "codex.cmd").is_file():
                choices = list(vendor.glob("node_modules/@openai/codex-win32-*/vendor/*/codex/codex.exe"))
                choices += list(vendor.glob("vendor/*/codex/codex.exe"))
                if len(choices) == 1:
                    candidates.extend(choices)
    return next((str(p) for p in candidates if p.is_absolute() and p.is_file()), None)


def locate(name):
    if os.name == "nt" and name in ("codex", "claude", "agy"):
        return windows_client(name, os.getenv("LOCALAPPDATA"), Path.home(),
                              os.getenv("PROCESSOR_ARCHITEW6432") or
                              os.getenv("PROCESSOR_ARCHITECTURE", ""), os.getenv("PATH", ""))
    return shutil.which(name)
