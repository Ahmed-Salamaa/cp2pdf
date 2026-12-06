"""Declarative build profile, schema, presets, and LaTeX escaping for CP2PDF v2.0."""

from __future__ import annotations

import copy
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from cp2pdf.config import DEFAULT_EXCLUDES, SUPPORTED_EXTENSIONS

_LATEX_ESCAPE_RE = re.compile(r'([\\{}&%#$~^_])')
_LATEX_REPLACEMENTS = {
    '\\': r'\textbackslash{}',
    '{': r'\{',
    '}': r'\}',
    '&': r'\&',
    '%': r'\%',
    '#': r'\#',
    '$': r'\$',
    '_': r'\_',
    '~': r'\textasciitilde{}',
    '^': r'\textasciicircum{}',
}


def latex_escape(text: str) -> str:
    """Safely escape user-supplied text for LaTeX in a single pass."""
    if not text:
        return ""
    return _LATEX_ESCAPE_RE.sub(lambda m: _LATEX_REPLACEMENTS[m.group(1)], str(text))


CODE_THEME_PALETTES: Dict[str, Dict[str, str]] = {
    "GitHub Light": {
        "code_bg_color": "#F6F8FA",
        "code_border_color": "#D0D7DE",
        "code_title_bg_color": "#EAEEF2",
        "code_title_fg_color": "#141413",
        "keyword_color": "#CF222E",
        "type_color": "#0550AE",
        "comment_color": "#57606A",
        "string_color": "#0A3069",
        "number_color": "#0550AE",
        "identifier_color": "#24292F",
    },
    "Black Border (No Background)": {
        "code_bg_color": "#FFFFFF",
        "code_border_color": "#000000",
        "code_title_bg_color": "#FFFFFF",
        "code_title_fg_color": "#000000",
        "keyword_color": "#D73A49",
        "type_color": "#005CC5",
        "comment_color": "#6A737D",
        "string_color": "#032F62",
        "number_color": "#005CC5",
        "identifier_color": "#141413",
    },
    "Light Gray Background": {
        "code_bg_color": "#EBEBEB",
        "code_border_color": "#EBEBEB",
        "code_title_bg_color": "#EBEBEB",
        "code_title_fg_color": "#000000",
        "keyword_color": "#D73A49",
        "type_color": "#005CC5",
        "comment_color": "#6A737D",
        "string_color": "#032F62",
        "number_color": "#005CC5",
        "identifier_color": "#141413",
    },
    "Solarized Light": {
        "code_bg_color": "#FDF6E3",
        "code_border_color": "#EEE8D5",
        "code_title_bg_color": "#EEE8D5",
        "code_title_fg_color": "#073642",
        "keyword_color": "#859900",
        "type_color": "#B58900",
        "comment_color": "#93A1A1",
        "string_color": "#2AA198",
        "number_color": "#D33682",
        "identifier_color": "#586E75",
    },
    "Monokai Print": {
        "code_bg_color": "#FAFAFA",
        "code_border_color": "#D4D4D8",
        "code_title_bg_color": "#272822",
        "code_title_fg_color": "#F8F8F2",
        "keyword_color": "#C41A16",
        "type_color": "#0074D9",
        "comment_color": "#75715E",
        "string_color": "#996600",
        "number_color": "#6F42C1",
        "identifier_color": "#1F2328",
    },
    "Nord Frost": {
        "code_bg_color": "#F4F6F9",
        "code_border_color": "#D8DEE9",
        "code_title_bg_color": "#E5E9F0",
        "code_title_fg_color": "#2E3440",
        "keyword_color": "#5E81AC",
        "type_color": "#4C566A",
        "comment_color": "#7B88A1",
        "string_color": "#4D7C5B",
        "number_color": "#B48EAD",
        "identifier_color": "#2E3440",
    },
    "Monochrome Crisp": {
        "code_bg_color": "#FFFFFF",
        "code_border_color": "#111111",
        "code_title_bg_color": "#F2F2F2",
        "code_title_fg_color": "#000000",
        "keyword_color": "#000000",
        "type_color": "#222222",
        "comment_color": "#666666",
        "string_color": "#333333",
        "number_color": "#111111",
        "identifier_color": "#000000",
    },
}


@dataclass
class ItemOverride:
    title: str = ""
    language: str = ""
    complexity: str = ""
    notes_before: str = ""
    page_break_before: bool = False
    column_break_before: bool = False
    order_index: Optional[int] = None


@dataclass
class ProjectConfig:
    target_dir: str = "."
    output_dir: str = "."
    output_basename: str = "CP_Template"
    output_format: str = "both"  # both | pdf | tex
    split_documents: str = "no"  # no | docs_and_code | per_top_folder
    latex_engine: str = "pdflatex"  # pdflatex | xelatex | lualatex
    compile_passes: int = 3
    sort_order: str = "dirs_first_alpha"  # dirs_first_alpha | alpha | extension | custom
    supported_extensions: List[str] = field(default_factory=lambda: list(SUPPORTED_EXTENSIONS))
    exclude_names: List[str] = field(default_factory=lambda: sorted(DEFAULT_EXCLUDES))


