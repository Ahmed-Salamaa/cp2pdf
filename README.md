# CP2PDF

[![CI](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/ci.yml/badge.svg)](https://github.com/Ahmed-Salamaa/cp2pdf/actions/workflows/ci.yml)

Turn a folder of competitive programming code and notes into a single PDF team reference document.

It reads C++, C, Python, Java, Rust, Go, Markdown, inline SVG, LaTeX and PDF files, then builds a syntax-highlighted LaTeX document with a table of contents.

You can use it from the terminal, a terminal UI, a desktop app, or a web app. They all share the same settings.

## Screenshots

| Web app | Web studio with PDF preview |
|:---:|:---:|
| <img src="docs/screenshots/web-home.png" alt="Web app home" width="420"> | <img src="docs/screenshots/web-studio.png" alt="Web studio" width="420"> |
| **Desktop app** | **Sample output** |
| <img src="docs/screenshots/desktop-gui.png" alt="Desktop app" width="420"> | [Open the sample PDF](samples/CP_Template_Sample.pdf) |

## Install

### Prebuilt binaries (easiest)

Download from the [Releases](https://github.com/Ahmed-Salamaa/cp2pdf/releases) page. Each system has two versions:

| File | What it is | Size |
|---|---|---|
| `cp2pdf-<system>-full` | Everything included. Nothing else to install. | about 200 MB |
| `cp2pdf-<system>` | Smaller. You must install TeX Live, Pandoc, librsvg and Poppler yourself. | about 80 MB |

Pick **full** if you are not sure. It needs internet the first time you build a PDF, because it downloads the LaTeX packages it uses. After that it works offline.

Both versions include the desktop app. Run the file with no arguments for the terminal UI, or add `gui` for the desktop app, for example `./cp2pdf-linux-x86_64-full gui`.

### From source

**Arch Linux**

```bash
bash packaging/arch/build_arch_pkg.sh
sudo pacman -U dist/cp2pdf-*.pkg.tar.*
```

This installs `cp2pdf`, `cp2pdf-gui`, `cp2pdf-web` and all dependencies.

The release page also has a ready-made `cp2pdf-*.pkg.tar.zst` for `sudo pacman -U`.

**Any system with Python 3.8+**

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
cp2pdf                                   # terminal UI
cp2pdf gui                               # desktop app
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

Run `cp2pdf build --help` for all options (engine, columns, font size, orientation, title, team, and more).

## Settings

Everything about the document is controlled by a profile: page size, columns, fonts, cover page, headers and footers, code theme and more. Start from a preset, or save and reload your own JSON file with `--profile`.

## Web app and hosting

```bash
pip install ".[web]"
gunicorn --bind 0.0.0.0:8000 --workers 2 --threads 4 --timeout 360 cp2pdf.web.wsgi:app
```

### Docker

The `Dockerfile` includes everything (TeX Live, Pandoc, librsvg, Poppler), so you only need Docker:

```bash
docker build -t cp2pdf .
docker run -d -p 8000:8000 --name cp2pdf cp2pdf
```

Open http://localhost:8000. To keep workspaces after the container is removed, add `-v cp2pdf_data:/data/cp2pdf_workspaces`.

Or with Docker Compose:

```bash
docker compose up -d
```

The first build is slow because TeX Live is large (over 1 GB image).

The web app needs TeX Live and Pandoc on the host, so it cannot run on serverless platforms such as Vercel.

## Docs

- [User guide](docs/USER_GUIDE.md)
- [Customization reference](docs/CUSTOMIZATION_REFERENCE.md)
- [Deployment](docs/DEPLOYMENT.md)
- [REST API](docs/API.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Binary releases](docs/BINARY_RELEASES.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

## License

MIT
