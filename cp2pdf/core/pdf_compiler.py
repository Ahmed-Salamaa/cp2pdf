"""LaTeX compilation engine with -no-shell-escape safety, .aux caching, and early convergence."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from cp2pdf.core import tools
from cp2pdf.env import env_bool, env_int, is_dev_mode, resolve_timeout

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
    diagnostic_summary: str = ""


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
        import pypdfium2 as pdfium  # type: ignore

        doc = pdfium.PdfDocument(pdf_path)
        try:
            return len(doc)
        finally:
            doc.close()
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


def _tex_subprocess_env() -> Dict[str, str]:
    """Expand TeX capacity limits so large 1,000+ file notebooks compile cleanly."""
    env = os.environ.copy()
    mem = str(env_int("CP2PDF_TEX_EXTRA_MEM", 20000000, minimum=1000000))
    env.setdefault("extra_mem_bot", mem)
    env.setdefault("extra_mem_top", mem)
    env.setdefault("pool_size", "10000000")
    env.setdefault("buf_size", "1000000")
    env.setdefault("save_size", "100000")
    return env


def _tex_line_snippet(tex_file: Optional[str], line_num: int, radius: int = 2) -> str:
    if not tex_file or not os.path.isfile(tex_file) or line_num <= 0:
        return ""
    try:
        with open(tex_file, "r", encoding="utf-8", errors="replace") as f:
            all_lines = f.read().splitlines()
        lo = max(1, line_num - radius)
        hi = min(len(all_lines), line_num + radius)
        out = []
        for idx in range(lo, hi + 1):
            marker = ">>" if idx == line_num else "  "
            out.append(f"  {marker} {idx:5d} | {all_lines[idx - 1]}")
        return "\n".join(out)
    except OSError:
        return ""


def _extract_latex_errors(
    log_text: str,
    tex_file: Optional[str] = None,
    engine: str = "",
    passes_run: int = 0,
    max_errors: int = 15,
) -> Tuple[List[str], str]:
    errors: List[str] = []
    detail_blocks: List[str] = []
    lines = log_text.splitlines()
    current_rel_file: Optional[str] = None
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        if line.startswith("CP2PDF_FILE:"):
            current_rel_file = line[len("CP2PDF_FILE:"):].strip()
            i += 1
            continue

        if line.startswith("!"):
            block = [line]
            line_no: Optional[int] = None
            j = i + 1
            while j < n and len(block) < 10:
                nxt = lines[j]
                if nxt.startswith("!") or nxt.startswith("CP2PDF_FILE:"):
                    break
                if nxt.startswith("See the LaTeX manual") or nxt.startswith("Type  H <return>"):
                    j += 1
                    continue
                if nxt.strip():
                    block.append(nxt)
                m_ln = re.match(r"^l\.(\d+)\b", nxt)
                if m_ln:
                    line_no = int(m_ln.group(1))
                    if j + 1 < n and lines[j + 1].strip() and len(block) < 10:
                        block.append(lines[j + 1])
                    j += 1
                    break
                j += 1

            prefix = f"[{current_rel_file}] " if current_rel_file else ""
            loc_tag = f" (line {line_no})" if line_no else ""
            headline = line
            if len(block) > 1 and not block[1].startswith("l."):
                headline += " " + block[1].strip()
            errors.append(f"{prefix}{headline}{loc_tag}")

            section_lines = [f"--- Error {len(errors)}: {prefix.strip() or 'LaTeX'}{loc_tag} ---"]
            section_lines.extend(block)
            if line_no and tex_file:
                snip = _tex_line_snippet(tex_file, line_no)
                if snip:
                    section_lines.append("Generated TeX context:")
                    section_lines.append(snip)
            detail_blocks.append("\n".join(section_lines))

            i = max(i + 1, j)
            if len(errors) >= max_errors:
                break
            continue
        i += 1

    header = f"Diagnostics ({engine or 'tex'}, passes={passes_run}, errors={len(errors)})"
    parts = [header]
    if detail_blocks:
        parts.extend(detail_blocks)
    else:
        for ln in lines:
            if "I can't find the format file" in ln or "Fatal format file error" in ln or "Emergency stop" in ln:
                errors.append(ln.strip())
                break
        parts.append("No explicit '!' LaTeX error line found; check log tail below.")
    if is_dev_mode() and lines:
        parts.append("--- Log Tail (development mode) ---")
        parts.extend(lines[-60:])

    return errors, "\n".join(parts)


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

    cache_dir = tools.ensure_tectonic_cache(progress_callback=progress_callback)
    strict_offline = env_bool("CP2PDF_TECTONIC_OFFLINE", False)
    has_bundled_cache = bool(tools.get_bundled_tectonic_cache_archive())

    cmd = ["tectonic", "-X", "compile", "--keep-logs"]
    if strict_offline:
        cmd.append("--only-cached")
    cmd.append(tex_basename)

    proc_env = os.environ.copy()
    if cache_dir:
        proc_env["TECTONIC_CACHE_DIR"] = cache_dir

    if strict_offline or has_bundled_cache:
        msg = "Running tectonic (using bundled offline LaTeX packages)..."
    else:
        msg = "Running tectonic (first run downloads LaTeX packages)..."
    if progress_callback:
        progress_callback(msg)
    else:
        print(msg)

    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=work_dir,
            env=proc_env,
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
    errors, diag_summary = _extract_latex_errors(log_text, tex_file=tex_file, engine="tectonic", passes_run=1)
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
    if not errors:
        diag_lines = [
            ln.strip()
            for ln in output.splitlines()
            if ln.strip() and ("error:" in ln.lower() or "caused by:" in ln.lower())
        ]
        if not diag_lines:
            diag_lines = [ln.strip() for ln in output.splitlines() if ln.strip()][-10:]
        if diag_lines:
            errors = diag_lines
        else:
            errors = ["Tectonic failed. If this is the first run, check your internet connection."]
    return CompileOutcome(
        success=False,
        pdf_path=None,
        log_path=log_path if os.path.exists(log_path) else None,
        passes_run=1,
        errors=errors,
        stdout_tail="\n".join(output.splitlines()[-45:]),
        diagnostic_summary=diag_summary,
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

    allowed_engines = {"pdflatex", "xelatex", "lualatex", "tectonic"}
    if engine not in allowed_engines:
        engine = "pdflatex"

    if engine == "tectonic":
        if shutil.which("tectonic"):
            return _compile_with_tectonic(tex_file, progress_callback, timeout_sec)
        return CompileOutcome(
            success=False,
            pdf_path=None,
            log_path=None,
            errors=["TeX engine 'tectonic' is not installed or not in PATH."],
        )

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
    tex_env = _tex_subprocess_env()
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
                env=tex_env,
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
                diagnostic_summary=f"Diagnostics ({engine}, passes={passes_run}): Timed out after {eff_timeout}s.",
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
                    env=tex_env,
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
                    diagnostic_summary=f"Diagnostics ({engine}, passes={passes_run}): Timed out after {eff_timeout}s.",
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

    errors, diag_summary = _extract_latex_errors(log_text, tex_file=tex_file, engine=engine, passes_run=passes_run)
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
            diagnostic_summary=diag_summary if errors else "",
        )

    return CompileOutcome(
        success=False,
        pdf_path=None,
        log_path=log_path if os.path.exists(log_path) else None,
        page_count=0,
        passes_run=passes_run,
        errors=errors or ["Compilation failed with no PDF output."],
        stdout_tail="\n".join(last_stdout.splitlines()[-45:]),
        diagnostic_summary=diag_summary,
    )
