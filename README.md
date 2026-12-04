# CP2PDF v2.0 — Competitive Programming Team Reference Document Studio

[![CI](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/ci.yml/badge.svg)](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/ci.yml)
[![Release Binaries](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/release-binaries.yml/badge.svg)](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/release-binaries.yml)

> **Live Web Studio**: [Launch CP2PDF Online](https://your-cp2pdf-host.example.com) *(deploy with `render.yaml` / `Dockerfile` and replace this URL with your live host link)*

**CP2PDF v2.0** converts Competitive Programming repositories (`C++`, `C`, `Python`, `Java`, `Rust`, `Go`, `Markdown`, inline `<svg>`, `LaTeX`, and external `PDF` formula sheets) into a compact, syntax-highlighted, contest-ready LaTeX Team Reference Document (TRD).

It runs across **four synchronized interfaces** backed by one shared profile schema:

1. **Multi-User Web Studio & REST API** (`cp2pdf web` / `cp2pdf.web.wsgi:app`)
2. **Native PyQt5 Desktop Studio GUI** (`cp2pdf gui` / `cp2pdf-gui`)
3. **Extended 9-Tab Terminal UI** (`cp2pdf` / `cp2pdf tui`)
4. **Headless Scriptable CLI** (`cp2pdf build`, `cp2pdf presets`)

```mermaid
flowchart LR
    GH["GitHub Repo URL / Local Folder / .zip"] --> Core["Core Engine (BuildProfile + Scanner + Pandoc + SVG + KACTL Hash + TeX Builder)"]
    Core --> PDF["Compiled PDF + master.tex"]
    CLI["CLI (cp2pdf build)"] --> Core
    TUI["9-Tab Curses TUI"] --> Core
    GUI["PyQt5 Desktop Studio"] --> Core
    WEB["Multi-User WSGI Web Studio (SQLite WAL + Session Isolation)"] --> Core
```

---

## Key Capabilities

- **9 Customization Categories (~95 Options)**:
  - **Project**: `pdflatex` / `xelatex` / `lualatex`, compile passes, sorting (`dirs_first_alpha`, `alpha`, `extension`, `custom`), file extensions, exclusions, single / `docs_and_code` / `per_top_folder` splitting.
  - **Cover Page**: Dedicated cover page or compact top banner, title, subtitle, team, authors, institution, logo image, alignment, top offset, accent color & rule, footer note.
  - **Table of Contents**: Toggle, custom title, depth (`1–5`), multi-column TOC (`1–3`), page break toggle, optional File Inventory Summary Table (lines + KACTL hashes).
  - **Page & Grid**: `a4paper`, `letterpaper`, `b5paper`, `a5paper`, `legalpaper`, `executivepaper`, or custom width/height; portrait/landscape; uniform or individual margins; `1–4` columns with divider rule & color; column balancing; 25-page ICPC budget tracker.
  - **Typography**: Computer Modern, Sans, Times, Palatino, Charter, Bookman, New Century, Utopia, Libertinus, or custom system fonts via `fontspec`; monospace fonts; `6pt–40pt` base size; line spacing; paragraph indent/skip; `microtype`; link colors.
  - **Sections**: Hierarchical numbering depth, 7 heading styles (`Bold`, `Italic`, `Small Caps`, `Normal`, `Uppercase Bold`, `Underlined Bold`, `Shaded Banner`), rule below sections, section break mode (`none`, `column_break`, `page_break`), custom before/after spacing, parent-folder deduplication.
  - **Headers & Footers**: Quick positions plus **Custom Templates** using `{title}`, `{team}`, `{institution}`, `{authors}`, `{section}`, `{page}`, `{total_pages}`, `{date}` and rule widths.
  - **Code & KACTL Hashing**: `tcolorbox` or plain `listings`, 7 syntax/frame themes + custom RGB hex colors, border radius/width, paddings, line numbers, tab size, line wrap, 6-char KACTL verification hashes, line counts, and non-destructive `#pragma once` / `#include` / comment stripping.
  - **Content & LaTeX Hooks**: Fence-safe Markdown heading shifting & cleanup, inline `<svg>` → PDF vector conversion, image width cap, and raw LaTeX `preamble` / `before_body` / `after_body` hooks.
- **Per-Item Overrides & Custom Order**: Custom display title, complexity badge (`O(N log N)`), language override, pre-file notes, page/column break before, and sibling ordering.
- **Direct GitHub Repository Import**: Import any `https://github.com/owner/repo`, `/tree/<branch>/<subdir>`, or `owner/repo` shorthand across Web, CLI, TUI, and Desktop GUI.
- **Multi-User Production Web Backend**: Cross-worker SQLite WAL persistence, `HttpOnly` session isolation, sliding-window rate limits, per-user concurrency/disk quotas, gzip + HTTP/1.1 keep-alive, `.aux` incremental caching, and both **Sheet View** and **Native Vector PDF** preview.

---

## Installation

### Option 1: Standalone Binaries (No Python Setup Required)
Download prebuilt executables for **Linux (`x86_64`, `arm64`)**, **Windows (`x86_64`)**, and **macOS (`arm64`)** from the [GitHub Releases](https://github.com/Ahmed-Salamaa/cp2pdf/releases) page. See [docs/BINARY_RELEASES.md](docs/BINARY_RELEASES.md).

### Option 2: Arch Linux (`pacman` / `makepkg`)
Install the prebuilt Arch package from [GitHub Releases](https://github.com/Ahmed-Salamaa/cp2pdf/releases), or build it directly from this repository:

```bash
# Install downloaded release package (pulls TeX Live, Pandoc, librsvg, Poppler, PyQt5 automatically)
sudo pacman -U cp2pdf-2.0.0-1-any.pkg.tar.zst

# Or build & install locally on Arch / Omarchy / Manjaro / EndeavourOS
bash packaging/arch/build_arch_pkg.sh
sudo pacman -U dist/cp2pdf-*.pkg.tar.*
```

Ready-to-publish AUR metadata (`PKGBUILD` + `.SRCINFO`) is also included under [packaging/aur/cp2pdf](packaging/aur/cp2pdf) and [packaging/aur/cp2pdf-git](packaging/aur/cp2pdf-git).

This installs `/usr/bin/cp2pdf`, `/usr/bin/cp2pdf-gui`, `/usr/bin/cp2pdf-web`, and the **CP2PDF Studio** desktop launcher (`cp2pdf.desktop`).

### Option 3: Install from Source / `pip`
```bash
git clone https://github.com/Ahmed-Salamaa/cp2pdf.git
cd cp2pdf

# Core CLI + TUI + Web Studio (zero external Python dependencies on Linux/macOS)
pip install .

# Optional: include PyQt5 Desktop GUI and Gunicorn production server
pip install ".[gui,web]"
```

### System Prerequisites for PDF Compilation
- **TeX Live / MiKTeX** (`pdflatex`, optionally `xelatex` / `lualatex`)
- **Pandoc** (`pandoc`) for `.md` notes
- **librsvg** (`rsvg-convert`) for inline `<svg>` vector diagrams
- **Poppler** (`pdftoppm`, `pdfinfo`) for live page previews in GUI and Web Studio

---

## Quick Start

```bash
# 1. Extended 9-Tab Terminal UI
python3 run.py samples/sample_repo

# 2. Native PyQt5 Desktop Studio GUI
python3 run.py gui samples/sample_repo

# 3. Multi-User Web Studio (local server)
python3 run.py web --host 127.0.0.1 --port 8000 --open

# 4. Headless CLI Build (local folder or direct GitHub repo URL)
python3 run.py build samples/sample_repo -o ./out --preset icpc_world_finals
python3 run.py build https://github.com/kth-competitive-programming/kactl/tree/main/content -o ./out --preset classic_kactl

# 5. Built-in Presets
python3 run.py presets
python3 run.py presets --export icpc_world_finals -o wf.profile.json
```

---

## Building Packages, Binaries & Running Tests

### 1. Build Native Arch Linux Package (`.pkg.tar.zst`)
On Arch Linux / Omarchy / Manjaro / EndeavourOS, ensure the Arch packaging tools are installed:

```bash
sudo pacman -S --needed base-devel python python-setuptools python-wheel
```

Then build and install the native Arch package directly from source:

```bash
# Build dist/cp2pdf-2.0.0-1-any.pkg.tar.zst (+ .sha256 checksum)
bash packaging/arch/build_arch_pkg.sh

# Optional: skip makepkg dependency checks if building without TeX Live installed yet
# MAKEPKG_FLAGS='-fd' bash packaging/arch/build_arch_pkg.sh

# Install system-wide (installs cp2pdf, cp2pdf-gui, cp2pdf-web, and CP2PDF Studio launcher)
sudo pacman -U dist/cp2pdf-*.pkg.tar.*

# Uninstall later
sudo pacman -R cp2pdf
```

See [packaging/arch/PKGBUILD](packaging/arch/PKGBUILD) and [docs/BINARY_RELEASES.md](docs/BINARY_RELEASES.md) for installed system paths.

### 2. Build Standalone Single-File Binary (Linux, Windows, macOS)
Package a self-contained single-file executable containing Python, PyQt5, TUI, and Web Studio static assets:

```bash
pip install ".[bundle]"
python3 packaging/build_binary.py

# Optional flags: custom output name or directory bundle (--onedir)
python3 packaging/build_binary.py --name cp2pdf-custom --onedir
```

Outputs are written to `dist/` alongside `<binary>.sha256` and smoke-tested automatically (`--help` and `presets`). External TeX Live, Pandoc, `rsvg-convert`, and `pdftoppm` binaries are invoked from `PATH` at compile time.

### 3. Environment Configuration (`.env`) & Running Tests
Local interfaces (`CLI`, `TUI`, `GUI`) run with unlimited compile timeouts by default, while the hosted Web Studio enforces bounded compile timeouts:

```bash
cp .env.example .env
# Edit .env to tune CP2PDF_LOCAL_COMPILE_TIMEOUT_SEC (0 = unlimited),
# CP2PDF_WEB_COMPILE_TIMEOUT_SEC (default 180), quotas, and CP2PDF_DATA_DIR

# Run the full automated unit & integration test suite
python3 -m unittest discover -s tests -v
```

### 4. Automated GitHub Releases (`v*` Tags)
Pushing any `v*` version tag triggers [.github/workflows/release-binaries.yml](.github/workflows/release-binaries.yml) to build Linux `x86_64`/`arm64`, Windows `x86_64`, macOS `arm64`, and the Arch Linux `.pkg.tar.zst` package with combined `SHA256SUMS.txt`:

```bash
git tag v2.0.0
git push origin v2.0.0
```

---

## Multi-User Hosting Quick Start

Deploy the Web Studio publicly for multiple concurrent teams using Docker or Gunicorn:

```bash
# Docker Compose
docker compose up --build

# Or Gunicorn directly with persistent SQLite + workspaces directory
CP2PDF_DATA_DIR=/var/lib/cp2pdf \
CP2PDF_TRUST_PROXY=1 \
gunicorn --bind 0.0.0.0:8000 --workers 2 --threads 4 --timeout 120 cp2pdf.web.wsgi:app
```

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for Render (`render.yaml`), Fly.io, Railway, and Nginx + `systemd` instructions.

---

## Documentation

| Guide | Covers |
|---|---|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Step-by-step usage for Web Studio, Desktop GUI, 9-Tab TUI, CLI, and GitHub import |
| [docs/CUSTOMIZATION_REFERENCE.md](docs/CUSTOMIZATION_REFERENCE.md) | All 9 categories, ~95 `BuildProfile` options, presets, tokens, KACTL hashes, and hooks |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Pipeline internals, 3-layer caching, frozen packaging, and multi-user SQLite WAL design |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Multi-user hosting, environment variables, quotas, security hardening, Docker/Render/VPS |
| [docs/API.md](docs/API.md) | Multi-user REST API endpoints, session cookies/headers, rate limits, and `curl` examples |
| [docs/BINARY_RELEASES.md](docs/BINARY_RELEASES.md) | Standalone PyInstaller binaries, Arch Linux PKGBUILD, and GitHub Actions release workflows |
| [CHANGELOG.md](CHANGELOG.md) | Release history and v2.0.0 changelog |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, testing (`python3 -m unittest discover -s tests -v`), and PR guidelines |
| [LICENSE](LICENSE) | MIT License |