@dataclass
class CoverConfig:
    include_cover_page: bool = True
    compact_title_banner: bool = False
    cover_title: str = "ICPC Team Reference"
    cover_subtitle: str = "Algorithms, Data Structures & Contest Notes"
    team_name: str = ""
    authors: str = ""
    institution: str = ""
    cover_date: str = r"\today"
    logo_path: str = ""
    cover_alignment: str = "center"  # center | left | right
    cover_top_offset: str = "6cm"
    cover_title_rule: bool = True
    cover_accent_color: str = "#141413"
    cover_footer_note: str = ""


@dataclass
class TocConfig:
    include_toc: bool = True
    toc_title: str = "Contents"
    toc_depth: int = 3
    toc_columns: int = 1
    toc_new_page_after: bool = True
    include_file_summary_table: bool = False


@dataclass
class PageConfig:
    page_format: str = "a4paper"
    custom_page_width: str = "210mm"
    custom_page_height: str = "297mm"
    orientation: str = "portrait"
    use_individual_margins: bool = False
    margin: str = "1.5cm"
    margin_top: str = "1.5cm"
    margin_bottom: str = "1.5cm"
    margin_left: str = "1.5cm"
    margin_right: str = "1.5cm"
    head_height: str = "14pt"
    head_sep: str = "auto"
    foot_skip: str = "auto"
    columns: int = 2
    column_sep: str = "0.5cm"
    column_sep_rule: str = "0pt"
    column_sep_rule_color: str = "#CBD5E1"
    column_balance: bool = False
    page_budget_limit: int = 25


@dataclass
class TypographyConfig:
    font_family: str = "Computer Modern (Default)"
    mono_font_family: str = "Default"
    custom_main_font: str = ""
    custom_mono_font: str = ""
    arabic_support: str = "auto"  # auto | on | off
    arabic_font: str = ""
    font_size: str = "10pt"
    code_font_size: str = "footnotesize"
    line_spacing: float = 1.0
    paragraph_indent: str = "0pt"
    paragraph_skip: str = "3pt"
    enable_microtype: bool = True
    hyperlink_color: str = "#141413"


@dataclass
class SectionConfig:
    section_numbering: bool = True
    secnum_depth: int = 5
    heading_style: str = "Bold"
    heading_color: str = "#141413"
    heading_rule_below: bool = False
    section_break_mode: str = "none"  # none | column_break | page_break
    section_size_scale: str = "normal"  # compact | normal | large
    section_space_before: str = "2.2ex"
    section_space_after: str = "1.0ex"
    subsection_space_before: str = "1.6ex"
    subsection_space_after: str = "0.7ex"
    subsubsection_space_before: str = "1.2ex"
    subsubsection_space_after: str = "0.5ex"
    deduplicate_parent_heading: bool = True


@dataclass
class HeaderFooterConfig:
    show_header: bool = True
    show_footer: bool = True
    page_number_location: str = "Bottom Center"
    header_left: str = ""
    header_center: str = ""
    header_right: str = ""
    footer_left: str = ""
    footer_center: str = ""
    footer_right: str = ""
    header_rule_width: str = "0pt"
    footer_rule_width: str = "0pt"
    header_footer_color: str = "#4B5563"


@dataclass
class CodeConfig:
    code_container: str = "tcolorbox"  # tcolorbox | listings_plain
    code_style: str = "GitHub Light"
    code_bg_color: str = "#F6F8FA"
    code_border_color: str = "#D0D7DE"
    code_title_bg_color: str = "#EAEEF2"
    code_title_fg_color: str = "#141413"
    keyword_color: str = "#CF222E"
    type_color: str = "#0550AE"
    comment_color: str = "#57606A"
    string_color: str = "#0A3069"
    number_color: str = "#0550AE"
    identifier_color: str = "#24292F"
    box_border_width: str = "0.5pt"
    box_corner_radius: str = "0.8mm"
    box_padding_left: str = "1.2mm"
    box_padding_right: str = "1.2mm"
    box_padding_top: str = "1mm"
    box_padding_bottom: str = "1mm"
    aboveskip: str = "0.7em"
    belowskip: str = "0.7em"
    show_code_filename: bool = True
    show_code_hash: bool = True
    show_line_count: bool = True
    show_line_numbers: str = "none"  # none | left | right
    line_number_step: int = 1
    tab_size: int = 4
    break_lines: bool = True
    break_at_whitespace: bool = False
    strip_pragma_once: bool = False
    strip_includes: bool = False
    strip_comments: bool = False


@dataclass
class ContentConfig:
    md_shift_headings: bool = True
    md_strip_heading_numbers: bool = True
    md_convert_svg: bool = True
    md_image_max_width: str = r"0.95\linewidth"
    custom_preamble_tex: str = ""
    custom_before_body_tex: str = ""
    custom_after_body_tex: str = ""


