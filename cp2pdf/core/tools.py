"""External tool lookup with bundled binaries and pure-Python fallbacks.

Order of preference for every tool:
  1. a binary shipped inside the "full" release (``bin/`` next to the bundle root)
  2. a system tool on PATH
  3. a Python fallback (page rendering and SVG conversion only)
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
from typing import Callable, Dict, Optional, Tuple

from cp2pdf.resources import get_bundle_root, get_resource_path

_UNICODE_ENGINE_PROBE_CACHE: Dict[Tuple[str, Optional[str], Optional[str]], bool] = {}


def setup_bundled_path() -> None:
    """Put the bundled ``bin/`` directory (full release builds) at the front of PATH."""
    bin_dir = os.path.join(get_bundle_root(), "bin")
    if os.path.isdir(bin_dir):
        current = os.environ.get("PATH", "")
        if bin_dir not in current.split(os.pathsep):
            os.environ["PATH"] = bin_dir + os.pathsep + current


def _have_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def can_render_pages() -> bool:
    return bool(shutil.which("pdftoppm")) or _have_module("pypdfium2")


def can_convert_svg() -> bool:
    return bool(shutil.which("rsvg-convert")) or (_have_module("svglib") and _have_module("reportlab"))


def can_compile_latex(engine: str = "pdflatex") -> bool:
    return bool(shutil.which(engine)) or bool(shutil.which("tectonic"))


def is_unicode_engine_available(engine: str) -> bool:
    """Return True if ``engine`` supports Unicode/fontspec and appears runnable."""
    eng = (engine or "").strip().lower()
    if eng not in ("xelatex", "lualatex", "tectonic"):
        return False
    exe_path = shutil.which(eng)
    if not exe_path:
        return False
    if eng == "tectonic":
        return True

    kpse = shutil.which("kpsewhich")
    if not kpse:
        return True

    cache_key = (eng, exe_path, kpse)
    if cache_key in _UNICODE_ENGINE_PROBE_CACHE:
        return _UNICODE_ENGINE_PROBE_CACHE[cache_key]

    required: List[Tuple[str, Tuple[str, ...]]] = [
        (f"{eng}.fmt", ("xetex",) if eng == "xelatex" else ("luahbtex", "luatex")),
        ("fontspec.sty", ()),
    ]
    if eng == "lualatex":
        required.append(("luaotfload-main.lua", ()))

    ok = True
    for target, engines in required:
        found = False
        probes = [[kpse, f"-engine={e}", target] for e in engines] + [[kpse, target]]
        for cmd in probes:
            try:
                proc = subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
                if proc.returncode == 0:
                    found = True
                    break
            except Exception:
                continue
        if not found:
            ok = False
            break

    _UNICODE_ENGINE_PROBE_CACHE[cache_key] = ok
    return ok


def resolve_effective_engine(requested: str = "pdflatex", needs_unicode: bool = False) -> str:
    """Resolve effective TeX engine, upgrading to a Unicode/fontspec engine when needed."""
    eng = (requested or "pdflatex").strip().lower()
    if needs_unicode:
        if eng in ("xelatex", "lualatex", "tectonic") and is_unicode_engine_available(eng):
            return eng
        bundled_bin = os.path.join(get_bundle_root(), "bin")
        if os.path.isdir(bundled_bin) and is_unicode_engine_available("tectonic"):
            return "tectonic"
        for candidate in ("xelatex", "lualatex", "tectonic"):
            if is_unicode_engine_available(candidate):
                return candidate
        return "pdflatex"

    if eng == "pdflatex" and not shutil.which("pdflatex") and shutil.which("tectonic"):
        return "tectonic"
    return eng


def get_bundled_arabic_font_paths() -> Optional[Tuple[str, str]]:
    """Return paths to bundled (Regular, Bold) Noto Sans Arabic TTF fonts, or None if unavailable."""
    reg = get_resource_path("cp2pdf", "fonts", "NotoSansArabic-Regular.ttf")
    bold = get_resource_path("cp2pdf", "fonts", "NotoSansArabic-Bold.ttf")
    if os.path.isfile(reg) and os.path.isfile(bold):
        return reg, bold
    return None


def get_bundled_tectonic_cache_archive() -> Optional[str]:
    """Return path to bundled ``tectonic_cache.tar.gz`` in offline releases, or None."""
    candidate = get_resource_path("tectonic_cache.tar.gz")
    if os.path.isfile(candidate):
        return candidate
    return None


def resolve_tectonic_cache_dir(env: Optional[Dict[str, str]] = None) -> str:
    """Resolve Tectonic's persistent cache directory via CLI or OS defaults."""
    eff_env = os.environ if env is None else env
    if shutil.which("tectonic"):
        try:
            proc = subprocess.run(
                ["tectonic", "-X", "show", "user-cache-dir"],
                env=eff_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=10,
                check=False,
            )
            out = (proc.stdout or "").strip()
            if proc.returncode == 0 and out:
                return out.splitlines()[-1].strip()
        except Exception:
            pass

    if eff_env.get("TECTONIC_CACHE_DIR"):
        return eff_env["TECTONIC_CACHE_DIR"]

    if sys.platform == "win32":
        base = eff_env.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, "TectonicProject", "Tectonic")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Caches", "Tectonic")
    xdg = eff_env.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(xdg, "Tectonic")


