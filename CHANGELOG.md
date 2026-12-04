# Changelog

All notable changes to **CP2PDF** are documented in this file.

## [2.0.0] - 2026-12-04

### Added
- **9-Category Customization Engine (`cp2pdf/core/profile.py`)**: Unified `BuildProfile` schema and `PROFILE_SCHEMA` covering Project, Cover, TOC, Page & Grid, Typography, Sections, Headers/Footers, Code & KACTL Hashing, and Content & LaTeX Hooks, plus `ItemOverride` per-file/folder metadata and JSON profile import/export.
- **5 Built-in Presets**: `default`, `icpc_world_finals`, `classic_kactl`, `study_handbook`, and `print_ink_saver`.
- **KACTL Verification & Preprocessing (`cp2pdf/core/code_processor.py`)**: Whitespace- and comment-invariant 6-character MD5 verification hashes, line counts, and non-destructive `#pragma once` / `#include` / comment stripping.
- **Headless CLI & 9-Tab Curses TUI (`cp2pdf/main.py`, `cp2pdf/ui/`)**: `tui`, `gui`, `web`, `build`, and `presets` subcommands; scrollable 9-tab TUI customizer with preset picker, JSON save/load, inline/multiline hook editors, live tree search, item reordering, and per-item override modal.
- **Native PyQt5 Desktop Studio (`cp2pdf/gui/`)**: 3-pane workbench with searchable tri-state file tree, inline source & override editor, 9-tab customizer, live `.tex` inspector, background `QThread` compilation, `pdftoppm` page viewer, 25-page budget badge, and Light/Dark themes.
- **Multi-User Web Studio & REST API (`cp2pdf/web/`)**: PEP 3333 WSGI server (`cp2pdf.web.wsgi:app`), SQLite WAL cross-worker persistence, `HttpOnly` session isolation, sliding-window rate limits, disk/concurrency quotas, HTTP/1.1 keep-alive, gzip, ETags, eager + batch page PNG rendering, native Vector PDF viewer, workspace switcher, and Docker/Render deployment configs.
- **Direct GitHub Repository Import (`cp2pdf/core/github_fetcher.py`)**: Import public GitHub URLs, `/tree/<branch>/<subdir>` links, or `owner/repo` shorthands across Web, CLI, TUI, and Desktop GUI with SSRF, zip-slip, and git flag-injection guards.
- **Standalone Multi-OS Binaries, Arch Linux Package & CI Workflows (`packaging/`, `.github/workflows/`)**: PyInstaller bundler (`packaging/build_binary.py`), native Arch Linux `PKGBUILD` + desktop launcher (`packaging/arch/`), and GitHub Actions workflows for automated testing (`ci.yml`) and Linux `x86_64`/`arm64`, Windows `x86_64`, macOS `arm64`, and Arch Linux `.pkg.tar.zst` releases (`release-binaries.yml`).
- **Environment-Configured Compile Timeouts (`cp2pdf/env.py`, `.env.example`)**: Local CLI/TUI/GUI builds run with unlimited timeouts by default while the Web Studio enforces a bounded `CP2PDF_WEB_COMPILE_TIMEOUT_SEC` limit.
- **Collapsible Tri-State Folder Selection**: File trees in both the Web Studio and PyQt5 Desktop GUI start with folders collapsed by default and support recursive tri-state folder checkboxes.
- **Documentation Suite**: `docs/USER_GUIDE.md`, `docs/CUSTOMIZATION_REFERENCE.md`, `docs/DEPLOYMENT.md`, `docs/API.md`, `docs/ARCHITECTURE.md`, and `docs/BINARY_RELEASES.md`.

### Fixed
- Markdown preprocessor no longer modifies `#` comments inside fenced code blocks, and SVG outputs use hash-unique filenames.
- Multi-column Pandoc tables and `\includepdf` documents compile cleanly inside `multicols*`.
- Balanced-brace heading deduplication prevents broken headings when Pandoc emits nested braces.
- Optional LaTeX packages and font metrics use `\IfFileExists` guards to prevent crashes on minimal TeX Live installations.

## [1.0.0] - Initial Release
- Initial curses TUI, directory scanner, Pandoc Markdown + SVG conversion, and `pdflatex` Team Reference Document generator.
