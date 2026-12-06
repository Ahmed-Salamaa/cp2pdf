"""Interactive file tree selector with search, Vim navigation, reordering, and per-item overrides."""

from __future__ import annotations

import curses
from typing import List, Optional, Tuple, Union

from cp2pdf import __version__
from cp2pdf.core.profile import BuildProfile, ItemOverride
from cp2pdf.core.scanner import TreeNode, flatten_selected_files
from cp2pdf.ui.config_menu import _edit_string_modal, _safe_addstr


def get_selection_state(node: TreeNode) -> int:
    if not node.is_dir:
        return 1 if node.selected else 0
    if not node.children:
        return 0
    states = [get_selection_state(c) for c in node.children]
    if all(s == 1 for s in states):
        return 1
    if all(s == 0 for s in states):
        return 0
    return 2


def toggle_selection(node: TreeNode, state: bool) -> None:
    node.selected = state
    for child in node.children:
        toggle_selection(child, state)


def _set_expanded_all(node: TreeNode, expanded: bool) -> None:
    if node.is_dir:
        if node.parent is not None:
            node.expanded = expanded
        else:
            node.expanded = True
        for c in node.children:
            _set_expanded_all(c, expanded)


def _node_matches_query(node: TreeNode, query: str) -> bool:
    if not query:
        return True
    q = query.lower()
    if q in node.name.lower() or q in node.rel_path.lower():
        return True
    if node.is_dir:
        return any(_node_matches_query(c, q) for c in node.children)
    return False


