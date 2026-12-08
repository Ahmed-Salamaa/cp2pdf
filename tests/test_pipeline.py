import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.core import arabic_renderer, tools
from cp2pdf.core.code_processor import compute_kactl_hash, preprocess_code_file
from cp2pdf.core.md_converter import pre_process_md
from cp2pdf.core.pipeline import generate_preview_tex_string, run_build_pipeline
from cp2pdf.core.profile import BuildProfile, CodeConfig, ItemOverride, get_preset_profile
from cp2pdf.core.tex_builder import generate_master_tex, strip_first_latex_heading
from cp2pdf.core.unicode_utils import (
    contains_arabic,
    wrap_arabic_runs_for_latex,
    wrap_arabic_runs_for_listings,
    wrap_arabic_runs_in_plain_latex,
)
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

    def test_arabic_detection_wrapping_and_tex_generation(self):
        self.assertTrue(contains_arabic("خوارزمية ديكسترا"))
        self.assertFalse(contains_arabic("dijkstra.cpp"))

        self.assertEqual(wrap_arabic_runs_in_plain_latex("ماتجرب.cpp"), r"\cpAr{ماتجرب}.cpp")
        wrapped_code = wrap_arabic_runs_for_listings("// خوارزمية a[i] 100%")
        self.assertEqual(wrapped_code, r"// %*\cpAr{خوارزمية}*) a[i] 100%")

        frag = (
            "\\subsection{خوارزمية}\n"
            "\\label{sec:ar}\n"
            "\\href{https://example.com/عربي}{نص الرابط}\n"
            "\\begin{lstlisting}\n"
            "// تعليق عربي\n"
            "\\end{lstlisting}\n"
        )
        wrapped_frag = wrap_arabic_runs_for_latex(frag)
        self.assertIn(r"\subsection{\cpAr{خوارزمية}}", wrapped_frag)
        self.assertIn(r"\label{sec:ar}", wrapped_frag)
        self.assertIn(r"\href{https://example.com/عربي}{\cpAr{نص الرابط}}", wrapped_frag)
        self.assertIn(r"// %*\cpAr{تعليق عربي}*)", wrapped_frag)

        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            build_dir = os.path.join(tmp, "build")
            tex_dir = os.path.join(tmp, "tex_out")
            os.makedirs(os.path.join(repo, "عربي"), exist_ok=True)
            os.makedirs(build_dir, exist_ok=True)
            os.makedirs(tex_dir, exist_ok=True)

            ar_cpp = os.path.join(repo, "عربي", "ماتجرب.cpp")
            with open(ar_cpp, "w", encoding="utf-8") as f:
                f.write("// خوارزمية البحث\nint solve(int x) { return x; }\n")
            ar_md = os.path.join(repo, "ملاحظات.md")
            with open(ar_md, "w", encoding="utf-8") as f:
                f.write("# مقدمة\n\nنص عربي مع تعقيد $O(N \\log N)$.\n")

            # KACTL hash remains invariant of Arabic wrapping
            with open(ar_cpp, "r", encoding="utf-8") as rf:
                expected_hash = compute_kactl_hash(rf.read(), ext=".cpp")
            proc_cpp, meta = preprocess_code_file(ar_cpp, build_dir, CodeConfig(), ascii_safe=False, arabic_escape=True)
            self.assertEqual(meta["hash"], expected_hash)
            self.assertTrue(os.path.basename(proc_cpp).isascii())
            with open(proc_cpp, "r", encoding="utf-8") as pf:
                self.assertIn(r"%*\cpAr{خوارزمية البحث}*)", pf.read())

            # Test XeTeX / Tectonic and LuaTeX Arabic preambles + bundled font staging
            p = get_preset_profile("default")
            p.project.target_dir = repo
            p.cover.cover_title = "مرجع المسابقات"
            p.typography.arabic_support = "on"

            xe_tex = os.path.join(tex_dir, "xe.tex")
            generate_master_tex([ar_cpp], [proc_cpp], repo, xe_tex, profile=p, effective_engine="xelatex", arabic_active=True)
            self.assertTrue(os.path.isfile(os.path.join(tex_dir, "cp2pdf_ar_regular.ttf")))
            self.assertTrue(os.path.isfile(os.path.join(tex_dir, "cp2pdf_ar_bold.ttf")))
            with open(xe_tex, "r", encoding="utf-8") as xf:
                xe_src = xf.read()
            self.assertIn(r"\TeXXeTstate=1", xe_src)
            self.assertIn(r"\DeclareRobustCommand{\cpAr}", xe_src)
            self.assertIn(r"\beginR", xe_src)
            self.assertIn(r"Script=Arabic", xe_src)
            self.assertNotIn(r"Renderer=HarfBuzz", xe_src)
            self.assertIn(r"\cpAr{مرجع المسابقات}", xe_src)

            lua_tex = os.path.join(tex_dir, "lua.tex")
            generate_master_tex([ar_cpp], [proc_cpp], repo, lua_tex, profile=p, effective_engine="lualatex", arabic_active=True)
            with open(lua_tex, "r", encoding="utf-8") as lf:
                lua_src = lf.read()
            self.assertIn(r"Renderer=HarfBuzz", lua_src)
            self.assertIn(r"\textdir TRT", lua_src)

            # Fallback warning when neither a Unicode TeX engine nor vector Arabic renderer is available
            p_fb = get_preset_profile("default")
            p_fb.project.target_dir = repo
            p_fb.project.output_dir = os.path.join(tmp, "fb_out")
            p_fb.project.latex_engine = "pdflatex"
            p_fb.project.compile_passes = 1
            with mock.patch("cp2pdf.core.tools.is_unicode_engine_available", return_value=False):
                with mock.patch("cp2pdf.core.arabic_renderer.is_available", return_value=False):
                    fb_res = run_build_pipeline(p_fb)
            self.assertTrue(any("Arabic text detected" in w for w in fb_res.warnings), fb_res.warnings)

            # End-to-end pdflatex + vector Arabic snippet rendering (even with Unicode engines disabled)
            if arabic_renderer.is_available():
                vec_repo = os.path.join(tmp, "vec_repo")
                vec_out = os.path.join(tmp, "vec_out")
                os.makedirs(vec_repo, exist_ok=True)
                with open(os.path.join(vec_repo, "segment_tree.cpp"), "w", encoding="utf-8") as sf:
                    sf.write(
                        "#include <vector>\n"
                        "// خوارزمية شجرة المقاطع\n"
                        "struct LazySegTree {\n"
                        "    int n;\n"
                        "    // تجربةdddddتجربة\n"
                        "};\n"
                    )
                with open(os.path.join(vec_repo, "ملاحظات.md"), "w", encoding="utf-8") as mf:
                    mf.write("# ملخص\nنص عربي مع تعقيد $O(\\log N)$.\n")

                p_vec = get_preset_profile("default")
                p_vec.project.target_dir = vec_repo
                p_vec.project.output_dir = vec_out
                p_vec.project.latex_engine = "pdflatex"
                p_vec.project.compile_passes = 1
                p_vec.project.output_format = "both"
                p_vec.cover.cover_title = "مرجع المسابقات"
                with mock.patch("cp2pdf.core.tools.is_unicode_engine_available", return_value=False):
                    vec_res = run_build_pipeline(p_vec)
                self.assertTrue(vec_res.success, vec_res.log_text)
                self.assertTrue(os.path.exists(vec_res.artifacts[0].pdf_path))
                self.assertGreaterEqual(vec_res.artifacts[0].page_count, 1)
                with open(vec_res.artifacts[0].tex_path, "r", encoding="utf-8") as tf:
                    vec_tex = tf.read()
                self.assertIn(r"\cpArImg{", vec_tex)
                display_lines = "\n".join(
                    ln for ln in vec_tex.splitlines() if not ln.startswith(r"\typeout{CP2PDF_FILE:")
                )
                self.assertNotIn("?????", display_lines)

            # Real end-to-end Unicode compilation when an engine is installed on this host
            if any(tools.is_unicode_engine_available(e) for e in ("xelatex", "lualatex", "tectonic")):
                p_real = get_preset_profile("icpc_world_finals")
                p_real.project.target_dir = repo
                p_real.project.output_dir = os.path.join(tmp, "real_ar_out")
                p_real.cover.cover_title = "مرجع المسابقات"
                real_res = run_build_pipeline(p_real)
                self.assertTrue(real_res.success, real_res.log_text)
                self.assertTrue(os.path.exists(real_res.artifacts[0].pdf_path))
                self.assertGreaterEqual(real_res.artifacts[0].page_count, 1)

    def test_latex_overflow_protections_and_heading_styles(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            long_dir = os.path.join(repo, "Very_Long_Category_Name_For_Competitive_Programming")
            os.makedirs(long_dir, exist_ok=True)
            long_cpp = os.path.join(long_dir, "super_long_algorithm_implementation_with_many_underscores.cpp")
            with open(long_cpp, "w", encoding="utf-8") as f:
                f.write(
                    "// https://example.com/very/long/path/with/many/segments/for/testing/wrapping\n"
                    "long long super_long_identifier_name_that_should_wrap_cleanly_inside_narrow_columns = 123456789012345LL;\n"
                )

            for hstyle in ("Shaded Banner", "Underlined Bold", "Uppercase Bold"):
                p = get_preset_profile("icpc_world_finals")
                p.project.target_dir = repo
                p.project.output_dir = os.path.join(tmp, f"out_{hstyle.replace(' ', '_')}")
                p.project.compile_passes = 1
                p.project.output_format = "both"
                p.page.columns = 3
                p.code.show_line_numbers = "left"
                p.toc.include_file_summary_table = True
                p.cover.cover_subtitle = "owner/very_long_repository_name_here"
                p.sections.heading_style = hstyle

                res = run_build_pipeline(p)
                self.assertTrue(res.success, f"{hstyle} failed: {res.log_text}")
                self.assertTrue(os.path.exists(res.artifacts[0].pdf_path))
                self.assertGreaterEqual(res.artifacts[0].page_count, 1)

                with open(res.artifacts[0].tex_path, "r", encoding="utf-8") as tf:
                    tex_src = tf.read()
                self.assertIn("columns=fullflexible", tex_src)
                self.assertIn("xleftmargin=2.2em", tex_src)
                self.assertIn(r"\cpBrk{}", tex_src)
                if hstyle == "Shaded Banner":
                    self.assertIn(r"\parbox", tex_src)
                    self.assertIn(r"\section[", tex_src)
                elif hstyle == "Underlined Bold":
                    self.assertIn(r"\cpUline{", tex_src)
                    self.assertIn(r"\section[", tex_src)


if __name__ == "__main__":
    unittest.main()
