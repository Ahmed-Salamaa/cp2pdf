"""Pre-warm Tectonic's LaTeX package cache for zero-download offline CP2PDF binaries."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.core import tools
from cp2pdf.core.pipeline import run_build_pipeline
from cp2pdf.core.profile import get_preset_profile


_SAMPLE_FILES = {
    "Graphs/dijkstra.cpp": (
        "#pragma once\n#include <bits/stdc++.h>\nusing namespace std;\n"
        "// Shortest paths in weighted graph\n"
        "vector<long long> dijkstra(int s, int n) {\n"
        "    return vector<long long>(n, 0);\n}\n"
    ),
    "Math/sieve.c": "int is_prime(int x) { return x > 1; }\n",
    "Strings/kmp.py": "def prefix_function(s):\n    return [0] * len(s)\n",
    "Misc/Main.java": "public class Main { public static void main(String[] args) {} }\n",
    "Misc/lib.rs": "pub fn add(a: i32, b: i32) -> i32 { a + b }\n",
    "Misc/util.go": "package main\nfunc helper() int { return 42 }\n",
    "Misc/run.sh": "#!/usr/bin/env bash\necho ok\n",
    "Arabic/ماتجرب.cpp": (
        "// خوارزمية ديكسترا لحساب أقصر مسار\n"
        "int solve_ar(int n) {\n"
        "    // تهيئة القيم\n"
        "    return n * 2;\n}\n"
    ),
    "Notes/guide.md": (
        "# Reference Guide\n\n"
        "**Bold**, *italic*, and inline code `O(n log n)` plus math $\\sum_{i=1}^{n} i = \\frac{n(n+1)}{2}$.\n\n"
        "| Algo | Complexity |\n|---|---|\n| Dijkstra | $O((V+E)\\log V)$ |\n\n"
        "<svg width=\"120\" height=\"30\" viewBox=\"0 0 120 30\" xmlns=\"http://www.w3.org/2000/svg\">"
        "<rect x=\"2\" y=\"2\" width=\"116\" height=\"26\" fill=\"none\" stroke=\"#222\"/>"
        "<text x=\"12\" y=\"19\" font-size=\"11\">Graph Flow</text></svg>\n"
    ),
    "Arabic/ملاحظات.md": (
        "# ملاحظات المسابقات\n\n"
        "تطبيق عملي مع تعقيد زمني $O(N \\log N)$ وجدول مختصر.\n\n"
        "| الخوارزمية | التعقيد |\n|---|---|\n| البحث الثنائي | $O(\\log N)$ |\n"
    ),
}


def _create_synthetic_repo(repo_dir: str) -> None:
    for rel, content in _SAMPLE_FILES.items():
        dest = os.path.join(repo_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)


def _archive_cache_dir(cache_dir: str, out_archive: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_archive)), exist_ok=True)
    with tarfile.open(out_archive, "w:gz") as tf:
        for root, dirs, files in os.walk(cache_dir):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".cp2pdf_seeded"))
            for fn in sorted(files):
                if fn.startswith(".cp2pdf_seeded") or fn.endswith((".lock", ".tmp")):
                    continue
                full = os.path.join(root, fn)
                if not os.path.isfile(full):
                    continue
                rel = os.path.relpath(full, cache_dir).replace("\\", "/")
                tf.add(full, arcname=rel)


def prewarm(tools_dir: str, output_archive: str) -> None:
    abs_tools = os.path.abspath(tools_dir)
    if os.path.isdir(abs_tools):
        os.environ["PATH"] = abs_tools + os.pathsep + os.environ.get("PATH", "")

    with tempfile.TemporaryDirectory(prefix="cp2pdf_prewarm_") as tmp:
        cache_dir = os.path.join(tmp, "tectonic_cache")
        os.makedirs(cache_dir, exist_ok=True)
        os.environ["TECTONIC_CACHE_DIR"] = cache_dir
        os.environ["CP2PDF_TECTONIC_OFFLINE"] = "0"

        repo_dir = os.path.join(tmp, "repo")
        _create_synthetic_repo(repo_dir)

        print(f"Pre-warming Tectonic cache into: {cache_dir}")
        for idx, preset_name in enumerate(
            ["default", "icpc_world_finals", "classic_kactl", "study_handbook", "print_ink_saver"]
        ):
            prof = get_preset_profile(preset_name)
            prof.project.target_dir = repo_dir
            prof.project.output_dir = os.path.join(tmp, f"out_{preset_name}")
            prof.project.latex_engine = "tectonic"
            prof.typography.arabic_support = "on"
            prof.typography.enable_microtype = True
            prof.typography.line_spacing = 1.08
            prof.cover.cover_title = f"Prewarm {preset_name} — مرجع"
            if preset_name == "classic_kactl":
                prof.code.code_style = "Black Border Only"

            res = run_build_pipeline(prof)
            if not res.success:
                raise RuntimeError(f"Prewarm failed on preset '{preset_name}': {res.errors}")
            print(f"  Preset OK: {preset_name} ({res.total_pages} pages)")

            if idx == 0 and res.artifacts and res.artifacts[0].pdf_path:
                pdf_copy = os.path.join(repo_dir, "Notes", "sheet.pdf")
                shutil.copy2(res.artifacts[0].pdf_path, pdf_copy)

        # Warm alternate style/typography combinations on a small 2-file subset
        small_files = [
            os.path.join(repo_dir, "Graphs", "dijkstra.cpp"),
            os.path.join(repo_dir, "Arabic", "ملاحظات.md"),
        ]
        variant_specs = [
            {"font_family": "Computer Modern Sans", "heading_style": "Small Caps", "mono": "Courier"},
            {"font_family": "Times", "heading_style": "Shaded Banner", "mono": "DejaVu Sans Mono"},
            {"font_family": "Libertinus", "heading_style": "Underlined Bold", "mono": "Default"},
            {"font_family": "Palatino", "heading_style": "Uppercase Bold", "mono": "Default"},
            {"font_family": "Charter", "heading_style": "Italic", "mono": "Default"},
        ]
        for idx, spec in enumerate(variant_specs):
            prof = get_preset_profile("default")
            prof.project.target_dir = repo_dir
            prof.project.output_dir = os.path.join(tmp, f"out_var_{idx}")
            prof.project.latex_engine = "tectonic"
            prof.typography.arabic_support = "on"
            prof.typography.font_family = spec["font_family"]
            prof.typography.mono_font_family = spec["mono"]
            prof.sections.heading_style = spec["heading_style"]
            res = run_build_pipeline(prof, selected_files=small_files)
            if not res.success:
                print(f"  Variant note ({spec['font_family']}): {res.errors}")
            else:
                print(f"  Variant OK: {spec['font_family']} / {spec['heading_style']}")

        sample_repo = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "samples", "sample_repo"))
        for sample_preset in ("default", "icpc_world_finals"):
            sprof = get_preset_profile(sample_preset)
            sprof.project.target_dir = sample_repo
            sprof.project.output_dir = os.path.join(tmp, f"out_sample_{sample_preset}")
            sprof.project.latex_engine = "tectonic"
            sprof.typography.arabic_support = "auto"
            sres = run_build_pipeline(sprof)
            if not sres.success:
                raise RuntimeError(f"Prewarm failed on sample_repo ({sample_preset}): {sres.errors}\n{sres.log_text}")
            print(f"  Sample OK: {sample_preset} ({sres.total_pages} pages)")

        cached_files = sum(len(fs) for _, _, fs in os.walk(cache_dir))
        print(f"Tectonic cache contents ({cached_files} files): {sorted(os.listdir(cache_dir))}")

        _archive_cache_dir(cache_dir, output_archive)
        size_mb = os.path.getsize(output_archive) / (1024 * 1024)
        print(f"Created Tectonic offline cache archive: {output_archive} ({size_mb:.2f} MiB)")

        # Strict offline self-verification against an empty cache directory
        verify_cache = os.path.join(tmp, "verify_cache")
        tools.ensure_tectonic_cache(cache_dir_override=verify_cache, archive_override=output_archive)
        os.environ["TECTONIC_CACHE_DIR"] = verify_cache
        os.environ["CP2PDF_TECTONIC_OFFLINE"] = "1"

        for label, tgt, ar_mode in (
            ("sample_repo", sample_repo, "auto"),
            ("arabic_repo", repo_dir, "on"),
        ):
            vprof = get_preset_profile("icpc_world_finals")
            vprof.project.target_dir = tgt
            vprof.project.output_dir = os.path.join(tmp, f"verify_{label}")
            vprof.project.latex_engine = "tectonic"
            vprof.typography.arabic_support = ar_mode
            vres = run_build_pipeline(vprof)
            if not vres.success:
                raise RuntimeError(f"Strict offline verification failed for {label}: {vres.errors}\n{vres.log_text}")
            print(f"  Strict offline verify OK ({label}): {vres.total_pages} pages")


def main() -> int:
    parser = argparse.ArgumentParser(description="Pre-warm Tectonic cache tarball for CP2PDF offline releases.")
    parser.add_argument("--tools-dir", required=True, help="Directory containing tectonic and pandoc binaries.")
    parser.add_argument("--output", required=True, help="Output .tar.gz archive path (e.g. tectonic_cache.tar.gz).")
    args = parser.parse_args()
    prewarm(args.tools_dir, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
