"""External tool lookup with bundled binaries and pure-Python fallbacks.

Order of preference for every tool:
  1. a binary shipped inside the "full" release (``bin/`` next to the bundle root)
  2. a system tool on PATH
  3. a Python fallback (page rendering and SVG conversion only)
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Optional

from cp2pdf.resources import get_bundle_root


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


def resolve_effective_engine(requested: str = "pdflatex") -> str:
    """Return 'tectonic' when pdflatex is requested but absent and bundled tectonic exists."""
    eng = (requested or "pdflatex").strip().lower()
    if eng == "pdflatex" and not shutil.which("pdflatex") and shutil.which("tectonic"):
        return "tectonic"
    return eng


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
