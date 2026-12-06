# CP2PDF v2.1 User Guide

This guide covers all four interfaces of **CP2PDF v2.1**: the **Web Studio**, **PyQt5 Desktop GUI**, **9-Tab Terminal UI**, and **Headless CLI**.

---

## 1. Web Studio

Start locally with:
```bash
python3 run.py web --host 127.0.0.1 --port 8000 --open
# Use --prod / --dev to switch CP2PDF_ENV between production and development
```

### Creating or Opening a Workspace
From the Landing View you can:
- **Open Demo CP Repo in Studio** — loads the bundled 5-file CP showcase (`Data_Structures`, `Graphs`, `Math`, `Strings` with inline `<svg>`, and `Contest` checklist).
- **Upload Local Folder** — recursively uploads a folder straight from your browser.
- **Upload `.zip` Archive** — uploads or drag-and-drops a `.zip` repository (up to 128 MB by default, configurable via `CP2PDF_MAX_UPLOAD_MB`).
- **Import GitHub Repo** — paste any `https://github.com/owner/repo`, `/tree/<branch>/<subdir>`, or `owner/repo` shorthand.
- **Start Blank Notebook** — creates an empty starter repository you can edit in-browser.

Each browser session automatically receives an isolated `cp2pdf_sid` cookie. Use the **Workspace** dropdown in the top bar (or bookmark `#project=<id>`) to switch between your active workspaces.

### Working Inside the Studio
- **Left Rail (Repository)**:
  - Filter files, check/uncheck files or folders, reorder siblings with **Up / Down**, create files with **+ File**, or import a new GitHub repo with **GitHub**.
  - Click any file to open it in the **Source & Overrides** editor (`Ctrl+S` / `Cmd+S` saves immediately).
- **Center Stage**:
  - **Customizer**: Configure all 9 categories while watching the **Live Layout Blueprint** update instantaneously. Your theme, style customizations, and workspace selections are saved automatically in your browser (`localStorage`), while the server only retains uploaded source files for the configured TTL.
  - **Source & Overrides**: Edit source code / Markdown and configure per-file `Custom Title`, `Complexity`, `Language`, `Pre-file Note`, `Page break before`, and `Column break before`.
  - **Live `.tex`**: Inspect or copy the exact generated `master.tex`.
- **Right Stage (PDF Output)**:
  - Click **Compile PDF** (warm builds reuse `.aux` and Pandoc/SVG caches for fast single-pass convergence).
  - Switch between **Sheet View** (cached high-DPI PNG pages with adjacent-page prefetch) and **Vector PDF** (native browser PDF viewer).
  - Export individual `.pdf`, `.tex`, or **Export All (.zip)** (PDFs + `.tex` + `cp2pdf.profile.json`).

---

## 2. PyQt5 Desktop Studio GUI

Launch with:
```bash
python3 run.py gui [directory_or_github_url] [--preset NAME] [--profile FILE]
```

- **Top Toolbar**: Choose local **Open Repo...**, reload the bundled **Sample**, import from **GitHub...**, apply built-in **Presets**, **Load/Save JSON** profiles, toggle **Light/Dark Theme**, **Refresh .tex**, and **Compile PDF** asynchronously in a background thread.
- **Left Pane**: Searchable tri-state tree (`All`, `None`, `+Fold`, `-Fold`, `Up`, `Down`) plus bottom **Overrides** and **Edit Source** tabs.
- **Center Pane**: 9 scrollable customization tabs + **Live .tex** tab.
- **Right Pane**: Page budget badge (`Pages: X / 25`), artifact switcher (when split mode is enabled), page navigation, zoom controls, **Open PDF**, and compiler log.

---

## 3. Extended 9-Tab Terminal UI (TUI)

Launch with:
```bash
python3 run.py [directory_or_github_url]
# or explicitly:
python3 run.py tui [directory_or_github_url] [--preset NAME] [--profile FILE]
```

### Configuration Studio Keys
| Key | Action |
|---|---|
| `Tab` / `Shift+Tab` / `1`–`9` | Switch between the 9 customization categories |
| `↑` / `↓` or `j` / `k` | Move cursor |
| `←` / `→` | Step enum/boolean/numeric options |
| `Enter` | Edit string, directory picker, or multiline LaTeX hook (`Ctrl+S` saves, `Ctrl+E` opens `$EDITOR`) |
| `P` | Open Built-in Preset picker |
| `G` | Import a GitHub repository URL or `owner/repo` |
| `S` / `L` | Save or Load a JSON profile |
| `F5` | Proceed to File Selection |
| `Q` / `Esc` | Quit |

### File Tree Selector Keys
| Key | Action |
|---|---|
| `↑` / `↓` / `j` / `k` | Move cursor |
| `←` / `→` / `h` / `l` | Collapse / expand folder |
| `Space` | Toggle file or folder recursively |
| `/` | Live filter by filename/path (`Esc` clears filter) |
| `M` | Edit Per-Item Overrides (Title, Complexity, Language, Note, Page/Column Break) |
| `U` / `D` | Reorder item up/down among siblings |
| `A` / `C` / `E` / `W` | Select All / Clear All / Expand All / Collapse All |
| `B` / `Esc` | Return to Configuration Studio keeping all settings |
| `Enter` | Confirm selection and build PDF |

---

## 4. Headless CLI

```bash
# Build using a preset
python3 run.py build ./my_cp_repo -o ./dist --preset icpc_world_finals

# Build directly from a GitHub repo or subfolder
python3 run.py build https://github.com/owner/repo/tree/main/src -o ./dist --hashes

# Override layout flags and save the resulting profile JSON for reuse
python3 run.py build ./my_cp_repo -o ./dist \
  --columns 3 --orientation landscape --font-size 8pt \
  --split docs_and_code --no-cover --hashes \
  --save-profile team_profile.json

# Rebuild later from saved JSON
python3 run.py build ./my_cp_repo --profile team_profile.json

# List or export presets
python3 run.py presets
python3 run.py presets --export classic_kactl -o classic_kactl.json
```
