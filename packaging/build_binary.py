"""Cross-platform PyInstaller binary builder and smoke tester for CP2PDF v2.0."""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import subprocess
import sys
from typing import List, Optional

HIDDEN_IMPORTS = [
    "cp2pdf.ui.config_menu",
    "cp2pdf.ui.tree_selector",
    "cp2pdf.ui.dir_picker",
    "cp2pdf.gui.app",
    "cp2pdf.gui.widgets",
    "cp2pdf.gui.preview_pane",
    "cp2pdf.gui.theme",
    "cp2pdf.web.server",
    "cp2pdf.web.app",
    "cp2pdf.web.storage",
    "cp2pdf.web.db",
    "cp2pdf.web.wsgi",
    "cp2pdf.core.github_fetcher",
    "cp2pdf.resources",
    "cp2pdf.env",
    "cp2pdf.core.tools",
    "cp2pdf.core.unicode_utils",
    "cp2pdf.core.arabic_renderer",
]

# Python fallbacks bundled only in the full release (page previews and SVG conversion).
FULL_HIDDEN_IMPORTS = ["pypdfium2", "PIL", "svglib.svglib", "reportlab.graphics.renderPDF"]
FULL_COLLECT_ALL = ["pypdfium2", "pypdfium2_raw", "svglib", "reportlab", "lxml", "cssselect2", "tinycss2"]


def normalize_platform_tag(sys_name: Optional[str] = None, machine: Optional[str] = None) -> str:
    s = (sys_name or platform.system()).lower()
    if s.startswith("win"):
        os_tag = "windows"
    elif s == "darwin":
        os_tag = "macos"
    else:
        os_tag = "linux"

    m = (machine or platform.machine()).lower()
    if m in ("x86_64", "amd64", "x64"):
        arch_tag = "x86_64"
    elif m in ("aarch64", "arm64"):
        arch_tag = "arm64"
    else:
        arch_tag = m or "unknown"
    return f"{os_tag}-{arch_tag}"


def build_pyinstaller_args(
    repo_root: str,
    binary_name: str,
    target_os: Optional[str] = None,
    onedir: bool = False,
    include_pyqt5_sip: bool = True,
    tools_dir: Optional[str] = None,
    tectonic_cache: Optional[str] = None,
) -> List[str]:
    is_win = (target_os or platform.system()).lower().startswith("win")
    sep = ";" if is_win else ":"

    static_src = os.path.join(repo_root, "cp2pdf", "web", "static")
    fonts_src = os.path.join(repo_root, "cp2pdf", "fonts")
    samples_src = os.path.join(repo_root, "samples", "sample_repo")
    env_example_src = os.path.join(repo_root, ".env.example")
    entry_script = os.path.join(repo_root, "run.py")

    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir" if onedir else "--onefile",
        "--name",
        binary_name,
        "--paths",
        repo_root,
        "--add-data",
        f"{static_src}{sep}cp2pdf/web/static",
        "--add-data",
        f"{samples_src}{sep}samples/sample_repo",
    ]
    if os.path.isdir(fonts_src):
        args.extend(["--add-data", f"{fonts_src}{sep}cp2pdf/fonts"])
    if os.path.isfile(env_example_src):
        args.extend(["--add-data", f"{env_example_src}{sep}."])
    if tectonic_cache:
        args.extend(["--add-data", f"{tectonic_cache}{sep}."])
    if tools_dir:
        # Full release: ship tectonic / pandoc next to the app so no installs are needed.
        args.extend(["--add-data", f"{tools_dir}{sep}bin"])
        for mod in FULL_HIDDEN_IMPORTS:
            args.extend(["--hidden-import", mod])
        for pkg in FULL_COLLECT_ALL:
            args.extend(["--collect-all", pkg])
    for mod in HIDDEN_IMPORTS:
        args.extend(["--hidden-import", mod])
    if include_pyqt5_sip:
        args.extend(["--hidden-import", "PyQt5.sip"])
    if is_win:
        args.extend(["--hidden-import", "unicurses", "--hidden-import", "_curses"])
    args.append(entry_script)
    return args


def write_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    digest = h.hexdigest()
    sha_path = file_path + ".sha256"
    with open(sha_path, "w", encoding="utf-8") as sf:
        sf.write(f"{digest}  {os.path.basename(file_path)}\n")
    return sha_path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build standalone CP2PDF binary via PyInstaller.")
    parser.add_argument("--name", default=None, help="Output binary base name.")
    parser.add_argument("--onedir", action="store_true", help="Build directory bundle instead of single-file binary.")
    parser.add_argument(
        "--tools-dir",
        default=None,
        help="Folder with tectonic and pandoc binaries to bundle (makes the 'full' release).",
    )
    parser.add_argument(
        "--tectonic-cache",
        default=None,
        help="Path to pre-warmed tectonic_cache.tar.gz to bundle (makes the zero-download 'offline' release).",
    )
    parser.add_argument("--skip-smoke", action="store_true", help="Skip running --help / presets smoke tests.")
    args = parser.parse_args(argv)

    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    tag = normalize_platform_tag()
    bin_name = args.name or f"cp2pdf-{tag}"

    has_pyqt = True
    try:
        __import__("PyQt5.sip")
    except Exception:
        has_pyqt = False

    cmd = build_pyinstaller_args(
        repo_root=repo_root,
        binary_name=bin_name,
        onedir=args.onedir,
        include_pyqt5_sip=has_pyqt,
        tools_dir=os.path.abspath(args.tools_dir) if args.tools_dir else None,
        tectonic_cache=os.path.abspath(args.tectonic_cache) if args.tectonic_cache else None,
    )
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=repo_root, check=True)

    is_win = platform.system().lower().startswith("win")
    exe_suffix = ".exe" if is_win else ""
    if args.onedir:
        bin_path = os.path.join(repo_root, "dist", bin_name, bin_name + exe_suffix)
    else:
        bin_path = os.path.join(repo_root, "dist", bin_name + exe_suffix)

    if not os.path.exists(bin_path):
        print(f"Error: Expected binary not found at {bin_path}", file=sys.stderr)
        return 1

    sha_path = write_sha256(bin_path)
    print(f"Built binary: {bin_path}")
    print(f"SHA256 file:  {sha_path}")

    if not args.skip_smoke:
        for subcmd in (["--help"], ["presets"]):
            res = subprocess.run([bin_path] + subcmd, capture_output=True, text=True, check=True)
            print(f"Smoke OK ({' '.join(subcmd)}): {len(res.stdout)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
