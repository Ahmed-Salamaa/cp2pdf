# CP2PDF

[![CI](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/ci.yml/badge.svg)](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/ci.yml)
[![Release Binaries](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/release-binaries.yml/badge.svg)](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/release-binaries.yml)
[![Real-Repo E2E Matrix](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/real-repos-e2e.yml/badge.svg)](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/real-repos-e2e.yml)

> **Online Web Studio:** https://cp2pdf.com *(coming soon — run locally with `cp2pdf web` or Docker in the meantime)*
> **GitHub:** https://github.com/Ahmed-Salamaa/cp2pdf

Turn a folder of competitive programming code and notes into a single PDF team reference document.

It reads C++, C, Python, Java, Rust, Go, Markdown, inline SVG, LaTeX and PDF files (including Arabic RTL text, code comments, Markdown, and headings via bundled Noto Sans Arabic fonts), then builds a syntax-highlighted LaTeX document with a table of contents, KACTL verification hashes, and page budget tracking.

Use it from the **terminal UI**, **desktop app**, **web app**, or **CLI** — all backed by the same JSON profile.

## Screenshots

| Web app | Web studio | Terminal UI |
|:---:|:---:|:---:|
| <img src="docs/screenshots/web-home.png" alt="Web app home" width="300"> | <img src="docs/screenshots/web-studio.png" alt="Web studio" width="300"> | <img src="docs/screenshots/tui-studio.png" alt="Terminal UI" width="300"> |
| **Desktop app (Light)** | **Desktop app (Dark + PDF)** | **Live `.tex` + Classic KACTL** |
| <img src="docs/screenshots/desktop-gui.png" alt="Desktop app" width="300"> | <img src="docs/screenshots/desktop-gui-dark.png" alt="Desktop app dark mode" width="300"> | <img src="docs/screenshots/desktop-gui-live-tex.png" alt="Desktop app Live LaTeX" width="300"> |

**Sample output:** [samples/CP_Template_Sample.pdf](samples/CP_Template_Sample.pdf)

## Install

### Prebuilt binaries (easiest)

