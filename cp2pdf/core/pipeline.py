"""End-to-end build pipeline and fast LaTeX preview generator for CP2PDF v2.0."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from cp2pdf.config import DOC_EXTENSIONS
from cp2pdf.core import arabic_renderer, tools
from cp2pdf.core.code_processor import preprocess_code_file
from cp2pdf.core.md_converter import convert_markdown_files
from cp2pdf.core.pdf_compiler import CompileOutcome, compile_pdf
from cp2pdf.core.profile import BuildProfile
from cp2pdf.core.scanner import flatten_selected_files, scan_directory
from cp2pdf.core.tex_builder import generate_master_tex
from cp2pdf.core.unicode_utils import contains_arabic, make_ascii_filename
from cp2pdf.env import resolve_timeout


@dataclass
class ArtifactOutput:
    label: str
    pdf_path: Optional[str] = None
    tex_path: Optional[str] = None
    log_path: Optional[str] = None
    page_count: int = 0
    errors: List[str] = field(default_factory=list)


@dataclass
class BuildResult:
    success: bool
    artifacts: List[ArtifactOutput] = field(default_factory=list)
    total_pages: int = 0
    total_files: int = 0
    total_lines: int = 0
    duration_seconds: float = 0.0
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    log_text: str = ""


def _resolve_selected_files(profile: BuildProfile, selected_files: Optional[List[str]]) -> List[str]:
    if selected_files is not None:
        return list(selected_files)
    tree = scan_directory(profile.project.target_dir, profile=profile)
    return flatten_selected_files(tree)


def _resolve_mode_timeouts(is_web: bool) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    if is_web:
        return (
            resolve_timeout(["CP2PDF_WEB_COMPILE_TIMEOUT_SEC", "CP2PDF_COMPILE_TIMEOUT_SEC"], default=None),
            resolve_timeout(["CP2PDF_WEB_PANDOC_TIMEOUT_SEC"], default=None),
            resolve_timeout(["CP2PDF_WEB_SVG_TIMEOUT_SEC"], default=None),
        )
    return (
        resolve_timeout(["CP2PDF_LOCAL_COMPILE_TIMEOUT_SEC"], default=None),
        resolve_timeout(["CP2PDF_LOCAL_TOOL_TIMEOUT_SEC"], default=None),
        resolve_timeout(["CP2PDF_LOCAL_TOOL_TIMEOUT_SEC"], default=None),
    )


def _detect_arabic_in_job(profile: BuildProfile, files: List[str], target_dir: str) -> bool:
    """Return True if Arabic RTL support should be active for this build job."""
    mode = (getattr(profile.typography, "arabic_support", "auto") or "auto").strip().lower()
    if mode == "off":
        return False
    if mode == "on":
        return True

    meta_strings = [
        profile.cover.cover_title,
        profile.cover.cover_subtitle,
        profile.cover.team_name,
        profile.cover.institution,
        profile.cover.authors,
        profile.cover.cover_footer_note,
        profile.toc.toc_title,
        profile.header_footer.header_left,
        profile.header_footer.header_center,
        profile.header_footer.header_right,
        profile.header_footer.footer_left,
        profile.header_footer.footer_center,
        profile.header_footer.footer_right,
    ]
    if any(contains_arabic(s) for s in meta_strings):
        return True

    for ov in profile.item_overrides.values():
        if contains_arabic(ov.title) or contains_arabic(ov.notes_before) or contains_arabic(ov.complexity):
            return True

    for fpath in files:
        rel = os.path.relpath(fpath, target_dir) if target_dir else fpath
        if contains_arabic(rel):
            return True
        if fpath.lower().endswith(".pdf"):
            continue
        try:
            with open(fpath, "r", encoding="utf-8", errors="ignore") as rf:
                while True:
                    chunk = rf.read(65536)
                    if not chunk:
                        break
                    if contains_arabic(chunk):
                        return True
        except OSError:
            continue
    return False


def _resolve_arabic_strategy(
    profile: BuildProfile,
    files: List[str],
    target_dir: str,
    build_dir: str,
) -> Tuple[str, bool, Optional[arabic_renderer.ArabicVectorRenderer], List[Tuple[str, str]]]:
    """Choose effective TeX engine and Arabic shaping backend (Unicode fontspec vs pdflatex vector)."""
    arabic_wanted = _detect_arabic_in_job(profile, files, target_dir)
    effective_engine = tools.resolve_effective_engine(
        profile.project.latex_engine,
        needs_unicode=arabic_wanted,
    )
    arabic_active = arabic_wanted and (effective_engine != "pdflatex")
    ar_renderer: Optional[arabic_renderer.ArabicVectorRenderer] = None
    notes: List[Tuple[str, str]] = []

    if arabic_wanted and effective_engine == "pdflatex":
        if arabic_renderer.is_available():
            ar_renderer = arabic_renderer.ArabicVectorRenderer(
                os.path.join(build_dir, "ar-glyphs"),
                rel_prefix="build/ar-glyphs",
                font_family=getattr(profile.typography, "arabic_font", ""),
                comment_color_hex=profile.code.comment_color,
                text_color_hex=profile.code.identifier_color,
            )
            notes.append(("info", "Arabic text detected on pdflatex — rendering vector Arabic snippets."))
        else:
            notes.append(
                (
                    "warn",
                    "Arabic text detected, but neither a Unicode LaTeX engine (xelatex/lualatex/tectonic) "
                    "nor Pango/Cairo is available; falling back to ASCII sanitization.",
                )
            )
    elif arabic_active and effective_engine != profile.project.latex_engine:
        notes.append(("info", f"Arabic text detected — switching TeX engine to {effective_engine} for Unicode RTL shaping."))

    return effective_engine, arabic_active, ar_renderer, notes


def _prepare_files(
    files: List[str],
    build_dir: str,
    profile: BuildProfile,
    pandoc_timeout_sec: Optional[int] = None,
    svg_timeout_sec: Optional[int] = None,
    repo_root: Optional[str] = None,
    diagnostics: Optional[List[str]] = None,
    effective_engine: Optional[str] = None,
    arabic_active: bool = False,
    arabic_renderer: Optional[arabic_renderer.ArabicVectorRenderer] = None,
) -> Tuple[List[str], Dict[str, dict], int]:
    """Preprocess code files (strip/hash/line-count) and convert markdown files."""
    code_meta: Dict[str, dict] = {}
    total_lines = 0
    pre_code_files: List[str] = []

    engine = effective_engine or tools.resolve_effective_engine(profile.project.latex_engine)
    ascii_safe = engine == "pdflatex"
    for fpath in files:
        if fpath.lower().endswith(DOC_EXTENSIONS):
            if not fpath.lower().endswith(".md") and (fpath.lower().endswith(".pdf") or not fpath.isascii()):
                staged = os.path.join(build_dir, make_ascii_filename(os.path.basename(fpath), fpath))
                shutil.copy2(fpath, staged)
                pre_code_files.append(staged)
            else:
                pre_code_files.append(fpath)
        else:
            proc_p, meta = preprocess_code_file(
                fpath,
                build_dir,
                profile.code,
                ascii_safe=ascii_safe,
                arabic_escape=arabic_active,
                arabic_renderer=arabic_renderer,
                comment_color_hex=profile.code.comment_color,
                text_color_hex=profile.code.identifier_color,
            )
            code_meta[fpath] = meta
            code_meta[proc_p] = meta
            total_lines += int(meta.get("lines", 0))
            pre_code_files.append(proc_p)

    processed = convert_markdown_files(
        pre_code_files,
        build_dir,
        content_cfg=profile.content,
        pandoc_timeout_sec=pandoc_timeout_sec,
        svg_timeout_sec=svg_timeout_sec,
        ascii_safe=(ascii_safe and arabic_renderer is None),
        repo_root=repo_root,
        diagnostics=diagnostics,
    )
    return processed, code_meta, total_lines


def generate_preview_tex_string(
    profile: BuildProfile,
    selected_files: Optional[List[str]] = None,
    is_web: bool = False,
) -> Tuple[str, Dict[str, int]]:
    """
    Generate master.tex quickly inside a temp workspace without invoking pdflatex.
    Returns (tex_source, stats_dict).
    """
    target_dir = os.path.abspath(profile.project.target_dir)
    chosen = _resolve_selected_files(profile, selected_files)
    if not chosen:
        return "% No files selected.\n", {"files": 0, "lines": 0}

    _compile_to, pandoc_to, svg_to = _resolve_mode_timeouts(is_web=is_web)
    with tempfile.TemporaryDirectory() as tmp:
        build_dir = os.path.join(tmp, "build")
        os.makedirs(build_dir, exist_ok=True)
        effective_engine, arabic_active, ar_renderer, _notes = _resolve_arabic_strategy(
            profile, chosen, target_dir, build_dir
        )
        processed, code_meta, total_lines = _prepare_files(
            chosen,
            build_dir,
            profile,
            pandoc_timeout_sec=pandoc_to,
            svg_timeout_sec=svg_to,
            repo_root=target_dir,
            effective_engine=effective_engine,
            arabic_active=arabic_active,
            arabic_renderer=ar_renderer,
        )
        master_tex = os.path.join(tmp, "master.tex")
        generate_master_tex(
            chosen,
            processed,
            target_dir,
            master_tex,
            profile=profile,
            code_meta=code_meta,
            effective_engine=effective_engine,
            arabic_active=arabic_active,
            arabic_renderer=ar_renderer,
        )
        with open(master_tex, "r", encoding="utf-8", errors="replace") as f:
            return f.read(), {"files": len(chosen), "lines": total_lines}


def run_build_pipeline(
    profile: BuildProfile,
    selected_files: Optional[List[str]] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
    safe_mode: bool = True,
    aux_cache_dir: Optional[str] = None,
    is_web: bool = False,
) -> BuildResult:
    """
    Execute the complete CP2PDF build pipeline according to BuildProfile.
    Supports split modes: 'no', 'docs_and_code', and 'per_top_folder'.
    """
    t0 = time.monotonic()
    logs: List[str] = []

    def _emit(msg: str) -> None:
        logs.append(msg)
        if progress_callback:
            progress_callback(msg)

    target_dir = os.path.abspath(profile.project.target_dir)
    output_dir = os.path.abspath(profile.project.output_dir)

    if not os.path.isdir(target_dir):
        err = f"Target directory does not exist: {target_dir}"
        _emit(err)
        return BuildResult(success=False, errors=[err], log_text="\n".join(logs))

    chosen = _resolve_selected_files(profile, selected_files)
    if not chosen:
        err = "No supported files selected."
        _emit(err)
        return BuildResult(success=False, errors=[err], log_text="\n".join(logs))

    os.makedirs(output_dir, exist_ok=True)

    fmt = profile.project.output_format.lower()
    want_pdf = fmt in ("both", "pdf")
    want_tex = fmt in ("both", "tex")
    split_mode = profile.project.split_documents
    base = (profile.project.output_basename or "CP_Template").strip() or "CP_Template"

    jobs: List[Tuple[str, str, List[str], str]] = []
    if split_mode == "docs_and_code":
        code_files = [f for f in chosen if not f.lower().endswith(DOC_EXTENSIONS)]
        doc_files = [f for f in chosen if f.lower().endswith(DOC_EXTENSIONS)]
        if code_files:
            jobs.append(("Source Code", f"{base}_Code", code_files, f"{profile.cover.cover_title} - Source Code"))
        if doc_files:
            jobs.append(("Documentation", f"{base}_Docs", doc_files, f"{profile.cover.cover_title} - Documentation"))
    elif split_mode == "per_top_folder":
        grouped: Dict[str, List[str]] = {}
        for fpath in chosen:
            rel = os.path.relpath(fpath, target_dir)
            parts = rel.split(os.sep)
            top = parts[0] if len(parts) > 1 else "Root"
            grouped.setdefault(top, []).append(fpath)
        for folder_name, flist in grouped.items():
            safe_slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in folder_name)
            jobs.append((folder_name, f"{base}_{safe_slug}", flist, f"{profile.cover.cover_title} - {folder_name}"))
    else:
        jobs.append(("Complete TRD", base, chosen, profile.cover.cover_title))

    result = BuildResult(success=True, total_files=len(chosen))

    compile_to, pandoc_to, svg_to = _resolve_mode_timeouts(is_web=is_web)

    with tempfile.TemporaryDirectory() as temp_env:
        build_dir = os.path.join(temp_env, "build")
        os.makedirs(build_dir, exist_ok=True)

        for label, out_stem, file_subset, job_title in jobs:
            _emit(f"Preparing {label} ({len(file_subset)} files)...")
            sub_profile = profile.clone()
            sub_profile.cover.cover_title = job_title

            effective_engine, arabic_active, ar_renderer, strategy_notes = _resolve_arabic_strategy(
                sub_profile, file_subset, target_dir, build_dir
            )
            for kind, msg in strategy_notes:
                if kind == "warn":
                    result.warnings.append(msg)
                    _emit(f"WARNING: {msg}")
                else:
                    _emit(msg)

            prep_diags: List[str] = []
            processed, code_meta, subset_lines = _prepare_files(
                file_subset,
                build_dir,
                sub_profile,
                pandoc_timeout_sec=pandoc_to,
                svg_timeout_sec=svg_to,
                repo_root=target_dir,
                diagnostics=prep_diags,
                effective_engine=effective_engine,
                arabic_active=arabic_active,
                arabic_renderer=ar_renderer,
            )
            for msg in prep_diags:
                result.warnings.append(msg)
                _emit(f"WARNING: {msg}")
            result.total_lines += subset_lines

            tex_work_path = os.path.join(temp_env, f"{out_stem}.tex")
            generate_master_tex(
                file_subset,
                processed,
                target_dir,
                tex_work_path,
                profile=sub_profile,
                code_meta=code_meta,
                safe_mode=safe_mode,
                effective_engine=effective_engine,
                arabic_active=arabic_active,
                arabic_renderer=ar_renderer,
            )

            art = ArtifactOutput(label=label)
            if want_tex:
                final_tex = os.path.join(output_dir, f"{out_stem}.tex")
                shutil.copy2(tex_work_path, final_tex)
                art.tex_path = final_tex
                _emit(f"Saved LaTeX: {final_tex}")

            if want_pdf:
                art_aux_dir = os.path.join(aux_cache_dir, out_stem) if aux_cache_dir else None
                outcome: CompileOutcome = compile_pdf(
                    tex_work_path,
                    engine=effective_engine,
                    passes=sub_profile.project.compile_passes,
                    safe_mode=safe_mode,
                    progress_callback=_emit,
                    aux_cache_dir=art_aux_dir,
                    timeout_sec=compile_to,
                )
                if outcome.success and outcome.pdf_path:
                    final_pdf = os.path.join(output_dir, f"{out_stem}.pdf")
                    shutil.copy2(outcome.pdf_path, final_pdf)
                    art.pdf_path = final_pdf
                    art.page_count = outcome.page_count
                    result.total_pages += outcome.page_count
                    _emit(f"Compiled PDF ({outcome.page_count} pages): {final_pdf}")
                else:
                    result.success = False
                    art.errors.extend(outcome.errors)
                    result.errors.extend(outcome.errors)
                    if outcome.log_path and os.path.exists(outcome.log_path):
                        fail_log = os.path.join(output_dir, f"{out_stem}_Failed.log")
                        shutil.copy2(outcome.log_path, fail_log)
                        art.log_path = fail_log
                        _emit(f"Compilation failed for {label}. Log saved to: {fail_log}")
                    for err_line in outcome.errors[:5]:
                        _emit(f"ERROR: {err_line}")
                    if outcome.diagnostic_summary:
                        logs.append(outcome.diagnostic_summary)
                    elif outcome.stdout_tail:
                        logs.append(outcome.stdout_tail)

            result.artifacts.append(art)

    budget = int(profile.page.page_budget_limit or 0)
    if want_pdf and budget > 0 and result.total_pages > budget:
        warn = f"Page budget exceeded: {result.total_pages} pages generated (limit: {budget})."
        result.warnings.append(warn)
        _emit(f"WARNING: {warn}")

    result.duration_seconds = round(time.monotonic() - t0, 2)
    result.log_text = "\n".join(logs)
    return result