def _edit_override_modal(stdscr, node: TreeNode, profile: BuildProfile) -> None:
    rel = node.rel_path
    ov = profile.item_overrides.get(rel, ItemOverride())
    fields = [
        ("title", "Custom Title", "str"),
        ("complexity", "Complexity Badge (e.g. O(N log N))", "str"),
        ("language", "Language Override (C++, Python, ...)", "str"),
        ("notes_before", "Pre-file Note", "str"),
        ("page_break_before", "Page Break Before", "bool"),
        ("column_break_before", "Column Break Before", "bool"),
    ]
    idx = 0
    while True:
        height, width = stdscr.getmaxyx()
        box_w = max(50, min(width - 4, 80))
        box_h = 11
        y0 = max(1, (height - box_h) // 2)
        x0 = max(1, (width - box_w) // 2)
        win = curses.newwin(box_h, box_w, y0, x0)
        win.keypad(True)
        if curses.has_colors():
            win.bkgd(' ', curses.color_pair(1))
        win.box()
        _safe_addstr(win, 1, 2, f"Item Override: {rel or node.name}"[:box_w - 4], curses.A_BOLD)
        for i, (k, lbl, kind) in enumerate(fields):
            val = getattr(ov, k)
            vstr = ("ON" if val else "OFF") if kind == "bool" else (str(val) or "(auto)")
            attr = curses.A_REVERSE | curses.A_BOLD if i == idx else 0
            _safe_addstr(win, 3 + i, 2, f" {lbl:<35}: {vstr}".ljust(box_w - 4)[:box_w - 4], attr)
        _safe_addstr(win, box_h - 2, 2, "[↑/↓] Move  [ENTER/SPACE] Edit  [ESC] Done")
        win.refresh()

        ch = win.getch()
        if ch == 27:
            break
        if ch in (curses.KEY_UP, ord('k')):
            idx = (idx - 1) % len(fields)
        elif ch in (curses.KEY_DOWN, ord('j')):
            idx = (idx + 1) % len(fields)
        elif ch in (10, 13, curses.KEY_ENTER, ord(' ')):
            k, lbl, kind = fields[idx]
            if kind == "bool":
                setattr(ov, k, not bool(getattr(ov, k)))
            else:
                res = _edit_string_modal(stdscr, lbl, str(getattr(ov, k)))
                if res is not None:
                    setattr(ov, k, res)
            stdscr.clear()
    profile.item_overrides[rel] = ov


def run_interactive_ui(
    tree_root: TreeNode,
    profile: Optional[BuildProfile] = None,
) -> Union[List[str], str]:
    """
    Display interactive file tree selector.
    Returns:
      - list of selected file paths when confirmed
      - "BACK" if user pressed B/ESC to return to config menu
      - [] if aborted / empty
    """
    action_result = {"outcome": "confirm"}

    def ui_loop(stdscr) -> None:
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
            curses.init_pair(5, curses.COLOR_CYAN, bg)
        except curses.error:
            pass

        cursor_y = 0
        offset = 0
        search_query = ""

        def get_flat_list(node: TreeNode, display_prefix: str = "", next_prefix: str = "") -> List[Tuple[TreeNode, str]]:
            visible: List[Tuple[TreeNode, str]] = []
            if search_query and not _node_matches_query(node, search_query):
                return visible
            visible.append((node, display_prefix))
            show_children = node.is_dir and (node.expanded or bool(search_query))
            if show_children:
                children = [c for c in node.children if _node_matches_query(c, search_query)]
                for i, child in enumerate(children):
                    is_last = i == len(children) - 1
                    pointer = "└── " if is_last else "├── "
                    child_display = next_prefix + pointer
                    child_next = next_prefix + ("    " if is_last else "│   ")
                    visible.extend(get_flat_list(child, child_display, child_next))
            return visible

        while True:
            stdscr.erase()
            height, width = stdscr.getmaxyx()
            flat_items = get_flat_list(tree_root)
            if not flat_items:
                flat_items = [(tree_root, "")]
            cursor_y = max(0, min(cursor_y, len(flat_items) - 1))

            max_visible = max(1, height - 5)
            if cursor_y < offset:
                offset = cursor_y
            elif cursor_y >= offset + max_visible:
                offset = cursor_y - max_visible + 1

            sel_count = len(flatten_selected_files(tree_root))
            header_text = f" CP2PDF v{__version__} - File Selection ({sel_count} files selected) "
            if search_query:
                header_text += f"[Filter: {search_query}] "
            attr_header = (curses.color_pair(1) | curses.A_BOLD) if has_color else curses.A_BOLD
            _safe_addstr(stdscr, 0, 0, header_text.center(width)[:width], attr_header)

            for i in range(max_visible):
                idx = offset + i
                if idx >= len(flat_items):
                    break
                node, prefix = flat_items[idx]
                state = get_selection_state(node)
                cb = "[x]" if state == 1 else ("[-]" if state == 2 else "[ ]")
                icon = ("📂 " if node.expanded else "📁 ") if node.is_dir else "📄 "
                ov_mark = ""
                if profile is not None and node.rel_path in profile.item_overrides:
                    ov = profile.item_overrides[node.rel_path]
                    if any([ov.title, ov.complexity, ov.language, ov.notes_before, ov.page_break_before, ov.column_break_before]):
                        ov_mark = " *"
                line_text = f" {cb} {prefix}{icon}{node.name}{ov_mark}"
                padded_line = line_text.ljust(width)[:max(1, width - 1)]
                screen_y = i + 2
                if idx == cursor_y:
                    attr_hi = (curses.color_pair(2) | curses.A_BOLD) if has_color else (curses.A_REVERSE | curses.A_BOLD)
                    _safe_addstr(stdscr, screen_y, 0, padded_line, attr_hi)
                else:
                    _safe_addstr(stdscr, screen_y, 0, padded_line)

            footer1 = " [↑/↓ j/k] Move  [←/→ h/l] Fold  [SPACE] Toggle  [/] Search  [M] Metadata  [U/D] Reorder "
            footer2 = " [A] All  [C] Clear  [E/W] Expand/Collapse All  [B/ESC] Back to Config  [ENTER] Build PDF "
            attr_footer = curses.color_pair(1) if has_color else curses.A_REVERSE
            _safe_addstr(stdscr, height - 2, 0, footer1.center(width)[:width], attr_footer)
            _safe_addstr(stdscr, height - 1, 0, footer2.center(width)[:width], attr_footer)
            stdscr.refresh()

            key = stdscr.getch()
            cur_node = flat_items[cursor_y][0]
            if key in (curses.KEY_UP, ord('k')):
                cursor_y -= 1
            elif key in (curses.KEY_DOWN, ord('j')):
                cursor_y += 1
            elif key == curses.KEY_NPAGE:
                cursor_y += max_visible
            elif key == curses.KEY_PPAGE:
                cursor_y -= max_visible
            elif key in (curses.KEY_RIGHT, ord('l')):
                if cur_node.is_dir:
                    cur_node.expanded = True
            elif key in (curses.KEY_LEFT, ord('h')):
                if cur_node.is_dir:
                    cur_node.expanded = False
            elif key == ord(' '):
                new_state = False if get_selection_state(cur_node) == 1 else True
                toggle_selection(cur_node, new_state)
            elif key in (ord('a'), ord('A')):
                toggle_selection(tree_root, True)
            elif key in (ord('c'), ord('C')):
                toggle_selection(tree_root, False)
            elif key in (ord('e'), ord('E')):
                _set_expanded_all(tree_root, True)
            elif key in (ord('w'), ord('W')):
                _set_expanded_all(tree_root, False)
            elif key == ord('/'):
                q = _edit_string_modal(stdscr, "Filter Files (empty clears)", search_query)
                if q is not None:
                    search_query = q
                    cursor_y = 0
                    offset = 0
                stdscr.clear()
            elif key in (ord('m'), ord('M')) and profile is not None and cur_node.parent is not None:
                _edit_override_modal(stdscr, cur_node, profile)
                stdscr.clear()
            elif key in (ord('u'), ord('U'), ord('d'), ord('D')) and cur_node.parent is not None:
                siblings = cur_node.parent.children
                pos = siblings.index(cur_node)
                target_pos = pos - 1 if key in (ord('u'), ord('U')) else pos + 1
                if 0 <= target_pos < len(siblings):
                    siblings[pos], siblings[target_pos] = siblings[target_pos], siblings[pos]
                    if profile is not None:
                        profile.project.sort_order = "custom"
                        for idx_s, sib in enumerate(siblings):
                            ov = profile.item_overrides.get(sib.rel_path, ItemOverride())
                            ov.order_index = idx_s
                            profile.item_overrides[sib.rel_path] = ov
            elif key in (ord('b'), ord('B'), 27):
                if search_query and key == 27:
                    search_query = ""
                    continue
                action_result["outcome"] = "back"
                return
            elif key in (10, 13, curses.KEY_ENTER):
                action_result["outcome"] = "confirm"
                return

    try:
        curses.wrapper(ui_loop)
    except Exception as e:
        print("UI Error: Terminal might be too small, or unsupported environment.")
        print(f"Details: {e}")
        return []

    if action_result["outcome"] == "back":
        return "BACK"

    selected = flatten_selected_files(tree_root)
    if profile is not None:
        import os
        abs_root = os.path.abspath(profile.project.target_dir)
        profile.selected_rel_paths = [os.path.relpath(p, abs_root).replace(os.sep, "/") for p in selected]
    return selected