@dataclass
class BuildProfile:
    project: ProjectConfig = field(default_factory=ProjectConfig)
    cover: CoverConfig = field(default_factory=CoverConfig)
    toc: TocConfig = field(default_factory=TocConfig)
    page: PageConfig = field(default_factory=PageConfig)
    typography: TypographyConfig = field(default_factory=TypographyConfig)
    sections: SectionConfig = field(default_factory=SectionConfig)
    header_footer: HeaderFooterConfig = field(default_factory=HeaderFooterConfig)
    code: CodeConfig = field(default_factory=CodeConfig)
    content: ContentConfig = field(default_factory=ContentConfig)
    item_overrides: Dict[str, ItemOverride] = field(default_factory=dict)
    selected_rel_paths: Optional[List[str]] = None

    def get_value(self, section: str, key: str) -> Any:
        sub = getattr(self, section)
        return getattr(sub, key)

    def set_value(self, section: str, key: str, value: Any) -> None:
        sub = getattr(self, section)
        current = getattr(sub, key)
        if isinstance(current, bool):
            if isinstance(value, str):
                value = value.strip().lower() in ("1", "true", "yes", "on")
            else:
                value = bool(value)
        elif isinstance(current, int) and not isinstance(current, bool):
            value = int(value)
        elif isinstance(current, float):
            value = float(value)
        elif isinstance(current, list) and isinstance(value, str):
            value = [x.strip() for x in value.split(",") if x.strip()]
        setattr(sub, key, value)
        if section == "code" and key == "code_style":
            self.apply_code_theme(str(value))

    def apply_code_theme(self, theme_name: Optional[str] = None) -> None:
        name = theme_name or self.code.code_style
        palette = CODE_THEME_PALETTES.get(name)
        if palette:
            for k, v in palette.items():
                setattr(self.code, k, v)

    def clone(self) -> "BuildProfile":
        return BuildProfile.from_dict(self.to_dict())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "project": asdict(self.project),
            "cover": asdict(self.cover),
            "toc": asdict(self.toc),
            "page": asdict(self.page),
            "typography": asdict(self.typography),
            "sections": asdict(self.sections),
            "header_footer": asdict(self.header_footer),
            "code": asdict(self.code),
            "content": asdict(self.content),
            "item_overrides": {k: asdict(v) for k, v in self.item_overrides.items()},
            "selected_rel_paths": list(self.selected_rel_paths) if self.selected_rel_paths is not None else None,
        }

    @classmethod
    def _hydrate(cls, dc_cls, raw: Any):
        obj = dc_cls()
        if not isinstance(raw, dict):
            return obj
        for k, v in raw.items():
            if hasattr(obj, k):
                cur = getattr(obj, k)
                if isinstance(cur, bool):
                    setattr(obj, k, bool(v))
                elif isinstance(cur, int) and not isinstance(cur, bool):
                    try:
                        setattr(obj, k, int(v))
                    except (TypeError, ValueError):
                        pass
                elif isinstance(cur, float):
                    try:
                        setattr(obj, k, float(v))
                    except (TypeError, ValueError):
                        pass
                elif isinstance(cur, list) and isinstance(v, list):
                    setattr(obj, k, [str(item) for item in v])
                elif v is not None:
                    setattr(obj, k, v)
        return obj

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BuildProfile":
        if not isinstance(data, dict):
            return cls()
        overrides: Dict[str, ItemOverride] = {}
        raw_ov = data.get("item_overrides", {})
        if isinstance(raw_ov, dict):
            for path_key, ov_data in raw_ov.items():
                if isinstance(ov_data, dict):
                    ov = ItemOverride(
                        title=str(ov_data.get("title", "")),
                        language=str(ov_data.get("language", "")),
                        complexity=str(ov_data.get("complexity", "")),
                        notes_before=str(ov_data.get("notes_before", "")),
                        page_break_before=bool(ov_data.get("page_break_before", False)),
                        column_break_before=bool(ov_data.get("column_break_before", False)),
                        order_index=ov_data.get("order_index", None),
                    )
                    overrides[str(path_key)] = ov
        sel = data.get("selected_rel_paths", None)
        if sel is not None and isinstance(sel, list):
            sel = [str(s) for s in sel]
        else:
            sel = None

        return cls(
            project=cls._hydrate(ProjectConfig, data.get("project")),
            cover=cls._hydrate(CoverConfig, data.get("cover")),
            toc=cls._hydrate(TocConfig, data.get("toc")),
            page=cls._hydrate(PageConfig, data.get("page")),
            typography=cls._hydrate(TypographyConfig, data.get("typography")),
            sections=cls._hydrate(SectionConfig, data.get("sections")),
            header_footer=cls._hydrate(HeaderFooterConfig, data.get("header_footer")),
            code=cls._hydrate(CodeConfig, data.get("code")),
            content=cls._hydrate(ContentConfig, data.get("content")),
            item_overrides=overrides,
            selected_rel_paths=sel,
        )

    def save_json(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2, ensure_ascii=False)

    @classmethod
    def load_json(cls, path: str) -> "BuildProfile":
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))


FONT_SIZE_CHOICES = [f"{i}pt" for i in range(6, 41)]

