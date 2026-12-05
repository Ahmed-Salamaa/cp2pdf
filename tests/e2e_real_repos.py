#!/usr/bin/env python3
"""Comprehensive end-to-end stress test suite against real large CP repositories."""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from typing import Callable, List, Optional
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.core.pipeline import BuildResult, run_build_pipeline
from cp2pdf.core.profile import BUILTIN_PRESETS, BuildProfile, get_preset_profile
from cp2pdf.web.app import create_app


@dataclass
class CaseOutcome:
    repo: str
    case: str
    status: str  # "PASS", "FAIL", "SKIP"
    files: int
    pages: int
    duration_s: float
    detail: str = ""


def _clone_if_needed(url: str, dest: str) -> str:
    if os.path.isdir(dest) and os.listdir(dest):
        return dest
    subprocess.run(["git", "clone", "--depth", "1", url, dest], check=True)
    return dest


def _engine_is_usable(engine: str) -> tuple[bool, str]:
    if not shutil.which(engine):
        return False, f"{engine} not found on PATH"
    if engine == "pdflatex":
        return True, ""
    with tempfile.TemporaryDirectory() as tmp:
        tf = os.path.join(tmp, "probe.tex")
        with open(tf, "w", encoding="utf-8") as f:
            f.write("\\documentclass{article}\n\\usepackage{fontspec}\n\\begin{document}\nok\n\\end{document}\n")
        try:
            proc = subprocess.run(
                [engine, "-interaction=nonstopmode", "probe.tex"],
                cwd=tmp,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=30,
            )
        except Exception as exc:
            return False, str(exc)
        if proc.returncode == 0 and os.path.isfile(os.path.join(tmp, "probe.pdf")):
            return True, ""
        tail = " | ".join((proc.stdout or "").splitlines()[-4:])
        return False, f"{engine} environment missing fonts/format ({tail})"


def _assert_valid_pdf(path: Optional[str]) -> None:
    if not path or not os.path.isfile(path):
        raise AssertionError(f"Expected PDF missing: {path}")
    with open(path, "rb") as f:
        header = f.read(5)
    if header != b"%PDF-":
        raise AssertionError(f"Invalid PDF header {header!r} in {path}")


def _record(outcomes: List[CaseOutcome], outcome: CaseOutcome) -> None:
    outcomes.append(outcome)
    print(
        f"[{outcome.status}] {outcome.repo} :: {outcome.case} "
        f"({outcome.files} files, {outcome.pages} pages, {outcome.duration_s}s) — {outcome.detail}",
        flush=True,
    )


def _run_pipeline_case(
    repo_name: str,
    case_name: str,
    repo_dir: str,
    configure: Callable[[BuildProfile], None],
) -> CaseOutcome:
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory() as out_dir:
        profile = get_preset_profile("default")
        profile.project.target_dir = repo_dir
        profile.project.output_dir = out_dir
        configure(profile)
        res: BuildResult = run_build_pipeline(profile)
        dur = round(time.monotonic() - t0, 2)
        if not res.success or res.total_pages < 1 or not res.artifacts:
            err_msg = "; ".join(res.errors[:4]) or "build failed"
            return CaseOutcome(repo_name, case_name, "FAIL", res.total_files, res.total_pages, dur, err_msg)
        for art in res.artifacts:
            try:
                _assert_valid_pdf(art.pdf_path)
            except AssertionError as exc:
                return CaseOutcome(repo_name, case_name, "FAIL", res.total_files, res.total_pages, dur, str(exc))
        return CaseOutcome(
            repo_name,
            case_name,
            "PASS",
            res.total_files,
            res.total_pages,
            dur,
            f"{len(res.artifacts)} artifact(s)",
        )


