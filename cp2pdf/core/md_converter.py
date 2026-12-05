"""Fence-safe Markdown preprocessing, cached SVG-to-PDF conversion, and cached Pandoc conversion."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import List, Optional

from cp2pdf.core import tools
from cp2pdf.core.profile import ContentConfig
from cp2pdf.core.unicode_utils import make_ascii_filename, sanitize_tex_for_pdflatex, strip_control_chars

_FENCE_SPLIT_RE = re.compile(r'(^```[^\n]*\n[\s\S]*?^```[ \t]*$|^~~~[^\n]*\n[\s\S]*?^~~~[ \t]*$)', re.MULTILINE)
_HEADER_BEFORE_RE = re.compile(r'([^\n])\n(#{1,6}[ \t]+.*)', re.MULTILINE)
_HEADER_AFTER_RE = re.compile(r'(^#{1,6}[ \t]+.*)\n([^\n])', re.MULTILINE)
_MANUAL_NUM_RE = re.compile(r'^(#+)[ \t]+[\d\.]+[ \t]+(.*)$', re.MULTILINE)
_EMPTY_HEADING_RE = re.compile(r'^(#+)[ \t]*$', re.MULTILINE)
_SVG_BLOCK_RE = re.compile(r'<svg\b[\s\S]*?</svg>', re.IGNORECASE)
_MD_IMAGE_RE = re.compile(r'!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
_TEX_SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".pdf"}

_MD_CACHE_DIR = os.path.join(tempfile.gettempdir(), "cp2pdf_md_cache")


def cleanup_md_cache(max_age_sec: float = 7200.0, max_bytes: int = 64 * 1024 * 1024) -> int:
    """Remove expired or over-quota cached Pandoc/SVG fragments from _MD_CACHE_DIR."""
    if not os.path.isdir(_MD_CACHE_DIR):
        return 0
    now = time.time()
    removed = 0
    entries: List[tuple[float, int, str]] = []
    try:
        for fn in os.listdir(_MD_CACHE_DIR):
            full = os.path.join(_MD_CACHE_DIR, fn)
            if not os.path.isfile(full):
                continue
            try:
                st = os.stat(full)
                if now - st.st_mtime > max_age_sec:
                    os.unlink(full)
                    removed += 1
                else:
                    entries.append((st.st_mtime, st.st_size, full))
            except OSError:
                pass
        total = sum(e[1] for e in entries)
        if total > max_bytes:
            entries.sort(key=lambda e: e[0])
            for _mt, sz, full in entries:
                if total <= max_bytes:
                    break
                try:
                    os.unlink(full)
                    total -= sz
                    removed += 1
                except OSError:
                    pass
    except OSError:
        pass
    return removed


def _atomic_copy(src: str, dst: str) -> None:
    tmp = f"{dst}.{os.getpid()}.{threading.get_ident()}.tmp"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _atomic_write_text(dst: str, content: str) -> None:
    tmp = f"{dst}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, dst)


def _sanitize_markdown_images(
    seg: str,
    md_dir: str,
    build_dir: str,
    repo_root: Optional[str],
    ascii_safe: bool,
    diagnostics: Optional[List[str]],
    rel_label: str,
) -> str:
    def _repl(m: re.Match) -> str:
        alt = (m.group(1) or "").strip()
        target = (m.group(2) or "").strip()
        lower = target.lower()
        if lower.startswith(("http://", "https://")):
            return f"[{alt or target}]({target})"
        if lower.startswith("data:"):
            return f"[Image: {alt}]" if alt else "[Image]"

        cand = os.path.abspath(os.path.join(md_dir, target))
        if repo_root:
            abs_root = os.path.realpath(repo_root)
            if os.path.commonpath([abs_root, os.path.realpath(cand)]) != abs_root:
                if diagnostics is not None:
                    diagnostics.append(f"[Markdown: {rel_label}] Skipped out-of-repo image link: {target}")
                return f"[Image: {alt or target}]"

        ext = os.path.splitext(cand)[1].lower()
        if not os.path.isfile(cand) or ext not in _TEX_SUPPORTED_IMAGE_EXTS:
            if diagnostics is not None:
                diagnostics.append(f"[Markdown: {rel_label}] Missing or unsupported image skipped: {target}")
            return f"[Image: {alt or os.path.basename(target)}]"

        img_path = cand
        if ascii_safe and not cand.isascii():
            staged = os.path.join(build_dir, make_ascii_filename(os.path.basename(cand), cand))
            shutil.copy2(cand, staged)
            img_path = staged
        return f"![{alt}]({img_path.replace(chr(92), '/')})"

    return _MD_IMAGE_RE.sub(_repl, seg)


def _transform_non_fenced_markdown(
    text: str,
    content_cfg: ContentConfig,
    md_dir: Optional[str] = None,
    build_dir: Optional[str] = None,
    repo_root: Optional[str] = None,
    ascii_safe: bool = False,
    diagnostics: Optional[List[str]] = None,
    rel_label: str = "",
) -> str:
    """Apply heading spacing/cleanup and safe image link normalization only outside fenced code blocks."""
    parts = _FENCE_SPLIT_RE.split(text)
    out_parts: List[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out_parts.append(part)
            continue
        seg = _HEADER_BEFORE_RE.sub(r'\1\n\n\2', part)
        seg = _HEADER_AFTER_RE.sub(r'\1\n\n\2', seg)
        if content_cfg.md_strip_heading_numbers:
            seg = _MANUAL_NUM_RE.sub(r'\1 \2', seg)
        seg = _EMPTY_HEADING_RE.sub('', seg)
        if md_dir and build_dir:
            seg = _sanitize_markdown_images(
                seg,
                md_dir=md_dir,
                build_dir=build_dir,
                repo_root=repo_root,
                ascii_safe=ascii_safe,
                diagnostics=diagnostics,
                rel_label=rel_label,
            )
        out_parts.append(seg)
    return "".join(out_parts)


def pre_process_md(
    file_path: str,
    build_dir: str,
    content_cfg: Optional[ContentConfig] = None,
    svg_timeout_sec: Optional[int] = None,
    repo_root: Optional[str] = None,
    ascii_safe: bool = False,
    diagnostics: Optional[List[str]] = None,
) -> str:
    """
    Preprocess Markdown cleanly with cached SVG->PDF conversion:
      1. Strip raw control characters and normalize images/headings outside fenced code blocks.
      2. Optionally strip manual heading numbers and empty headings.
      3. Optionally convert raw <svg> blocks to PDF vectors using rsvg-convert with hash-unique names.
    """
    cfg = content_cfg or ContentConfig()
    with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
        original = f.read()

    rel_label = os.path.relpath(file_path, repo_root).replace("\\", "/") if repo_root else os.path.basename(file_path)
    cleaned_original = strip_control_chars(original)
    new_content = _transform_non_fenced_markdown(
        cleaned_original,
        cfg,
        md_dir=os.path.dirname(os.path.abspath(file_path)),
        build_dir=build_dir,
        repo_root=repo_root,
        ascii_safe=ascii_safe,
        diagnostics=diagnostics,
        rel_label=rel_label,
    )
    modified = (new_content != original)

    stem_ascii = make_ascii_filename(os.path.splitext(os.path.basename(file_path))[0] + ".md", file_path)[:-3]

    if cfg.md_convert_svg:
        matches = _SVG_BLOCK_RE.findall(new_content)
        if matches:
            os.makedirs(_MD_CACHE_DIR, exist_ok=True)
            for i, svg_content in enumerate(matches):
                svg_key = hashlib.sha256(svg_content.encode('utf-8', errors='replace')).hexdigest()[:16]
                cached_pdf = os.path.join(_MD_CACHE_DIR, f"svg_{svg_key}.pdf")
                pdf_filename = os.path.join(build_dir, f"{stem_ascii}_svg_{i}.pdf")

                if os.path.exists(cached_pdf):
                    shutil.copy2(cached_pdf, pdf_filename)
                    pdf_latex_path = pdf_filename.replace('\\', '/')
                    new_content = new_content.replace(svg_content, f"\n![]({pdf_latex_path})\n", 1)
                    modified = True
                else:
                    svg_filename = os.path.join(build_dir, f"{stem_ascii}_svg_{i}.svg")
                    with open(svg_filename, 'w', encoding='utf-8') as sf:
                        sf.write(svg_content)
                    try:
                        tools.svg_to_pdf(svg_filename, pdf_filename, timeout=svg_timeout_sec)
                        _atomic_copy(pdf_filename, cached_pdf)
                        pdf_latex_path = pdf_filename.replace('\\', '/')
                        new_content = new_content.replace(svg_content, f"\n![]({pdf_latex_path})\n", 1)
                        modified = True
                    except Exception as exc:
                        if diagnostics is not None:
                            diagnostics.append(f"[Markdown: {rel_label}] Inline <svg> conversion failed: {exc}")

    if not modified and not (ascii_safe and not file_path.isascii()):
        return file_path

    new_md_path = os.path.join(build_dir, f"{stem_ascii}.md")
    with open(new_md_path, 'w', encoding='utf-8') as nf:
        nf.write(new_content)
    return new_md_path


def convert_markdown_files(
    selected_files: List[str],
    build_dir: str,
    content_cfg: Optional[ContentConfig] = None,
    pandoc_timeout_sec: Optional[int] = None,
    svg_timeout_sec: Optional[int] = None,
    ascii_safe: bool = False,
    repo_root: Optional[str] = None,
    diagnostics: Optional[List[str]] = None,
) -> List[str]:
    """
    Convert `.md` files in selected_files into LaTeX fragments inside build_dir via Pandoc,
    reusing cached Pandoc + SVG outputs when content and Markdown options are unchanged.
    """
    cfg = content_cfg or ContentConfig()
    os.makedirs(_MD_CACHE_DIR, exist_ok=True)
    processed_files: List[str] = []

    for file_path in selected_files:
        if file_path.lower().endswith('.md'):
            with open(file_path, 'rb') as rf:
                raw_bytes = rf.read()

            cache_key = hashlib.sha256(
                raw_bytes
                + f"|{cfg.md_shift_headings}|{cfg.md_strip_heading_numbers}|{cfg.md_convert_svg}|{ascii_safe}|{file_path}".encode("utf-8")
            ).hexdigest()[:20]

            base_ascii = make_ascii_filename(os.path.splitext(os.path.basename(file_path))[0] + ".tex", file_path)
            tex_out_path = os.path.join(build_dir, base_ascii)
            stem_prefix = base_ascii[:-4]

            cached_tex = os.path.join(_MD_CACHE_DIR, f"frag_{cache_key}.tex")
            cached_meta = os.path.join(_MD_CACHE_DIR, f"frag_{cache_key}.svgs.json")

            # Fast path: reuse cached Pandoc fragment if any referenced SVG PDFs are also restored
            if os.path.exists(cached_tex):
                try:
                    restored_ok = True
                    if os.path.exists(cached_meta):
                        import json
                        with open(cached_meta, 'r', encoding='utf-8') as mf:
                            svg_refs = json.load(mf)
                        for ref in svg_refs:
                            c_pdf = os.path.join(_MD_CACHE_DIR, ref["cache_file"])
                            target_pdf = os.path.join(build_dir, ref["build_name"])
                            if not os.path.exists(c_pdf):
                                restored_ok = False
                                break
                            shutil.copy2(c_pdf, target_pdf)
                    if restored_ok:
                        # Update embedded build_dir path in cached fragment to current build_dir
                        with open(cached_tex, 'r', encoding='utf-8') as cf:
                            frag_txt = cf.read()
                        frag_txt = frag_txt.replace("__CP2PDF_BUILD_DIR__", build_dir.replace('\\', '/'))
                        with open(tex_out_path, 'w', encoding='utf-8') as tf:
                            tf.write(frag_txt)
                        processed_files.append(tex_out_path)
                        continue
                except Exception:
                    pass

            target_md_path = pre_process_md(
                file_path,
                build_dir,
                content_cfg=cfg,
                svg_timeout_sec=svg_timeout_sec,
                repo_root=repo_root,
                ascii_safe=ascii_safe,
                diagnostics=diagnostics,
            )
            cmd = [
                "pandoc",
                target_md_path,
                "-f", "gfm",
                "-t", "latex",
                "--listings",
            ]
            if cfg.md_shift_headings:
                cmd.append("--shift-heading-level-by=1")
            cmd.extend(["-o", tex_out_path])

            try:
                subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=pandoc_timeout_sec)
                if ascii_safe:
                    with open(tex_out_path, 'r', encoding='utf-8', errors='replace') as tf:
                        frag_raw = tf.read()
                    frag_clean = sanitize_tex_for_pdflatex(frag_raw)
                    if frag_clean != frag_raw:
                        with open(tex_out_path, 'w', encoding='utf-8') as tf:
                            tf.write(frag_clean)
                processed_files.append(tex_out_path)
                # Store relocatable copy atomically in cache
                try:
                    import json
                    with open(tex_out_path, 'r', encoding='utf-8') as tf:
                        frag_txt = tf.read()
                    norm_bdir = build_dir.replace('\\', '/')
                    svg_refs = []
                    for fn in os.listdir(build_dir):
                        if fn.startswith(f"{stem_prefix}_svg_") and fn.endswith(".pdf"):
                            full_svg_pdf = os.path.join(build_dir, fn)
                            with open(full_svg_pdf, 'rb') as sf:
                                s_hash = hashlib.sha256(sf.read()).hexdigest()[:16]
                            c_name = f"svg_{s_hash}.pdf"
                            c_path = os.path.join(_MD_CACHE_DIR, c_name)
                            if not os.path.exists(c_path):
                                _atomic_copy(full_svg_pdf, c_path)
                            svg_refs.append({"build_name": fn, "cache_file": c_name})
                    _atomic_write_text(cached_meta, json.dumps(svg_refs))
                    _atomic_write_text(cached_tex, frag_txt.replace(norm_bdir, "__CP2PDF_BUILD_DIR__"))
                except Exception:
                    pass
            except FileNotFoundError:
                msg = f"[Markdown: {os.path.basename(file_path)}] 'pandoc' is not installed or not in PATH."
                if diagnostics is not None:
                    diagnostics.append(msg)
                else:
                    print(f"Error: {msg}")
            except subprocess.TimeoutExpired:
                msg = f"[Markdown: {os.path.basename(file_path)}] pandoc timed out after {pandoc_timeout_sec}s."
                if diagnostics is not None:
                    diagnostics.append(msg)
            except subprocess.CalledProcessError as exc:
                err = exc.stderr.decode("utf-8", errors="replace").strip() if exc.stderr else f"exit {exc.returncode}"
                msg = f"[Markdown: {os.path.basename(file_path)}] pandoc failed: {err}"
                if diagnostics is not None:
                    diagnostics.append(msg)
                else:
                    print(f"Error: {msg}")
        else:
            processed_files.append(file_path)

    return processed_files
