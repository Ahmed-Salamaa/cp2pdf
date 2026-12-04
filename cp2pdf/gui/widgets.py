"""Reusable PyQt5 Studio widgets: Schema Form Builder, Color Picker, and Repo Tree + Editor."""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional

from PyQt5 import QtCore, QtGui, QtWidgets

from cp2pdf.core.profile import BuildProfile, ItemOverride
from cp2pdf.core.scanner import TreeNode, scan_directory


class ColorPickerWidget(QtWidgets.QWidget):
    colorChanged = QtCore.pyqtSignal(str)

    def __init__(self, initial: str = "#141413", parent=None):
        super().__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.swatch = QtWidgets.QPushButton()
        self.swatch.setFixedSize(28, 24)
        self.swatch.setCursor(QtCore.Qt.PointingHandCursor)

        self.hex_edit = QtWidgets.QLineEdit(initial)
        self.hex_edit.setMaxLength(7)
        self.hex_edit.setFixedWidth(90)

        layout.addWidget(self.swatch)
        layout.addWidget(self.hex_edit)
        layout.addStretch()

        self._update_swatch(initial)
        self.swatch.clicked.connect(self._open_dialog)
        self.hex_edit.editingFinished.connect(self._on_edit)

    def _update_swatch(self, hex_val: str) -> None:
        c = QtGui.QColor(hex_val)
        if c.isValid():
            self.swatch.setStyleSheet(f"background-color: {c.name()}; border: 1px solid #888; border-radius: 3px;")

    def _open_dialog(self) -> None:
        cur = QtGui.QColor(self.hex_edit.text().strip() or "#141413")
        chosen = QtWidgets.QColorDialog.getColor(cur, self, "Select Color")
        if chosen.isValid():
            name = chosen.name().upper()
            self.hex_edit.setText(name)
            self._update_swatch(name)
            self.colorChanged.emit(name)

    def _on_edit(self) -> None:
        val = self.hex_edit.text().strip()
        if not val.startswith("#"):
            val = "#" + val
        c = QtGui.QColor(val)
        if c.isValid():
            up = c.name().upper()
            self.hex_edit.setText(up)
            self._update_swatch(up)
            self.colorChanged.emit(up)

    def set_value(self, hex_val: str) -> None:
        self.hex_edit.blockSignals(True)
        self.hex_edit.setText(hex_val)
        self._update_swatch(hex_val)
        self.hex_edit.blockSignals(False)


