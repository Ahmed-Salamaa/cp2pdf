# Contributing to CP2PDF v2.0

Thank you for contributing to **CP2PDF**! Whether you are fixing a LaTeX edge case, adding a customization option, improving the TUI/GUI/Web Studio, or expanding test coverage, this guide outlines how the codebase is structured and verified.

---

## Repository Layout

| Path | Responsibility |
|---|---|
| `cp2pdf/core/` | `BuildProfile` schema & presets (`profile.py`), directory scanner (`scanner.py`), KACTL hash/preprocessor (`code_processor.py`), fence-safe Markdown/SVG converter (`md_converter.py`), LaTeX generator (`tex_builder.py`), compiler (`pdf_compiler.py`), build orchestrator (`pipeline.py`), GitHub repo fetcher (`github_fetcher.py`) |
| `cp2pdf/ui/` | 9-tab curses TUI studio (`config_menu.py`), file tree selector (`tree_selector.py`), directory picker (`dir_picker.py`) |
| `cp2pdf/gui/` | Native PyQt5 Desktop Studio (`app.py`, `widgets.py`, `preview_pane.py`, `theme.py`) |
| `cp2pdf/web/` | Multi-user WSGI server (`app.py`, `wsgi.py`, `server.py`), SQLite WAL store (`db.py`), workspace/job manager (`storage.py`), frontend (`static/`) |
| `cp2pdf/resources.py` | Source & PyInstaller `_MEIPASS` resource resolution |
| `packaging/` | Cross-platform PyInstaller binary builder (`build_binary.py`) |
| `.github/workflows/` | CI test matrix (`ci.yml`) and multi-OS binary release pipeline (`release-binaries.yml`) |
| `docs/` | Architecture, User Guide, Customization Reference, Deployment, API, and Binary Release docs |
| `tests/` | `unittest` suite covering core, pipeline, profile, CLI, GUI, Web API, multi-user isolation, and packaging |

---

## Local Development Setup

```bash
git clone https://github.com/Ahmed-Salamaa/cp2pdf.git
cd cp2pdf
pip install -e ".[gui,web]"
```

System tools needed for full integration tests: `pdflatex`, `pandoc`, `rsvg-convert`, and `pdftoppm`.

---

## Running Tests

Run the entire `unittest` suite:
```bash
python3 -m unittest discover -s tests -v
```

For headless environments (e.g. CI or SSH without a display server), run PyQt5 tests with:
```bash
QT_QPA_PLATFORM=offscreen QT_QPA_PLATFORMTHEME="" python3 -m unittest discover -s tests -v
```

---

## Guidelines

1. **Single Schema Source of Truth**: When adding a new customization option, add it to the appropriate dataclass and `PROFILE_SCHEMA` in `cp2pdf/core/profile.py` so the TUI, Desktop GUI, and Web Customizer pick it up automatically.
2. **LaTeX Package Safety**: Any optional `.sty` package or font metric must be wrapped in `\IfFileExists{...}{...}{}` in `cp2pdf/core/tex_builder.py` so minimal TeX Live installations never abort.
3. **Multi-User Web Security**:
   - Every workspace/job endpoint must enforce `owner_hash` ownership via `_assert_project_access` / `_assert_job_access`.
   - Never run LaTeX without `-no-shell-escape` in `safe_mode=True`, and always route user-supplied LaTeX through `sanitize_untrusted_tex()`.
   - Resolve all workspace paths through `safe_resolve_project_path()`.
4. **Pull Requests**: Keep changes focused, update relevant `docs/` if behavior changes, and verify `python3 -m unittest discover -s tests -v` passes before opening a PR.