PROFILE_SCHEMA: List[Dict[str, Any]] = [
    {
        "id": "project",
        "title": "Project",
        "fields": [
            {"section": "project", "key": "target_dir", "label": "Target Directory", "kind": "dir", "help": "Root folder containing CP templates and notes."},
            {"section": "project", "key": "output_dir", "label": "Output Directory", "kind": "dir", "help": "Destination folder for generated PDF / TeX files."},
            {"section": "project", "key": "output_basename", "label": "Output Base Name", "kind": "str", "help": "Base filename without extension."},
            {"section": "project", "key": "output_format", "label": "Output Format", "kind": "choice", "choices": ["both", "pdf", "tex"], "help": "Generate PDF, LaTeX source, or both."},
            {"section": "project", "key": "split_documents", "label": "Split Documents", "kind": "choice", "choices": ["no", "docs_and_code", "per_top_folder"], "help": "Single combined PDF, separate Docs/Code, or per-top-folder."},
            {"section": "project", "key": "latex_engine", "label": "LaTeX Engine", "kind": "choice", "choices": ["pdflatex", "xelatex", "lualatex", "tectonic"], "help": "TeX compiler engine."},
            {"section": "project", "key": "compile_passes", "label": "Compile Passes", "kind": "int", "min": 1, "max": 5, "help": "Number of compiler runs for TOC and page refs."},
            {"section": "project", "key": "sort_order", "label": "Sort Order", "kind": "choice", "choices": ["dirs_first_alpha", "alpha", "extension", "custom"], "help": "Ordering of files and folders in output."},
            {"section": "project", "key": "supported_extensions", "label": "Supported Extensions", "kind": "list", "help": "Comma-separated extensions scanned from repo."},
            {"section": "project", "key": "exclude_names", "label": "Exclude Names", "kind": "list", "help": "Comma-separated file/folder names to ignore."},
        ],
    },
    {
        "id": "cover",
        "title": "Cover",
        "fields": [
            {"section": "cover", "key": "include_cover_page", "label": "Include Cover Page", "kind": "bool", "help": "Dedicated title page before Contents."},
            {"section": "cover", "key": "compact_title_banner", "label": "Compact Top Banner", "kind": "bool", "help": "Compact inline header banner when cover page is off."},
            {"section": "cover", "key": "cover_title", "label": "Cover Title", "kind": "str", "help": "Main document title."},
            {"section": "cover", "key": "cover_subtitle", "label": "Subtitle", "kind": "str", "help": "Secondary subtitle line."},
            {"section": "cover", "key": "team_name", "label": "Team Name", "kind": "str", "help": "Contest team name (also usable as {team})."},
            {"section": "cover", "key": "authors", "label": "Authors / Members", "kind": "str", "help": "Team member names (usable as {authors})."},
            {"section": "cover", "key": "institution", "label": "Institution / Org", "kind": "str", "help": "University or club (usable as {institution})."},
            {"section": "cover", "key": "cover_date", "label": "Date Text", "kind": "str", "help": "Literal date or \\today."},
            {"section": "cover", "key": "logo_path", "label": "Logo Image Path", "kind": "str", "help": "Optional PNG/PDF/JPG logo path on cover."},
            {"section": "cover", "key": "cover_alignment", "label": "Alignment", "kind": "choice", "choices": ["center", "left", "right"], "help": "Text alignment on the cover page."},
            {"section": "cover", "key": "cover_top_offset", "label": "Top Offset", "kind": "str", "help": "Vertical space before cover title (e.g. 6cm)."},
            {"section": "cover", "key": "cover_title_rule", "label": "Accent Rule", "kind": "bool", "help": "Draw decorative horizontal rule on cover."},
            {"section": "cover", "key": "cover_accent_color", "label": "Accent Color", "kind": "color", "help": "Hex color for cover title accent and rule."},
            {"section": "cover", "key": "cover_footer_note", "label": "Cover Footer Note", "kind": "str", "help": "Small note shown near bottom of cover."},
        ],
    },
    {
        "id": "toc",
        "title": "TOC",
        "fields": [
            {"section": "toc", "key": "include_toc", "label": "Include Table of Contents", "kind": "bool", "help": "Render LaTeX \\tableofcontents."},
            {"section": "toc", "key": "toc_title", "label": "TOC Heading", "kind": "str", "help": "Custom Contents heading title."},
            {"section": "toc", "key": "toc_depth", "label": "TOC Depth", "kind": "int", "min": 1, "max": 5, "help": "Heading levels listed in TOC."},
            {"section": "toc", "key": "toc_columns", "label": "TOC Columns", "kind": "int", "min": 1, "max": 3, "help": "Multi-column layout inside TOC."},
            {"section": "toc", "key": "toc_new_page_after", "label": "Page Break After TOC", "kind": "bool", "help": "Start content on a fresh page after TOC."},
            {"section": "toc", "key": "include_file_summary_table", "label": "Include File Inventory", "kind": "bool", "help": "Emit compact summary table of files, lines, and hashes."},
        ],
    },
    {
        "id": "page",
        "title": "Page & Grid",
        "fields": [
            {"section": "page", "key": "page_format", "label": "Page Format", "kind": "choice", "choices": ["a4paper", "letterpaper", "b5paper", "a5paper", "legalpaper", "executivepaper", "custom"], "help": "Paper size preset or custom dimensions."},
            {"section": "page", "key": "custom_page_width", "label": "Custom Width", "kind": "str", "help": "Used when Page Format is custom (e.g. 210mm)."},
            {"section": "page", "key": "custom_page_height", "label": "Custom Height", "kind": "str", "help": "Used when Page Format is custom (e.g. 297mm)."},
            {"section": "page", "key": "orientation", "label": "Orientation", "kind": "choice", "choices": ["portrait", "landscape"], "help": "Page orientation."},
            {"section": "page", "key": "use_individual_margins", "label": "Individual Margins", "kind": "bool", "help": "Use separate top/bottom/left/right margins."},
            {"section": "page", "key": "margin", "label": "Uniform Margin", "kind": "str", "help": "Applied to all sides when Individual Margins is off."},
            {"section": "page", "key": "margin_top", "label": "Top Margin", "kind": "str", "help": "Top margin when Individual Margins is on."},
            {"section": "page", "key": "margin_bottom", "label": "Bottom Margin", "kind": "str", "help": "Bottom margin when Individual Margins is on."},
            {"section": "page", "key": "margin_left", "label": "Left Margin", "kind": "str", "help": "Left / binding margin."},
            {"section": "page", "key": "margin_right", "label": "Right Margin", "kind": "str", "help": "Right margin."},
            {"section": "page", "key": "head_height", "label": "Header Height", "kind": "str", "help": "Geometry headheight (e.g. 14pt)."},
            {"section": "page", "key": "head_sep", "label": "Header Sep", "kind": "str", "help": "Space below header or 'auto'."},
            {"section": "page", "key": "foot_skip", "label": "Footer Skip", "kind": "str", "help": "Space above footer or 'auto'."},
            {"section": "page", "key": "columns", "label": "Columns", "kind": "int", "min": 1, "max": 4, "help": "Body column count (1–4)."},
            {"section": "page", "key": "column_sep", "label": "Column Gap", "kind": "str", "help": "Horizontal gap between columns."},
            {"section": "page", "key": "column_sep_rule", "label": "Column Divider Rule", "kind": "str", "help": "Vertical rule width between columns (e.g. 0pt, 0.4pt)."},
            {"section": "page", "key": "column_sep_rule_color", "label": "Divider Rule Color", "kind": "color", "help": "Hex color of column divider rule."},
            {"section": "page", "key": "column_balance", "label": "Balance Final Columns", "kind": "bool", "help": "Use balanced multicols instead of multicols*."},
            {"section": "page", "key": "page_budget_limit", "label": "Page Budget Limit", "kind": "int", "min": 1, "max": 500, "help": "Warn if PDF exceeds limit (e.g. 25 for ICPC)."},
        ],
    },
    {
        "id": "typography",
        "title": "Typography",
        "fields": [
            {"section": "typography", "key": "font_family", "label": "Main Font Family", "kind": "choice", "choices": ["Computer Modern (Default)", "Computer Modern Sans", "Times", "Palatino", "Charter", "Bookman", "New Century", "Utopia", "Helvetica (Sans)", "Libertinus", "Custom System Font (XeLaTeX/LuaLaTeX)"], "help": "Body and heading typeface."},
            {"section": "typography", "key": "mono_font_family", "label": "Code Mono Font", "kind": "choice", "choices": ["Default", "Courier", "DejaVu Sans Mono", "Custom Mono (XeLaTeX/LuaLaTeX)"], "help": "Monospace typeface for listings."},
            {"section": "typography", "key": "custom_main_font", "label": "Custom System Font", "kind": "str", "help": "Font name for XeLaTeX/LuaLaTeX fontspec."},
            {"section": "typography", "key": "custom_mono_font", "label": "Custom Mono Font", "kind": "str", "help": "Mono font name for XeLaTeX/LuaLaTeX fontspec."},
            {"section": "typography", "key": "arabic_support", "label": "Arabic RTL Support", "kind": "choice", "choices": ["auto", "on", "off"], "help": "Shape Arabic text/comments automatically with XeTeX/LuaTeX/Tectonic."},
            {"section": "typography", "key": "arabic_font", "label": "Arabic Font Override", "kind": "str", "help": "Optional Arabic OpenType font name (blank uses bundled Noto Sans Arabic)."},
            {"section": "typography", "key": "font_size", "label": "Base Font Size", "kind": "choice", "choices": FONT_SIZE_CHOICES, "help": "Base document text size."},
            {"section": "typography", "key": "code_font_size", "label": "Code Font Size", "kind": "choice", "choices": ["tiny", "scriptsize", "footnotesize", "small", "normalsize"], "help": "LaTeX size command for code listings."},
            {"section": "typography", "key": "line_spacing", "label": "Line Spacing", "kind": "float", "min": 0.75, "max": 2.0, "help": "Line spread multiplier (e.g. 0.95, 1.0, 1.15)."},
            {"section": "typography", "key": "paragraph_indent", "label": "Paragraph Indent", "kind": "str", "help": "First-line indent (e.g. 0pt, 1em)."},
            {"section": "typography", "key": "paragraph_skip", "label": "Paragraph Spacing", "kind": "str", "help": "Vertical space between paragraphs."},
            {"section": "typography", "key": "enable_microtype", "label": "Enable Microtype", "kind": "bool", "help": "Optical margin & spacing refinement when available."},
            {"section": "typography", "key": "hyperlink_color", "label": "Hyperlink Color", "kind": "color", "help": "Color of TOC & URL hyperlinks."},
        ],
    },
    {
        "id": "sections",
        "title": "Sections",
        "fields": [
            {"section": "sections", "key": "section_numbering", "label": "Numbered Sections", "kind": "bool", "help": "Show hierarchical numbers (1., 1.1., ...)."},
            {"section": "sections", "key": "secnum_depth", "label": "Numbering Depth", "kind": "int", "min": 0, "max": 5, "help": "Deepest section level numbered."},
            {"section": "sections", "key": "heading_style", "label": "Heading Style", "kind": "choice", "choices": ["Bold", "Italic", "Small Caps", "Normal", "Uppercase Bold", "Underlined Bold", "Shaded Banner"], "help": "Visual formatting for section titles."},
            {"section": "sections", "key": "heading_color", "label": "Heading Color", "kind": "color", "help": "Hex color of section headings."},
            {"section": "sections", "key": "heading_rule_below", "label": "Rule Below Sections", "kind": "bool", "help": "Draw hairline rule beneath top-level sections."},
            {"section": "sections", "key": "section_break_mode", "label": "Top Section Break", "kind": "choice", "choices": ["none", "column_break", "page_break"], "help": "Insert break before each top-level folder section."},
            {"section": "sections", "key": "section_size_scale", "label": "Heading Size Scale", "kind": "choice", "choices": ["compact", "normal", "large"], "help": "Relative scale of section/subsection titles."},
            {"section": "sections", "key": "section_space_before", "label": "Section Space Before", "kind": "str", "help": "Vertical space before \\section."},
            {"section": "sections", "key": "section_space_after", "label": "Section Space After", "kind": "str", "help": "Vertical space after \\section."},
            {"section": "sections", "key": "subsection_space_before", "label": "Subsec Space Before", "kind": "str", "help": "Vertical space before \\subsection."},
            {"section": "sections", "key": "subsection_space_after", "label": "Subsec Space After", "kind": "str", "help": "Vertical space after \\subsection."},
            {"section": "sections", "key": "subsubsection_space_before", "label": "Subsubsec Before", "kind": "str", "help": "Vertical space before \\subsubsection."},
            {"section": "sections", "key": "subsubsection_space_after", "label": "Subsubsec After", "kind": "str", "help": "Vertical space after \\subsubsection."},
            {"section": "sections", "key": "deduplicate_parent_heading", "label": "Deduplicate Same-Name Heading", "kind": "bool", "help": "Skip redundant heading when file matches folder name."},
        ],
    },
    {
        "id": "header_footer",
        "title": "Header/Footer",
        "fields": [
            {"section": "header_footer", "key": "show_header", "label": "Show Header", "kind": "bool", "help": "Enable running page header."},
            {"section": "header_footer", "key": "show_footer", "label": "Show Footer", "kind": "bool", "help": "Enable running page footer."},
            {"section": "header_footer", "key": "page_number_location", "label": "Header/Footer Mode", "kind": "choice", "choices": ["Bottom Center", "Bottom Right", "Bottom Left", "Top Center", "Top Right", "Top Left", "Header Right (Page X of Y)", "Custom Templates", "None"], "help": "Quick page-number preset or Custom Templates."},
            {"section": "header_footer", "key": "header_left", "label": "Header Left", "kind": "str", "help": "Tokens: {title} {team} {institution} {authors} {section} {page} {total_pages} {date}"},
            {"section": "header_footer", "key": "header_center", "label": "Header Center", "kind": "str", "help": "Supports template tokens."},
            {"section": "header_footer", "key": "header_right", "label": "Header Right", "kind": "str", "help": "Supports template tokens."},
            {"section": "header_footer", "key": "footer_left", "label": "Footer Left", "kind": "str", "help": "Supports template tokens."},
            {"section": "header_footer", "key": "footer_center", "label": "Footer Center", "kind": "str", "help": "Supports template tokens."},
            {"section": "header_footer", "key": "footer_right", "label": "Footer Right", "kind": "str", "help": "Supports template tokens."},
            {"section": "header_footer", "key": "header_rule_width", "label": "Header Rule Width", "kind": "str", "help": "Line thickness under header (e.g. 0pt, 0.4pt)."},
            {"section": "header_footer", "key": "footer_rule_width", "label": "Footer Rule Width", "kind": "str", "help": "Line thickness above footer (e.g. 0pt, 0.4pt)."},
            {"section": "header_footer", "key": "header_footer_color", "label": "Header/Footer Color", "kind": "color", "help": "Hex color of running header/footer text."},
        ],
    },
    {
        "id": "code",
        "title": "Code & Hash",
        "fields": [
            {"section": "code", "key": "code_container", "label": "Code Container", "kind": "choice", "choices": ["tcolorbox", "listings_plain"], "help": "Framed tcolorbox or compact listings block."},
            {"section": "code", "key": "code_style", "label": "Syntax & Box Theme", "kind": "choice", "choices": list(CODE_THEME_PALETTES.keys()) + ["Custom Colors"], "help": "Selecting a theme updates the colors below."},
            {"section": "code", "key": "code_bg_color", "label": "Background Color", "kind": "color", "help": "Code block background hex."},
            {"section": "code", "key": "code_border_color", "label": "Border Color", "kind": "color", "help": "Frame rule hex color."},
            {"section": "code", "key": "code_title_bg_color", "label": "Title Bar Bg", "kind": "color", "help": "Title bar fill hex color."},
            {"section": "code", "key": "code_title_fg_color", "label": "Title Bar Text", "kind": "color", "help": "Title bar text hex color."},
            {"section": "code", "key": "keyword_color", "label": "Keyword Color", "kind": "color", "help": "Syntax color for language keywords."},
            {"section": "code", "key": "type_color", "label": "Type Color", "kind": "color", "help": "Syntax color for primitives/types."},
            {"section": "code", "key": "comment_color", "label": "Comment Color", "kind": "color", "help": "Syntax color for comments."},
            {"section": "code", "key": "string_color", "label": "String Color", "kind": "color", "help": "Syntax color for string literals."},
            {"section": "code", "key": "number_color", "label": "Number Color", "kind": "color", "help": "Syntax color for numeric literals."},
            {"section": "code", "key": "identifier_color", "label": "Identifier Color", "kind": "color", "help": "Base text color inside code blocks."},
            {"section": "code", "key": "box_border_width", "label": "Border Width", "kind": "str", "help": "Frame line thickness (e.g. 0.5pt)."},
            {"section": "code", "key": "box_corner_radius", "label": "Corner Radius", "kind": "str", "help": "tcolorbox arc radius (e.g. 0mm, 1mm)."},
            {"section": "code", "key": "box_padding_left", "label": "Pad Left", "kind": "str", "help": "Inner left padding."},
            {"section": "code", "key": "box_padding_right", "label": "Pad Right", "kind": "str", "help": "Inner right padding."},
            {"section": "code", "key": "box_padding_top", "label": "Pad Top", "kind": "str", "help": "Inner top padding."},
            {"section": "code", "key": "box_padding_bottom", "label": "Pad Bottom", "kind": "str", "help": "Inner bottom padding."},
            {"section": "code", "key": "aboveskip", "label": "Space Above Code", "kind": "str", "help": "Vertical space before code listing."},
            {"section": "code", "key": "belowskip", "label": "Space Below Code", "kind": "str", "help": "Vertical space after code listing."},
            {"section": "code", "key": "show_code_filename", "label": "Show Filename", "kind": "bool", "help": "Include filename in listing title bar."},
            {"section": "code", "key": "show_code_hash", "label": "KACTL Hash Badge", "kind": "bool", "help": "Append 6-char whitespace/comment-invariant MD5 hash."},
            {"section": "code", "key": "show_line_count", "label": "Show Line Count", "kind": "bool", "help": "Append line count badge to code header."},
            {"section": "code", "key": "show_line_numbers", "label": "Line Numbers", "kind": "choice", "choices": ["none", "left", "right"], "help": "Show line numbers in listings."},
            {"section": "code", "key": "line_number_step", "label": "Line Number Step", "kind": "int", "min": 1, "max": 20, "help": "Print every N-th line number."},
            {"section": "code", "key": "tab_size", "label": "Tab Size", "kind": "int", "min": 1, "max": 8, "help": "Spaces per tab character."},
            {"section": "code", "key": "break_lines", "label": "Wrap Long Lines", "kind": "bool", "help": "Wrap lines exceeding column width."},
            {"section": "code", "key": "break_at_whitespace", "label": "Wrap At Whitespace", "kind": "bool", "help": "Prefer breaking wrapped lines at spaces."},
            {"section": "code", "key": "strip_pragma_once", "label": "Strip #pragma once", "kind": "bool", "help": "Omit #pragma once lines in build copy."},
            {"section": "code", "key": "strip_includes", "label": "Strip #include Lines", "kind": "bool", "help": "Omit #include lines in build copy."},
            {"section": "code", "key": "strip_comments", "label": "Strip Comments", "kind": "bool", "help": "Remove comments from code in build copy."},
        ],
    },
    {
        "id": "content",
        "title": "Content & Hooks",
        "fields": [
            {"section": "content", "key": "md_shift_headings", "label": "Shift MD Headings", "kind": "bool", "help": "Shift Markdown headings under folder hierarchy."},
            {"section": "content", "key": "md_strip_heading_numbers", "label": "Strip MD Numbers", "kind": "bool", "help": "Remove manual numeric prefixes in MD headings."},
            {"section": "content", "key": "md_convert_svg", "label": "Convert Inline SVGs", "kind": "bool", "help": "Render <svg> blocks to PDF vectors via rsvg-convert."},
            {"section": "content", "key": "md_image_max_width", "label": "Max Image Width", "kind": "str", "help": "LaTeX width cap for embedded graphics."},
            {"section": "content", "key": "custom_preamble_tex", "label": "Custom Preamble TeX", "kind": "multiline", "help": "Raw LaTeX injected at end of preamble (macros/packages)."},
            {"section": "content", "key": "custom_before_body_tex", "label": "Before Body TeX", "kind": "multiline", "help": "Raw LaTeX injected right before first content section."},
            {"section": "content", "key": "custom_after_body_tex", "label": "After Body TeX", "kind": "multiline", "help": "Raw LaTeX injected right before \\end{document}."},
        ],
    },
]


