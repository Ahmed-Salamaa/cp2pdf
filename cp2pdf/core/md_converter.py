"""Fence-safe Markdown preprocessing, cached SVG-to-PDF conversion, and cached Pandoc conversion."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
from typing import List, Optional

from cp2pdf.core import tools
from cp2pdf.core.profile import ContentConfig
from cp2pdf.core.unicode_utils import sanitize_tex_for_pdflatex

_FENCE_SPLIT_RE = re.compile(r'(^```[^\n]*\n[\s\S]*?^```[ \t]*$|^~~~[^\n]*\n[\s\S]*?^~~~[ \t]*$)', re.MULTILINE)
_HEADER_BEFORE_RE = re.compile(r'([^\n])\n(#{1,6}[ \t]+.*)', re.MULTILINE)
_HEADER_AFTER_RE = re.compile(r'(^#{1,6}[ \t]+.*)\n([^\n])', re.MULTILINE)
_MANUAL_NUM_RE = re.compile(r'^(#+)[ \t]+[\d\.]+[ \t]+(.*)$', re.MULTILINE)
_EMPTY_HEADING_RE = re.compile(r'^(#+)[ \t]*$', re.MULTILINE)
_SVG_BLOCK_RE = re.compile(r'<svg\b[\s\S]*?</svg>', re.IGNORECASE)

_MD_CACHE_DIR = os.path.join(tempfile.gettempdir(), "cp2pdf_md_cache")


def _atomic_copy(src: str, dst: str) -> None:
    tmp = f"{dst}.{os.getpid()}.{threading.get_ident()}.tmp"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _atomic_write_text(dst: str, content: str) -> None:
    tmp = f"{dst}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, dst)


def _transform_non_fenced_markdown(text: str, content_cfg: ContentConfig) -> str:
    """Apply heading spacing/cleanup only outside fenced code blocks."""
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
        out_parts.append(seg)
    return "".join(out_parts)


def pre_process_md(
    file_path: str,
    build_dir: str,
    content_cfg: Optional[ContentConfig] = None,
    svg_timeout_sec: Optional[int] = None,
) -> str:
    """
    Preprocess Markdown cleanly with cached SVG->PDF conversion:
      1. Ensure blank lines around headings outside fenced code blocks.
      2. Optionally strip manual heading numbers and empty headings.
      3. Optionally convert raw <svg> blocks to PDF vectors using rsvg-convert with hash-unique names.
    """
    cfg = content_cfg or ContentConfig()
    with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
        original = f.read()

    new_content = _transform_non_fenced_markdown(original, cfg)
    modified = (new_content != original)

    hash_suffix = hashlib.md5(file_path.encode('utf-8', errors='replace')).hexdigest()[:6]
    base_name = os.path.splitext(os.path.basename(file_path))[0]

    if cfg.md_convert_svg:
        matches = _SVG_BLOCK_RE.findall(new_content)
        if matches:
            os.makedirs(_MD_CACHE_DIR, exist_ok=True)
            for i, svg_content in enumerate(matches):
                svg_key = hashlib.sha256(svg_content.encode('utf-8', errors='replace')).hexdigest()[:16]
                cached_pdf = os.path.join(_MD_CACHE_DIR, f"svg_{svg_key}.pdf")
                pdf_filename = os.path.join(build_dir, f"{base_name}_{hash_suffix}_svg_{i}.pdf")

                if os.path.exists(cached_pdf):
                    shutil.copy2(cached_pdf, pdf_filename)
                    pdf_latex_path = pdf_filename.replace('\\', '/')
                    new_content = new_content.replace(svg_content, f"\n![]({pdf_latex_path})\n", 1)
                    modified = True
                else:
                    svg_filename = os.path.join(build_dir, f"{base_name}_{hash_suffix}_svg_{i}.svg")
                    with open(svg_filename, 'w', encoding='utf-8') as sf:
                        sf.write(svg_content)
                    try:
                        tools.svg_to_pdf(svg_filename, pdf_filename, timeout=svg_timeout_sec)
                        _atomic_copy(pdf_filename, cached_pdf)
                        pdf_latex_path = pdf_filename.replace('\\', '/')
                        new_content = new_content.replace(svg_content, f"\n![]({pdf_latex_path})\n", 1)
                        modified = True
                    except Exception:
                        pass

    if not modified:
        return file_path

    new_md_path = os.path.join(build_dir, f"{base_name}_{hash_suffix}.md")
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

            base_name = os.path.splitext(os.path.basename(file_path))[0]
            hash_suffix = hashlib.md5(file_path.encode('utf-8', errors='replace')).hexdigest()[:6]
            tex_out_path = os.path.join(build_dir, f"{base_name}_{hash_suffix}.tex")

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
                        if fn.startswith(f"{base_name}_{hash_suffix}_svg_") and fn.endswith(".pdf"):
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
                print(f"Error: 'pandoc' is not installed or not in PATH. Skipping {file_path}")
            except subprocess.CalledProcessError as exc:
                err = exc.stderr.decode("utf-8", errors="replace") if exc.stderr else ""
                print(f"Error converting {file_path} using pandoc: {err}")
        else:
            processed_files.append(file_path)

    return processed_files
