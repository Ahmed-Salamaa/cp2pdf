"""Frozen-safe resource path resolution for source, wheel, and PyInstaller binaries."""

from __future__ import annotations

import os
import sys


def get_bundle_root() -> str:
    """Return the PyInstaller _MEIPASS root when frozen, or the repository/package root otherwise."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return os.path.abspath(meipass)
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def get_resource_path(*parts: str) -> str:
    """Resolve a bundled relative path across frozen, source, and system-installed layouts."""
    pkg_parent = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    candidates = [
        os.path.join(get_bundle_root(), *parts),
        os.path.join(pkg_parent, *parts),
        os.path.join(sys.prefix, "share", "cp2pdf", *parts),
        os.path.join("/usr/share/cp2pdf", *parts),
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return candidates[1]