class SchemaCategoryTab(QtWidgets.QScrollArea):
    """Scrollable form tab generated from a PROFILE_SCHEMA category."""

    valueChanged = QtCore.pyqtSignal(str, str, object)

    def __init__(self, category: Dict[str, Any], profile: BuildProfile, on_browse_dir: Callable[[str, str], None], parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.category = category
        self.widgets_by_key: Dict[tuple[str, str], tuple[str, Any]] = {}
        self._suppress = False

        container = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(container)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)
        form.setLabelAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)

        if category["id"] == "header_footer":
            token_bar = QtWidgets.QLabel(
                "Template tokens: {title}  {team}  {institution}  {authors}  {section}  {page}  {total_pages}  {date}"
            )
            token_bar.setObjectName("MutedLabel")
            token_bar.setWordWrap(True)
            form.addRow(token_bar)

        for fd in category["fields"]:
            sec = fd["section"]
            key = fd["key"]
            kind = fd["kind"]
            val = profile.get_value(sec, key)

            label = QtWidgets.QLabel(fd["label"])
            label.setToolTip(fd.get("help", ""))

            widget: QtWidgets.QWidget
            if kind == "bool":
                cb = QtWidgets.QCheckBox()
                cb.setChecked(bool(val))
                cb.toggled.connect(lambda checked, s=sec, k=key: self._emit(s, k, checked))
                widget = cb
            elif kind == "choice":
                combo = QtWidgets.QComboBox()
                combo.addItems([str(c) for c in fd["choices"]])
                idx = combo.findText(str(val))
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                combo.currentTextChanged.connect(lambda txt, s=sec, k=key: self._emit(s, k, txt))
                widget = combo
            elif kind == "int":
                sp = QtWidgets.QSpinBox()
                sp.setRange(int(fd.get("min", 0)), int(fd.get("max", 9999)))
                sp.setValue(int(val))
                sp.valueChanged.connect(lambda v, s=sec, k=key: self._emit(s, k, v))
                widget = sp
            elif kind == "float":
                dsp = QtWidgets.QDoubleSpinBox()
                dsp.setRange(float(fd.get("min", 0.1)), float(fd.get("max", 10.0)))
                dsp.setSingleStep(0.05)
                dsp.setDecimals(2)
                dsp.setValue(float(val))
                dsp.valueChanged.connect(lambda v, s=sec, k=key: self._emit(s, k, v))
                widget = dsp
            elif kind == "color":
                cp = ColorPickerWidget(str(val))
                cp.colorChanged.connect(lambda c, s=sec, k=key: self._emit(s, k, c))
                widget = cp
            elif kind == "multiline":
                te = QtWidgets.QPlainTextEdit(str(val))
                te.setObjectName("CodeEditor")
                te.setMinimumHeight(88)
                te.setMaximumHeight(140)
                te.textChanged.connect(lambda s=sec, k=key, w=te: self._emit(s, k, w.toPlainText()))
                widget = te
            elif kind == "dir":
                row_w = QtWidgets.QWidget()
                row_l = QtWidgets.QHBoxLayout(row_w)
                row_l.setContentsMargins(0, 0, 0, 0)
                row_l.setSpacing(6)
                le = QtWidgets.QLineEdit(str(val))
                le.editingFinished.connect(lambda s=sec, k=key, w=le: self._emit(s, k, w.text()))
                btn = QtWidgets.QPushButton("Browse...")
                btn.clicked.connect(lambda _, s=sec, k=key: on_browse_dir(s, k))
                row_l.addWidget(le)
                row_l.addWidget(btn)
                widget = row_w
                self.widgets_by_key[(sec, key)] = ("dir", le)
            elif kind == "list":
                txt = ", ".join(val) if isinstance(val, list) else str(val)
                le = QtWidgets.QLineEdit(txt)
                le.editingFinished.connect(lambda s=sec, k=key, w=le: self._emit(s, k, w.text()))
                widget = le
            else:
                le = QtWidgets.QLineEdit(str(val))
                le.editingFinished.connect(lambda s=sec, k=key, w=le: self._emit(s, k, w.text()))
                widget = le

            if (sec, key) not in self.widgets_by_key:
                self.widgets_by_key[(sec, key)] = (kind, widget)

            widget.setToolTip(fd.get("help", ""))
            form.addRow(label, widget)

        self.setWidget(container)

    def _emit(self, sec: str, key: str, value: Any) -> None:
        if not self._suppress:
            self.valueChanged.emit(sec, key, value)

    def sync_from_profile(self, profile: BuildProfile) -> None:
        self._suppress = True
        try:
            for (sec, key), (kind, widget) in self.widgets_by_key.items():
                val = profile.get_value(sec, key)
                if kind == "bool":
                    widget.setChecked(bool(val))
                elif kind == "choice":
                    idx = widget.findText(str(val))
                    if idx >= 0:
                        widget.setCurrentIndex(idx)
                elif kind == "int":
                    widget.setValue(int(val))
                elif kind == "float":
                    widget.setValue(float(val))
                elif kind == "color":
                    widget.set_value(str(val))
                elif kind == "multiline":
                    if widget.toPlainText() != str(val):
                        widget.setPlainText(str(val))
                elif kind == "list":
                    widget.setText(", ".join(val) if isinstance(val, list) else str(val))
                else:
                    widget.setText(str(val))
        finally:
            self._suppress = False


