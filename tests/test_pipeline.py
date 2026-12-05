import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.core.md_converter import pre_process_md
from cp2pdf.core.pipeline import generate_preview_tex_string, run_build_pipeline
from cp2pdf.core.profile import BuildProfile, ItemOverride, get_preset_profile
from cp2pdf.core.tex_builder import strip_first_latex_heading
from cp2pdf.main import run_app


class TestAdvancedPipeline(unittest.TestCase):
    def test_fence_safe_markdown_and_unique_svg(self):
        with tempfile.TemporaryDirectory() as tmp:
            dir_a = os.path.join(tmp, "A")
            dir_b = os.path.join(tmp, "B")
            build_dir = os.path.join(tmp, "build")
            os.makedirs(dir_a)
            os.makedirs(dir_b)
            os.makedirs(build_dir)

            md_a = os.path.join(dir_a, "note.md")
            md_b = os.path.join(dir_b, "note.md")
            svg = '<svg width="40" height="20" xmlns="http://www.w3.org/2000/svg"><rect width="40" height="20"/></svg>'
            with open(md_a, "w", encoding="utf-8") as f:
                f.write(f"# 1. Topic\n```python\n# 2. keep comment inside fence\n```\n{svg}\n")
            with open(md_b, "w", encoding="utf-8") as f:
                f.write(f"# Heading B\n{svg}\n")

            out_a = pre_process_md(md_a, build_dir)
            out_b = pre_process_md(md_b, build_dir)
            with open(out_a, "r", encoding="utf-8") as f:
                txt_a = f.read()
            self.assertIn("# Topic", txt_a)
            self.assertIn("# 2. keep comment inside fence", txt_a)
            self.assertNotEqual(out_a, out_b)

    def test_balanced_brace_strip_heading(self):
        tex = r"\subsection{\texorpdfstring{Topic \textbf{1}}{Topic 1}}\label{topic-1}" + "\nBody text\n"
        stripped = strip_first_latex_heading(tex)
        self.assertEqual(stripped.strip(), "Body text")

    def test_split_modes_and_overrides_and_cli_build(self):
        sample_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "samples", "sample_repo"))

        with tempfile.TemporaryDirectory() as tmp:
            p = get_preset_profile("icpc_world_finals")
            p.project.target_dir = sample_dir
            p.project.output_dir = os.path.join(tmp, "split_out")
            p.project.split_documents = "docs_and_code"
            p.item_overrides["Math/math.cpp"] = ItemOverride(
                title="Number Theory Core",
                complexity="O(log N)",
                notes_before="Verified on 64-bit inputs.",
            )
            res = run_build_pipeline(p)
            self.assertTrue(res.success, res.log_text)
            self.assertEqual(len(res.artifacts), 2)
            for art in res.artifacts:
                self.assertTrue(os.path.exists(art.pdf_path))
                self.assertGreaterEqual(art.page_count, 1)

            p.project.split_documents = "per_top_folder"
            tex_str, stats = generate_preview_tex_string(p)
            self.assertIn("Number Theory Core", tex_str)
            self.assertEqual(stats["files"], 5)

            cli_out = os.path.join(tmp, "cli_out")
            rc = run_app(["build", sample_dir, "-o", cli_out, "--preset", "print_ink_saver", "--columns", "2"])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.exists(os.path.join(cli_out, "CP_Template.pdf")))

    def test_pdflatex_sanitizes_unicode_emojis_and_bullets(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            out = os.path.join(tmp, "out")
            os.makedirs(repo)
            with open(os.path.join(repo, "settings.txt"), "w", encoding="utf-8") as f:
                f.write("Run In Terminal: ✔️\nSave All Files Before Run: ✔️\nBox: ┌───┐\n")
            with open(os.path.join(repo, "fast.cpp"), "w", encoding="utf-8") as f:
                f.write("// 🚀 Fast IO ✅\n#include <iostream>\nint main() { return 0; }\n")
            with open(os.path.join(repo, "notes.md"), "w", encoding="utf-8") as f:
                f.write("# Notes\n\n- Run In Terminal: ✔️\n\n```cpp\n// ✔️ inside fence\nint x = 1;\n```\n")

            p = get_preset_profile("default")
            p.project.target_dir = repo
            p.project.output_dir = out
            p.project.latex_engine = "pdflatex"
            p.project.passes = 1
            res = run_build_pipeline(p)
            self.assertTrue(res.success, res.log_text)
            self.assertEqual(len(res.artifacts), 1)
            self.assertTrue(os.path.exists(res.artifacts[0].pdf_path))
            self.assertGreaterEqual(res.artifacts[0].page_count, 1)


if __name__ == "__main__":
    unittest.main()
