"""LaTeX compilation engine with -no-shell-escape safety, .aux caching, and early convergence."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from cp2pdf.env import resolve_timeout

_UNSET = object()


@dataclass
class CompileOutcome:
    success: bool
    pdf_path: Optional[str]
    log_path: Optional[str]
    page_count: int = 0
    passes_run: int = 0
    errors: List[str] = field(default_factory=list)
    stdout_tail: str = ""


def count_pdf_pages(pdf_path: str) -> int:
    """Count pages in a compiled PDF using pdfinfo or binary PDF fallback."""
    if not pdf_path or not os.path.exists(pdf_path):
        return 0
    if shutil.which("pdfinfo"):
        try:
            res = subprocess.run(
                ["pdfinfo", pdf_path],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                m = re.search(r'^Pages:\s+(\d+)', res.stdout, re.MULTILINE)
                if m:
                    return int(m.group(1))
        except Exception:
            pass

    try:
        with open(pdf_path, "rb") as f:
            raw = f.read()
        counts = [int(x) for x in re.findall(rb'/Type\s*/Pages\b[^>]*?/Count\s+(\d+)', raw)]
        if counts:
            return max(counts)
        return len(re.findall(rb'/Type\s*/Page\b(?!s)', raw))
    except Exception:
        return 0


def _extract_latex_errors(log_text: str, max_errors: int = 10) -> List[str]:
    errors: List[str] = []
    lines = log_text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("!"):
            snippet = line
            if i + 1 < len(lines) and lines[i + 1].strip():
                snippet += " " + lines[i + 1].strip()
            errors.append(snippet)
            if len(errors) >= max_errors:
                break
    return errors


_AUX_EXTS = (".aux", ".toc", ".out")


def _aux_state_hash(work_dir: str, stem: str) -> str:
    h = hashlib.sha1()
    for ext in _AUX_EXTS:
        p = os.path.join(work_dir, stem + ext)
        h.update(ext.encode("ascii"))
        if os.path.exists(p):
            try:
                with open(p, "rb") as f:
                    data = f.read()
                if ext == ".aux":
                    # Ignore volatile temp-dir paths inside lstlisting list-of-listings entries
                    lines = [ln for ln in data.splitlines(True) if not ln.startswith(b"\\@writefile{lol}")]
                    data = b"".join(lines)
                h.update(data)
            except OSError:
                pass
    return h.hexdigest()


def _seed_aux_files(aux_cache_dir: Optional[str], work_dir: str, stem: str) -> bool:
    if not aux_cache_dir or not os.path.isdir(aux_cache_dir):
        return False
    seeded = False
    for ext in _AUX_EXTS:
        src = os.path.join(aux_cache_dir, stem + ext)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(work_dir, stem + ext))
            seeded = True
    return seeded


def _clear_aux_files(work_dir: str, stem: str) -> None:
    for ext in _AUX_EXTS:
        p = os.path.join(work_dir, stem + ext)
        if os.path.exists(p):
            try:
                os.unlink(p)
            except OSError:
                pass


def _save_aux_files(aux_cache_dir: Optional[str], work_dir: str, stem: str) -> None:
    if not aux_cache_dir:
        return
    os.makedirs(aux_cache_dir, exist_ok=True)
    for ext in _AUX_EXTS:
        src = os.path.join(work_dir, stem + ext)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(aux_cache_dir, stem + ext))


def _compile_with_tectonic(
    tex_file: str,
    progress_callback: Optional[Callable[[str], None]],
    timeout_sec,
) -> CompileOutcome:
    """Compile with Tectonic, used when no system TeX engine exists (full release builds).

    Tectonic reruns itself until references settle and downloads missing LaTeX packages
    on first use, so it needs internet access the first time.
    """
    if timeout_sec is _UNSET:
        eff_timeout = resolve_timeout(["CP2PDF_LOCAL_COMPILE_TIMEOUT_SEC"], default=None)
    elif timeout_sec is None or int(timeout_sec) <= 0:
        eff_timeout = None
    else:
        eff_timeout = int(timeout_sec)

    work_dir = os.path.dirname(os.path.abspath(tex_file))
    tex_basename = os.path.basename(tex_file)
    stem = tex_basename[:-4] if tex_basename.endswith(".tex") else tex_basename
    pdf_path = os.path.join(work_dir, stem + ".pdf")
    log_path = os.path.join(work_dir, stem + ".log")

    msg = "Running tectonic (first run downloads LaTeX packages)..."
    if progress_callback:
        progress_callback(msg)
    else:
        print(msg)

    try:
        proc = subprocess.run(
            ["tectonic", "-X", "compile", "--keep-logs", tex_basename],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=work_dir,
            text=True,
            errors="replace",
            timeout=eff_timeout,
        )
    except subprocess.TimeoutExpired:
        return CompileOutcome(
            success=False,
            pdf_path=None,
            log_path=log_path if os.path.exists(log_path) else None,
            errors=[f"LaTeX compilation timed out after {eff_timeout}s."],
        )

    output = proc.stdout or ""
    log_text = output
    if os.path.exists(log_path):
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
                log_text = lf.read()
        except OSError:
            pass
    errors = _extract_latex_errors(log_text)
    if proc.returncode == 0 and os.path.exists(pdf_path):
        return CompileOutcome(
            success=True,
            pdf_path=pdf_path,
            log_path=log_path if os.path.exists(log_path) else None,
            page_count=count_pdf_pages(pdf_path),
            passes_run=1,
            errors=errors,
            stdout_tail="\n".join(output.splitlines()[-35:]),
        )
    return CompileOutcome(
        success=False,
        pdf_path=None,
        log_path=log_path if os.path.exists(log_path) else None,
        passes_run=1,
        errors=errors or ["Tectonic failed. If this is the first run, check your internet connection."],
        stdout_tail="\n".join(output.splitlines()[-45:]),
    )


def compile_pdf(
    tex_file: str,
    engine: str = "pdflatex",
    passes: int = 3,
    safe_mode: bool = True,
    progress_callback: Optional[Callable[[str], None]] = None,
    aux_cache_dir: Optional[str] = None,
    timeout_sec: Optional[int] = _UNSET,  # type: ignore[assignment]
) -> CompileOutcome:
    """
    Compile tex_file into a PDF using pdflatex / xelatex / lualatex.
    Uses aux_cache_dir and early `.aux`/`.toc`/`.out` convergence detection to avoid redundant passes.
    """
    if not os.path.exists(tex_file):
        return CompileOutcome(
            success=False,
            pdf_path=None,
            log_path=None,
            errors=[f"{tex_file} not found."],
        )

    allowed_engines = {"pdflatex", "xelatex", "lualatex"}
    if engine not in allowed_engines:
        engine = "pdflatex"

    if not shutil.which(engine):
        if shutil.which("tectonic"):
            return _compile_with_tectonic(tex_file, progress_callback, timeout_sec)
        return CompileOutcome(
            success=False,
            pdf_path=None,
            log_path=None,
            errors=[f"TeX engine '{engine}' is not installed or not in PATH."],
        )

    passes = max(1, min(5, int(passes)))
    if timeout_sec is _UNSET:
        eff_timeout = resolve_timeout(["CP2PDF_LOCAL_COMPILE_TIMEOUT_SEC"], default=None)
    elif timeout_sec is None or int(timeout_sec) <= 0:
        eff_timeout = None
    else:
        eff_timeout = int(timeout_sec)
    work_dir = os.path.dirname(os.path.abspath(tex_file))
    tex_basename = os.path.basename(tex_file)
    stem = tex_basename[:-4] if tex_basename.endswith(".tex") else tex_basename
    pdf_path = os.path.join(work_dir, stem + ".pdf")
    log_path = os.path.join(work_dir, stem + ".log")

    cmd = [engine, "-interaction=nonstopmode"]
    if safe_mode:
        cmd.append("-no-shell-escape")
    cmd.append(tex_basename)

    seeded_from_cache = _seed_aux_files(aux_cache_dir, work_dir, stem)
    last_stdout = ""
    passes_run = 0

    for idx in range(1, passes + 1):
        before_hash = _aux_state_hash(work_dir, stem)
        msg = f"Running {engine} (Pass {idx}/{passes})..."
        if progress_callback:
            progress_callback(msg)
        else:
            print(msg)

        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=work_dir,
                text=True,
                errors="replace",
                timeout=eff_timeout,
            )
        except subprocess.TimeoutExpired:
            return CompileOutcome(
                success=False,
                pdf_path=None,
                log_path=log_path if os.path.exists(log_path) else None,
                page_count=0,
                passes_run=passes_run,
                errors=[f"LaTeX compilation timed out after {eff_timeout}s."],
                stdout_tail="\n".join(last_stdout.splitlines()[-30:]),
            )
        passes_run += 1
        last_stdout = proc.stdout or ""

        # If cached .aux caused Pass 1 failure, clean and retry Pass 1 fresh
        if idx == 1 and not os.path.exists(pdf_path) and seeded_from_cache:
            _clear_aux_files(work_dir, stem)
            seeded_from_cache = False
            before_hash = _aux_state_hash(work_dir, stem)
            try:
                proc = subprocess.run(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    cwd=work_dir,
                    text=True,
                    errors="replace",
                    timeout=eff_timeout,
                )
            except subprocess.TimeoutExpired:
                return CompileOutcome(
                    success=False,
                    pdf_path=None,
                    log_path=log_path if os.path.exists(log_path) else None,
                    page_count=0,
                    passes_run=passes_run,
                    errors=[f"LaTeX compilation timed out after {eff_timeout}s."],
                )
            passes_run += 1
            last_stdout = proc.stdout or ""

        if not os.path.exists(pdf_path):
            break

        after_hash = _aux_state_hash(work_dir, stem)
        needs_rerun = ("Rerun to get" in last_stdout) or ("Label(s) may have changed" in last_stdout)
        # Early exit once Pass 1 (seeded) or Pass 2+ converges without rerun warnings
        if (idx >= 2 or seeded_from_cache) and before_hash == after_hash and not needs_rerun:
            if progress_callback:
                progress_callback(f"Converged after pass {idx}.")
            break

    log_text = last_stdout
    if os.path.exists(log_path):
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
                log_text = lf.read()
        except OSError:
            pass

    errors = _extract_latex_errors(log_text)
    if os.path.exists(pdf_path):
        _save_aux_files(aux_cache_dir, work_dir, stem)
        pages = count_pdf_pages(pdf_path)
        return CompileOutcome(
            success=True,
            pdf_path=pdf_path,
            log_path=log_path if os.path.exists(log_path) else None,
            page_count=pages,
            passes_run=passes_run,
            errors=errors,
            stdout_tail="\n".join(last_stdout.splitlines()[-35:]),
        )

    return CompileOutcome(
        success=False,
        pdf_path=None,
        log_path=log_path if os.path.exists(log_path) else None,
        page_count=0,
        passes_run=passes_run,
        errors=errors or ["Compilation failed with no PDF output."],
        stdout_tail="\n".join(last_stdout.splitlines()[-45:]),
    )
