"""Right-hand PyQt5 pane: background build worker, rendered PDF page viewer, and compiler log."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import List, Optional

from PyQt5 import QtCore, QtGui, QtWidgets

from cp2pdf.core.pipeline import BuildResult, run_build_pipeline
from cp2pdf.core.profile import BuildProfile


class BuildWorker(QtCore.QThread):
    progress = QtCore.pyqtSignal(str)
    finished_result = QtCore.pyqtSignal(object)

    def __init__(self, profile: BuildProfile, selected_files: Optional[List[str]] = None):
        super().__init__()
        self.profile = profile.clone()
        self.selected_files = selected_files

    def run(self) -> None:
        res = run_build_pipeline(
            self.profile,
            selected_files=self.selected_files,
            progress_callback=lambda m: self.progress.emit(m),
        )
        self.finished_result.emit(res)


class PdfPreviewPane(QtWidgets.QWidget):
    """Displays rendered PDF pages via pdftoppm with zoom, paging, budget indicator, and compiler log."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._temp_render_dir = tempfile.mkdtemp(prefix="cp2pdf_gui_pages_")
        self._page_images: List[str] = []
        self._current_page_idx = 0
        self._zoom = 1.0
        self._last_result: Optional[BuildResult] = None

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        status_row = QtWidgets.QHBoxLayout()
        self.budget_badge = QtWidgets.QLabel("Pages: -- / 25")
        self.budget_badge.setObjectName("BudgetOk")
        self.metrics_lbl = QtWidgets.QLabel("Ready to compile")
        self.metrics_lbl.setObjectName("MutedLabel")
        status_row.addWidget(self.budget_badge)
        status_row.addWidget(self.metrics_lbl, 1)
        layout.addLayout(status_row)

        ctrl_row = QtWidgets.QHBoxLayout()
        ctrl_row.setSpacing(4)
        self.artifact_combo = QtWidgets.QComboBox()
        self.artifact_combo.currentIndexChanged.connect(self._on_artifact_changed)

        self.prev_btn = QtWidgets.QPushButton("Prev")
        self.page_lbl = QtWidgets.QLabel("0 / 0")
        self.page_lbl.setAlignment(QtCore.Qt.AlignCenter)
        self.page_lbl.setMinimumWidth(52)
        self.next_btn = QtWidgets.QPushButton("Next")

        self.zoom_out_btn = QtWidgets.QPushButton("-")
        self.zoom_reset_btn = QtWidgets.QPushButton("100%")
        self.zoom_in_btn = QtWidgets.QPushButton("+")
        self.open_ext_btn = QtWidgets.QPushButton("Open PDF")

        self.prev_btn.clicked.connect(lambda: self._go_page(-1))
        self.next_btn.clicked.connect(lambda: self._go_page(1))
        self.zoom_out_btn.clicked.connect(lambda: self._set_zoom(self._zoom - 0.15))
        self.zoom_reset_btn.clicked.connect(lambda: self._set_zoom(1.0))
        self.zoom_in_btn.clicked.connect(lambda: self._set_zoom(self._zoom + 0.15))
        self.open_ext_btn.clicked.connect(self._open_external)

        ctrl_row.addWidget(self.artifact_combo, 1)
        ctrl_row.addWidget(self.prev_btn)
        ctrl_row.addWidget(self.page_lbl)
        ctrl_row.addWidget(self.next_btn)
        ctrl_row.addWidget(self.zoom_out_btn)
        ctrl_row.addWidget(self.zoom_reset_btn)
        ctrl_row.addWidget(self.zoom_in_btn)
        ctrl_row.addWidget(self.open_ext_btn)
        layout.addLayout(ctrl_row)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(QtCore.Qt.AlignCenter)
        self.page_canvas = QtWidgets.QLabel("Compile to render live PDF pages.")
        self.page_canvas.setAlignment(QtCore.Qt.AlignCenter)
        self.scroll.setWidget(self.page_canvas)
        splitter.addWidget(self.scroll)

        log_box = QtWidgets.QWidget()
        log_layout = QtWidgets.QVBoxLayout(log_box)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.setSpacing(2)
        log_hdr = QtWidgets.QLabel("Compiler Output")
        log_hdr.setObjectName("MutedLabel")
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setObjectName("CodeEditor")
        self.log_view.setReadOnly(True)
        log_layout.addWidget(log_hdr)
        log_layout.addWidget(self.log_view)
        splitter.addWidget(log_box)
        splitter.setSizes([520, 140])

        layout.addWidget(splitter)

    def append_log(self, msg: str) -> None:
        self.log_view.appendPlainText(msg)

    def show_build_result(self, result: BuildResult, budget_limit: int) -> None:
        self._last_result = result
        if result.log_text:
            self.log_view.setPlainText(result.log_text)

        over_budget = budget_limit > 0 and result.total_pages > budget_limit
        self.budget_badge.setText(f"Pages: {result.total_pages} / {budget_limit}" if budget_limit > 0 else f"Pages: {result.total_pages}")
        self.budget_badge.setObjectName("BudgetWarn" if (over_budget or not result.success) else "BudgetOk")
        self.budget_badge.style().unpolish(self.budget_badge)
        self.budget_badge.style().polish(self.budget_badge)

        status = "Compiled" if result.success else "Failed"
        self.metrics_lbl.setText(f"{status} in {result.duration_seconds}s | {result.total_files} files | {result.total_lines} lines")

        self.artifact_combo.blockSignals(True)
        self.artifact_combo.clear()
        for art in result.artifacts:
            if art.pdf_path and os.path.exists(art.pdf_path):
                self.artifact_combo.addItem(f"{art.label} ({art.page_count}p)", art.pdf_path)
        self.artifact_combo.blockSignals(False)

        if self.artifact_combo.count() > 0:
            self._render_pdf(self.artifact_combo.itemData(0))
        else:
            self._page_images = []
            self.page_lbl.setText("0 / 0")
            err_msg = "\n".join(result.errors) if result.errors else "No PDF generated (check output format or compiler log)."
            self.page_canvas.setPixmap(QtGui.QPixmap())
            self.page_canvas.setText(err_msg)

    def _on_artifact_changed(self, idx: int) -> None:
        if idx >= 0:
            pdf_path = self.artifact_combo.itemData(idx)
            if pdf_path:
                self._render_pdf(pdf_path)

    def _render_pdf(self, pdf_path: str) -> None:
        for fn in os.listdir(self._temp_render_dir):
            try:
                os.unlink(os.path.join(self._temp_render_dir, fn))
            except OSError:
                pass
        self._page_images = []
        self._current_page_idx = 0

        if not shutil.which("pdftoppm"):
            self.page_canvas.setText(f"PDF ready at:\n{pdf_path}\n(Install poppler 'pdftoppm' for inline page previews.)")
            return

        prefix = os.path.join(self._temp_render_dir, "page")
        subprocess.run(
            ["pdftoppm", "-png", "-r", "130", pdf_path, prefix],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        imgs = sorted(
            os.path.join(self._temp_render_dir, f)
            for f in os.listdir(self._temp_render_dir)
            if f.endswith(".png")
        )
        self._page_images = imgs
        self._display_current_page()

    def _display_current_page(self) -> None:
        if not self._page_images:
            self.page_lbl.setText("0 / 0")
            return
        self._current_page_idx = max(0, min(self._current_page_idx, len(self._page_images) - 1))
        self.page_lbl.setText(f"{self._current_page_idx + 1} / {len(self._page_images)}")
        pix = QtGui.QPixmap(self._page_images[self._current_page_idx])
        if pix.isNull():
            self.page_canvas.setText("Failed to load rendered page.")
            return
        avail_w = max(320, self.scroll.viewport().width() - 28)
        target_w = int(avail_w * self._zoom)
        scaled = pix.scaledToWidth(target_w, QtCore.Qt.SmoothTransformation)
        self.page_canvas.setPixmap(scaled)

    def _go_page(self, delta: int) -> None:
        if self._page_images:
            self._current_page_idx = max(0, min(len(self._page_images) - 1, self._current_page_idx + delta))
            self._display_current_page()

    def _set_zoom(self, val: float) -> None:
        self._zoom = max(0.4, min(2.5, round(val, 2)))
        self.zoom_reset_btn.setText(f"{int(self._zoom * 100)}%")
        self._display_current_page()

    def _open_external(self) -> None:
        idx = self.artifact_combo.currentIndex()
        if idx >= 0:
            path = self.artifact_combo.itemData(idx)
            if path and os.path.exists(path):
                QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))

    def cleanup(self) -> None:
        shutil.rmtree(self._temp_render_dir, ignore_errors=True)