def _call_wsgi(app, method: str, path: str, query: str = "", body: bytes = b"", content_type: str = "", sid: str = "e2e_web_session_token"):
    environ = {}
    setup_testing_defaults(environ)
    environ["REQUEST_METHOD"] = method
    environ["PATH_INFO"] = path
    environ["QUERY_STRING"] = query
    environ["CONTENT_LENGTH"] = str(len(body))
    environ["wsgi.input"] = io.BytesIO(body)
    environ["HTTP_X_CP2PDF_SESSION"] = sid
    if content_type:
        environ["CONTENT_TYPE"] = content_type
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    chunks = list(app(environ, start_response))
    return captured["status"], captured["headers"], b"".join(chunks)


def _run_web_e2e_case(repo_name: str, repo_dir: str) -> CaseOutcome:
    t0 = time.monotonic()
    files_payload = []
    for root, dirs, files in os.walk(repo_dir):
        if ".git" in dirs:
            dirs.remove(".git")
        for fn in sorted(files):
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, repo_dir).replace(os.sep, "/")
            if os.path.getsize(full) > 5 * 1024 * 1024:
                continue
            with open(full, "rb") as f:
                files_payload.append({"path": rel, "content_b64": base64.b64encode(f.read()).decode("ascii")})

    with tempfile.TemporaryDirectory() as data_dir:
        app = create_app(data_dir=data_dir)
        try:
            st, _, body = _call_wsgi(
                app,
                "POST",
                "/api/projects",
                body=json.dumps({"mode": "files", "preset": "icpc_world_finals", "files": files_payload}).encode("utf-8"),
                content_type="application/json",
            )
            if not st.startswith("201"):
                raise AssertionError(f"Create failed ({st}): {body[:200]!r}")
            proj = json.loads(body.decode("utf-8"))
            pid = proj["project_id"]

            if os.path.exists(os.path.join(data_dir, "projects", pid, "profile.json")):
                raise AssertionError("profile.json unexpectedly written to server project dir")

            prof = proj["profile"]
            prof["project"]["compile_passes"] = 1
            st_s, _, scan_b = _call_wsgi(
                app,
                "POST",
                f"/api/projects/{pid}/scan",
                body=json.dumps({"profile": prof}).encode("utf-8"),
                content_type="application/json",
            )
            if not st_s.startswith("200"):
                raise AssertionError(f"Scan failed ({st_s}): {scan_b[:200]!r}")

            st_b, _, build_b = _call_wsgi(
                app,
                "POST",
                f"/api/projects/{pid}/build",
                query="wait=1",
                body=json.dumps({"profile": prof}).encode("utf-8"),
                content_type="application/json",
            )
            if not st_b.startswith("200"):
                raise AssertionError(f"Build HTTP {st_b}: {build_b[:200]!r}")
            job = json.loads(build_b.decode("utf-8"))
            if job["status"] != "completed" or job["total_pages"] < 1:
                raise AssertionError(f"Build failed: {job.get('errors')}")

            jid = job["job_id"]
            art_id = job["artifacts"][0]["id"]
            st_p, _, png = _call_wsgi(app, "GET", f"/api/jobs/{jid}/page/{art_id}/1.png")
            if not st_p.startswith("200") or not png.startswith(b"\x89PNG\r\n\x1a\n"):
                raise AssertionError(f"Page 1 PNG render failed ({st_p})")

            st_z, _, zbytes = _call_wsgi(app, "GET", f"/api/jobs/{jid}/download/bundle.zip")
            if not st_z.startswith("200"):
                raise AssertionError(f"Bundle download failed ({st_z})")
            with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
                if "cp2pdf.profile.json" not in zf.namelist():
                    raise AssertionError("bundle.zip missing cp2pdf.profile.json")

            app.manager.run_maintenance()
            app.manager.close()
            dur = round(time.monotonic() - t0, 2)
            return CaseOutcome(repo_name, "web_e2e_stateless_build", "PASS", job["total_files"], job["total_pages"], dur, "scan+build+png+zip")
        except Exception as exc:
            app.manager.close()
            dur = round(time.monotonic() - t0, 2)
            return CaseOutcome(repo_name, "web_e2e_stateless_build", "FAIL", 0, 0, dur, str(exc))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run comprehensive real-repo E2E build tests.")
    parser.add_argument("--target", choices=["all", "salamaa", "faraj"], default="all", help="Which repository suite to run.")
    parser.add_argument("--salamaa-dir", default=None, help="Path to local Ahmed-Salamaa/CP-Template clone.")
    parser.add_argument("--faraj-dir", default=None, help="Path to local Ahmad-Faraj/CP-Template clone.")
    parser.add_argument("--require-all-engines", action="store_true", help="Fail if xelatex or lualatex cannot compile fontspec.")
    args = parser.parse_args(argv)

    run_salamaa = args.target in ("all", "salamaa")
    run_faraj = args.target in ("all", "faraj")

    tmp_clone_root = None
    try:
        salamaa_dir = args.salamaa_dir
        faraj_dir = args.faraj_dir
        if (run_salamaa and not salamaa_dir) or (run_faraj and not faraj_dir):
            tmp_clone_root = tempfile.mkdtemp(prefix="cp2pdf_e2e_repos_")
            if run_salamaa and not salamaa_dir:
                salamaa_dir = _clone_if_needed(
                    "https://github.com/Ahmed-Salamaa/CP-Template.git",
                    os.path.join(tmp_clone_root, "Ahmed-Salamaa-CP-Template"),
                )
            if run_faraj and not faraj_dir:
                faraj_dir = _clone_if_needed(
                    "https://github.com/Ahmad-Faraj/CP-Template.git",
                    os.path.join(tmp_clone_root, "Ahmad-Faraj-CP-Template"),
                )

        engine_ok = {eng: _engine_is_usable(eng) for eng in ("xelatex", "lualatex")}
        outcomes: List[CaseOutcome] = []

        if run_salamaa and salamaa_dir:
            for preset_key in BUILTIN_PRESETS:
                def _cfg_preset(p: BuildProfile, k: str = preset_key) -> None:
                    loaded = get_preset_profile(k)
                    loaded.project.target_dir = p.project.target_dir
                    loaded.project.output_dir = p.project.output_dir
                    loaded.project.compile_passes = 1
                    p.__dict__.update(loaded.__dict__)

                _record(outcomes, _run_pipeline_case("Ahmed-Salamaa/CP-Template", f"preset:{preset_key}", salamaa_dir, _cfg_preset))

            for hstyle in ("Underlined Bold", "Shaded Banner", "Uppercase Bold", "Small Caps"):
                def _cfg_heading(p: BuildProfile, hs: str = hstyle) -> None:
                    loaded = get_preset_profile("icpc_world_finals")
                    loaded.project.target_dir = p.project.target_dir
                    loaded.project.output_dir = p.project.output_dir
                    loaded.project.compile_passes = 1
                    loaded.sections.heading_style = hs
                    p.__dict__.update(loaded.__dict__)

                _record(outcomes, _run_pipeline_case("Ahmed-Salamaa/CP-Template", f"heading:{hstyle}", salamaa_dir, _cfg_heading))

            def _cfg_strip(p: BuildProfile) -> None:
                loaded = get_preset_profile("classic_kactl")
                loaded.project.target_dir = p.project.target_dir
                loaded.project.output_dir = p.project.output_dir
                loaded.project.compile_passes = 1
                loaded.code.strip_comments = True
                loaded.code.strip_includes = True
                loaded.code.strip_pragma_once = True
                loaded.code.show_code_hash = True
                loaded.toc.include_file_summary_table = True
                p.__dict__.update(loaded.__dict__)

            _record(outcomes, _run_pipeline_case("Ahmed-Salamaa/CP-Template", "strip+hashes+inventory", salamaa_dir, _cfg_strip))

            for split_mode in ("docs_and_code", "per_top_folder"):
                def _cfg_split(p: BuildProfile, sm: str = split_mode) -> None:
                    loaded = get_preset_profile("icpc_world_finals")
                    loaded.project.target_dir = p.project.target_dir
                    loaded.project.output_dir = p.project.output_dir
                    loaded.project.compile_passes = 1
                    loaded.project.split_documents = sm
                    p.__dict__.update(loaded.__dict__)

                _record(outcomes, _run_pipeline_case("Ahmed-Salamaa/CP-Template", f"split:{split_mode}", salamaa_dir, _cfg_split))

            for eng in ("xelatex", "lualatex"):
                usable, reason = engine_ok[eng]
                if not usable and not args.require_all_engines:
                    _record(outcomes, CaseOutcome("Ahmed-Salamaa/CP-Template", f"engine:{eng}", "SKIP", 0, 0, 0.0, reason))
                    continue

                def _cfg_eng(p: BuildProfile, e: str = eng) -> None:
                    loaded = get_preset_profile("icpc_world_finals")
                    loaded.project.target_dir = p.project.target_dir
                    loaded.project.output_dir = p.project.output_dir
                    loaded.project.compile_passes = 1
                    loaded.project.latex_engine = e
                    p.__dict__.update(loaded.__dict__)

                _record(outcomes, _run_pipeline_case("Ahmed-Salamaa/CP-Template", f"engine:{eng}", salamaa_dir, _cfg_eng))

            _record(outcomes, _run_web_e2e_case("Ahmed-Salamaa/CP-Template", salamaa_dir))

        if run_faraj and faraj_dir:
            for preset_key in ("icpc_world_finals", "classic_kactl"):
                def _cfg_faraj_preset(p: BuildProfile, k: str = preset_key) -> None:
                    loaded = get_preset_profile(k)
                    loaded.project.target_dir = p.project.target_dir
                    loaded.project.output_dir = p.project.output_dir
                    loaded.project.compile_passes = 1
                    p.__dict__.update(loaded.__dict__)

                _record(outcomes, _run_pipeline_case("Ahmad-Faraj/CP-Template", f"preset:{preset_key}", faraj_dir, _cfg_faraj_preset))

            def _cfg_faraj_strip(p: BuildProfile) -> None:
                loaded = get_preset_profile("print_ink_saver")
                loaded.project.target_dir = p.project.target_dir
                loaded.project.output_dir = p.project.output_dir
                loaded.project.compile_passes = 1
                loaded.code.strip_comments = True
                loaded.code.strip_includes = True
                p.__dict__.update(loaded.__dict__)

            _record(outcomes, _run_pipeline_case("Ahmad-Faraj/CP-Template", "print_ink_saver+strip", faraj_dir, _cfg_faraj_strip))

            usable_xe, reason_xe = engine_ok["xelatex"]
            if not usable_xe and not args.require_all_engines:
                _record(outcomes, CaseOutcome("Ahmad-Faraj/CP-Template", "engine:xelatex", "SKIP", 0, 0, 0.0, reason_xe))
            else:
                def _cfg_faraj_xe(p: BuildProfile) -> None:
                    loaded = get_preset_profile("icpc_world_finals")
                    loaded.project.target_dir = p.project.target_dir
                    loaded.project.output_dir = p.project.output_dir
                    loaded.project.compile_passes = 1
                    loaded.project.latex_engine = "xelatex"
                    p.__dict__.update(loaded.__dict__)

                _record(outcomes, _run_pipeline_case("Ahmad-Faraj/CP-Template", "engine:xelatex", faraj_dir, _cfg_faraj_xe))

        lines = [
            f"### CP2PDF Real-Repo E2E Results ({args.target})",
            "",
            "| Repository | Case | Status | Files | Pages | Time (s) | Notes |",
            "|---|---|---|---:|---:|---:|---|",
        ]
        failures = 0
        for o in outcomes:
            if o.status == "FAIL":
                failures += 1
            lines.append(f"| {o.repo} | `{o.case}` | {o.status} | {o.files} | {o.pages} | {o.duration_s} | {o.detail} |")
        report = "\n".join(lines)
        print("\n" + report, flush=True)

        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as sf:
                sf.write(report + "\n")

        return 1 if failures else 0
    finally:
        if tmp_clone_root:
            shutil.rmtree(tmp_clone_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
