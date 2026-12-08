"""Master LaTeX builder driven by BuildProfile for CP2PDF v2.0."""

from __future__ import annotations

import os
import re
import shutil
from typing import Dict, List, Optional, Tuple

from cp2pdf.config import LANGUAGE_BY_EXT
from cp2pdf.core import tools
from cp2pdf.core.profile import BuildProfile, CODE_THEME_PALETTES, ItemOverride, latex_escape
from cp2pdf.core.unicode_utils import (
    contains_arabic,
    sanitize_display_for_pdflatex,
    sanitize_tex_for_pdflatex,
    sanitize_text_for_pdflatex,
    wrap_arabic_runs_for_latex,
    wrap_arabic_runs_in_plain_latex,
)


_UNSAFE_TEX_COMMANDS_RE = re.compile(
    r'\\(?:immediate\s*\\)?(?:write18|openin|openout)\b[^%\n]*',
    re.IGNORECASE,
)
_UNSAFE_TEX_PATH_RE = re.compile(
    r'\\(?:input|include|lstinputlisting|includepdf|includegraphics|verbatiminput)\s*(?:\[[^\]]*\])?\s*\{\s*(?:/|\.\.)[^}]*\}',
    re.IGNORECASE,
)


def sanitize_untrusted_tex(tex_str: str) -> str:
    """Strip shell-escape primitives and absolute/traversal file inclusions from untrusted LaTeX."""
    if not tex_str:
        return ""
    cleaned = _UNSAFE_TEX_COMMANDS_RE.sub("% [blocked unsafe LaTeX primitive]", tex_str)
    cleaned = _UNSAFE_TEX_PATH_RE.sub("% [blocked unsafe external path]", cleaned)
    return cleaned


def _hex_clean(color_str: str, default: str = "141413") -> str:
    s = (color_str or "").strip().lstrip("#").upper()
    if re.fullmatch(r"[0-9A-F]{6}", s):
        return s
    return default


def strip_first_latex_heading(tex_content: str) -> str:
    """
    Remove the first \\section / \\subsection / \\subsubsection / \\paragraph / \\subparagraph
    (and optional trailing \\label{...}) using balanced-brace matching.
    """
    m = re.search(r'\\(section|subsection|subsubsection|paragraph|subparagraph)\*?\{', tex_content)
    if not m:
        return tex_content

    start = m.start()
    idx = m.end()  # right after opening '{'
    depth = 1
    n = len(tex_content)
    while idx < n and depth > 0:
        ch = tex_content[idx]
        if ch == '\\' and idx + 1 < n:
            idx += 2
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
        idx += 1

    # Also consume optional immediate \label{...} emitted by pandoc
    rest = tex_content[idx:]
    label_m = re.match(r'\s*\\label\{[^}]*\}', rest)
    if label_m:
        idx += label_m.end()

    return (tex_content[:start] + tex_content[idx:]).lstrip('\n')


def _sanitize_pandoc_tables(tex_content: str, in_multicol: bool) -> str:
    """
    Make Pandoc-generated longtables safe with hyperref and multicols:
      - Remove `\\def\\LTcaptype{none}` which causes `! LaTeX Error: No counter 'none' defined.`
      - In multi-column mode, convert `longtable` into a column-width-safe `tabular`.
    """
    tex_content = re.sub(r'\\def\\LTcaptype\{none\}[^\n]*\n?', '', tex_content)
    if not in_multicol:
        return tex_content

    lt_re = re.compile(
        r'\\begin\{longtable\}(?:\[[^\]]*\])?\{([^}]*)\}([\s\S]*?)\\end\{longtable\}',
        re.MULTILINE,
    )

    def _convert_lt(m: re.Match) -> str:
        col_spec = m.group(1)
        body = m.group(2)
        # Strip longtable-specific pagination directives
        body = re.sub(r'\\(endfirsthead|endhead|endfoot|endlastfoot)\b', '', body)
        # Move \bottomrule after header-only remnants if Pandoc placed it before rows
        # Pandoc puts: \toprule ... \midrule ... \endhead \bottomrule ... \endlastfoot <rows>
        # If \bottomrule appears before actual body rows, move one \bottomrule to the end
        has_bottom = r'\bottomrule' in body
        if has_bottom:
            body = re.sub(r'\\bottomrule(?:\\noalign\{\})?\s*', '', body)
            body = body.rstrip() + '\n\\bottomrule\n'
        return (
            "\\par\\smallskip\\noindent\n"
            f"\\sbox0{{\\small\\begin{{tabular}}{{{col_spec}}}\n{body}\n\\end{{tabular}}}}\n"
            "\\ifdim\\wd0>\\linewidth\\resizebox{\\linewidth}{!}{\\usebox0}\\else\\usebox0\\fi\n"
            "\\par\\smallskip\n"
        )

    return lt_re.sub(_convert_lt, tex_content)


def _shift_latex_headings(tex_content: str, shift: int) -> str:
    if shift <= 0:
        return tex_content
    levels = ['section', 'subsection', 'subsubsection', 'paragraph', 'subparagraph']

    def _repl(match: re.Match) -> str:
        cmd = match.group(1)
        try:
            i = levels.index(cmd)
            return '\\' + levels[min(i + shift, len(levels) - 1)] + '{'
        except ValueError:
            return match.group(0)

    return re.sub(r'\\(section|subsection|subsubsection|paragraph|subparagraph)\{', _repl, tex_content)


def _tex_rel_path(path: str, tex_dir: Optional[str]) -> str:
    """Return POSIX path relative to ``tex_dir`` when inside it so TeX avoids system temp prefixes."""
    norm = path.replace("\\", "/")
    if not tex_dir:
        return norm
    try:
        abs_p = os.path.abspath(path)
        abs_td = os.path.abspath(tex_dir)
        if os.path.commonpath([abs_td, abs_p]) == abs_td:
            return os.path.relpath(abs_p, abs_td).replace("\\", "/")
    except ValueError:
        pass
    return norm


_CP_AR_IMG_RE = re.compile(r"(\\cpArImg\{[^}]*\}\{[^}]*\}\{[^}]*\})")


def _insert_break_opportunities(escaped_text: str) -> str:
    """Insert \\cpBrk{} after escaped underscores and slashes so long paths/names wrap cleanly."""
    if not escaped_text or (r"\_" not in escaped_text and "/" not in escaped_text):
        return escaped_text
    if r"\cpArImg" not in escaped_text:
        return escaped_text.replace(r"\_", r"\_\cpBrk{}").replace("/", r"/\cpBrk{}")
    parts = _CP_AR_IMG_RE.split(escaped_text)
    for idx in range(0, len(parts), 2):
        parts[idx] = parts[idx].replace(r"\_", r"\_\cpBrk{}").replace("/", r"/\cpBrk{}")
    return "".join(parts)


