"""Source code preprocessing and cached KACTL-style verification hashing."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from collections import OrderedDict
from typing import Tuple

from cp2pdf.core.profile import CodeConfig
from cp2pdf.core.unicode_utils import (
    contains_arabic,
    make_ascii_filename,
    sanitize_text_for_pdflatex,
    strip_control_chars,
    wrap_arabic_runs_for_listings,
)

_C_COMMENT_RE = re.compile(
    r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
    re.MULTILINE,
)
_PY_COMMENT_RE = re.compile(
    r'#[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
    re.MULTILINE,
)

_HASH_CACHE: "OrderedDict[tuple[str, str], str]" = OrderedDict()
_MAX_HASH_CACHE = 512


def strip_c_comments(text: str) -> str:
    """Strip C/C++/Java/JS/Rust/Go comments while preserving string literals."""
    def _repl(match: re.Match) -> str:
        tok = match.group(0)
        if tok.startswith('//') or tok.startswith('/*'):
            return ''
        return tok

    return _C_COMMENT_RE.sub(_repl, text)


def strip_hash_comments(text: str) -> str:
    """Strip # comments for Python/shell while preserving string literals."""
    def _repl(match: re.Match) -> str:
        tok = match.group(0)
        if tok.startswith('#'):
            return ''
        return tok

    return _PY_COMMENT_RE.sub(_repl, text)


def compute_kactl_hash(code_text: str, ext: str = ".cpp") -> str:
    """
    Compute a cached 6-character KACTL-style verification hash.
    Skips spawning `cpp` when no `#define` macro exists and caches by content SHA-1.
    """
    ext_l = ext.lower()
    content_key = (hashlib.sha1(code_text.encode("utf-8", errors="replace")).hexdigest(), ext_l)
    cached = _HASH_CACHE.get(content_key)
    if cached is not None:
        _HASH_CACHE.move_to_end(content_key)
        return cached

    normalized = ""
    if ext_l in (".cpp", ".cc", ".cxx", ".c", ".h", ".hpp") and "#define" in code_text and shutil.which("cpp"):
        try:
            proc = subprocess.run(
                ["cpp", "-dD", "-P", "-fpreprocessed"],
                input=code_text,
                text=True,
                capture_output=True,
                timeout=2,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                normalized = re.sub(r"\s+", "", proc.stdout)
        except Exception:
            normalized = ""

    if not normalized:
        stripped = strip_hash_comments(code_text) if ext_l in (".py", ".sh") else strip_c_comments(code_text)
        normalized = re.sub(r"\s+", "", stripped)

    digest = hashlib.md5(normalized.encode("utf-8", errors="replace")).hexdigest()[:6]
    _HASH_CACHE[content_key] = digest
    if len(_HASH_CACHE) > _MAX_HASH_CACHE:
        _HASH_CACHE.popitem(last=False)
    return digest


def preprocess_code_file(
    src_path: str,
    build_dir: str,
    code_cfg: CodeConfig,
    ascii_safe: bool = False,
    arabic_escape: bool = False,
    arabic_renderer=None,
    comment_color_hex: str = "",
    text_color_hex: str = "",
) -> Tuple[str, dict]:
    """
    Create a build-dir copy if stripping options are active, and compute line count + KACTL hash.
    Never mutates the original source file.
    """
    with open(src_path, "r", encoding="utf-8", errors="replace") as f:
        raw_text = f.read()

    ext = os.path.splitext(src_path)[1].lower()
    code_hash = compute_kactl_hash(raw_text, ext=ext)

    text = strip_control_chars(raw_text)
    modified = (text != raw_text)

    if code_cfg.strip_pragma_once:
        new_text = re.sub(r'^[ \t]*#pragma[ \t]+once[ \t]*\r?\n?', '', text, flags=re.MULTILINE)
        if new_text != text:
            text = new_text
            modified = True

    if code_cfg.strip_includes:
        new_text = re.sub(r'^[ \t]*#include[ \t]+[<"][^>"]+[>"][ \t]*\r?\n?', '', text, flags=re.MULTILINE)
        if new_text != text:
            text = new_text
            modified = True

    if code_cfg.strip_comments:
        new_text = strip_hash_comments(text) if ext in (".py", ".sh") else strip_c_comments(text)
        new_text = re.sub(r'\n{3,}', '\n\n', new_text).strip('\n') + '\n'
        if new_text != text:
            text = new_text
            modified = True

    lines = [ln for ln in text.splitlines() if ln.strip() != ""]
    line_count = len(lines) if text.strip() else 0

    if ascii_safe and (not text.isascii() or not src_path.isascii()):
        if arabic_renderer is not None and contains_arabic(text):
            text = arabic_renderer.replace_in_listings(
                text,
                comment_color_hex=comment_color_hex,
                text_color_hex=text_color_hex,
            )
        else:
            text = sanitize_text_for_pdflatex(text, for_listings=True)
        modified = True
    else:
        if arabic_escape and contains_arabic(text):
            text = wrap_arabic_runs_for_listings(text)
            modified = True
        if not src_path.isascii():
            modified = True

    meta = {
        "lines": line_count,
        "raw_lines": len(raw_text.splitlines()),
        "hash": code_hash,
    }

    if not modified:
        return src_path, meta

    safe_name = make_ascii_filename(os.path.basename(src_path), src_path)
    out_path = os.path.join(build_dir, safe_name)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    return out_path, meta
