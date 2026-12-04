"""Directory scanning, sorting, selection, and tree serialization for CP2PDF v2.0."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from cp2pdf.config import DEFAULT_EXCLUDES, SUPPORTED_EXTENSIONS


class TreeNode:
    """Represents a file or directory in the selection tree."""

    def __init__(self, name: str, path: str, is_dir: bool, parent: Optional["TreeNode"] = None, rel_path: str = ""):
        self.name = name
        self.path = path
        self.rel_path = rel_path
        self.is_dir = is_dir
        self.parent = parent
        self.children: List[TreeNode] = []
        self.expanded = False
        self.selected = True


def _sort_entries(
    dirs: List[tuple],
    files: List[tuple],
    sort_order: str,
    item_overrides: Dict[str, Any],
) -> tuple[List[tuple], List[tuple]]:
    def ov_rank(rel_path: str, fallback_name: str):
        ov = item_overrides.get(rel_path)
        idx = getattr(ov, "order_index", None) if ov is not None else None
        return (0 if idx is not None else 1, idx if idx is not None else 0, fallback_name.lower())

    if sort_order == "custom":
        dirs.sort(key=lambda item: ov_rank(item[2], item[0]))
        files.sort(key=lambda item: ov_rank(item[2], item[0]))
    elif sort_order == "extension":
        dirs.sort(key=lambda item: item[0].lower())
        files.sort(key=lambda item: (os.path.splitext(item[0])[1].lower(), item[0].lower()))
    else:
        dirs.sort(key=lambda item: item[0].lower())
        files.sort(key=lambda item: item[0].lower())
    return dirs, files


def scan_directory(base_path: str, profile: Any = None) -> TreeNode:
    """
    Recursively scans base_path and builds a TreeNode hierarchy.
    Honors profile.project (supported_extensions, exclude_names, sort_order),
    profile.item_overrides, and profile.selected_rel_paths if provided.
    """
    abs_base = os.path.abspath(base_path)
    root_name = os.path.basename(os.path.normpath(abs_base)) or abs_base

    if profile is not None:
        exts = tuple(e.lower() for e in (profile.project.supported_extensions or SUPPORTED_EXTENSIONS))
        excludes = set(profile.project.exclude_names or DEFAULT_EXCLUDES)
        sort_order = profile.project.sort_order or "dirs_first_alpha"
        item_overrides = profile.item_overrides or {}
        selected_set = set(profile.selected_rel_paths) if profile.selected_rel_paths is not None else None
    else:
        exts = tuple(e.lower() for e in SUPPORTED_EXTENSIONS)
        excludes = set(DEFAULT_EXCLUDES)
        sort_order = "dirs_first_alpha"
        item_overrides = {}
        selected_set = None

    root_node = TreeNode(root_name, abs_base, True, rel_path="")

    def _build_tree(current_dir: str, parent_node: TreeNode) -> None:
        try:
            entries = sorted(os.listdir(current_dir), key=lambda s: s.lower())
        except OSError:
            return

        dirs = []
        files = []
        for entry in entries:
            if entry in excludes:
                continue
            full_path = os.path.join(current_dir, entry)
            rel_path = os.path.relpath(full_path, abs_base).replace(os.sep, "/")
            if os.path.isdir(full_path):
                dirs.append((entry, full_path, rel_path))
            elif os.path.isfile(full_path):
                if entry.lower().endswith(exts):
                    files.append((entry, full_path, rel_path))

        dirs, files = _sort_entries(dirs, files, sort_order, item_overrides)

        if sort_order == "alpha":
            combined = sorted(
                [(d[0], d[1], d[2], True) for d in dirs] + [(f[0], f[1], f[2], False) for f in files],
                key=lambda x: x[0].lower(),
            )
            for name, full_path, rel_path, is_dir in combined:
                if is_dir:
                    d_node = TreeNode(name, full_path, True, parent=parent_node, rel_path=rel_path)
                    _build_tree(full_path, d_node)
                    if d_node.children:
                        d_node.selected = all(c.selected for c in d_node.children)
                        parent_node.children.append(d_node)
                else:
                    f_node = TreeNode(name, full_path, False, parent=parent_node, rel_path=rel_path)
                    if selected_set is not None:
                        f_node.selected = rel_path in selected_set
                    parent_node.children.append(f_node)
            return

        for d_name, d_path, d_rel in dirs:
            dir_node = TreeNode(d_name, d_path, True, parent=parent_node, rel_path=d_rel)
            _build_tree(d_path, dir_node)
            if dir_node.children:
                dir_node.selected = any(c.selected for c in dir_node.children)
                parent_node.children.append(dir_node)

        for f_name, f_path, f_rel in files:
            file_node = TreeNode(f_name, f_path, False, parent=parent_node, rel_path=f_rel)
            if selected_set is not None:
                file_node.selected = f_rel in selected_set
            parent_node.children.append(file_node)

    _build_tree(abs_base, root_node)
    root_node.expanded = True
    return root_node


def flatten_selected_files(tree_root: TreeNode) -> List[str]:
    """Return selected file paths in tree traversal order."""
    selected: List[str] = []

    def _walk(node: TreeNode) -> None:
        if not node.is_dir and node.selected:
            selected.append(node.path)
        for child in node.children:
            _walk(child)

    _walk(tree_root)
    return selected


def flatten_all_files(tree_root: TreeNode) -> List[str]:
    """Return all file paths in tree traversal order."""
    items: List[str] = []

    def _walk(node: TreeNode) -> None:
        if not node.is_dir:
            items.append(node.path)
        for child in node.children:
            _walk(child)

    _walk(tree_root)
    return items


def serialize_tree(node: TreeNode, base_path: str) -> Dict[str, Any]:
    """Serialize TreeNode hierarchy into JSON-friendly dictionaries for API/Web clients."""
    abs_base = os.path.abspath(base_path)
    rel = "" if node.parent is None else os.path.relpath(node.path, abs_base).replace(os.sep, "/")
    return {
        "name": node.name,
        "rel_path": rel,
        "is_dir": node.is_dir,
        "selected": node.selected,
        "ext": "" if node.is_dir else os.path.splitext(node.name)[1].lower(),
        "children": [serialize_tree(c, abs_base) for c in node.children],
    }
