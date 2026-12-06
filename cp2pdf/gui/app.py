"""Main PyQt5 Desktop Studio Window for CP2PDF v2.0."""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from typing import Any, List, Optional

from PyQt5 import QtCore, QtGui, QtWidgets

from cp2pdf import __version__
from cp2pdf.core.github_fetcher import fetch_github_repo, is_github_url
from cp2pdf.core.pipeline import BuildResult, generate_preview_tex_string
from cp2pdf.core.profile import BUILTIN_PRESETS, BuildProfile, PROFILE_SCHEMA, get_preset_profile
from cp2pdf.resources import get_resource_path
from cp2pdf.gui.preview_pane import BuildWorker, PdfPreviewPane
from cp2pdf.gui.theme import get_stylesheet
from cp2pdf.gui.widgets import RepoTreeAndEditorPanel, SchemaCategoryTab


class GitHubFetchWorker(QtCore.QThread):
    fetched = QtCore.pyqtSignal(str, str)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, url: str):
        super().__init__()
        self.url = url

    def run(self) -> None:
        tmp_dir = tempfile.mkdtemp(prefix="cp2pdf_gui_gh_")
        atexit.register(shutil.rmtree, tmp_dir, True)
        try:
            spec = fetch_github_repo(self.url, tmp_dir, allow_shorthand=True)
            self.fetched.emit(tmp_dir, spec.slug)
        except Exception as exc:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            self.failed.emit(str(exc))