class RepoTreeAndEditorPanel(QtWidgets.QWidget):
    """Left-hand pane: File tree selection + Per-item overrides + Inline source editor."""

    selectionChanged = QtCore.pyqtSignal()
    fileSaved = QtCore.pyqtSignal(str)

    def __init__(self, profile: BuildProfile, parent=None):
        super().__init__(parent)
        self.profile = profile
        self.current_rel_path: Optional[str] = None
        self.current_abs_path: Optional[str] = None
        self._suppress_tree = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        search_row = QtWidgets.QHBoxLayout()
        self.search_input = QtWidgets.QLineEdit()
        self.search_input.setPlaceholderText("Filter files or folders...")
        self.search_input.textChanged.connect(self._apply_filter)
        search_row.addWidget(self.search_input)
        layout.addLayout(search_row)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(4)
        for text, cb in [
            ("All", lambda: self._set_all_checked(True)),
            ("None", lambda: self._set_all_checked(False)),
            ("+Fold", lambda: self.tree.expandAll()),
            ("-Fold", lambda: self.tree.collapseAll()),
            ("Up", lambda: self._move_selected(-1)),
            ("Down", lambda: self._move_selected(1)),
        ]:
            b = QtWidgets.QPushButton(text)
            b.setMinimumWidth(0)
            b.setStyleSheet("padding: 4px 5px; font-size: 12px;")
            b.clicked.connect(cb)
            btn_row.addWidget(b)
        layout.addLayout(btn_row)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)

        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Repository Files & Folders"])
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.currentItemChanged.connect(self._on_current_changed)
        splitter.addWidget(self.tree)

        self.sub_tabs = QtWidgets.QTabWidget()

        ov_widget = QtWidgets.QWidget()
        ov_form = QtWidgets.QFormLayout(ov_widget)
        ov_form.setContentsMargins(8, 8, 8, 8)
        ov_form.setSpacing(6)
        self.ov_target_lbl = QtWidgets.QLabel("Select a file or folder above")
        self.ov_target_lbl.setObjectName("MutedLabel")
        self.ov_title = QtWidgets.QLineEdit()
        self.ov_complexity = QtWidgets.QLineEdit()
        self.ov_complexity.setPlaceholderText("e.g. O(N log N)")
        self.ov_lang = QtWidgets.QLineEdit()
        self.ov_lang.setPlaceholderText("auto / C++ / Python")
        self.ov_notes = QtWidgets.QLineEdit()
        self.ov_page_break = QtWidgets.QCheckBox("Page break before")
        self.ov_col_break = QtWidgets.QCheckBox("Column break before")
        apply_ov_btn = QtWidgets.QPushButton("Apply Item Override")
        apply_ov_btn.clicked.connect(self._save_item_override)

        ov_form.addRow(self.ov_target_lbl)
        ov_form.addRow("Custom Title", self.ov_title)
        ov_form.addRow("Complexity", self.ov_complexity)
        ov_form.addRow("Language", self.ov_lang)
        ov_form.addRow("Note Before", self.ov_notes)
        ov_form.addRow(self.ov_page_break)
        ov_form.addRow(self.ov_col_break)
        ov_form.addRow(apply_ov_btn)
        self.sub_tabs.addTab(ov_widget, "Overrides")

        ed_widget = QtWidgets.QWidget()
        ed_layout = QtWidgets.QVBoxLayout(ed_widget)
        ed_layout.setContentsMargins(6, 6, 6, 6)
        ed_layout.setSpacing(6)
        self.editor = QtWidgets.QPlainTextEdit()
        self.editor.setObjectName("CodeEditor")
        self.save_file_btn = QtWidgets.QPushButton("Save File Changes")
        self.save_file_btn.clicked.connect(self._save_editor_file)
        self.save_file_btn.setEnabled(False)
        ed_layout.addWidget(self.editor)
        ed_layout.addWidget(self.save_file_btn)
        self.sub_tabs.addTab(ed_widget, "Edit Source")

        splitter.addWidget(self.sub_tabs)
        splitter.setSizes([340, 260])
        layout.addWidget(splitter)

    def reload_tree(self, profile: BuildProfile) -> None:
        self.profile = profile
        self._suppress_tree = True
        self.tree.clear()
        target_dir = os.path.abspath(profile.project.target_dir)
        if not os.path.isdir(target_dir):
            self._suppress_tree = False
            return

        root_node = scan_directory(target_dir, profile=profile)

        def _populate(node: TreeNode, parent_item: Optional[QtWidgets.QTreeWidgetItem]) -> QtWidgets.QTreeWidgetItem:
            item = QtWidgets.QTreeWidgetItem([node.name])
            item.setData(0, QtCore.Qt.UserRole, node.rel_path)
            item.setData(0, QtCore.Qt.UserRole + 1, node.path)
            item.setData(0, QtCore.Qt.UserRole + 2, node.is_dir)
            item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsAutoTristate)
            if not node.is_dir:
                item.setCheckState(0, QtCore.Qt.Checked if node.selected else QtCore.Qt.Unchecked)
            if parent_item is None:
                self.tree.addTopLevelItem(item)
            else:
                parent_item.addChild(item)
            for child in node.children:
                _populate(child, item)
            return item

        for top_child in root_node.children:
            top_item = _populate(top_child, None)
            top_item.setExpanded(False)
        self._suppress_tree = False

    def get_selected_paths(self) -> List[str]:
        paths: List[str] = []

        def _walk(item: QtWidgets.QTreeWidgetItem) -> None:
            is_dir = item.data(0, QtCore.Qt.UserRole + 2)
            if not is_dir and item.checkState(0) == QtCore.Qt.Checked:
                paths.append(item.data(0, QtCore.Qt.UserRole + 1))
            for i in range(item.childCount()):
                _walk(item.child(i))

        for i in range(self.tree.topLevelItemCount()):
            _walk(self.tree.topLevelItem(i))
        return paths

    def _on_item_changed(self, item: QtWidgets.QTreeWidgetItem, _col: int) -> None:
        if self._suppress_tree:
            return
        abs_root = os.path.abspath(self.profile.project.target_dir)
        selected = self.get_selected_paths()
        self.profile.selected_rel_paths = [
            os.path.relpath(p, abs_root).replace(os.sep, "/") for p in selected
        ]
        self.selectionChanged.emit()

    def _on_current_changed(self, current: Optional[QtWidgets.QTreeWidgetItem], _prev) -> None:
        if not current:
            return
        rel = current.data(0, QtCore.Qt.UserRole) or ""
        abs_p = current.data(0, QtCore.Qt.UserRole + 1) or ""
        is_dir = bool(current.data(0, QtCore.Qt.UserRole + 2))
        self.current_rel_path = rel
        self.current_abs_path = abs_p
        self.ov_target_lbl.setText(rel or current.text(0))

        ov = self.profile.item_overrides.get(rel, ItemOverride())
        self.ov_title.setText(ov.title)
        self.ov_complexity.setText(ov.complexity)
        self.ov_lang.setText(ov.language)
        self.ov_notes.setText(ov.notes_before)
        self.ov_page_break.setChecked(ov.page_break_before)
        self.ov_col_break.setChecked(ov.column_break_before)

        if not is_dir and abs_p and os.path.isfile(abs_p) and not abs_p.lower().endswith(".pdf"):
            try:
                with open(abs_p, "r", encoding="utf-8", errors="replace") as f:
                    self.editor.setPlainText(f.read())
                self.editor.setReadOnly(False)
                self.save_file_btn.setEnabled(True)
            except OSError:
                self.editor.setPlainText("")
                self.save_file_btn.setEnabled(False)
        else:
            self.editor.setPlainText("(Directory or binary PDF selected)")
            self.editor.setReadOnly(True)
            self.save_file_btn.setEnabled(False)

    def _save_item_override(self) -> None:
        if not self.current_rel_path:
            return
        ov = self.profile.item_overrides.get(self.current_rel_path, ItemOverride())
        ov.title = self.ov_title.text().strip()
        ov.complexity = self.ov_complexity.text().strip()
        ov.language = self.ov_lang.text().strip()
        ov.notes_before = self.ov_notes.text().strip()
        ov.page_break_before = self.ov_page_break.isChecked()
        ov.column_break_before = self.ov_col_break.isChecked()
        self.profile.item_overrides[self.current_rel_path] = ov
        self.selectionChanged.emit()

    def _save_editor_file(self) -> None:
        if not self.current_abs_path or not os.path.isfile(self.current_abs_path):
            return
        with open(self.current_abs_path, "w", encoding="utf-8") as f:
            f.write(self.editor.toPlainText())
        self.fileSaved.emit(self.current_abs_path)

    def _set_all_checked(self, checked: bool) -> None:
        self._suppress_tree = True
        state = QtCore.Qt.Checked if checked else QtCore.Qt.Unchecked

        def _apply(item: QtWidgets.QTreeWidgetItem) -> None:
            if not item.data(0, QtCore.Qt.UserRole + 2):
                item.setCheckState(0, state)
            for i in range(item.childCount()):
                _apply(item.child(i))

        for i in range(self.tree.topLevelItemCount()):
            _apply(self.tree.topLevelItem(i))
        self._suppress_tree = False
        self._on_item_changed(self.tree.topLevelItem(0), 0) if self.tree.topLevelItemCount() else None

    def _apply_filter(self, query: str) -> None:
        q = query.strip().lower()

        def _filter_item(item: QtWidgets.QTreeWidgetItem) -> bool:
            if item.childCount() == 0:
                vis = (not q) or (q in item.text(0).lower()) or (q in (item.data(0, QtCore.Qt.UserRole) or "").lower())
                item.setHidden(not vis)
                return vis
            any_vis = False
            for i in range(item.childCount()):
                if _filter_item(item.child(i)):
                    any_vis = True
            vis = any_vis or (not q) or (q in item.text(0).lower())
            item.setHidden(not vis)
            if q and any_vis:
                item.setExpanded(True)
            return vis

        for i in range(self.tree.topLevelItemCount()):
            _filter_item(self.tree.topLevelItem(i))

    def _move_selected(self, delta: int) -> None:
        item = self.tree.currentItem()
        if not item:
            return
        parent = item.parent()
        if parent is None:
            idx = self.tree.indexOfTopLevelItem(item)
            target = idx + delta
            if 0 <= target < self.tree.topLevelItemCount():
                self._suppress_tree = True
                taken = self.tree.takeTopLevelItem(idx)
                self.tree.insertTopLevelItem(target, taken)
                self.tree.setCurrentItem(taken)
                self._suppress_tree = False
                self._record_custom_order([self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())])
        else:
            idx = parent.indexOfChild(item)
            target = idx + delta
            if 0 <= target < parent.childCount():
                self._suppress_tree = True
                taken = parent.takeChild(idx)
                parent.insertChild(target, taken)
                self.tree.setCurrentItem(taken)
                self._suppress_tree = False
                self._record_custom_order([parent.child(i) for i in range(parent.childCount())])

    def _record_custom_order(self, siblings: List[QtWidgets.QTreeWidgetItem]) -> None:
        self.profile.project.sort_order = "custom"
        for i, sib in enumerate(siblings):
            rel = sib.data(0, QtCore.Qt.UserRole)
            if rel:
                ov = self.profile.item_overrides.get(rel, ItemOverride())
                ov.order_index = i
                self.profile.item_overrides[rel] = ov
        self.selectionChanged.emit()
