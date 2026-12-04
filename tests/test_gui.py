import os
import sys
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_PLATFORMTHEME"] = ""

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from PyQt5 import QtCore, QtWidgets

from cp2pdf.core.profile import BuildProfile
from cp2pdf.gui.app import CP2PDFStudioWindow


class TestGuiHeadless(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_studio_window_loads_and_previews(self):
        sample_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "samples", "sample_repo"))
        profile = BuildProfile()
        profile.project.target_dir = sample_dir

        win = CP2PDFStudioWindow(initial_profile=profile)
        self.assertEqual(win.center_tabs.count(), 10)
        self.assertIn("\\begin{document}", win.tex_preview.toPlainText())

        top_count = win.tree_panel.tree.topLevelItemCount()
        self.assertEqual(top_count, 5)
        first_folder = win.tree_panel.tree.topLevelItem(0)
        self.assertFalse(first_folder.isExpanded())
        self.assertEqual(len(win.tree_panel.get_selected_paths()), 5)
        first_folder.setCheckState(0, QtCore.Qt.Unchecked)
        self.assertEqual(len(win.tree_panel.get_selected_paths()), 4)
        first_folder.setCheckState(0, QtCore.Qt.Checked)
        self.assertEqual(len(win.tree_panel.get_selected_paths()), 5)

        idx = win.preset_combo.findData("icpc_world_finals")
        self.assertGreaterEqual(idx, 0)
        win.preset_combo.setCurrentIndex(idx)
        win._apply_selected_preset()
        self.assertEqual(win.profile.page.columns, 3)
        self.assertIn("\\begin{multicols*}{3}", win.tex_preview.toPlainText())

        win.resize(1440, 880)
        win.show()
        self.app.processEvents()
        pix = win.grab()
        self.assertFalse(pix.isNull())
        win.close()


if __name__ == "__main__":
    unittest.main()
