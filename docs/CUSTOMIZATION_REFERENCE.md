# Customization & Profile Reference

Every CP2PDF configuration is stored as a portable JSON document matching `BuildProfile` in [cp2pdf/core/profile.py](../cp2pdf/core/profile.py).

---

## Built-in Presets

| Preset Key | Summary |
|---|---|
| `default` | 2-column portrait A4, 10pt Computer Modern, cover page + TOC, GitHub Light code blocks |
| `icpc_world_finals` | 3-column landscape A4, 7pt base / `scriptsize` code, compact asymmetric margins (`1.0cm` left), `0.4pt` column rule, compact top banner + 2-col TOC, KACTL hashes + line counts, `Page X of Y` header, `#pragma once` stripped |
| `classic_kactl` | 3-column landscape sans-serif (`Computer Modern Sans`), 8pt, shaded section banners, File Inventory Summary table, line numbers every 5 lines |
| `study_handbook` | 1-column portrait A4, 11pt Palatino, generous `2.0cm` margins, Small Caps headings, Solarized Light code blocks |
| `print_ink_saver` | 2-column portrait A4, 9pt, pure monochrome `#000000` rules, zero gray fills for crisp laser printing |

---

## Category Reference

### 1. `project`
- `target_dir`, `output_dir`, `output_basename`
- `output_format`: `both` | `pdf` | `tex`
- `split_documents`: `no` | `docs_and_code` | `per_top_folder`
- `latex_engine`: `pdflatex` | `xelatex` | `lualatex` | `tectonic` (automatically upgrades to a Unicode engine when Arabic text is detected)
- `compile_passes`: `1–5` (early convergence stops automatically when `.aux`/`.toc`/`.out` stabilize)
- `sort_order`: `dirs_first_alpha` | `alpha` | `extension` | `custom`
- `supported_extensions`: default `.cpp, .cc, .cxx, .c, .h, .hpp, .py, .java, .rs, .go, .js, .ts, .sh, .txt, .md, .tex, .pdf`
- `exclude_names`: folders/files skipped during scan

### 2. `cover`
- `include_cover_page`, `compact_title_banner` (inline top banner when cover page is off)
- `cover_title`, `cover_subtitle`, `team_name`, `authors`, `institution`, `cover_date` (`\today` or literal)
- `logo_path`, `cover_alignment` (`center` | `left` | `right`), `cover_top_offset`, `cover_title_rule`, `cover_accent_color`, `cover_footer_note`

### 3. `toc`
- `include_toc`, `toc_title`, `toc_depth` (`1–5`), `toc_columns` (`1–3`), `toc_new_page_after`
- `include_file_summary_table`: emits an inventory table listing every file, line count, and KACTL hash

### 4. `page`
- `page_format`: `a4paper` | `letterpaper` | `b5paper` | `a5paper` | `legalpaper` | `executivepaper` | `custom`
- `custom_page_width`, `custom_page_height`, `orientation` (`portrait` | `landscape`)
- `use_individual_margins`, `margin`, `margin_top`, `margin_bottom`, `margin_left`, `margin_right`
- `head_height`, `head_sep`, `foot_skip`
- `columns` (`1–4`), `column_sep`, `column_sep_rule`, `column_sep_rule_color`, `column_balance`, `page_budget_limit`

### 5. `typography`
- `font_family`: `Computer Modern (Default)`, `Computer Modern Sans`, `Times`, `Palatino`, `Charter`, `Bookman`, `New Century`, `Utopia`, `Helvetica (Sans)`, `Libertinus`, `Custom System Font (XeLaTeX/LuaLaTeX)`
- `mono_font_family`, `custom_main_font`, `custom_mono_font`
- `arabic_support`: `auto` | `on` | `off` (`auto` enables RTL shaping across headings, TOC, Markdown, code comments, and filenames whenever Arabic text is detected)
- `arabic_font`: optional OpenType Arabic font name (blank uses the bundled Noto Sans Arabic Regular/Bold fonts)
- `font_size` (`6pt`–`40pt`), `code_font_size` (`tiny` | `scriptsize` | `footnotesize` | `small` | `normalsize`)
- `line_spacing`, `paragraph_indent`, `paragraph_skip`, `enable_microtype`, `hyperlink_color`

### 6. `sections`
- `section_numbering`, `secnum_depth` (`0–5`)
- `heading_style`: `Bold` | `Italic` | `Small Caps` | `Normal` | `Uppercase Bold` | `Underlined Bold` | `Shaded Banner`
- `heading_color`, `heading_rule_below`, `section_break_mode` (`none` | `column_break` | `page_break`), `section_size_scale` (`compact` | `normal` | `large`)
- `section_space_before`, `section_space_after`, `subsection_space_before`, `subsection_space_after`, `subsubsection_space_before`, `subsubsection_space_after`
- `deduplicate_parent_heading`: skips redundant child heading when filename matches its parent folder

### 7. `header_footer`
- `show_header`, `show_footer`, `page_number_location` (`Bottom Center`, `Bottom Right`, `Bottom Left`, `Top Center`, `Top Right`, `Top Left`, `Header Right (Page X of Y)`, `Custom Templates`, `None`)
- `header_left`, `header_center`, `header_right`, `footer_left`, `footer_center`, `footer_right`
- **Supported Template Tokens**: `{title}`, `{team}`, `{institution}`, `{authors}`, `{section}`, `{page}`, `{total_pages}`, `{date}`
- `header_rule_width`, `footer_rule_width`, `header_footer_color`

### 8. `code`
- `code_container`: `tcolorbox` | `listings_plain`
- `code_style`: `GitHub Light` | `Black Border (No Background)` | `Light Gray Background` | `Solarized Light` | `Monokai Print` | `Nord Frost` | `Monochrome Crisp` | `Custom Colors`
- Color hexes: `code_bg_color`, `code_border_color`, `code_title_bg_color`, `code_title_fg_color`, `keyword_color`, `type_color`, `comment_color`, `string_color`, `number_color`, `identifier_color`
- Geometry: `box_border_width`, `box_corner_radius`, `box_padding_left/right/top/bottom`, `aboveskip`, `belowskip`
- Metadata & Stripping: `show_code_filename`, `show_code_hash` (6-char whitespace/comment-invariant MD5), `show_line_count`, `show_line_numbers` (`none`/`left`/`right`), `line_number_step`, `tab_size`, `break_lines`, `break_at_whitespace`, `strip_pragma_once`, `strip_includes`, `strip_comments`

### 9. `content`
- `md_shift_headings`, `md_strip_heading_numbers`, `md_convert_svg`, `md_image_max_width`
- `custom_preamble_tex`, `custom_before_body_tex`, `custom_after_body_tex`

---

## Per-Item Overrides (`item_overrides`)
Keyed by relative POSIX path (e.g. `"Graphs/dijkstra.cpp"`):
```json
{
  "item_overrides": {
    "Graphs/dijkstra.cpp": {
      "title": "Dijkstra Shortest Paths",
      "complexity": "O((V+E) log V)",
      "language": "C++",
      "notes_before": "Requires non-negative edge weights.",
      "page_break_before": false,
      "column_break_before": true,
      "order_index": 0
    }
  }
}
```