def _safe_latex_escape(
    text: str,
    is_pdflatex: bool,
    fallback: str = "item",
    arabic_active: bool = False,
    arabic_renderer=None,
    breakable: bool = False,
) -> str:
    if is_pdflatex:
        if arabic_renderer is not None and contains_arabic(text):
            out = arabic_renderer.replace_in_plain_latex(text)
            return _insert_break_opportunities(out) if breakable else out
        if text:
            text = sanitize_display_for_pdflatex(text, fallback_label=fallback)
        out = latex_escape(text)
        return _insert_break_opportunities(out) if breakable else out
    escaped = latex_escape(text)
    if breakable:
        escaped = _insert_break_opportunities(escaped)
    if arabic_active and text:
        return wrap_arabic_runs_in_plain_latex(escaped)
    return escaped


def _format_hf_template(
    template: str,
    profile: BuildProfile,
    effective_engine: Optional[str] = None,
    arabic_active: bool = False,
    arabic_renderer=None,
) -> str:
    if not template:
        return ""
    is_pdf = (effective_engine or tools.resolve_effective_engine(profile.project.latex_engine)) == "pdflatex"
    tokens = {
        "{title}": _safe_latex_escape(profile.cover.cover_title, is_pdf, "title", arabic_active=arabic_active, arabic_renderer=arabic_renderer),
        "{team}": _safe_latex_escape(profile.cover.team_name, is_pdf, "team", arabic_active=arabic_active, arabic_renderer=arabic_renderer),
        "{institution}": _safe_latex_escape(profile.cover.institution, is_pdf, "inst", arabic_active=arabic_active, arabic_renderer=arabic_renderer),
        "{authors}": _safe_latex_escape(profile.cover.authors, is_pdf, "authors", arabic_active=arabic_active, arabic_renderer=arabic_renderer),
        "{date}": r"\today" if profile.cover.cover_date.strip() == r"\today" else _safe_latex_escape(profile.cover.cover_date, is_pdf, "date", arabic_active=arabic_active, arabic_renderer=arabic_renderer),
        "{section}": r"\leftmark",
        "{page}": r"\thepage",
        "{total_pages}": r"\IfFileExists{lastpage.sty}{\pageref*{LastPage}}{?}",
    }
    # Replace placeholder tokens before escaping literal text between them
    token_re = re.compile("|".join(re.escape(k) for k in tokens))
    parts: List[str] = []
    pos = 0
    for m in token_re.finditer(template):
        if m.start() > pos:
            parts.append(_safe_latex_escape(template[pos:m.start()], is_pdf, "hf", arabic_active=arabic_active, arabic_renderer=arabic_renderer))
        parts.append(tokens[m.group(0)])
        pos = m.end()
    if pos < len(template):
        parts.append(_safe_latex_escape(template[pos:], is_pdf, "hf", arabic_active=arabic_active, arabic_renderer=arabic_renderer))
    return "".join(parts)


def _stage_arabic_fonts(tex_dir: Optional[str]) -> bool:
    if not tex_dir:
        return False
    bundled = tools.get_bundled_arabic_font_paths()
    if not bundled:
        return False
    reg_src, bold_src = bundled
    os.makedirs(tex_dir, exist_ok=True)
    shutil.copy2(reg_src, os.path.join(tex_dir, "cp2pdf_ar_regular.ttf"))
    shutil.copy2(bold_src, os.path.join(tex_dir, "cp2pdf_ar_bold.ttf"))
    return True


def _build_font_packages(
    profile: BuildProfile,
    effective_engine: Optional[str] = None,
    arabic_active: bool = False,
    tex_dir: Optional[str] = None,
) -> str:
    typo = profile.typography
    engine = effective_engine or tools.resolve_effective_engine(profile.project.latex_engine)
    lines: List[str] = []

    if engine in ("xelatex", "lualatex", "tectonic"):
        lines.append(r"\IfFileExists{fontspec.sty}{\usepackage{fontspec}}{}")
        if typo.custom_main_font.strip():
            lines.append(rf"\setmainfont{{{typo.custom_main_font.strip()}}}")
        if typo.custom_mono_font.strip():
            lines.append(rf"\setmonofont{{{typo.custom_mono_font.strip()}}}")

        if arabic_active:
            staged_bundled = _stage_arabic_fonts(tex_dir)
            ar_opts = "Script=Arabic,Renderer=HarfBuzz" if engine == "lualatex" else "Script=Arabic"
            if staged_bundled:
                bundled_def = (
                    r"\newfontfamily\cpArabicFont["
                    "Path=./,Extension=.ttf,"
                    "UprightFont=cp2pdf_ar_regular,BoldFont=cp2pdf_ar_bold,"
                    f"ItalicFont=cp2pdf_ar_regular,BoldItalicFont=cp2pdf_ar_bold,{ar_opts}"
                    r"]{cp2pdf_ar_regular}"
                )
            else:
                bundled_def = (
                    rf"\IfFontExistsTF{{Noto Sans Arabic}}{{\newfontfamily\cpArabicFont[{ar_opts}]{{Noto Sans Arabic}}}}"
                    rf"{{\IfFontExistsTF{{Amiri}}{{\newfontfamily\cpArabicFont[{ar_opts}]{{Amiri}}}}{{\newfontfamily\cpArabicFont{{\rmdefault}}}}}}"
                )

            custom_ar = (getattr(typo, "arabic_font", "") or "").strip()
            if custom_ar:
                lines.append(
                    rf"\IfFontExistsTF{{{custom_ar}}}{{\newfontfamily\cpArabicFont[{ar_opts}]{{{custom_ar}}}}}{{{bundled_def}}}"
                )
            else:
                lines.append(bundled_def)

            if engine == "lualatex":
                lines.append(r"\DeclareRobustCommand{\cpAr}[1]{\texorpdfstring{{\textdir TRT\upshape\cpArabicFont #1}}{#1}}")
            else:
                lines.append(r"\TeXXeTstate=1")
                lines.append(r"\DeclareRobustCommand{\cpAr}[1]{\texorpdfstring{{\beginR\upshape\cpArabicFont #1\endR}}{#1}}")
    else:
        lines.append(r"\usepackage[utf8]{inputenc}")
        lines.append(
            r"\IfFileExists{lmodern.sty}{\IfFileExists{fontenc.sty}{\usepackage[T1]{fontenc}}{}\usepackage{lmodern}}{}"
        )

    fc = typo.font_family
    if fc == "Computer Modern Sans":
        lines.append(r"\renewcommand{\familydefault}{\sfdefault}")
    elif fc.startswith("Libertinus"):
        if engine in ("xelatex", "lualatex", "tectonic"):
            lines.append(r"\IfFileExists{libertinus.sty}{\usepackage[nomath]{libertinus}}{}")
        else:
            lines.append(r"\IfFileExists{libertinus.sty}{\usepackage{libertinus}}{}")
        lines.append(r"\IfFileExists{DejaVuSansMono.sty}{\usepackage[scaled=0.85]{DejaVuSansMono}}{}")
    elif fc.startswith("Times"):
        lines.append(r"\IfFileExists{ptmr7t.tfm}{\IfFileExists{mathptmx.sty}{\usepackage{mathptmx}}{}}{}")
    elif fc.startswith("Palatino"):
        lines.append(r"\IfFileExists{pplr7t.tfm}{\IfFileExists{mathpazo.sty}{\usepackage{mathpazo}}{}}{}")
    elif fc.startswith("Charter"):
        lines.append(r"\IfFileExists{bchr7t.tfm}{\IfFileExists{charter.sty}{\usepackage{charter}}{}}{}")
    elif fc.startswith("Bookman"):
        lines.append(r"\IfFileExists{pbkr7t.tfm}{\IfFileExists{bookman.sty}{\usepackage{bookman}}{}}{}")
    elif fc.startswith("New Century"):
        lines.append(r"\IfFileExists{pncr7t.tfm}{\IfFileExists{newcent.sty}{\usepackage{newcent}}{}}{}")
    elif fc.startswith("Utopia"):
        lines.append(r"\IfFileExists{putr7t.tfm}{\IfFileExists{utopia.sty}{\usepackage{utopia}}{}}{}")
    elif fc.startswith("Helvetica"):
        lines.append(r"\IfFileExists{phvr7t.tfm}{\IfFileExists{helvet.sty}{\usepackage{helvet}\renewcommand{\familydefault}{\sfdefault}}{}}{}")

    mc = typo.mono_font_family
    if mc == "Courier":
        lines.append(r"\IfFileExists{pcrr7t.tfm}{\IfFileExists{courier.sty}{\usepackage{courier}}{}}{}")
    elif mc == "DejaVu Sans Mono":
        lines.append(r"\IfFileExists{DejaVuSansMono.sty}{\usepackage[scaled=0.85]{DejaVuSansMono}}{}")

    return "\n".join(lines)


