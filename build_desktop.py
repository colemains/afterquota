"""Build from a clean Python 3.12 virtual environment at the project root."""
from importlib import metadata
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

VERSION = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]


def notices():
    lines = ["AfterQuota " + VERSION, Path("LICENSE").read_text(), "Build environment and license notices"]
    for dist in sorted(metadata.distributions(), key=lambda d: d.name.lower()):
        lines.append(f"\n=== {dist.name} {dist.version} ===")
        for path in dist.files or ():
            if path.name.lower().startswith(("license", "notice", "copying")) and ".dist-info/" in str(path):
                lines.append(path.locate().read_text(encoding="utf-8", errors="replace"))
    for path in [Path(sys.base_prefix)/"LICENSE.txt",
                 Path(sys.base_prefix)/"lib"/f"python{sys.version_info.major}.{sys.version_info.minor}"/"LICENSE.txt"]:
        if path.is_file():
            lines.append(path.read_text(encoding="utf-8", errors="replace"))
    Path("build").mkdir(exist_ok=True)
    Path("build/NOTICES.txt").write_text("\n".join(lines), encoding="utf-8")


def build():
    notices()
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
            "--windowed", "--noupx", "--name", "AfterQuota", "--specpath", "build",
            "--add-data", str(Path("build/NOTICES.txt").resolve()) + ":.",
            "--add-data", str(Path("LICENSE").resolve()) + ":."]
    for package in ("openai", "anthropic", "google-genai", "pydantic", "httpx2"):
        try:
            metadata.version(package)
        except metadata.PackageNotFoundError:
            continue
        args.extend(["--copy-metadata", package])
    for module in ("openai", "anthropic", "google.genai"):
        args.extend(["--collect-submodules", module, "--collect-data", module])
    if sys.platform == "darwin":
        args += ["--osx-bundle-identifier", "io.github.colemains.afterquota"]
    subprocess.run(args + [str(Path("desktop_entry.py").resolve())], check=True)
    tag = f"AfterQuota-{VERSION}-{platform.system()}-{platform.machine()}"
    release = Path("packages")
    release.mkdir(exist_ok=True)
    if sys.platform == "darwin":
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
                        "dist/AfterQuota.app", str(release/(tag+".zip"))], check=True)
    else:
        shutil.make_archive(str(release/tag), "zip" if sys.platform == "win32" else "gztar",
                            root_dir="dist", base_dir="AfterQuota")


if __name__ == "__main__":
    build()
