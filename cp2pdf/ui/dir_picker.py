"""Curses directory picker for CP2PDF v2.0."""

from __future__ import annotations

import curses
import os
from typing import Optional


def _safe_addstr(win, y: int, x: int, text: str, attr: int = 0) -> None:
    try:
        win.addstr(y, x, text, attr)
    except curses.error:
        pass


def run_dir_picker(stdscr, start_dir: str = ".") -> Optional[str]:
    try:
        curses.curs_set(0)
    except curses.error:
        pass

    stdscr.nodelay(0)
    stdscr.keypad(True)
    has_color = False
    try:
        has_color = curses.has_colors()
    except curses.error:
        pass

    current_dir = os.path.abspath(start_dir or ".")
    if not os.path.isdir(current_dir):
        current_dir = os.path.abspath(".")

    cursor_y = 0
    offset = 0

    def get_items(path: str):
        try:
            items = [d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d))]
            items.sort(key=lambda x: x.lower())
            return [".."] + items
        except OSError:
            return [".."]

    items = get_items(current_dir)

    while True:
        stdscr.erase()
        height, width = stdscr.getmaxyx()

        max_visible = max(1, height - 4)
        if cursor_y < offset:
            offset = cursor_y
        elif cursor_y >= offset + max_visible:
            offset = cursor_y - max_visible + 1

        header_text = f" Directory Picker | Current: {current_dir} "
        attr_header = (curses.color_pair(1) | curses.A_BOLD) if has_color else curses.A_BOLD
        _safe_addstr(stdscr, 0, 0, header_text.ljust(width)[:width], attr_header)

        for i in range(max_visible):
            idx = offset + i
            if idx >= len(items):
                break
            item = items[idx]
            icon = "🔙 " if item == ".." else "📁 "
            line_text = f"  {icon}{item}"
            padded_line = line_text.ljust(width)[:max(1, width - 1)]
            screen_y = i + 2
            if idx == cursor_y:
                hi = (curses.color_pair(2) | curses.A_BOLD) if has_color else (curses.A_REVERSE | curses.A_BOLD)
                _safe_addstr(stdscr, screen_y, 0, padded_line, hi)
            else:
                _safe_addstr(stdscr, screen_y, 0, padded_line)

        footer_text1 = " [↑/↓ j/k] Move   [ENTER] Open Folder   [X] Select Current Folder   [ESC] Cancel "
        attr_footer = curses.color_pair(1) if has_color else curses.A_REVERSE
        _safe_addstr(stdscr, height - 1, 0, footer_text1.center(width)[:width], attr_footer)
        stdscr.refresh()

        key = stdscr.getch()
        if key in (curses.KEY_UP, ord('k')):
            cursor_y = max(0, cursor_y - 1)
        elif key in (curses.KEY_DOWN, ord('j')):
            cursor_y = min(len(items) - 1, cursor_y + 1)
        elif key == curses.KEY_NPAGE:
            cursor_y = min(len(items) - 1, cursor_y + max_visible)
        elif key == curses.KEY_PPAGE:
            cursor_y = max(0, cursor_y - max_visible)
        elif key in (10, 13, curses.KEY_ENTER):
            selected_item = items[cursor_y]
            new_dir = os.path.abspath(os.path.join(current_dir, selected_item))
            if os.path.isdir(new_dir):
                current_dir = new_dir
                items = get_items(current_dir)
                cursor_y = 0
                offset = 0
        elif key in (ord('x'), ord('X')):
            return current_dir
        elif key == 27:
            return None
