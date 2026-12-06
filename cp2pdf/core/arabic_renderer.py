"""Vector Arabic PDF snippet renderer for pdflatex compatibility via Pango/Cairo."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from typing import Dict, List, Optional, Tuple

from cp2pdf.core import tools
from cp2pdf.core.profile import latex_escape
from cp2pdf.core.unicode_utils import (
    _ARABIC_RUN_RE,
    _LST_BLOCK_RE,
    _NON_DISPLAY_CMD_RE,
    _VERBATIM_INLINE_RE,
    _consume_braced_arg,
    _consume_bracket_arg,
    contains_arabic,
    sanitize_tex_for_pdflatex,
    sanitize_text_for_pdflatex,
)

try:
    import cairo  # type: ignore
    import gi  # type: ignore

    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo  # type: ignore

    _HAS_PANGOCAIRO = True
except Exception:
    cairo = None  # type: ignore
    Pango = None  # type: ignore
    PangoCairo = None  # type: ignore
    _HAS_PANGOCAIRO = False


def is_available() -> bool:
    """Return True if either PyGObject PangoCairo or pango-view CLI is available."""
    return _HAS_PANGOCAIRO or bool(shutil.which("pango-view"))


def _hex_to_rgb01(color_hex: Optional[str]) -> Tuple[float, float, float]:
    s = (color_hex or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9A-Fa-f]{6}", s):
        return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)
    return (0.14, 0.16, 0.18)


class ArabicVectorRenderer:
    """Renders UTF-8 Arabic runs into tight baseline-aligned PDF snippets for pdflatex."""

    def __init__(
        self,
        out_dir: str,
        rel_prefix: str = "build/ar-glyphs",
        font_family: str = "",
        comment_color_hex: Optional[str] = None,
        text_color_hex: Optional[str] = None,
    ):
        self.out_dir = os.path.abspath(out_dir)
        self.rel_prefix = rel_prefix.replace("\\", "/").strip("/")
        self.font_family = (font_family or "").strip() or "Noto Sans Arabic"
        self.comment_color_hex = comment_color_hex
        self.text_color_hex = text_color_hex
        self._cache: Dict[Tuple[str, bool, str, str], Tuple[str, str, str]] = {}
        self._fc_conf_path: Optional[str] = None
        os.makedirs(self.out_dir, exist_ok=True)

    def _ensure_fontconfig_conf(self) -> Optional[str]:
        if self._fc_conf_path and os.path.isfile(self._fc_conf_path):
            return self._fc_conf_path
        bundled = tools.get_bundled_arabic_font_paths()
        if not bundled:
            return None
        fonts_dir = os.path.dirname(os.path.abspath(bundled[0])).replace("\\", "/")
        conf_path = os.path.join(self.out_dir, "fonts-ar.conf")
        xml = (
            '<?xml version="1.0"?>\n'
            '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
            "<fontconfig>\n"
            '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>\n'
            f"  <dir>{fonts_dir}</dir>\n"
            "</fontconfig>\n"
        )
        with open(conf_path, "w", encoding="utf-8") as cf:
            cf.write(xml)
        self._fc_conf_path = conf_path
        return conf_path

    def _render_via_pangocairo(
        self,
        text: str,
        out_pdf: str,
        bold: bool,
        color_hex: Optional[str],
    ) -> Tuple[str, str]:
        fsize = 10.0
        style = "Bold " if bold else ""
        desc_str = f"{self.font_family} {style}{fsize:g}"

        tmp_surf = cairo.PDFSurface(None, 1, 1)
        tmp_ctx = cairo.Context(tmp_surf)
        layout = PangoCairo.create_layout(tmp_ctx)
        layout.set_auto_dir(True)
        layout.set_font_description(Pango.FontDescription.from_string(desc_str))
        layout.set_text(text, -1)
        _ink, logical = layout.get_extents()
        scale = float(Pango.SCALE)
        pad = 0.5
        w = max(1.0, (logical.width / scale) + 2.0 * pad)
        h = max(1.0, (logical.height / scale) + 2.0 * pad)
        baseline = (layout.get_baseline() / scale) + pad
        tmp_surf.finish()

        surf = cairo.PDFSurface(out_pdf, w, h)
        ctx = cairo.Context(surf)
        ctx.set_source_rgb(*_hex_to_rgb01(color_hex))
        ctx.move_to(pad, pad)
        layout2 = PangoCairo.create_layout(ctx)
        layout2.set_auto_dir(True)
        layout2.set_font_description(Pango.FontDescription.from_string(desc_str))
        layout2.set_text(text, -1)
        PangoCairo.show_layout(ctx, layout2)
        surf.finish()

        k = 0.88 / fsize
        return f"{h * k:.3f}em", f"-{(h - baseline) * k:.3f}em"

    def _render_via_cli(
        self,
        text: str,
        out_pdf: str,
        bold: bool,
        color_hex: Optional[str],
    ) -> Tuple[str, str]:
        style = "Bold " if bold else ""
        desc_str = f"{self.font_family} {style}10"
        fg = (color_hex or "").strip()
        if not fg.startswith("#"):
            fg = "#" + (fg if re.fullmatch(r"[0-9A-Fa-f]{6}", fg) else "24292F")

        cmd = [
            "pango-view",
            "--no-display",
            "--background=transparent",
            "--margin=1",
            f"--foreground={fg}",
            f"--font={desc_str}",
            f"--text={text}",
            f"--output={out_pdf}",
        ]
        env = os.environ.copy()
        fc_conf = self._ensure_fontconfig_conf()
        if fc_conf:
            env["FONTCONFIG_FILE"] = fc_conf
        subprocess.run(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return "2.086em", "-0.788em"

    def render_macro(
        self,
        text: str,
        bold: bool = False,
        color_hex: Optional[str] = None,
    ) -> str:
        """Render ``text`` into a cached vector PDF and return a ``\\cpArImg{...}`` macro call."""
        c_key = (color_hex or "").strip().lower()
        key = (text, bool(bold), c_key, self.font_family)
        cached = self._cache.get(key)
        if cached is not None:
            raise_em, height_em, rel_pdf = cached
            return rf"\cpArImg{{{raise_em}}}{{{height_em}}}{{{rel_pdf}}}"

        digest = hashlib.sha1(f"{text}|{int(bool(bold))}|{c_key}|{self.font_family}".encode("utf-8")).hexdigest()[:12]
        pdf_name = f"ar-{digest}.pdf"
        out_pdf = os.path.join(self.out_dir, pdf_name)
        rel_pdf = f"{self.rel_prefix}/{pdf_name}" if self.rel_prefix else pdf_name

        if _HAS_PANGOCAIRO:
            height_em, raise_em = self._render_via_pangocairo(text, out_pdf, bold=bold, color_hex=color_hex)
        elif shutil.which("pango-view"):
            height_em, raise_em = self._render_via_cli(text, out_pdf, bold=bold, color_hex=color_hex)
        else:
            raise RuntimeError("No PangoCairo or pango-view backend available for vector Arabic rendering.")

        self._cache[key] = (raise_em, height_em, rel_pdf)
        return rf"\cpArImg{{{raise_em}}}{{{height_em}}}{{{rel_pdf}}}"

    def replace_in_plain_latex(
        self,
        raw_text: str,
        bold: bool = False,
        color_hex: Optional[str] = None,
    ) -> str:
        """Escape plain text for pdflatex while rendering Arabic runs into vector PDFs."""
        if not raw_text:
            return raw_text
        if not contains_arabic(raw_text):
            return latex_escape(sanitize_text_for_pdflatex(raw_text, for_listings=False))

        out: List[str] = []
        pos = 0
        for m in _ARABIC_RUN_RE.finditer(raw_text):
            if m.start() > pos:
                chunk = raw_text[pos:m.start()]
                out.append(latex_escape(sanitize_text_for_pdflatex(chunk, for_listings=False)))
            out.append(self.render_macro(m.group(0), bold=bold, color_hex=color_hex))
            pos = m.end()
        if pos < len(raw_text):
            chunk = raw_text[pos:]
            out.append(latex_escape(sanitize_text_for_pdflatex(chunk, for_listings=False)))
        return "".join(out)

    def replace_in_listings(
        self,
        code_text: str,
        comment_color_hex: Optional[str] = None,
        text_color_hex: Optional[str] = None,
    ) -> str:
        """Replace Arabic runs inside listings with ``%*\\cpArImg{...}*)`` while sanitizing other UTF-8."""
        if not code_text or not contains_arabic(code_text):
            return sanitize_text_for_pdflatex(code_text, for_listings=True)

        c_hex = comment_color_hex or self.comment_color_hex
        t_hex = text_color_hex or self.text_color_hex

        rendered_lines: List[str] = []
        in_block_comment = False
        for line in code_text.splitlines(keepends=True):
            if not contains_arabic(line):
                # Track multiline C-style comment state crudely for following lines
                open_i = line.rfind("/*")
                close_i = line.rfind("*/")
                if open_i != -1 and open_i > close_i:
                    in_block_comment = True
                elif close_i != -1:
                    in_block_comment = False
                rendered_lines.append(sanitize_text_for_pdflatex(line, for_listings=True))
                continue

            placeholders: List[Tuple[str, str]] = []
            parts: List[str] = []
            pos = 0
            for idx, m in enumerate(_ARABIC_RUN_RE.finditer(line)):
                if m.start() > pos:
                    parts.append(line[pos:m.start()])
                prefix = line[:m.start()]
                is_comment = in_block_comment or ("//" in prefix) or ("#" in prefix) or ("/*" in prefix)
                color = c_hex if is_comment else t_hex
                token = f"CPARV{idx}END"
                macro = f"%*{self.render_macro(m.group(0), color_hex=color)}*)"
                placeholders.append((token, macro))
                parts.append(token)
                pos = m.end()
            if pos < len(line):
                parts.append(line[pos:])

            sanitized = sanitize_text_for_pdflatex("".join(parts), for_listings=True)
            for token, macro in placeholders:
                sanitized = sanitized.replace(token, macro)
            rendered_lines.append(sanitized)

            open_i = line.rfind("/*")
            close_i = line.rfind("*/")
            if open_i != -1 and open_i > close_i:
                in_block_comment = True
            elif close_i != -1:
                in_block_comment = False

        return "".join(rendered_lines)

    def _replace_non_listing_latex(self, segment: str) -> str:
        if not contains_arabic(segment):
            return sanitize_tex_for_pdflatex(segment)

        placeholders: List[Tuple[str, str]] = []
        out: List[str] = []
        n = len(segment)
        pos = 0
        chunk_start = 0

        def _flush_plain(up_to: int) -> None:
            nonlocal chunk_start
            if up_to <= chunk_start:
                chunk_start = up_to
                return
            sub = segment[chunk_start:up_to]
            chunk_start = up_to
            if not contains_arabic(sub):
                out.append(sanitize_text_for_pdflatex(sub))
                return
            p = 0
            tmp_parts: List[str] = []
            for m in _ARABIC_RUN_RE.finditer(sub):
                if m.start() > p:
                    tmp_parts.append(sub[p:m.start()])
                token = f"CPARV{len(placeholders)}END"
                placeholders.append((token, self.render_macro(m.group(0))))
                tmp_parts.append(token)
                p = m.end()
            if p < len(sub):
                tmp_parts.append(sub[p:])
            out.append(sanitize_text_for_pdflatex("".join(tmp_parts)))

        while pos < n:
            ch = segment[pos]
            if ch == "%" and (pos == 0 or segment[pos - 1] != "\\"):
                _flush_plain(pos)
                nl = segment.find("\n", pos)
                end = n if nl == -1 else nl + 1
                out.append(sanitize_text_for_pdflatex(segment[pos:end]))
                pos = end
                chunk_start = pos
                continue

            if ch == "\\":
                mv = _VERBATIM_INLINE_RE.match(segment, pos)
                if mv:
                    delim = mv.group(1)
                    close = segment.find(delim, mv.end())
                    if close != -1:
                        _flush_plain(pos)
                        end = close + 1
                        out.append(sanitize_text_for_pdflatex(segment[pos:end]))
                        pos = end
                        chunk_start = pos
                        continue

                mc = _NON_DISPLAY_CMD_RE.match(segment, pos)
                if mc:
                    _flush_plain(pos)
                    end = mc.end()
                    end = _consume_bracket_arg(segment, end)
                    end = _consume_braced_arg(segment, end)
                    out.append(sanitize_text_for_pdflatex(segment[pos:end]))
                    pos = end
                    chunk_start = pos
                    continue

            pos += 1

        _flush_plain(n)
        result = "".join(out)
        for token, macro in placeholders:
            result = result.replace(token, macro)
        return result

    def replace_in_latex_fragment(self, tex_src: str) -> str:
        """Replace Arabic runs cleanly across a LaTeX fragment for pdflatex."""
        if not tex_src:
            return tex_src
        if not contains_arabic(tex_src):
            return sanitize_tex_for_pdflatex(tex_src)
        parts = _LST_BLOCK_RE.split(tex_src)
        result: List[str] = []
        for idx, part in enumerate(parts):
            if idx % 2 == 1:
                result.append(self.replace_in_listings(part))
            else:
                result.append(self._replace_non_listing_latex(part))
        return "".join(result)