def _build_heading_style_setup(profile: BuildProfile) -> str:
    sec = profile.sections
    style = sec.heading_style
    scale = sec.section_size_scale

    if scale == "compact":
        s1, s2, s3 = r"\large", r"\normalsize", r"\small"
    elif scale == "large":
        s1, s2, s3 = r"\LARGE", r"\Large", r"\large"
    else:
        s1, s2, s3 = r"\Large", r"\large", r"\normalsize"

    fmt = r"\bfseries"
    extra_wrap_open = ""
    extra_wrap_close = ""
    if style == "Italic":
        fmt = r"\itshape\bfseries"
    elif style == "Small Caps":
        fmt = r"\scshape\bfseries"
    elif style == "Normal":
        fmt = r"\normalfont"
    elif style == "Uppercase Bold":
        fmt = r"\bfseries\MakeUppercase"
    elif style == "Underlined Bold":
        fmt = r"\bfseries"
    elif style == "Shaded Banner":
        fmt = r"\bfseries"

    color_cmd = r"\color{cpheading}"

    rule_suffix = r" \hrulefill" if sec.heading_rule_below else ""
    # Emit \raggedright and color before format macro so Uppercase Bold never uppercases \color{...}
    sec_fmt = rf"\normalfont{s1}\raggedright{color_cmd}{fmt}"
    sub_fmt = rf"\normalfont{s2}\raggedright{color_cmd}{fmt}"
    ssub_fmt = rf"\normalfont{s3}\raggedright{color_cmd}{fmt}"
    para_fmt = rf"\normalfont\normalsize\raggedright{color_cmd}{fmt}"

    break_cmd = ""
    if sec.section_break_mode == "column_break":
        break_cmd = r"\columnbreak "
    elif sec.section_break_mode == "page_break":
        break_cmd = r"\newpage "

    numbering_block = ""
    if sec.section_numbering:
        numbering_block = fr"""\renewcommand{{\thesection}}{{\arabic{{section}}.}}
\renewcommand{{\thesubsection}}{{\thesection\arabic{{subsection}}.}}
\renewcommand{{\thesubsubsection}}{{\thesubsection\arabic{{subsubsection}}.}}
\renewcommand{{\theparagraph}}{{\thesubsubsection\arabic{{paragraph}}.}}
\renewcommand{{\thesubparagraph}}{{\theparagraph\arabic{{subparagraph}}.}}
\setcounter{{secnumdepth}}{{{sec.secnum_depth}}}"""
    else:
        numbering_block = r"\setcounter{secnumdepth}{0}"

    return fr"""\makeatletter
\renewcommand\section{{{break_cmd}\@startsection {{section}}{{1}}{{\z@}}%
                                   {{-{sec.section_space_before} \@plus -0.6ex \@minus -.2ex}}%
                                   {{{sec.section_space_after} \@plus .2ex}}%
                                   {{{sec_fmt}}}}}
\renewcommand\subsection{{\@startsection{{subsection}}{{2}}{{\z@}}%
                                     {{-{sec.subsection_space_before} \@plus -0.5ex \@minus -.2ex}}%
                                     {{{sec.subsection_space_after} \@plus .2ex}}%
                                     {{{sub_fmt}}}}}
\renewcommand\subsubsection{{\@startsection{{subsubsection}}{{3}}{{\z@}}%
                                     {{-{sec.subsubsection_space_before} \@plus -0.4ex \@minus -.2ex}}%
                                     {{{sec.subsubsection_space_after} \@plus .2ex}}%
                                     {{{ssub_fmt}}}}}
\renewcommand\paragraph{{\@startsection{{paragraph}}{{4}}{{\z@}}%
                                     {{-1.2ex \@plus -0.5ex \@minus -.2ex}}%
                                     {{0.6ex \@plus .2ex}}%
                                     {{{para_fmt}}}}}
\renewcommand\subparagraph{{\@startsection{{subparagraph}}{{5}}{{\z@}}%
                                     {{-1.0ex \@plus -0.5ex \@minus -.2ex}}%
                                     {{0.5ex \@plus .2ex}}%
                                     {{{para_fmt}}}}}
\makeatother
{numbering_block}
\setcounter{{tocdepth}}{{{profile.toc.toc_depth}}}"""


