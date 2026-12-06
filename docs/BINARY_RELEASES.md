# Standalone Binaries & Automated GitHub Releases

CP2PDF builds single-file executables containing Python, CLI, TUI (`windows-curses` on Windows), PyQt5 Desktop GUI, and Web Studio static assets/samples.

---

## Supported Release Targets

| Target Artifact | Runner | Architecture | Notes |
|---|---|---|---|
| `cp2pdf-linux-x86_64` / `-full` / `-offline` | `ubuntu-latest` | Linux x86_64 | Single binary |
| `cp2pdf-windows-x86_64.exe` / `-full.exe` / `-offline.exe` | `windows-latest` | Windows x86_64 | Double-click `.exe` |
| `cp2pdf-macos-arm64.zip` / `-full.zip` / `-offline.zip` | `macos-latest` | macOS Apple Silicon | Unzipped with `+x` preserved |
| `cp2pdf-2.2.0-1-any.pkg.tar.zst` | `archlinux:latest` container | Arch Linux (`any`) | Native `pacman` package |

Double-clicking any downloaded binary (or running with zero arguments outside a TTY) launches the **PyQt5 Desktop Studio** directly (`CP2PDF_DEFAULT_UI=auto`). From a terminal, pass `tui`, `web`, or `build` for the other interfaces.

---

## Triggering a Release via GitHub Actions

1. Ensure workflows are enabled in your repository (`Actions` tab).
2. Push a version tag starting with `v`:
   ```bash
   git tag -a v2.2.0 -m "Release v2.2.0"
   git push origin v2.2.0
   ```
3. [release-binaries.yml](../.github/workflows/release-binaries.yml) builds the lite and full binaries for each OS in parallel, smoke-tests each executable (`--help`, `presets`, and a real PDF build on `-full`), packages macOS binaries as `.zip`, combines checksums into `SHA256SUMS.txt`, and publishes a GitHub Release automatically.
4. You can also run **Build & Release Standalone Binaries** manually via `workflow_dispatch` to download test artifacts without tagging.

---

## Building Locally

```bash
pip install ".[bundle]"
python packaging/build_binary.py
```

Outputs are placed in `dist/` alongside `<binary>.sha256`.

### Three variants

| Variant | Contents |
|---|---|
| `cp2pdf-<os>-<arch>` (lite) | Python, PyQt5, Noto Sans Arabic fonts, and the app. Uses `pdflatex`/`xelatex`/`lualatex`, `pandoc`, `rsvg-convert`, and `pdftoppm` from your `PATH`. |
| `...-full` | Lite plus bundled Tectonic and Pandoc (in `bin/`), and Python fallbacks (`pypdfium2` for page previews, `svglib` for SVG). Downloads LaTeX packages once on first PDF build. |
| `...-offline` | Everything in `-full` plus a pre-warmed `tectonic_cache.tar.gz` archive seeded automatically on first build so PDF compilation works with **zero internet downloads** (`CP2PDF_TECTONIC_OFFLINE=1` passes `--only-cached`). |

Pre-warm and build the `-offline` variant locally:

```bash
pip install ".[bundle]"
python packaging/prewarm_tectonic_cache.py --tools-dir ./tools --output tools_cache/tectonic_cache.tar.gz
python packaging/build_binary.py --tools-dir ./tools --tectonic-cache tools_cache/tectonic_cache.tar.gz
```

At startup the app adds the bundled `bin/` folder to `PATH` (`cp2pdf.core.tools.setup_bundled_path`). A system TeX engine is used when present; otherwise Tectonic is used, which downloads LaTeX packages on its first run.

---

## Arch Linux Native Package (`pacman` / `makepkg`)

CP2PDF ships an official [PKGBUILD](../packaging/arch/PKGBUILD), desktop launcher ([cp2pdf.desktop](../packaging/arch/cp2pdf.desktop)), scalable icon ([cp2pdf.svg](../packaging/arch/cp2pdf.svg)), and helper script ([build_arch_pkg.sh](../packaging/arch/build_arch_pkg.sh)).

### Install Release Package

```bash
sudo pacman -U cp2pdf-2.2.0-1-any.pkg.tar.zst
```

### Build & Install Locally

```bash
bash packaging/arch/build_arch_pkg.sh
sudo pacman -U dist/cp2pdf-*.pkg.tar.*
```

### Installed System Paths & Commands

| Item | Path |
|---|---|
| CLI / 9-Tab TUI entrypoint | `/usr/bin/cp2pdf` |
| Desktop Studio GUI entrypoint | `/usr/bin/cp2pdf-gui` |
| Web Studio Server entrypoint | `/usr/bin/cp2pdf-web` |
| Desktop launcher (`CP2PDF Studio`) | `/usr/share/applications/cp2pdf.desktop` |
| Scalable icon | `/usr/share/icons/hicolor/scalable/apps/cp2pdf.svg` |
| Sample repo & `.env.example` | `/usr/share/cp2pdf/samples/sample_repo`, `/usr/share/cp2pdf/.env.example` |

To uninstall later:

```bash
sudo pacman -R cp2pdf
```

---

## AUR Packages (`cp2pdf` & `cp2pdf-git`)

Ready-to-publish AUR metadata lives under `packaging/aur/`:
- [packaging/aur/cp2pdf/](../packaging/aur/cp2pdf/PKGBUILD) (`cp2pdf` + `.SRCINFO` pinned to release tag `v2.2.0`)
- [packaging/aur/cp2pdf-git/](../packaging/aur/cp2pdf-git/PKGBUILD) (`cp2pdf-git` + `.SRCINFO` tracking `main`)

To publish either package to `aur.archlinux.org`:

```bash
# Release package (after pushing tag v2.2.0)
git clone ssh://aur@aur.archlinux.org/cp2pdf.git /tmp/aur-cp2pdf
cp packaging/aur/cp2pdf/PKGBUILD packaging/aur/cp2pdf/.SRCINFO /tmp/aur-cp2pdf/
# Run updpkgsums inside /tmp/aur-cp2pdf && makepkg --printsrcinfo > .SRCINFO, then git push

# VCS package (tracks main branch directly)
git clone ssh://aur@aur.archlinux.org/cp2pdf-git.git /tmp/aur-cp2pdf-git
cp packaging/aur/cp2pdf-git/PKGBUILD packaging/aur/cp2pdf-git/.SRCINFO /tmp/aur-cp2pdf-git/
cd /tmp/aur-cp2pdf-git && git add PKGBUILD .SRCINFO && git commit -m "Initial import: cp2pdf-git" && git push
```
