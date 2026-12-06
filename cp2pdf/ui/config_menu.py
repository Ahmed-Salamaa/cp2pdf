"""Tabbed 9-category curses Configuration Studio for CP2PDF v2.0."""

from __future__ import annotations

import atexit
import curses
import os
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional

from cp2pdf.core.github_fetcher import fetch_github_repo
from cp2pdf import __version__
from cp2pdf.core import tools
from cp2pdf.core.profile import BUILTIN_PRESETS, BuildProfile, PROFILE_SCHEMA, get_preset_profile


def _safe_addstr(win, y: int, x: int, text: str, attr: int = 0) -> None:
    try:
        win.addstr(y, x, text, attr)
    except curses.error:
        pass


def _edit_string_modal(stdscr, title: str, initial: str) -> Optional[str]:
    """Inline curses modal string editor with cursor movement and ESC cancel."""
    buf = list(initial or "")
    pos = len(buf)
    try:
        curses.curs_set(1)
    except curses.error:
        pass

    while True:
        height, width = stdscr.getmaxyx()
        box_w = max(34, min(width - 4, 78))
        box_h = 6
        y0 = max(1, (height - box_h) // 2)
        x0 = max(1, (width - box_w) // 2)

        win = curses.newwin(box_h, box_w, y0, x0)
        win.keypad(True)
        if curses.has_colors():
            win.bkgd(' ', curses.color_pair(1))
        win.box()
        _safe_addstr(win, 1, 2, f"Edit: {title}"[:box_w - 4], curses.A_BOLD)

        inner_w = box_w - 4
        text_str = "".join(buf)
        scroll_x = max(0, pos - inner_w + 1)
        vis = text_str[scroll_x:scroll_x + inner_w]
        _safe_addstr(win, 3, 2, " " * inner_w, curses.A_REVERSE)
        _safe_addstr(win, 3, 2, vis, curses.A_REVERSE)
        _safe_addstr(win, 4, 2, "[ENTER] Save   [ESC] Cancel"[:box_w - 4])
        try:
            win.move(3, 2 + (pos - scroll_x))
        except curses.error:
            pass
        win.refresh()

        ch = win.get_wch()
        if ch in ('\n', '\r') or ch == curses.KEY_ENTER:
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            return "".join(buf).strip()
        if ch == '\x1b':
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            return None
        if ch in (curses.KEY_BACKSPACE, '\b', '\x7f'):
            if pos > 0:
                buf.pop(pos - 1)
                pos -= 1
        elif ch == curses.KEY_DC:
            if pos < len(buf):
                buf.pop(pos)
        elif ch == curses.KEY_LEFT:
            pos = max(0, pos - 1)
        elif ch == curses.KEY_RIGHT:
            pos = min(len(buf), pos + 1)
        elif ch == curses.KEY_HOME:
            pos = 0
        elif ch == curses.KEY_END:
            pos = len(buf)
        elif isinstance(ch, str) and ch.isprintable():
            buf.insert(pos, ch)
            pos += 1


def _edit_multiline_modal(stdscr, title: str, initial: str) -> Optional[str]:
    """Simple multi-line modal editor (with Ctrl+E external $EDITOR fallback)."""
    lines = (initial or "").splitlines() or [""]
    row = len(lines) - 1
    col = len(lines[row])
    try:
        curses.curs_set(1)
    except curses.error:
        pass

    while True:
        height, width = stdscr.getmaxyx()
        box_w = max(44, min(width - 4, 88))
        box_h = max(10, min(height - 4, 18))
        y0 = max(1, (height - box_h) // 2)
        x0 = max(1, (width - box_w) // 2)

        win = curses.newwin(box_h, box_w, y0, x0)
        win.keypad(True)
        if curses.has_colors():
            win.bkgd(' ', curses.color_pair(1))
        win.box()
        _safe_addstr(win, 1, 2, f"Multiline LaTeX: {title}"[:box_w - 4], curses.A_BOLD)

        view_h = box_h - 5
        view_w = box_w - 4
        row_off = max(0, row - view_h + 1)
        for i in range(view_h):
            idx = row_off + i
            _safe_addstr(win, 2 + i, 2, " " * view_w, curses.A_REVERSE)
            if idx < len(lines):
                _safe_addstr(win, 2 + i, 2, lines[idx][:view_w], curses.A_REVERSE)

        _safe_addstr(win, box_h - 2, 2, "[Ctrl+S] Save  [Ctrl+E] $EDITOR  [ESC] Cancel"[:box_w - 4])
        try:
            win.move(2 + (row - row_off), 2 + min(col, view_w - 1))
        except curses.error:
            pass
        win.refresh()

        ch = win.get_wch()
        if ch == '\x13':  # Ctrl+S
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            return "\n".join(lines).strip()
        if ch == '\x05':  # Ctrl+E -> external editor
            editor = os.environ.get("EDITOR", "nano")
            if shutil.which(editor):
                with tempfile.NamedTemporaryFile("w+", suffix=".tex", delete=False, encoding="utf-8") as tf:
                    tf.write("\n".join(lines))
                    tpath = tf.name
                curses.endwin()
                try:
                    subprocess.run([editor, tpath], check=False)
                    with open(tpath, "r", encoding="utf-8", errors="replace") as rf:
                        content = rf.read().strip()
                    os.unlink(tpath)
                    stdscr.refresh()
                    try:
                        curses.curs_set(0)
                    except curses.error:
                        pass
                    return content
                except Exception:
                    stdscr.refresh()
        if ch == '\x1b':
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            return None
        if ch in ('\n', '\r') or ch == curses.KEY_ENTER:
            tail = lines[row][col:]
            lines[row] = lines[row][:col]
            lines.insert(row + 1, tail)
            row += 1
            col = 0
        elif ch in (curses.KEY_BACKSPACE, '\b', '\x7f'):
            if col > 0:
                lines[row] = lines[row][:col - 1] + lines[row][col:]
                col -= 1
            elif row > 0:
                prev_len = len(lines[row - 1])
                lines[row - 1] += lines.pop(row)
                row -= 1
                col = prev_len
        elif ch == curses.KEY_UP:
            if row > 0:
                row -= 1
                col = min(col, len(lines[row]))
        elif ch == curses.KEY_DOWN:
            if row < len(lines) - 1:
                row += 1
                col = min(col, len(lines[row]))
        elif ch == curses.KEY_LEFT:
            if col > 0:
                col -= 1
        elif ch == curses.KEY_RIGHT:
            if col < len(lines[row]):
                col += 1
        elif isinstance(ch, str) and ch.isprintable():
            lines[row] = lines[row][:col] + ch + lines[row][col:]
            col += 1


def _preset_picker_modal(stdscr) -> Optional[str]:
    keys = list(BUILTIN_PRESETS.keys())
    idx = 0
    while True:
        height, width = stdscr.getmaxyx()
        box_w = max(50, min(width - 4, 84))
        box_h = min(height - 4, len(keys) * 2 + 6)
        y0 = max(1, (height - box_h) // 2)
        x0 = max(1, (width - box_w) // 2)
        win = curses.newwin(box_h, box_w, y0, x0)
        win.keypad(True)
        if curses.has_colors():
            win.bkgd(' ', curses.color_pair(1))
        win.box()
        _safe_addstr(win, 1, 2, "Apply Built-in Preset", curses.A_BOLD)
        for i, k in enumerate(keys):
            if 3 + i * 2 >= box_h - 2:
                break
            info = BUILTIN_PRESETS[k]
            attr = curses.A_REVERSE | curses.A_BOLD if i == idx else 0
            _safe_addstr(win, 3 + i * 2, 2, f" {info['name']} ({k}) ".ljust(box_w - 4)[:box_w - 4], attr)
            _safe_addstr(win, 4 + i * 2, 4, info['description'][:box_w - 6])
        _safe_addstr(win, box_h - 2, 2, "[↑/↓] Choose  [ENTER] Apply  [ESC] Cancel")
        win.refresh()
        ch = win.getch()
        if ch in (curses.KEY_UP, ord('k')):
            idx = (idx - 1) % len(keys)
        elif ch in (curses.KEY_DOWN, ord('j')):
            idx = (idx + 1) % len(keys)
        elif ch in (10, 13, curses.KEY_ENTER):
            return keys[idx]
        elif ch == 27:
            return None


def _format_field_value(val: Any, kind: str) -> str:
    if kind == "bool":
        return "ON" if val else "OFF"
    if kind == "list":
        return ", ".join(val) if isinstance(val, list) else str(val)
    if kind == "multiline":
        s = str(val or "").strip()
        if not s:
            return "(empty)"
        first = s.splitlines()[0]
        return f"({len(s.splitlines())} lines) {first[:28]}"
    return str(val)


def run_config_menu(initial_profile: Optional[BuildProfile] = None) -> Optional[BuildProfile]:
    """Run the 9-tab curses configuration studio and return an updated BuildProfile, or None if cancelled."""
    profile = initial_profile.clone() if initial_profile is not None else BuildProfile()

    def ui_loop(stdscr) -> Optional[BuildProfile]:
        nonlocal profile
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.nodelay(0)
        stdscr.keypad(True)

        has_color = False
        try:
            curses.start_color()
            curses.use_default_colors()
            has_color = True
            bg = -1
            curses.init_pair(1, curses.COLOR_WHITE, curses.COLOR_BLUE)
            curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_CYAN)
            curses.init_pair(3, curses.COLOR_GREEN, bg)
            curses.init_pair(4, curses.COLOR_YELLOW, bg)
            curses.init_pair(5, curses.COLOR_WHITE, curses.COLOR_RED)
        except curses.error:
            pass

        missing_pkgs = [
            name for name, ok in (
                ("pandoc", shutil.which("pandoc")),
                ("pdflatex", tools.can_compile_latex("pdflatex")),
                ("rsvg-convert", tools.can_convert_svg()),
            ) if not ok
        ]
        tab_idx = 0
        cursor_idx = 0
        scroll_offset = 0
        status_msg = ""

        while True:
            stdscr.erase()
            height, width = stdscr.getmaxyx()

            cat = PROFILE_SCHEMA[tab_idx]
            fields: List[Dict[str, Any]] = list(cat["fields"]) + [
                {"section": "_action", "key": "BUILD", "label": "[ Proceed to File Selection & Build ]", "kind": "action", "help": "Open tree selector to pick files and compile."}
            ]
            cursor_idx = max(0, min(cursor_idx, len(fields) - 1))

            attr_header = (curses.color_pair(1) | curses.A_BOLD) if has_color else curses.A_BOLD
            title_bar = f" CP2PDF v{__version__} Studio | Tab {tab_idx + 1}/{len(PROFILE_SCHEMA)}: {cat['title']} "
            _safe_addstr(stdscr, 0, 0, title_bar.ljust(width)[:width], attr_header)

            tab_x = 0
            for i, c in enumerate(PROFILE_SCHEMA):
                lbl = f" {i + 1}:{c['title']} "
                t_attr = (curses.color_pair(2) | curses.A_BOLD) if i == tab_idx and has_color else (curses.A_REVERSE if i == tab_idx else 0)
                if tab_x + len(lbl) < width:
                    _safe_addstr(stdscr, 1, tab_x, lbl, t_attr)
                tab_x += len(lbl)

            top_y = 3
            if missing_pkgs:
                warn_txt = f" Missing tools: {', '.join(missing_pkgs)} "
                attr_err = (curses.color_pair(5) | curses.A_BOLD) if has_color else curses.A_REVERSE
                _safe_addstr(stdscr, 2, 0, warn_txt.ljust(width)[:width], attr_err)
                top_y = 3

            # Reserve bottom 3 lines for help + status + keybindings
            max_rows = max(1, height - top_y - 3)
            if cursor_idx < scroll_offset:
                scroll_offset = cursor_idx
            elif cursor_idx >= scroll_offset + max_rows:
                scroll_offset = cursor_idx - max_rows + 1

            for row_i in range(max_rows):
                f_idx = scroll_offset + row_i
                if f_idx >= len(fields):
                    break
                fd = fields[f_idx]
                y = top_y + row_i
                if fd["kind"] == "action":
                    line = f"  {fd['label']}"
                else:
                    val = profile.get_value(fd["section"], fd["key"])
                    val_str = _format_field_value(val, fd["kind"])
                    if fd["kind"] in ("bool", "choice", "int", "float"):
                        line = f"  [{fd['label']:<26}] < {val_str} >"
                    else:
                        line = f"  [{fd['label']:<26}] {val_str}"
                padded = line.ljust(width)[:max(1, width - 1)]
                if f_idx == cursor_idx:
                    hi = (curses.color_pair(2) | curses.A_BOLD) if has_color else (curses.A_REVERSE | curses.A_BOLD)
                    _safe_addstr(stdscr, y, 0, padded, hi)
                else:
                    _safe_addstr(stdscr, y, 0, padded)

            cur_fd = fields[cursor_idx]
            help_line = f" {cur_fd.get('help', '')}"
            if status_msg:
                help_line = f" {status_msg}"
            _safe_addstr(stdscr, height - 3, 0, help_line.ljust(width)[:width], curses.A_DIM)

            footer1 = " [Tab / 1-9] Switch Tab  [↑/↓ or j/k] Move  [←/→] Step Option  [ENTER] Edit/Select "
            footer2 = " [P] Presets  [G] GitHub URL  [S] Save JSON  [L] Load JSON  [F5] Files/Build  [Q/ESC] Quit "
            attr_footer = curses.color_pair(1) if has_color else curses.A_REVERSE
            _safe_addstr(stdscr, height - 2, 0, footer1.center(width)[:width], attr_footer)
            _safe_addstr(stdscr, height - 1, 0, footer2.center(width)[:width], attr_footer)

            stdscr.refresh()
            key = stdscr.getch()
            status_msg = ""

            if key in (ord('q'), ord('Q'), 27):
                return None
            if key in (9, ord(']')):  # Tab
                tab_idx = (tab_idx + 1) % len(PROFILE_SCHEMA)
                cursor_idx = 0
                scroll_offset = 0
            elif key in (curses.KEY_BTAB, ord('[')):
                tab_idx = (tab_idx - 1) % len(PROFILE_SCHEMA)
                cursor_idx = 0
                scroll_offset = 0
            elif ord('1') <= key <= ord('9'):
                idx_num = key - ord('1')
                if idx_num < len(PROFILE_SCHEMA):
                    tab_idx = idx_num
                    cursor_idx = 0
                    scroll_offset = 0
            elif key in (curses.KEY_UP, ord('k')):
                cursor_idx = (cursor_idx - 1) % len(fields)
            elif key in (curses.KEY_DOWN, ord('j')):
                cursor_idx = (cursor_idx + 1) % len(fields)
            elif key == curses.KEY_PPAGE:
                cursor_idx = max(0, cursor_idx - max_rows)
            elif key == curses.KEY_NPAGE:
                cursor_idx = min(len(fields) - 1, cursor_idx + max_rows)
            elif key in (curses.KEY_RIGHT, curses.KEY_LEFT, ord('l'), ord('h')) and key not in (ord('l'),):
                if cur_fd["kind"] != "action":
                    delta = 1 if key == curses.KEY_RIGHT else -1
                    _step_field(profile, cur_fd, delta)
            elif key in (ord('p'), ord('P')):
                chosen_preset = _preset_picker_modal(stdscr)
                if chosen_preset:
                    keep_target = profile.project.target_dir
                    keep_out = profile.project.output_dir
                    profile = get_preset_profile(chosen_preset)
                    profile.project.target_dir = keep_target
                    profile.project.output_dir = keep_out
                    status_msg = f"Applied preset: {chosen_preset}"
                stdscr.clear()
            elif key in (ord('g'), ord('G')):
                gh_url = _edit_string_modal(stdscr, "GitHub Repo URL or owner/repo", "")
                if gh_url:
                    try:
                        tmp_gh = tempfile.mkdtemp(prefix="cp2pdf_tui_gh_")
                        atexit.register(shutil.rmtree, tmp_gh, True)
                        spec = fetch_github_repo(gh_url, tmp_gh, allow_shorthand=True)
                        profile.project.target_dir = tmp_gh
                        profile.cover.cover_subtitle = spec.slug
                        status_msg = f"Imported GitHub repo: {spec.slug}"
                    except Exception as exc:
                        status_msg = f"GitHub import failed: {exc}"
                stdscr.clear()
            elif key in (ord('s'), ord('S')):
                path = _edit_string_modal(stdscr, "Save Profile JSON Path", "cp2pdf.profile.json")
                if path:
                    try:
                        profile.save_json(path)
                        status_msg = f"Saved profile to {path}"
                    except Exception as exc:
                        status_msg = f"Save failed: {exc}"
                stdscr.clear()
            elif key in (ord('l'), ord('L')):
                path = _edit_string_modal(stdscr, "Load Profile JSON Path", "cp2pdf.profile.json")
                if path:
                    try:
                        profile = BuildProfile.load_json(path)
                        status_msg = f"Loaded profile from {path}"
                    except Exception as exc:
                        status_msg = f"Load failed: {exc}"
                stdscr.clear()
            elif key == curses.KEY_F5:
                return profile
            elif key in (10, 13, curses.KEY_ENTER):
                if cur_fd["kind"] == "action":
                    return profile
                if cur_fd["kind"] == "dir":
                    from cp2pdf.ui.dir_picker import run_dir_picker
                    cur_dir = str(profile.get_value(cur_fd["section"], cur_fd["key"]))
                    picked = run_dir_picker(stdscr, cur_dir)
                    if picked:
                        rel = os.path.relpath(picked, ".") if picked != os.path.abspath(".") else "."
                        profile.set_value(cur_fd["section"], cur_fd["key"], rel)
                    stdscr.clear()
                elif cur_fd["kind"] == "bool":
                    _step_field(profile, cur_fd, 1)
                elif cur_fd["kind"] == "choice":
                    _step_field(profile, cur_fd, 1)
                elif cur_fd["kind"] == "multiline":
                    cur_val = str(profile.get_value(cur_fd["section"], cur_fd["key"]))
                    edited = _edit_multiline_modal(stdscr, cur_fd["label"], cur_val)
                    if edited is not None:
                        profile.set_value(cur_fd["section"], cur_fd["key"], edited)
                    stdscr.clear()
                else:
                    cur_val = _format_field_value(profile.get_value(cur_fd["section"], cur_fd["key"]), cur_fd["kind"])
                    edited = _edit_string_modal(stdscr, cur_fd["label"], cur_val)
                    if edited is not None:
                        try:
                            profile.set_value(cur_fd["section"], cur_fd["key"], edited)
                        except ValueError as exc:
                            status_msg = f"Invalid value: {exc}"
                    stdscr.clear()

    try:
        return curses.wrapper(ui_loop)
    except Exception as e:
        print(f"Error launching TUI configuration studio: {e}")
        return None


def _step_field(profile: BuildProfile, fd: Dict[str, Any], delta: int) -> None:
    sec, key, kind = fd["section"], fd["key"], fd["kind"]
    cur = profile.get_value(sec, key)
    if kind == "bool":
        profile.set_value(sec, key, not bool(cur))
    elif kind == "choice":
        choices = fd["choices"]
        try:
            idx = choices.index(cur)
        except ValueError:
            idx = 0
        profile.set_value(sec, key, choices[(idx + delta) % len(choices)])
    elif kind == "int":
        lo = fd.get("min", 0)
        hi = fd.get("max", 999)
        profile.set_value(sec, key, max(lo, min(hi, int(cur) + delta)))
    elif kind == "float":
        lo = fd.get("min", 0.5)
        hi = fd.get("max", 3.0)
        profile.set_value(sec, key, round(max(lo, min(hi, float(cur) + 0.05 * delta)), 2))