def ensure_tectonic_cache(
    progress_callback: Optional[Callable[[str], None]] = None,
    cache_dir_override: Optional[str] = None,
    archive_override: Optional[str] = None,
) -> Optional[str]:
    """Seed the persistent Tectonic package cache once from the bundled offline archive."""
    archive = archive_override or get_bundled_tectonic_cache_archive()
    if not archive or not os.path.isfile(archive):
        return cache_dir_override or os.environ.get("TECTONIC_CACHE_DIR") or None

    target_dir = cache_dir_override or resolve_tectonic_cache_dir()
    os.makedirs(target_dir, exist_ok=True)
    abs_dest = os.path.realpath(target_dir)

    h = hashlib.sha256()
    with open(archive, "rb") as af:
        while True:
            chunk = af.read(65536)
            if not chunk:
                break
            h.update(chunk)
    digest = h.hexdigest()[:16]

    marker = os.path.join(abs_dest, f".cp2pdf_seeded_{digest}")
    if os.path.isfile(marker):
        return target_dir

    msg = "Preparing bundled offline LaTeX packages (first run only)..."
    if progress_callback:
        progress_callback(msg)

    with tarfile.open(archive, "r:gz") as tf:
        for member in tf.getmembers():
            raw_name = (member.name or "").lstrip("/")
            if not raw_name or raw_name == ".":
                continue
            parts = [p for p in raw_name.replace("\\", "/").split("/") if p and p != "."]
            if not parts or any(p == ".." for p in parts):
                raise ValueError(f"Unsafe archive entry path: {member.name}")
            if not (member.isdir() or member.isreg()):
                continue

            dest_path = os.path.abspath(os.path.join(abs_dest, *parts))
            if os.path.commonpath([abs_dest, dest_path]) != abs_dest:
                raise ValueError(f"Archive path escapes cache directory: {member.name}")

            if member.isdir():
                os.makedirs(dest_path, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                if not os.path.exists(dest_path):
                    src_f = tf.extractfile(member)
                    if src_f is not None:
                        with src_f, open(dest_path, "wb") as dst_f:
                            shutil.copyfileobj(src_f, dst_f)

    with open(marker, "w", encoding="utf-8") as mf:
        mf.write(f"seeded={digest}\n")
    return target_dir


def render_pages(
    pdf_path: str,
    prefix: str,
    dpi: int,
    first: Optional[int] = None,
    last: Optional[int] = None,
    single: bool = False,
    timeout: Optional[float] = None,
) -> None:
    """Render PDF pages to PNG like ``pdftoppm -png``.

    Output is ``<prefix>.png`` when ``single`` is true, otherwise ``<prefix>-<page>.png``.
    """
    if shutil.which("pdftoppm"):
        cmd = ["pdftoppm", "-png", "-r", str(dpi)]
        if first is not None:
            cmd += ["-f", str(first)]
        if last is not None:
            cmd += ["-l", str(last)]
        if single:
            cmd.append("-singlefile")
        cmd += [pdf_path, prefix]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=True)
        return

    import pypdfium2 as pdfium  # type: ignore

    doc = pdfium.PdfDocument(pdf_path)
    total = len(doc)
    lo = max(1, first or 1)
    hi = min(total, last or total)
    width = len(str(total))
    try:
        for num in range(lo, hi + 1):
            image = doc[num - 1].render(scale=float(dpi) / 72.0).to_pil()
            out = prefix + ".png" if single else f"{prefix}-{str(num).zfill(width)}.png"
            image.save(out, "PNG")
    finally:
        doc.close()


def svg_to_pdf(svg_path: str, pdf_path: str, timeout: Optional[float] = None) -> None:
    """Convert an SVG file to a vector PDF. Raises on failure."""
    if shutil.which("rsvg-convert"):
        subprocess.run(
            ["rsvg-convert", "-f", "pdf", svg_path, "-o", pdf_path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
        return

    from reportlab.graphics import renderPDF  # type: ignore
    from svglib.svglib import svg2rlg  # type: ignore

    drawing = svg2rlg(svg_path)
    if drawing is None:
        raise ValueError("SVG could not be parsed.")
    renderPDF.drawToFile(drawing, pdf_path)
