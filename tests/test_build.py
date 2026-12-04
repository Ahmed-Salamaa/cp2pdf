import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.core.md_converter import convert_markdown_files
from cp2pdf.core.pdf_compiler import compile_pdf
from cp2pdf.core.scanner import flatten_selected_files, scan_directory
from cp2pdf.core.tex_builder import generate_master_tex


def test_full_pipeline():
    sample_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "samples", "sample_repo"))
    tree = scan_directory(sample_dir)
    assert tree is not None

    selected_files = flatten_selected_files(tree)
    assert len(selected_files) == 5, f"Expected 5 files, found {len(selected_files)}"

    with tempfile.TemporaryDirectory() as tmpdir:
        build_dir = os.path.join(tmpdir, "build")
        os.makedirs(build_dir)

        processed_files = convert_markdown_files(selected_files, build_dir)
        assert len(processed_files) == len(selected_files)

        master_tex = os.path.join(tmpdir, "master.tex")
        generate_master_tex(selected_files, processed_files, sample_dir, master_tex)
        assert os.path.exists(master_tex)

        outcome = compile_pdf(master_tex)
        assert outcome.success and os.path.exists(master_tex.replace(".tex", ".pdf"))


class TestBuildIntegration(unittest.TestCase):
    def test_sample_repo_pipeline(self):
        test_full_pipeline()


if __name__ == "__main__":
    unittest.main()