Download from the [Releases](https://github.com/Ahmed-Salamaa/cp2pdf/releases) page. Each system has three versions:

| File | What it is | Size |
|---|---|---|
| `cp2pdf-<system>-offline` | **100% offline, zero downloads.** Includes everything in `-full` plus a pre-warmed Tectonic LaTeX package cache and bundled Arabic fonts. | ~160–200 MB |
| `cp2pdf-<system>-full` | Includes Tectonic, Pandoc, Noto Sans Arabic fonts, and Python fallbacks. Fetches LaTeX packages once on first PDF build, then works offline. | ~105–130 MB |
| `cp2pdf-<system>` | Smaller. Uses TeX Live, Pandoc, librsvg and Poppler from your system `PATH`. | ~27–64 MB |

Pick **`-offline`** if you want an executable that compiles immediately with zero internet access, or **`-full`** for a smaller download. Set `CP2PDF_TECTONIC_OFFLINE=1` to force Tectonic strict cached-only mode (`--only-cached`).

**Plug & play:** Double-clicking a prebuilt executable opens the **Desktop Studio GUI** directly (on macOS, unzip `cp2pdf-macos-arm64-full.zip` first). From a terminal you can also pass `tui`, `web`, or `build` (for example `./cp2pdf-linux-x86_64-full web --open`).

### Arch Linux

```bash
bash packaging/arch/build_arch_pkg.sh
sudo pacman -U dist/cp2pdf-*.pkg.tar.*
```

This installs `cp2pdf`, `cp2pdf-gui`, `cp2pdf-web`, desktop launcher, and all TeX/Pandoc/Qt dependencies.

The release page also has a ready-made `cp2pdf-*.pkg.tar.zst` for `sudo pacman -U`.

### From source (`pip`, Python 3.8+)

Install these tools first:

- TeX Live (`pdflatex`, optionally `xelatex` / `lualatex`)
- Pandoc, for Markdown files
- librsvg (`rsvg-convert`), for inline SVG
- Poppler (`pdftoppm`), for page previews

Then:

```bash
git clone https://github.com/Ahmed-Salamaa/cp2pdf.git
cd cp2pdf
pip install .            # CLI, TUI and web app
pip install ".[gui]"     # also the PyQt5 desktop app
```

## Use

```bash
cp2pdf                                   # 9-tab terminal UI
cp2pdf gui                               # PyQt5 desktop app
cp2pdf web --open                        # web app at http://127.0.0.1:8000
cp2pdf build ./my-notebook -o ./out      # build without any UI
cp2pdf presets                           # list built-in presets
```

Build straight from GitHub:

```bash
cp2pdf build https://github.com/kth-competitive-programming/kactl/tree/main/content -o ./out --preset classic_kactl
```

Try it on the included sample:

```bash
cp2pdf build samples/sample_repo -o ./out --preset icpc_world_finals
```

Run `cp2pdf build --help` for all options (`--engine`, `--columns`, `--font-size`, `--orientation`, `--split`, `--title`, `--team`, `--hashes`, and more).

## Settings & `.env`

Everything about the document is controlled by a profile across 9 categories (Project, Cover, TOC, Page & Grid, Typography, Sections, Header/Footer, Code & Hash, Content & Hooks). Start from a preset (`default`, `icpc_world_finals`, `classic_kactl`, `study_handbook`, `print_ink_saver`), or save and reload your own JSON file with `--profile`.

Server and runtime behavior (`CP2PDF_ENV=development|production`, `CP2PDF_DEFAULT_UI`, quotas, automatic cleanup TTLs, and TeX memory limits) is configured in one place via [.env.example](.env.example). Local runs, Docker, Docker Compose, Render, and standalone binaries all load [.env.example](.env.example) automatically with precedence `os.environ` > `.env` > `.env.example`, so copy it to `.env` for local overrides or edit [.env.example](.env.example) once to update every deployment. Compile/tool timeouts default to `0` (unlimited) and upload/disk caps default to 128 MB / 4 GB so large 1,000+ file templates build cleanly locally; if hosting publicly, add bounded timeouts in `.env` (see [Deployment](docs/DEPLOYMENT.md)).

## Web app and hosting

```bash
pip install ".[web]"
gunicorn --bind 0.0.0.0:8000 --workers 2 --threads 4 --timeout 360 cp2pdf.web.wsgi:app
```

### Docker

The `Dockerfile` includes everything (TeX Live + Latin Modern, Pandoc, librsvg, Poppler), so you only need Docker:

```bash
docker build -t cp2pdf .
docker run -d -p 8000:8000 --name cp2pdf cp2pdf
```

Open http://localhost:8000. To keep workspaces after the container is removed, add `-v cp2pdf_data:/data/cp2pdf_workspaces`.

Or with Docker Compose:

```bash
docker compose up -d
```

The first build is slow because TeX Live is large (over 1 GB image). The web app needs TeX Live and Pandoc on the host, so it cannot run on serverless platforms such as Vercel.

## Docs

| Guide | What it covers |
|---|---|
| [User guide](docs/USER_GUIDE.md) | Web Studio, Desktop GUI, 9-Tab TUI, CLI, and GitHub import |
| [Customization reference](docs/CUSTOMIZATION_REFERENCE.md) | All 9 categories, `BuildProfile` options, presets, tokens, and hooks |
| [Deployment](docs/DEPLOYMENT.md) | Docker, Gunicorn, `.env` quotas, and VPS / cloud hosting |
| [REST API](docs/API.md) | Multi-user API endpoints, sessions, rate limits, and `curl` examples |
| [Architecture](docs/ARCHITECTURE.md) | Pipeline internals, caching, `pdflatex` UTF-8 handling, and SQLite WAL |
| [Binary releases](docs/BINARY_RELEASES.md) | Lite vs Full standalone binaries, Tectonic fallback, and Arch PKGBUILD |
| [Contributing](CONTRIBUTING.md) | Development setup and running tests |
| [Changelog](CHANGELOG.md) | Version history |

## License

MIT