def _build_header_footer_setup(
    profile: BuildProfile,
    effective_engine: Optional[str] = None,
    arabic_active: bool = False,
    arabic_renderer=None,
) -> str:
    hf = profile.header_footer
    lines: List[str] = [r"\pagestyle{fancy}", r"\fancyhf{}"]
    loc = hf.page_number_location

    if loc == "Custom Templates":
        if hf.show_header:
            hl = _format_hf_template(hf.header_left, profile, effective_engine=effective_engine, arabic_active=arabic_active, arabic_renderer=arabic_renderer)
            hc = _format_hf_template(hf.header_center, profile, effective_engine=effective_engine, arabic_active=arabic_active, arabic_renderer=arabic_renderer)
            hr = _format_hf_template(hf.header_right, profile, effective_engine=effective_engine, arabic_active=arabic_active, arabic_renderer=arabic_renderer)
            if hl:
                lines.append(rf"\fancyhead[L]{{\color{{cphf}} {hl}}}")
            if hc:
                lines.append(rf"\fancyhead[C]{{\color{{cphf}} {hc}}}")
            if hr:
                lines.append(rf"\fancyhead[R]{{\color{{cphf}} {hr}}}")
        if hf.show_footer:
            fl = _format_hf_template(hf.footer_left, profile, effective_engine=effective_engine, arabic_active=arabic_active, arabic_renderer=arabic_renderer)
            fc = _format_hf_template(hf.footer_center, profile, effective_engine=effective_engine, arabic_active=arabic_active, arabic_renderer=arabic_renderer)
            fr = _format_hf_template(hf.footer_right, profile, effective_engine=effective_engine, arabic_active=arabic_active, arabic_renderer=arabic_renderer)
            if fl:
                lines.append(rf"\fancyfoot[L]{{\color{{cphf}} {fl}}}")
            if fc:
                lines.append(rf"\fancyfoot[C]{{\color{{cphf}} {fc}}}")
            if fr:
                lines.append(rf"\fancyfoot[R]{{\color{{cphf}} {fr}}}")
    elif loc == "None":
        pass
    elif loc == "Header Right (Page X of Y)":
        if hf.show_header:
            is_pdf = (effective_engine or tools.resolve_effective_engine(profile.project.latex_engine)) == "pdflatex"
            title_esc = _safe_latex_escape(
                profile.cover.team_name or profile.cover.cover_title,
                is_pdf,
                "title",
                arabic_active=arabic_active,
                arabic_renderer=arabic_renderer,
            )
            lines.append(rf"\fancyhead[L]{{\color{{cphf}} \small {title_esc}}}")
            lines.append(r"\fancyhead[R]{\color{cphf} \small Page \thepage{} of \IfFileExists{lastpage.sty}{\pageref*{LastPage}}{?}}")
    else:
        pos_map = {
            "Bottom Center": (r"\fancyfoot[C]", True),
            "Bottom Right": (r"\fancyfoot[R]", True),
            "Bottom Left": (r"\fancyfoot[L]", True),
            "Top Center": (r"\fancyhead[C]", False),
            "Top Right": (r"\fancyhead[R]", False),
            "Top Left": (r"\fancyhead[L]", False),
        }
        cmd, is_foot = pos_map.get(loc, (r"\fancyfoot[C]", True))
        if (is_foot and hf.show_footer) or (not is_foot and hf.show_header):
            lines.append(rf"{cmd}{{\color{{cphf}}\thepage}}")

    hr_w = hf.header_rule_width if hf.show_header else "0pt"
    fr_w = hf.footer_rule_width if hf.show_footer else "0pt"
    lines.append(rf"\renewcommand{{\headrulewidth}}{{{hr_w}}}")
    lines.append(rf"\renewcommand{{\footrulewidth}}{{{fr_w}}}")
    return "\n".join(lines)


def _profile_from_legacy_kwargs(
    title: str,
    page_format: str,
    orientation: str,
    columns: int,
    font_choice: str,
    font_size: str,
    heading_style: str,
    margin: str,
    code_style: str,
    page_number_location: str,
) -> BuildProfile:
    p = BuildProfile()
    p.cover.cover_title = title
    p.page.page_format = page_format
    p.page.orientation = orientation.lower()
    p.page.columns = int(columns)
    p.page.margin = margin
    p.typography.font_family = font_choice
    p.typography.font_size = font_size
    p.sections.heading_style = heading_style
    p.header_footer.page_number_location = page_number_location
    p.code.code_style = code_style
    p.apply_code_theme(code_style)
    return p


