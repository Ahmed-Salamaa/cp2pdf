# CP2PDF v2.1 Architecture

This document explains the internal design of CP2PDF across its shared core pipeline, caching layers, frozen binary packaging, and multi-user web architecture.

---

## 1. Core Typesetting Pipeline

All four interfaces (CLI, TUI, Desktop GUI, and Web Studio) construct a `BuildProfile` (`cp2pdf/core/profile.py`) and invoke `run_build_pipeline()` (`cp2pdf/core/pipeline.py`) or `generate_preview_tex_string()`:

1. **Discovery (`scanner.py`)**: Recursively scans `target_dir`, filtering by `supported_extensions` and `exclude_names`, applying `sort_order` (`dirs_first_alpha`, `alpha`, `extension`, or `custom` via `item_overrides[rel_path].order_index`), and honoring `selected_rel_paths`.
2. **Code Preprocessing (`code_processor.py`)**: Computes 6-character KACTL verification hashes (whitespace- and comment-invariant MD5; skips `cpp` subprocess if no `#define` exists and caches by content SHA-1) and optionally writes stripped copies (`#pragma once`, `#include`, comments) into a temporary build directory.
3. **Markdown & Vector Graphics (`md_converter.py`, `unicode_utils.py`)**: Strips control characters, splits Markdown around fenced code blocks so `#` comments inside fences are never modified, normalizes missing/remote Markdown images, converts inline `<svg>` diagrams to vector PDFs via `rsvg-convert` (or `svglib` fallback), invokes `pandoc` (`gfm` → `latex`), and sanitizes UTF-8/emojis for 8-bit `pdflatex` + `listings`.
4. **Master LaTeX Generation (`tex_builder.py`)**: Emits `master.tex` with `\typeout{CP2PDF_FILE:...}` diagnostic markers, cover page or compact banner, single/multi-column TOC, optional file inventory table, custom margins/grid/columns, templated `fancyhdr` headers/footers, custom hex colors, `tcolorbox`/`listings` blocks (chunking >600-line listings in multi-column mode), `TS1` font fallbacks when `lmodern` is absent, balanced-brace heading deduplication, `multicols`-safe `\includepdf` and `tabular` tables, and sanitized user LaTeX hooks.
5. **Compilation & Diagnostics (`pdf_compiler.py`)**: Executes `pdflatex` / `xelatex` / `lualatex` (or bundled `tectonic`) with `-interaction=nonstopmode -no-shell-escape`, expanded TeX memory (`CP2PDF_TEX_EXTRA_MEM`), per-pass timeouts (`CP2PDF_LOCAL_COMPILE_TIMEOUT_SEC` locally, `CP2PDF_WEB_COMPILE_TIMEOUT_SEC` on web), and source-attributed failure diagnostics.

---

## 2. Three-Layer Caching System

- **In-Process Hash Cache (`_HASH_CACHE`)**: Bounded LRU cache (`512` entries) keyed by `(sha1(code), ext)` prevents re-running `cpp` across previews and builds.
- **Persistent Fragment Cache (`cp2pdf_md_cache`)**: Keyed by SHA-256 of Markdown bytes + conversion flags. Cached SVG PDFs and Pandoc `.tex` fragments are written via PID/thread-unique temp files and committed atomically with `os.replace()` for multi-worker safety.
- **Incremental `.aux` Convergence Cache (`aux_cache_dir`)**: Seeds `.aux`, `.toc`, and `.out` from the previous build of a project, ignores volatile temp-dir `\@writefile{lol}` lines when hashing convergence state, stops immediately once Pass 1 (when seeded) or Pass 2 converges, and automatically cleans and retries Pass 1 if a stale cache breaks compilation.

---

## 3. Multi-User Web Backend (`cp2pdf/web/`)

- **Cross-Worker Persistence (`db.py`)**: Uses SQLite in `WAL` mode (`state.sqlite3`) with short-lived per-operation `contextlib.closing` connections so multiple Gunicorn worker processes share project metadata, job progress/artifacts, and sliding-window rate limits.
- **Session Ownership (`app.py`, `storage.py`)**: Every client is bound to an `HttpOnly; SameSite=Lax` `cp2pdf_sid` cookie (or `X-CP2PDF-Session` header). Only the SHA-256 `owner_hash` matching a project or job can access or mutate it (`403 Forbidden` otherwise).
- **Quotas, Rate Limiting & Auto-Cleanup**: Sliding-window build rate limits (`429 Too Many Requests` + `Retry-After`), per-user active build cap, per-user project cap, global LRU disk eviction, and a background janitor thread (`CP2PDF_CLEANUP_INTERVAL_SEC`) that prunes expired workspaces, superseded/expired jobs, orphan directories, and stale `cp2pdf_md_cache` fragments.
- **Transport & Preview Rendering**: HTTP/1.1 keep-alive (`_KeepAliveHandler`), gzip compression (`Accept-Encoding: gzip`), static `ETag` `304`, bounded `CP2PDF_PRERENDER_PAGES` PNG pre-rendering + on-demand page rendering (`pdftoppm` or `pypdfium2`), and `/api/jobs/<id>/inline/<pdf>` for native browser PDF viewing.

---

## 4. Standalone Frozen Binaries (`cp2pdf/resources.py`, `packaging/build_binary.py`)

When bundled with PyInstaller (`--onefile`), `sys._MEIPASS` holds the extracted `cp2pdf/web/static` and `samples/sample_repo` directories. `get_resource_path()` resolves bundled assets across source checkouts, system/Arch packages, `pip` installs, and frozen executables.