class CP2PDFStudioWindow(QtWidgets.QMainWindow):
    def __init__(self, initial_profile: Optional[BuildProfile] = None):
        super().__init__()
        self.profile = initial_profile.clone() if initial_profile is not None else BuildProfile()
        if self.profile.project.target_dir == ".":
            sample_dir = get_resource_path("samples", "sample_repo")
            if os.path.isdir(sample_dir):
                self.profile.project.target_dir = sample_dir
        if self.profile.project.output_dir == "." and (
            getattr(sys, "frozen", False) or not os.access(os.path.abspath("."), os.W_OK)
        ):
            self.profile.project.output_dir = os.path.join(os.path.expanduser("~"), "CP2PDF_Output")
        self._dark_mode = False
        self._worker: Optional[BuildWorker] = None
        self._gh_worker: Optional[GitHubFetchWorker] = None
        self._schema_tabs: List[SchemaCategoryTab] = []

        self.setWindowTitle(f"CP2PDF v{__version__} — Contest Reference Studio")
        self.resize(1460, 880)

        self._build_toolbar()
        self._build_body()
        self._apply_theme()
        self.tree_panel.reload_tree(self.profile)
        self.refresh_tex_preview()

    def _build_toolbar(self) -> None:
        tb = self.addToolBar("Main")
        tb.setMovable(False)

        self.target_lbl = QtWidgets.QLineEdit(self.profile.project.target_dir)
        self.target_lbl.setMaximumWidth(210)
        self.target_lbl.editingFinished.connect(self._on_target_edited)
        btn_repo = QtWidgets.QPushButton("Open Repo...")
        btn_repo.clicked.connect(lambda: self._browse_dir("project", "target_dir"))
        btn_sample = QtWidgets.QPushButton("Sample")
        btn_sample.setToolTip("Load bundled CP sample repository")
        btn_sample.clicked.connect(self._load_sample_repo)
        self.gh_btn = QtWidgets.QPushButton("GitHub...")
        self.gh_btn.clicked.connect(self._import_github_dialog)

        self.preset_combo = QtWidgets.QComboBox()
        for k, info in BUILTIN_PRESETS.items():
            self.preset_combo.addItem(info["name"], k)
        btn_apply_preset = QtWidgets.QPushButton("Apply Preset")
        btn_apply_preset.clicked.connect(self._apply_selected_preset)

        btn_load = QtWidgets.QPushButton("Load JSON")
        btn_load.clicked.connect(self._load_profile_dialog)
        btn_save = QtWidgets.QPushButton("Save JSON")
        btn_save.clicked.connect(self._save_profile_dialog)

        self.theme_btn = QtWidgets.QPushButton("Dark Theme")
        self.theme_btn.clicked.connect(self._toggle_theme)

        btn_tex = QtWidgets.QPushButton("Refresh .tex")
        btn_tex.clicked.connect(self.refresh_tex_preview)

        self.build_btn = QtWidgets.QPushButton("Compile PDF")
        self.build_btn.setObjectName("PrimaryBuildBtn")
        self.build_btn.clicked.connect(self.start_build)

        tb.addWidget(QtWidgets.QLabel(" Repo: "))
        tb.addWidget(self.target_lbl)
        tb.addWidget(btn_repo)
        tb.addWidget(btn_sample)
        tb.addWidget(self.gh_btn)
        tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(" Preset: "))
        tb.addWidget(self.preset_combo)
        tb.addWidget(btn_apply_preset)
        tb.addSeparator()
        tb.addWidget(btn_load)
        tb.addWidget(btn_save)
        tb.addWidget(self.theme_btn)
        tb.addSeparator()
        tb.addWidget(btn_tex)
        tb.addWidget(self.build_btn)

    def _build_body(self) -> None:
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        splitter.setContentsMargins(8, 8, 8, 8)

        self.tree_panel = RepoTreeAndEditorPanel(self.profile)
        self.tree_panel.selectionChanged.connect(self.refresh_tex_preview)
        self.tree_panel.fileSaved.connect(lambda _p: self.refresh_tex_preview())
        splitter.addWidget(self.tree_panel)

        self.center_tabs = QtWidgets.QTabWidget()
        for cat in PROFILE_SCHEMA:
            tab = SchemaCategoryTab(cat, self.profile, on_browse_dir=self._browse_dir)
            tab.valueChanged.connect(self._on_schema_value_changed)
            self._schema_tabs.append(tab)
            self.center_tabs.addTab(tab, cat["title"].replace("&", "&&"))

        tex_wrap = QtWidgets.QWidget()
        tex_lay = QtWidgets.QVBoxLayout(tex_wrap)
        tex_lay.setContentsMargins(8, 8, 8, 8)
        self.tex_stats_lbl = QtWidgets.QLabel("LaTeX Source")
        self.tex_stats_lbl.setObjectName("MutedLabel")
        self.tex_preview = QtWidgets.QPlainTextEdit()
        self.tex_preview.setObjectName("CodeEditor")
        self.tex_preview.setReadOnly(True)
        tex_lay.addWidget(self.tex_stats_lbl)
        tex_lay.addWidget(self.tex_preview)
        self.center_tabs.addTab(tex_wrap, "Live .tex")
        splitter.addWidget(self.center_tabs)

        self.preview_pane = PdfPreviewPane()
        splitter.addWidget(self.preview_pane)

        splitter.setSizes([360, 550, 530])
        self.setCentralWidget(splitter)

    def _apply_theme(self) -> None:
        self.setStyleSheet(get_stylesheet(dark=self._dark_mode))

    def _toggle_theme(self) -> None:
        self._dark_mode = not self._dark_mode
        self.theme_btn.setText("Light Theme" if self._dark_mode else "Dark Theme")
        self._apply_theme()

    def _load_sample_repo(self) -> None:
        sample_dir = get_resource_path("samples", "sample_repo")
        if not os.path.isdir(sample_dir):
            QtWidgets.QMessageBox.warning(self, "Sample Not Found", f"Bundled sample directory not found: {sample_dir}")
            return
        self.profile.project.target_dir = sample_dir
        self.target_lbl.setText(sample_dir)
        self._sync_all_tabs()
        self.tree_panel.reload_tree(self.profile)
        self.refresh_tex_preview()

    def _on_target_edited(self) -> None:
        val = self.target_lbl.text().strip()
        if not val:
            return
        if is_github_url(val):
            self._start_github_fetch(val)
            return
        if os.path.isdir(val):
            self.profile.project.target_dir = val
            self._sync_all_tabs()
            self.tree_panel.reload_tree(self.profile)
            self.refresh_tex_preview()

    def _import_github_dialog(self) -> None:
        url, ok = QtWidgets.QInputDialog.getText(
            self,
            "Import GitHub Repository",
            "Enter GitHub URL, /tree/branch/subdir link, or owner/repo:",
        )
        if ok and url.strip():
            self._start_github_fetch(url.strip())

    def _start_github_fetch(self, url: str) -> None:
        if self._gh_worker and self._gh_worker.isRunning():
            return
        self.gh_btn.setEnabled(False)
        self.gh_btn.setText("Fetching...")
        self.preview_pane.append_log(f"Importing GitHub repository: {url} ...")
        self._gh_worker = GitHubFetchWorker(url)
        self._gh_worker.fetched.connect(self._on_github_fetched)
        self._gh_worker.failed.connect(self._on_github_failed)
        self._gh_worker.start()

    def _on_github_fetched(self, local_dir: str, slug: str) -> None:
        self.gh_btn.setEnabled(True)
        self.gh_btn.setText("GitHub...")
        self.profile.project.target_dir = local_dir
        self.profile.cover.cover_subtitle = slug
        self.target_lbl.setText(local_dir)
        self._sync_all_tabs()
        self.tree_panel.reload_tree(self.profile)
        self.refresh_tex_preview()
        self.preview_pane.append_log(f"Imported {slug} -> {local_dir}")

    def _on_github_failed(self, err: str) -> None:
        self.gh_btn.setEnabled(True)
        self.gh_btn.setText("GitHub...")
        self.preview_pane.append_log(f"GitHub import failed: {err}")
        QtWidgets.QMessageBox.warning(self, "GitHub Import Failed", err)

    def _browse_dir(self, section: str, key: str) -> None:
        cur = str(self.profile.get_value(section, key))
        chosen = QtWidgets.QFileDialog.getExistingDirectory(self, "Select Directory", os.path.abspath(cur or "."))
        if chosen:
            self.profile.set_value(section, key, chosen)
            self._sync_all_tabs()
            if section == "project" and key == "target_dir":
                self.target_lbl.setText(chosen)
                self.tree_panel.reload_tree(self.profile)
            self.refresh_tex_preview()

    def _on_schema_value_changed(self, section: str, key: str, value: Any) -> None:
        try:
            self.profile.set_value(section, key, value)
        except Exception:
            return
        if section == "code" and key == "code_style":
            self._sync_all_tabs()
        if section == "project" and key in ("supported_extensions", "exclude_names", "sort_order", "target_dir"):
            self.target_lbl.setText(self.profile.project.target_dir)
            self.tree_panel.reload_tree(self.profile)
        self.refresh_tex_preview()

    def _sync_all_tabs(self) -> None:
        for tab in self._schema_tabs:
            tab.sync_from_profile(self.profile)

    def _apply_selected_preset(self) -> None:
        key = self.preset_combo.currentData()
        if not key:
            return
        keep_target = self.profile.project.target_dir
        keep_out = self.profile.project.output_dir
        keep_sel = self.profile.selected_rel_paths
        keep_ov = self.profile.item_overrides
        self.profile = get_preset_profile(key)
        self.profile.project.target_dir = keep_target
        self.profile.project.output_dir = keep_out
        self.profile.selected_rel_paths = keep_sel
        self.profile.item_overrides = keep_ov
        self._sync_all_tabs()
        self.tree_panel.reload_tree(self.profile)
        self.refresh_tex_preview()

    def _load_profile_dialog(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load Profile JSON", ".", "JSON (*.json)")
        if path:
            self.profile = BuildProfile.load_json(path)
            self.target_lbl.setText(self.profile.project.target_dir)
            self._sync_all_tabs()
            self.tree_panel.reload_tree(self.profile)
            self.refresh_tex_preview()

    def _save_profile_dialog(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save Profile JSON", "cp2pdf.profile.json", "JSON (*.json)")
        if path:
            self.profile.save_json(path)

    def refresh_tex_preview(self) -> None:
        selected = self.tree_panel.get_selected_paths()
        tex_str, stats = generate_preview_tex_string(self.profile, selected_files=selected)
        self.tex_preview.setPlainText(tex_str)
        self.tex_stats_lbl.setText(f"Generated LaTeX — {stats['files']} files, {stats['lines']} code lines")

    def start_build(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        selected = self.tree_panel.get_selected_paths()
        self.build_btn.setEnabled(False)
        self.build_btn.setText("Compiling...")
        self.preview_pane.log_view.clear()
        self._worker = BuildWorker(self.profile, selected_files=selected)
        self._worker.progress.connect(self.preview_pane.append_log)
        self._worker.finished_result.connect(self._on_build_finished)
        self._worker.start()

    def _on_build_finished(self, result: BuildResult) -> None:
        self.build_btn.setEnabled(True)
        self.build_btn.setText("Compile PDF")
        self.preview_pane.show_build_result(result, budget_limit=int(self.profile.page.page_budget_limit or 0))

    def closeEvent(self, event) -> None:
        self.preview_pane.cleanup()
        super().closeEvent(event)


def launch_gui(initial_profile: Optional[BuildProfile] = None) -> int:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    app.setApplicationName("CP2PDF Studio")
    if hasattr(app, "setDesktopFileName"):
        app.setDesktopFileName("cp2pdf")

    win = CP2PDFStudioWindow(initial_profile=initial_profile)
    for icon_path in (
        get_resource_path("packaging", "arch", "cp2pdf.svg"),
        "/usr/share/icons/hicolor/scalable/apps/cp2pdf.svg",
    ):
        if os.path.exists(icon_path):
            icon = QtGui.QIcon(icon_path)
            app.setWindowIcon(icon)
            win.setWindowIcon(icon)
            break

    win.show()
    return app.exec_()