def generate_master_tex(
    selected_files: List[str],
    processed_files: List[str],
    target_dir: str,
    output_path: str,
    title: str = "ICPC Team Reference",
    page_format: str = "a4paper",
    orientation: str = "portrait",
    columns: int = 1,
    font_choice: str = "Computer Modern (Default)",
    font_size: str = "10pt",
    heading_style: str = "Bold",
    margin: str = "1.5cm",
    code_style: str = "Light Gray Background",
    page_number_location: str = "Bottom Center",
    profile: Optional[BuildProfile] = None,
    code_meta: Optional[Dict[str, dict]] = None,
    safe_mode: bool = True,
    effective_engine: Optional[str] = None,
    arabic_active: bool = False,
    arabic_renderer=None,
) -> None:
    """
    Generate master.tex containing all selected files while preserving directory hierarchy
    and applying every BuildProfile customization.
    """
    if profile is None:
        profile = _profile_from_legacy_kwargs(
            title, page_format, orientation, columns, font_choice,
            font_size, heading_style, margin, code_style, page_number_location,
        )

    code_meta = code_meta or {}
    cov = profile.cover
    toc = profile.toc
    pg = profile.page
    typo = profile.typography
    sec = profile.sections
    code_cfg = profile.code
    cont = profile.content

    try:
        f_size = float(typo.font_size.replace("pt", "").strip())
    except ValueError:
        f_size = 10.0

    footskip_val = f"{max(30.0, f_size * 1.5)}pt" if pg.foot_skip == "auto" else pg.foot_skip
    headsep_val = f"{max(20.0, f_size * 1.5)}pt" if pg.head_sep == "auto" else pg.head_sep

    if pg.page_format == "custom":
        geom_paper = f"paperwidth={pg.custom_page_width}, paperheight={pg.custom_page_height}"
    else:
        geom_paper = pg.page_format

    if pg.use_individual_margins:
        geom_margins = (
            f"top={pg.margin_top}, bottom={pg.margin_bottom}, "
            f"left={pg.margin_left}, right={pg.margin_right}"
        )
    else:
        geom_margins = f"margin={pg.margin}, top={pg.margin}, bottom={pg.margin}"

    geom_opts = (
        f"{geom_paper}, {pg.orientation.lower()}, {geom_margins}, "
        f"includehead, includefoot, headheight={pg.head_height}, "
        f"headsep={headsep_val}, footskip={footskip_val}, heightrounded"
    )

    if "Black Border" in code_cfg.code_style:
        tcb_style = (
            f"colback=white, colframe=black, colbacktitle=white, coltitle=black, "
            f"titlerule=0.5pt, boxrule={code_cfg.box_border_width}, arc={code_cfg.box_corner_radius},"
        )
        lst_global_style = "backgroundcolor=\\color{white},\n    frame=single,\n    rulecolor=\\color{black},"
    elif code_cfg.code_style == "Light Gray Background":
        tcb_style = (
            f"colback=codebg, colframe=codebg, colbacktitle=codebg, coltitle=black, "
            f"boxrule=0pt, arc={code_cfg.box_corner_radius},"
        )
        lst_global_style = "backgroundcolor=\\color{codebg},\n    frame=single,\n    rulecolor=\\color{codebg},"
    else:
        tcb_style = (
            f"colback=cpcodebg, colframe=cpcodeborder, colbacktitle=cpcodetitlebg, "
            f"coltitle=cpcodetitlefg, titlerule=0.4pt, boxrule={code_cfg.box_border_width}, "
            f"arc={code_cfg.box_corner_radius},"
        )
        lst_global_style = (
            f"backgroundcolor=\\color{{cpcodebg}},\n    frame=single,\n    "
            f"rulecolor=\\color{{cpcodeborder}},"
        )

    line_nums_opt = f"numbers={code_cfg.show_line_numbers},\n    stepnumber={code_cfg.line_number_step},\n    numberstyle=\\tiny\\color{{cpcodenum}}," if code_cfg.show_line_numbers != "none" else "numbers=none,"
    if code_cfg.show_line_numbers == "left":
        lst_margins = "xleftmargin=2.2em,\n    xrightmargin=0.3em,\n    numbersep=6pt,"
    elif code_cfg.show_line_numbers == "right":
        lst_margins = "xleftmargin=0.3em,\n    xrightmargin=2.2em,\n    numbersep=6pt,"
    else:
        lst_margins = "xleftmargin=0.3em,\n    xrightmargin=0.3em,"
    code_size_cmd = f"\\{typo.code_font_size}" if typo.code_font_size in ("tiny", "scriptsize", "footnotesize", "small", "normalsize") else r"\footnotesize"

    multicol_env = "multicols" if pg.column_balance else "multicols*"
    cols = max(1, int(pg.columns))

    effective_engine = effective_engine or tools.resolve_effective_engine(profile.project.latex_engine)
    is_pdflatex = effective_engine == "pdflatex"
    tex_dir = os.path.dirname(os.path.abspath(output_path))

    font_pkgs = _build_font_packages(
        profile,
        effective_engine=effective_engine,
        arabic_active=arabic_active,
        tex_dir=tex_dir,
    )
    heading_setup = _build_heading_style_setup(profile)
    hf_setup = _build_header_footer_setup(
        profile,
        effective_engine=effective_engine,
        arabic_active=arabic_active,
        arabic_renderer=arabic_renderer,
    )

    def _disp(val: str, fallback: str = "item", breakable: bool = False) -> str:
        return _safe_latex_escape(
            val,
            is_pdflatex,
            fallback=fallback,
            arabic_active=arabic_active,
            arabic_renderer=arabic_renderer,
            breakable=breakable,
        )

    ts1_fallback = ""
    if is_pdflatex:
        ts1_fallback = (
            r"\IfFileExists{lmodern.sty}{}{\AtBeginDocument{%" "\n"
            r"  \UndeclareTextCommand{\textdollar}{TS1}\UndeclareTextCommand{\textdollar}{OT1}\DeclareTextCommandDefault{\textdollar}{\ensuremath{\mathdollar}}%" "\n"
            r"  \UndeclareTextCommand{\textbullet}{TS1}\DeclareTextSymbolDefault{\textbullet}{OMS}%" "\n"
            r"  \UndeclareTextCommand{\textasteriskcentered}{TS1}\DeclareTextSymbolDefault{\textasteriskcentered}{OMS}%" "\n"
            r"  \UndeclareTextCommand{\textbackslash}{TS1}\DeclareTextSymbolDefault{\textbackslash}{OMS}%" "\n"
            r"  \UndeclareTextCommand{\textbar}{TS1}\DeclareTextSymbolDefault{\textbar}{OMS}%" "\n"
            r"  \UndeclareTextCommand{\textbraceleft}{TS1}\DeclareTextSymbolDefault{\textbraceleft}{OMS}%" "\n"
            r"  \UndeclareTextCommand{\textbraceright}{TS1}\DeclareTextSymbolDefault{\textbraceright}{OMS}%" "\n"
            r"  \UndeclareTextCommand{\textless}{TS1}\DeclareTextSymbolDefault{\textless}{OML}%" "\n"
            r"  \UndeclareTextCommand{\textgreater}{TS1}\DeclareTextSymbolDefault{\textgreater}{OML}%" "\n"
            r"  \UndeclareTextCommand{\textquotesingle}{TS1}\DeclareTextCommandDefault{\textquotesingle}{'}%" "\n"
            r"  \UndeclareTextCommand{\textasciigrave}{TS1}\DeclareTextCommandDefault{\textasciigrave}{`}%" "\n"
            r"  \UndeclareTextCommand{\textminus}{TS1}\DeclareTextCommandDefault{\textminus}{\ensuremath{-}}%" "\n"
            r"  \UndeclareTextCommand{\textdegree}{TS1}\DeclareTextCommandDefault{\textdegree}{\ensuremath{^\circ}}%" "\n"
            r"}}"
        )

    microtype_line = r"\IfFileExists{microtype.sty}{\usepackage[expansion=false]{microtype}}{}" if typo.enable_microtype else ""
    setspace_line = ""
    if abs(float(typo.line_spacing) - 1.0) > 1e-3:
        setspace_line = rf"\IfFileExists{{setspace.sty}}{{\usepackage{{setspace}}\setstretch{{{typo.line_spacing:.2f}}}}}{{}}"

    preamble = fr"""\documentclass{{extarticle}}
{font_pkgs}
\usepackage{{anyfontsize}}
\usepackage{{scrextend}}
\changefontsizes{{{typo.font_size}}}
\usepackage{{amsmath}}
\usepackage{{amssymb}}
\usepackage{{longtable}}
\usepackage{{booktabs}}
\usepackage{{array}}
\usepackage{{calc}}
\usepackage{{multicol}}
\usepackage{{listings}}
\usepackage{{xcolor}}
\usepackage[most]{{tcolorbox}}
\tcbuselibrary{{listings, breakable}}
\usepackage[{geom_opts}]{{geometry}}
\PassOptionsToPackage{{hyphens}}{{url}}
\usepackage{{hyperref}}
\def\UrlBreaks{{\do\/\do-\do_\do.\do=\do?\do&\do\%}}
\DeclareRobustCommand{{\cpBrk}}{{\texorpdfstring{{\allowbreak}}{{}}}}
\IfFileExists{{ulem.sty}}{{\usepackage[normalem]{{ulem}}\providecommand{{\cpUline}}[1]{{\uline{{#1}}}}}}{{\providecommand{{\cpUline}}[1]{{\underline{{#1}}}}}}
\emergencystretch=3em
\hfuzz=1pt
{ts1_fallback}
\usepackage{{pdfpages}}
\usepackage{{fancyhdr}}
\usepackage{{graphicx}}
\IfFileExists{{lastpage.sty}}{{\usepackage{{lastpage}}}}{{}}
{microtype_line}
{setspace_line}
{r'''
\newsavebox{\cpArSaveBox}
\DeclareRobustCommand{\cpArImg}[3]{%
  \texorpdfstring{%
    \sbox{\cpArSaveBox}{\raisebox{#1}{\includegraphics[width=!,height=#2]{#3}}}%
    \ifdim\wd\cpArSaveBox>\linewidth\resizebox{\linewidth}{!}{\usebox{\cpArSaveBox}}\else\usebox{\cpArSaveBox}\fi%
  }{Arabic}%
}''' if (is_pdflatex and arabic_renderer is not None) else ''}

\setlength{{\parindent}}{{{typo.paragraph_indent}}}
\setlength{{\parskip}}{{{typo.paragraph_skip}}}
\setlength{{\columnsep}}{{{pg.column_sep}}}
\setlength{{\columnseprule}}{{{pg.column_sep_rule}}}
\def\columnseprulecolor{{\color{{cpcolrule}}}}

\providecommand{{\tightlist}}{{%
  \setlength{{\itemsep}}{{0pt}}\setlength{{\parskip}}{{0pt}}}}
\providecommand{{\pandocbounded}}[1]{{#1}}
\newcommand{{\passthrough}}[1]{{#1}}
\setkeys{{Gin}}{{width={cont.md_image_max_width},keepaspectratio}}

% Customizable Colors
\definecolor{{cpcoveraccent}}{{HTML}}{{{_hex_clean(cov.cover_accent_color, "141413")}}}
\definecolor{{cpheading}}{{HTML}}{{{_hex_clean(sec.heading_color, "141413")}}}
\definecolor{{cphyper}}{{HTML}}{{{_hex_clean(typo.hyperlink_color, "141413")}}}
\definecolor{{cpcolrule}}{{HTML}}{{{_hex_clean(pg.column_sep_rule_color, "CBD5E1")}}}
\definecolor{{cphf}}{{HTML}}{{{_hex_clean(profile.header_footer.header_footer_color, "4B5563")}}}
\definecolor{{codebg}}{{RGB}}{{235,235,235}}
\definecolor{{cpcodebg}}{{HTML}}{{{_hex_clean(code_cfg.code_bg_color, "F6F8FA")}}}
\definecolor{{cpcodeborder}}{{HTML}}{{{_hex_clean(code_cfg.code_border_color, "D0D7DE")}}}
\definecolor{{cpcodetitlebg}}{{HTML}}{{{_hex_clean(code_cfg.code_title_bg_color, "EAEEF2")}}}
\definecolor{{cpcodetitlefg}}{{HTML}}{{{_hex_clean(code_cfg.code_title_fg_color, "141413")}}}
\definecolor{{codekw}}{{HTML}}{{{_hex_clean(code_cfg.keyword_color, "D73A49")}}}
\definecolor{{codetype}}{{HTML}}{{{_hex_clean(code_cfg.type_color, "005CC5")}}}
\definecolor{{codecomment}}{{HTML}}{{{_hex_clean(code_cfg.comment_color, "6A737D")}}}
\definecolor{{codestring}}{{HTML}}{{{_hex_clean(code_cfg.string_color, "032F62")}}}
\definecolor{{cpcodenum}}{{HTML}}{{{_hex_clean(code_cfg.number_color, "005CC5")}}}
\definecolor{{cpcodeident}}{{HTML}}{{{_hex_clean(code_cfg.identifier_color, "24292E")}}}

\hypersetup{{
    colorlinks=true,
    linkcolor=cphyper,
    filecolor=cphyper,
    urlcolor=cphyper,
}}

{heading_setup}

{hf_setup}

\lstset{{
    language=C++,
    basicstyle=\ttfamily{code_size_cmd}\color{{cpcodeident}},
    keywordstyle=\color{{codekw}}\bfseries,
    stringstyle=\color{{codestring}},
    commentstyle=\color{{codecomment}}\itshape,
    identifierstyle=\color{{cpcodeident}},
    morekeywords={{int, float, double, bool, void, char, auto, long, const, struct, class, unsigned, template, typename, constexpr, noexcept, override, final}},
    {lst_global_style}
    {line_nums_opt}
    showspaces=false,
    showstringspaces=false,
    showtabs=false,
    tabsize={int(code_cfg.tab_size)},
    columns=fullflexible,
    keepspaces=true,
    captionpos=b,
    breaklines={'true' if code_cfg.break_lines else 'false'},
    breakatwhitespace={'true' if code_cfg.break_at_whitespace else 'false'},
    breakautoindent=true,
    breakindent=0.5em,
    escapeinside={{\%*}}{{*)}},
    extendedchars=true,
    literate={{≤}}{{{{$\leq$}}}}1 {{≥}}{{{{$\geq$}}}}1 {{—}}{{{{---}}}}1 {{‘}}{{{{`}}}}1 {{’}}{{{{'}}}}1 {{“}}{{{{``}}}}1 {{”}}{{{{''}}}}1 {{×}}{{{{$\times$}}}}1 {{÷}}{{{{$\div$}}}}1 {{≈}}{{{{$\approx$}}}}1 {{≡}}{{{{$\equiv$}}}}1 {{↓}}{{{{$\downarrow$}}}}1 {{→}}{{{{$\rightarrow$}}}}1 {{ω}}{{{{$\omega$}}}}1 {{−}}{{{{$-$}}}}1,
    aboveskip={code_cfg.aboveskip},
    belowskip={code_cfg.belowskip},
    {lst_margins}
}}
"""

    if cont.custom_preamble_tex.strip():
        pre_hook = sanitize_untrusted_tex(cont.custom_preamble_tex.strip()) if safe_mode else cont.custom_preamble_tex.strip()
        preamble += "\n% --- User Custom Preamble ---\n" + pre_hook + "\n"

    body_start: List[str] = [r"\begin{document}"]

    title_tex = _disp(cov.cover_title, "title")
    subtitle_tex = _disp(cov.cover_subtitle, "subtitle", breakable=True)
    team_tex = _disp(cov.team_name, "team")
    authors_tex = _disp(cov.authors, "authors")
    inst_tex = _disp(cov.institution, "inst")
    date_tex = r"\today" if cov.cover_date.strip() == r"\today" else _disp(cov.cover_date, "date")

    if cov.include_cover_page:
        align_env = {"left": "flushleft", "right": "flushright"}.get(cov.cover_alignment, "center")
        body_start.append(f"% --- Cover Page ---\n\\vspace*{{{cov.cover_top_offset}}}\n\\begin{{{align_env}}}")
        if cov.logo_path.strip() and os.path.exists(cov.logo_path.strip()):
            logo_clean = cov.logo_path.strip().replace("\\", "/")
            body_start.append(rf"  \includegraphics[max width=4.5cm,max height=3.5cm]{{{logo_clean}}} \\[0.8cm]")
        body_start.append(rf"  {{\Huge\bfseries\color{{cpcoveraccent}} {title_tex}}} \\[0.5cm]")
        if subtitle_tex:
            body_start.append(rf"  {{\Large {subtitle_tex}}} \\[0.6cm]")
        if cov.cover_title_rule:
            body_start.append(r"  {\color{cpcoveraccent}\rule{0.55\linewidth}{1.2pt}} \\[0.8cm]")
        if team_tex:
            body_start.append(rf"  {{\Large\bfseries {team_tex}}} \\[0.3cm]")
        if inst_tex:
            body_start.append(rf"  {{\large {inst_tex}}} \\[0.25cm]")
        if authors_tex:
            body_start.append(rf"  {{\normalsize {authors_tex}}} \\[0.6cm]")
        body_start.append(rf"  {{\large {date_tex}}}")
        if cov.cover_footer_note.strip():
            body_start.append(rf"  \\[2cm]{{\small\color{{cphf}} {_disp(cov.cover_footer_note, 'note')}}}")
        body_start.append(f"\\end{{{align_env}}}\n\\thispagestyle{{empty}}\n\\newpage")
    elif cov.compact_title_banner:
        meta_parts = [p for p in [team_tex, inst_tex, authors_tex] if p]
        meta_line = " $\\cdot$ ".join(meta_parts)
        body_start.append(
            f"\\noindent{{\\Large\\bfseries\\color{{cpcoveraccent}} {title_tex}}}"
            + (f" \\hfill {{\\small {meta_line}}}" if meta_line else "")
            + "\n\\par\\noindent{\\color{cpcoveraccent}\\rule{\\linewidth}{0.8pt}}\\vspace{0.5em}"
        )

    if toc.include_toc:
        if toc.toc_title.strip():
            body_start.append(rf"\renewcommand{{\contentsname}}{{{_disp(toc.toc_title, 'toc')}}}")
        if toc.toc_columns > 1:
            body_start.append(rf"\begin{{multicols}}{{{int(toc.toc_columns)}}}")
        body_start.append(r"\tableofcontents")
        if toc.toc_columns > 1:
            body_start.append(r"\end{multicols}")
        if toc.toc_new_page_after:
            body_start.append(r"\newpage")
        else:
            body_start.append(r"\vspace{0.6em}")

    if toc.include_file_summary_table and selected_files:
        body_start.append(r"\subsection*{Included Files Inventory}")
        body_start.append(r"\begin{center}\small\begin{tabular}{@{}>{\raggedright\arraybackslash}p{0.70\linewidth}rr@{}}\toprule")
        body_start.append(r"\textbf{File} & \textbf{Lines} & \textbf{Hash} \\ \midrule")
        for orig_f, proc_f in zip(selected_files, processed_files):
            rel = os.path.relpath(orig_f, target_dir).replace(os.sep, "/")
            m_info = code_meta.get(orig_f) or code_meta.get(proc_f) or {}
            ln_txt = str(m_info.get("lines", "-"))
            hs_txt = str(m_info.get("hash", "-"))
            body_start.append(f"{_disp(rel, 'file', breakable=True)} & {ln_txt} & \\texttt{{{latex_escape(hs_txt)}}} \\\\")
        body_start.append(r"\bottomrule\end{tabular}\end{center}\vspace{0.6em}")

    if cont.custom_before_body_tex.strip():
        before_hook = sanitize_untrusted_tex(cont.custom_before_body_tex.strip()) if safe_mode else cont.custom_before_body_tex.strip()
        body_start.append("% --- Custom Before Body ---\n" + before_hook)

    # Build nested tree structure while preserving the incoming order of selected_files
    tree: dict = {}
    for orig_file, proc_file in zip(selected_files, processed_files):
        rel_path = os.path.relpath(orig_file, target_dir).replace(os.sep, "/")
        parts = rel_path.split("/")
        curr = tree
        for part in parts[:-1]:
            if part not in curr:
                curr[part] = {}
            curr = curr[part]
        curr[parts[-1]] = (orig_file, proc_file, rel_path)

    def _item_sort_key(item: Tuple[str, object]):
        name, val = item
        is_dir = isinstance(val, dict)
        if profile.project.sort_order == "alpha":
            return (0, 0, name.lower())
        if profile.project.sort_order == "extension" and not is_dir:
            return (1, 0, os.path.splitext(name)[1].lower(), name.lower())
        if profile.project.sort_order == "custom" and not is_dir:
            rel_p = val[2]
            ov = profile.item_overrides.get(rel_p)
            idx = ov.order_index if ov and ov.order_index is not None else 999999
            return (1, idx, name.lower())
        return (0 if is_dir else 1, 0, name.lower())

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(preamble)
        f.write("\n".join(body_start) + "\n")

        if cols > 1:
            f.write(f"\\begin{{{multicol_env}}}{{{cols}}}\\sloppy\n")

        def _emit_heading(depth: int, clean_text: str) -> None:
            has_short = False
            if sec.heading_style == "Underlined Bold":
                rendered = rf"\cpUline{{{clean_text}}}"
                has_short = True
            elif sec.heading_style == "Shaded Banner" and depth == 1:
                rendered = rf"\colorbox{{cpcodetitlebg}}{{\parbox{{\dimexpr\linewidth-2\fboxsep\relax}}{{\strut\raggedright {clean_text}}}}}"
                has_short = True
            else:
                rendered = clean_text
            cmd_name = "section" if depth == 1 else ("subsection" if depth == 2 else "subsubsection")
            if has_short:
                f.write(f"\\{cmd_name}[{clean_text}]{{{rendered}}}\n")
            else:
                f.write(f"\\{cmd_name}{{{rendered}}}\n")
            if depth == 1 and sec.heading_rule_below:
                f.write("\\par\\nobreak\\vspace{-0.35ex}\\noindent{\\color{cpheading}\\rule{\\linewidth}{0.4pt}}\\par\\nobreak\\vspace{0.35ex}\n")

        def write_tree(node: dict, depth: int = 1, parent_name: str = "") -> None:
            for name, content in sorted(node.items(), key=_item_sort_key):
                clean_name = _disp(name, "dir" if isinstance(content, dict) else "file", breakable=True)

                if isinstance(content, dict):
                    _emit_heading(depth, clean_name)
                    write_tree(content, depth + 1, name)
                    continue

                orig_file, proc_file, rel_path = content
                ov: ItemOverride = profile.item_overrides.get(rel_path, ItemOverride())
                safe_typeout_rel = sanitize_text_for_pdflatex(rel_path, for_listings=True)
                f.write(f"\\typeout{{CP2PDF_FILE:{safe_typeout_rel}}}\n")

                if ov.page_break_before:
                    if cols > 1:
                        f.write(f"\\end{{{multicol_env}}}\n\\newpage\n\\begin{{{multicol_env}}}{{{cols}}}\\sloppy\n")
                    else:
                        f.write("\\newpage\n")
                elif ov.column_break_before and cols > 1:
                    f.write("\\columnbreak\n")

                file_base = os.path.splitext(name)[0]
                display_base = ov.title.strip() if ov.title.strip() else file_base
                clean_file_base = _disp(display_base, "item", breakable=True)

                skip_heading = sec.deduplicate_parent_heading and (file_base.lower() == parent_name.lower()) and not ov.title.strip()

                proc_lower = proc_file.lower()
                if proc_lower.endswith('.tex'):
                    with open(proc_file, 'r', encoding='utf-8', errors='replace') as tf:
                        tex_content = tf.read()

                    if depth > 1 and cont.md_shift_headings:
                        tex_content = _shift_latex_headings(tex_content, depth - 1)

                    if skip_heading:
                        tex_content = strip_first_latex_heading(tex_content)

                    tex_content = _sanitize_pandoc_tables(tex_content, in_multicol=(cols > 1))
                    if is_pdflatex and arabic_renderer is not None:
                        tex_content = arabic_renderer.replace_in_latex_fragment(tex_content)
                    elif arabic_active and not is_pdflatex:
                        tex_content = wrap_arabic_runs_for_latex(tex_content)

                    # Only rewrite if it's in build_dir (converted md), never overwrite user's source .tex
                    if orig_file != proc_file:
                        with open(proc_file, 'w', encoding='utf-8') as tf:
                            tf.write(tex_content)
                        tex_to_input = _tex_rel_path(proc_file, tex_dir)
                        if ov.notes_before.strip():
                            f.write(f"\\par\\noindent{{\\small\\itshape {_disp(ov.notes_before.strip(), 'note')}}}\\par\\smallskip\n")
                        f.write(f"\\input{{{tex_to_input}}}\n")
                    else:
                        if not skip_heading:
                            _emit_heading(depth, clean_file_base)
                        if ov.notes_before.strip():
                            f.write(f"\\par\\noindent{{\\small\\itshape {_disp(ov.notes_before.strip(), 'note')}}}\\par\\smallskip\n")
                        safe_raw_tex = sanitize_untrusted_tex(tex_content) if safe_mode else tex_content
                        if is_pdflatex:
                            if arabic_renderer is not None:
                                safe_raw_tex = arabic_renderer.replace_in_latex_fragment(safe_raw_tex)
                            else:
                                safe_raw_tex = sanitize_tex_for_pdflatex(safe_raw_tex)
                        elif arabic_active:
                            safe_raw_tex = wrap_arabic_runs_for_latex(safe_raw_tex)
                        f.write(safe_raw_tex + "\n")

                elif proc_lower.endswith('.pdf'):
                    pdf_tex_path = _tex_rel_path(proc_file, tex_dir)
                    if cols > 1:
                        f.write(f"\\end{{{multicol_env}}}\n")
                    if skip_heading:
                        f.write(f"\\includepdf[pages=-]{{{pdf_tex_path}}}\n")
                    else:
                        cmd_map = {1: "section", 2: "subsection"}
                        sec_cmd = cmd_map.get(depth, "subsubsection")
                        f.write(f"\\includepdf[pages=-, pagecommand={{\\{sec_cmd}{{{clean_file_base}}}}}]{{{pdf_tex_path}}}\n")
                    if cols > 1:
                        f.write(f"\\begin{{{multicol_env}}}{{{cols}}}\\sloppy\n")
                else:
                    if not skip_heading:
                        _emit_heading(depth, clean_file_base)
                    if ov.notes_before.strip():
                        f.write(f"\\par\\noindent{{\\small\\itshape {_disp(ov.notes_before.strip(), 'note')}}}\\par\\smallskip\n")

                    ext = os.path.splitext(orig_file)[1].lower()
                    lang = ov.language.strip() if ov.language.strip() else LANGUAGE_BY_EXT.get(ext, "")

                    header_left = clean_name if code_cfg.show_code_filename else clean_file_base
                    meta_badges: List[str] = []
                    m_info = code_meta.get(orig_file) or code_meta.get(proc_file) or {}
                    if ov.complexity.strip():
                        meta_badges.append(_disp(ov.complexity.strip(), "O"))
                    if code_cfg.show_line_count and "lines" in m_info:
                        meta_badges.append(f"{m_info['lines']}L")
                    if code_cfg.show_code_hash and "hash" in m_info:
                        meta_badges.append(f"\\texttt{{{latex_escape(m_info['hash'])}}}")

                    if meta_badges:
                        box_title = rf"{{\sloppy\raggedright\textbf{{{header_left}}}\hfill\mbox{{\scriptsize [{' | '.join(meta_badges)}]}}}}".strip()
                    else:
                        box_title = rf"{{\sloppy\raggedright\textbf{{{header_left}}}}}"

                    proc_tex_path = _tex_rel_path(proc_file, tex_dir)
                    lang_opt = f"language={lang}" if lang else "language={}"
                    raw_lines = int(m_info.get("raw_lines") or 0)

                    if code_cfg.code_container == "listings_plain":
                        f.write(
                            f"\\lstinputlisting[{lang_opt}, title={{{box_title}}}]{{{proc_tex_path}}}\n"
                        )
                    elif cols > 1 and raw_lines > 600:
                        # Split huge files across breakable chunks so TeX boxes inside multicols stay within capacity.
                        chunk = 500
                        for start_ln in range(1, raw_lines + 1, chunk):
                            end_ln = min(raw_lines, start_ln + chunk - 1)
                            chunk_title = box_title if start_ln == 1 else rf"{{\sloppy\raggedright\textbf{{{header_left}}}\hfill\mbox{{\scriptsize [lines {start_ln}--{end_ln}]}}}}"
                            f.write(
                                f"\\begin{{tcolorbox}}[\n"
                                f"    title={{{chunk_title}}},\n"
                                f"    breakable,\n"
                                f"    left={code_cfg.box_padding_left}, right={code_cfg.box_padding_right}, "
                                f"top={code_cfg.box_padding_top}, bottom={code_cfg.box_padding_bottom},\n"
                                f"    {tcb_style}\n"
                                f"]\n"
                                f"\\lstinputlisting[{lang_opt}, firstline={start_ln}, lastline={end_ln}, firstnumber={start_ln}, frame=none, backgroundcolor={{}}, aboveskip=0pt, belowskip=0pt]{{{proc_tex_path}}}\n"
                                f"\\end{{tcolorbox}}\n"
                            )
                    else:
                        f.write(
                            f"\\begin{{tcolorbox}}[\n"
                            f"    title={{{box_title}}},\n"
                            f"    breakable,\n"
                            f"    left={code_cfg.box_padding_left}, right={code_cfg.box_padding_right}, "
                            f"top={code_cfg.box_padding_top}, bottom={code_cfg.box_padding_bottom},\n"
                            f"    {tcb_style}\n"
                            f"]\n"
                            f"\\lstinputlisting[{lang_opt}, frame=none, backgroundcolor={{}}, aboveskip=0pt, belowskip=0pt]{{{proc_tex_path}}}\n"
                            f"\\end{{tcolorbox}}\n"
                        )

        write_tree(tree, depth=1)

        if cols > 1:
            f.write(f"\\end{{{multicol_env}}}\n")

        if cont.custom_after_body_tex.strip():
            after_hook = sanitize_untrusted_tex(cont.custom_after_body_tex.strip()) if safe_mode else cont.custom_after_body_tex.strip()
            f.write("% --- Custom After Body ---\n" + after_hook + "\n")

        f.write(r"\end{document}" + "\n")
