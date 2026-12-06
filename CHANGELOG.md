# Changelog

All notable changes to **CP2PDF** are documented in this file.

## [2.2.0] - 2026-12-07

### Added
- **Full Arabic RTL Support & Bundled Fonts (`cp2pdf/fonts/`, `cp2pdf/core/`)**: Bundled SIL OFL Noto Sans Arabic Regular/Bold fonts, added `typography.arabic_support` (`auto`/`on`/`off`) and `typography.arabic_font` profile/CLI options (`--arabic`, `--arabic-font`), automatic Unicode TeX engine upgrade (`xelatex`/`lualatex`/`tectonic`), and zero-conflict `\DeclareRobustCommand{\cpAr}` RTL shaping across cover pages, TOC, headings, headers/footers, Markdown, and source code comments (preserving KACTL hashes).
- **Zero-Download `-offline` Standalone Binaries (`packaging/prewarm_tectonic_cache.py`, `cp2pdf/core/tools.py`, `.github/workflows/release-binaries.yml`)**: Added `cp2pdf-linux-x86_64-offline`, `cp2pdf-windows-x86_64-offline.exe`, and `cp2pdf-macos-arm64-offline.zip` bundling a pre-warmed Tectonic LaTeX package cache (`tectonic_cache.tar.gz`) seeded automatically once on first build, plus `CP2PDF_TECTONIC_OFFLINE=1` (`--only-cached`) strict offline mode verified in CI for both English and Arabic templates.

## [2.1.1] - 2026-12-07

### Changed
- **Unlimited Default Timeouts & Larger Local Capacity**: Defaulted all compile, Pandoc, SVG, page-render, and GitHub import (`CP2PDF_GITHUB_TIMEOUT_SEC`) timeouts to `0` (unlimited) and increased default limits (`CP2PDF_MAX_UPLOAD_MB=128`, `CP2PDF_MAX_DISK_MB=4096`, `CP2PDF_MD_CACHE_MAX_MB=128`, 4x zip extraction safety cap, 2h stale-running job janitor threshold) so large 1,000+ file CP templates build cleanly locally. Added notes in `.env.example`, `README.md`, and `docs/DEPLOYMENT.md` recommending bounded timeout caps for public deployments.
- **`.env.example` Single Source of Truth**: `cp2pdf/env.py` (`load_dotenv`) now loads `.env.example` automatically as the base defaults file (`os.environ` > `.env` > `.env.example`). Deduplicated `Dockerfile`, `docker-compose.yml`, and `render.yaml`, updated `.dockerignore` to exclude local `.env`, and bundled `.env.example` in PyInstaller standalone binaries.

## [2.1.0] - 2026-12-06

### Added
- **Plug-and-Play `full` Standalone Binaries & Release Packaging**: Release workflows now publish both lite and `-full` builds (bundling Tectonic, Pandoc, `pypdfium2`, and `svglib`), zip macOS executables cleanly for Finder, combine checksums into `SHA256SUMS.txt`, and default zero-argument binary launches directly to the PyQt5 Desktop GUI (with a new **Sample** toolbar button and writable `~/CP2PDF_Output` default).
- **Development vs. Production Modes & Source-Attributed Diagnostics (`cp2pdf/env.py`, `cp2pdf/core/pdf_compiler.py`)**: Added `CP2PDF_ENV` (`--mode`, `--dev`, `--prod`), `\typeout{CP2PDF_FILE:...}` tracking, structured error context snippets, Pandoc/SVG diagnostics, and production path/traceback redaction.
- **Centralized Environment Config (`cp2pdf/env.py`, `.env.example`)**: Unified `AppSettings` (`load_settings()`) covering `CP2PDF_ENV`, `CP2PDF_DEFAULT_UI`, `CP2PDF_HOST`, `CP2PDF_PORT`, storage retention, cache bounds, rendering DPI, and TeX memory limits.
- **Browser-Saved Styles & Automatic Server Self-Cleaning (`cp2pdf/web/`)**: Web Studio stores theme, styles, and per-workspace profiles in browser `localStorage` and rescans files via stateless `POST /api/projects/<id>/scan`, while the server retains only uploaded workspace files and automatically prunes expired workspaces, superseded jobs, orphan directories, and Pandoc caches on a background janitor loop.
- **Real-Repo E2E Suite & Parallel CI Matrix (`tests/e2e_real_repos.py`, `.github/workflows/real-repos-e2e.yml`)**: Automated stress verification across `Ahmed-Salamaa/CP-Template` and `Ahmad-Faraj/CP-Template`.
- **Web Studio GitHub Navigation**: Added GitHub repository link to the Web Studio top bar and landing footer.

### Fixed
- **TUI Crash (`profile`)**: Added missing `nonlocal profile` declaration in `cp2pdf/ui/config_menu.py` so `cp2pdf` launches cleanly with no preconfiguration.
- **Large Real-Repo `pdflatex` Compatibility (`cp2pdf/core/unicode_utils.py`, `cp2pdf/core/tex_builder.py`, `cp2pdf/core/md_converter.py`)**: Sanitized UTF-8/emojis/control characters for `pdflatex` & `listings`, mapped non-ASCII filenames/display titles, added `\UndeclareTextCommand` `TS1` fallbacks when `lmodern` is missing, handled remote/missing Markdown image links, expanded TeX memory limits, and chunked >600-line multi-column `tcolorbox` listings.
- **Tectonic Auto-Fallback**: `cp2pdf/core/tools.py` & `tex_builder.py` automatically switch to `fontspec`/XeTeX preamble when bundled `tectonic` is used in `-full` binaries.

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