def _make_presets() -> Dict[str, Dict[str, Any]]:
    default_p = BuildProfile()

    icpc_wf = BuildProfile()
    icpc_wf.project.split_documents = "no"
    icpc_wf.cover.include_cover_page = False
    icpc_wf.cover.compact_title_banner = True
    icpc_wf.cover.cover_title = "ICPC Team Reference Document"
    icpc_wf.cover.cover_subtitle = "25-Page Contest Notebook"
    icpc_wf.toc.toc_columns = 2
    icpc_wf.toc.toc_depth = 2
    icpc_wf.toc.toc_new_page_after = False
    icpc_wf.page.page_format = "a4paper"
    icpc_wf.page.orientation = "landscape"
    icpc_wf.page.use_individual_margins = True
    icpc_wf.page.margin_top = "0.8cm"
    icpc_wf.page.margin_bottom = "0.7cm"
    icpc_wf.page.margin_left = "1.0cm"
    icpc_wf.page.margin_right = "0.6cm"
    icpc_wf.page.head_height = "12pt"
    icpc_wf.page.head_sep = "8pt"
    icpc_wf.page.foot_skip = "12pt"
    icpc_wf.page.columns = 3
    icpc_wf.page.column_sep = "0.35cm"
    icpc_wf.page.column_sep_rule = "0.4pt"
    icpc_wf.page.page_budget_limit = 25
    icpc_wf.typography.font_size = "7pt"
    icpc_wf.typography.code_font_size = "scriptsize"
    icpc_wf.typography.line_spacing = 0.94
    icpc_wf.typography.paragraph_skip = "1.5pt"
    icpc_wf.sections.section_size_scale = "compact"
    icpc_wf.sections.heading_rule_below = True
    icpc_wf.sections.section_space_before = "1.4ex"
    icpc_wf.sections.section_space_after = "0.5ex"
    icpc_wf.sections.subsection_space_before = "1.0ex"
    icpc_wf.sections.subsection_space_after = "0.3ex"
    icpc_wf.header_footer.page_number_location = "Custom Templates"
    icpc_wf.header_footer.header_left = "{title}"
    icpc_wf.header_footer.header_center = "{team}"
    icpc_wf.header_footer.header_right = "Page {page} of {total_pages}"
    icpc_wf.header_footer.header_rule_width = "0.4pt"
    icpc_wf.code.code_style = "Black Border (No Background)"
    icpc_wf.code.apply_theme if False else icpc_wf.apply_code_theme("Black Border (No Background)")
    icpc_wf.code.box_corner_radius = "0mm"
    icpc_wf.code.box_padding_left = "0.8mm"
    icpc_wf.code.box_padding_right = "0.8mm"
    icpc_wf.code.box_padding_top = "0.6mm"
    icpc_wf.code.box_padding_bottom = "0.6mm"
    icpc_wf.code.aboveskip = "0.4em"
    icpc_wf.code.belowskip = "0.4em"
    icpc_wf.code.show_code_hash = True
    icpc_wf.code.show_line_count = True
    icpc_wf.code.strip_pragma_once = True

    classic_kactl = copy.deepcopy(icpc_wf)
    classic_kactl.typography.font_family = "Computer Modern Sans"
    classic_kactl.typography.font_size = "8pt"
    classic_kactl.sections.heading_style = "Shaded Banner"
    classic_kactl.sections.heading_color = "#1E293B"
    classic_kactl.code.code_style = "GitHub Light"
    classic_kactl.apply_code_theme("GitHub Light")
    classic_kactl.code.show_line_numbers = "left"
    classic_kactl.code.line_number_step = 5
    classic_kactl.toc.include_file_summary_table = True

    study_handbook = BuildProfile()
    study_handbook.project.split_documents = "no"
    study_handbook.page.orientation = "portrait"
    study_handbook.page.columns = 1
    study_handbook.page.margin = "2.0cm"
    study_handbook.typography.font_family = "Palatino"
    study_handbook.typography.font_size = "11pt"
    study_handbook.typography.code_font_size = "small"
    study_handbook.typography.line_spacing = 1.15
    study_handbook.typography.paragraph_skip = "5pt"
    study_handbook.sections.heading_style = "Small Caps"
    study_handbook.sections.heading_rule_below = True
    study_handbook.code.code_style = "Solarized Light"
    study_handbook.apply_code_theme("Solarized Light")
    study_handbook.code.show_line_numbers = "left"
    study_handbook.code.show_code_hash = False

    ink_saver = BuildProfile()
    ink_saver.page.columns = 2
    ink_saver.page.margin = "1.0cm"
    ink_saver.page.column_sep_rule = "0.3pt"
    ink_saver.page.column_sep_rule_color = "#000000"
    ink_saver.typography.font_size = "9pt"
    ink_saver.typography.hyperlink_color = "#000000"
    ink_saver.sections.heading_color = "#000000"
    ink_saver.header_footer.header_footer_color = "#000000"
    ink_saver.code.code_style = "Monochrome Crisp"
    ink_saver.apply_code_theme("Monochrome Crisp")
    ink_saver.code.box_corner_radius = "0mm"

    return {
        "default": {
            "name": "Balanced 2-Col TRD",
            "description": "Default 2-column portrait A4 notebook with cover page, TOC, and syntax highlighting.",
            "profile": default_p,
        },
        "icpc_world_finals": {
            "name": "ICPC World Finals (25p)",
            "description": "Dense 3-col landscape A4, 7pt typography, compact margins, KACTL hashes, Page X of Y header.",
            "profile": icpc_wf,
        },
        "classic_kactl": {
            "name": "Classic KACTL Studio",
            "description": "3-col landscape sans-serif layout with shaded section banners, file inventory table, and line numbers.",
            "profile": classic_kactl,
        },
        "study_handbook": {
            "name": "Study Handbook (1-Col)",
            "description": "1-column 11pt Palatino handbook with generous margins and Solarized code frames.",
            "profile": study_handbook,
        },
        "print_ink_saver": {
            "name": "Print Ink Saver",
            "description": "High-contrast monochrome layout with zero background fills for crisp laser printing.",
            "profile": ink_saver,
        },
    }


BUILTIN_PRESETS: Dict[str, Dict[str, Any]] = _make_presets()


def get_preset_profile(name: str) -> BuildProfile:
    if name not in BUILTIN_PRESETS:
        available = ", ".join(BUILTIN_PRESETS.keys())
        raise ValueError(f"Unknown preset '{name}'. Available presets: {available}")
    return BUILTIN_PRESETS[name]["profile"].clone()
