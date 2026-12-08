import concurrent.futures
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import yaml

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.core.pipeline import BuildResult, _resolve_mode_timeouts
from cp2pdf.core.tex_builder import sanitize_untrusted_tex
from cp2pdf.env import load_dotenv, load_settings, resolve_timeout
from cp2pdf.web.app import create_app
from tests.test_web import _call_wsgi


class TestMultiUserWeb(unittest.TestCase):
    def test_session_isolation_and_workspace_listing(self):
        with tempfile.TemporaryDirectory() as td:
            app = create_app(data_dir=td)
            sid_a = "user_alpha_session_token"
            sid_b = "user_bravo_session_token"

            st, hdrs, body = _call_wsgi(
                app,
                "POST",
                "/api/projects",
                body=json.dumps({"mode": "demo", "preset": "icpc_world_finals"}).encode("utf-8"),
                content_type="application/json",
                session_id=sid_a,
            )
            self.assertTrue(st.startswith("201"), body)
            self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")
            pid_a = json.loads(body.decode("utf-8"))["project_id"]

            st, _, body = _call_wsgi(app, "POST", f"/api/projects/{pid_a}/build", query="wait=1", session_id=sid_a)
            self.assertTrue(st.startswith("200"), body)
            jid_a = json.loads(body.decode("utf-8"))["job_id"]

            st, _, body = _call_wsgi(
                app,
                "POST",
                "/api/projects",
                body=json.dumps({"mode": "empty", "preset": "default"}).encode("utf-8"),
                content_type="application/json",
                session_id=sid_b,
            )
            self.assertTrue(st.startswith("201"), body)
            pid_b = json.loads(body.decode("utf-8"))["project_id"]

            for method, path, query in [
                ("GET", f"/api/projects/{pid_a}", ""),
                ("DELETE", f"/api/projects/{pid_a}", ""),
                ("POST", f"/api/projects/{pid_a}/files", ""),
                ("PUT", f"/api/projects/{pid_a}/profile", "rescan=0"),
                ("GET", f"/api/projects/{pid_a}/file", "path=Math/math.cpp"),
                ("DELETE", f"/api/projects/{pid_a}/file", "path=Math/math.cpp"),
                ("POST", f"/api/projects/{pid_a}/build", "wait=1"),
                ("GET", f"/api/jobs/{jid_a}", ""),
                ("GET", f"/api/jobs/{jid_a}/download/bundle.zip", ""),
            ]:
                req_body = json.dumps({"files": []}).encode("utf-8") if path.endswith("/files") else b"{}"
                st_b, _, _ = _call_wsgi(app, method, path, query=query, body=req_body, content_type="application/json", session_id=sid_b)
                self.assertTrue(st_b.startswith("403"), f"Expected 403 for {method} {path}, got {st_b}")

            _, _, list_a = _call_wsgi(app, "GET", "/api/projects", session_id=sid_a)
            _, _, list_b = _call_wsgi(app, "GET", "/api/projects", session_id=sid_b)
            ids_a = [p["project_id"] for p in json.loads(list_a.decode())["projects"]]
            ids_b = [p["project_id"] for p in json.loads(list_b.decode())["projects"]]
            self.assertIn(pid_a, ids_a)
            self.assertNotIn(pid_b, ids_a)
            self.assertIn(pid_b, ids_b)
            self.assertNotIn(pid_a, ids_b)

    def test_cross_worker_sqlite_persistence(self):
        """Simulate two independent Gunicorn workers sharing CP2PDF_DATA_DIR."""
        with tempfile.TemporaryDirectory() as shared_dir:
            worker1 = create_app(data_dir=shared_dir)
            worker2 = create_app(data_dir=shared_dir)
            sid = "cross_worker_session_99"

            st, _, body = _call_wsgi(
                worker1,
                "POST",
                "/api/projects",
                body=json.dumps({"mode": "demo", "preset": "icpc_world_finals"}).encode("utf-8"),
                content_type="application/json",
                session_id=sid,
            )
            self.assertTrue(st.startswith("201"))
            pid = json.loads(body.decode())["project_id"]

            st, _, body = _call_wsgi(worker1, "POST", f"/api/projects/{pid}/build", query="wait=1", session_id=sid)
            self.assertTrue(st.startswith("200"))
            job = json.loads(body.decode())
            jid = job["job_id"]
            pdf_name = job["artifacts"][0]["pdf_name"]

            st2, _, p_body = _call_wsgi(worker2, "GET", f"/api/projects/{pid}", session_id=sid)
            self.assertTrue(st2.startswith("200"))
            self.assertEqual(json.loads(p_body.decode())["project_id"], pid)

            st2, _, j_body = _call_wsgi(worker2, "GET", f"/api/jobs/{jid}", session_id=sid)
            self.assertTrue(st2.startswith("200"))
            self.assertEqual(json.loads(j_body.decode())["status"], "completed")

            st2, _, pdf_bytes = _call_wsgi(worker2, "GET", f"/api/jobs/{jid}/download/{pdf_name}", session_id=sid)
            self.assertTrue(st2.startswith("200"))
            self.assertTrue(pdf_bytes.startswith(b"%PDF-"))

    def test_concurrent_multiuser_builds(self):
        with tempfile.TemporaryDirectory() as td:
            app = create_app(data_dir=td)

            def run_user_flow(idx: int):
                sid = f"concurrent_user_{idx}_token"
                st, _, body = _call_wsgi(
                    app,
                    "POST",
                    "/api/projects",
                    body=json.dumps({"mode": "empty", "preset": "default"}).encode("utf-8"),
                    content_type="application/json",
                    session_id=sid,
                )
                assert st.startswith("201"), body
                pid = json.loads(body.decode())["project_id"]

                _call_wsgi(
                    app,
                    "PUT",
                    f"/api/projects/{pid}/file",
                    body=json.dumps({"path": "Algorithms/template.cpp", "content": f"int user_fn_{idx}() {{ return {idx}; }}\n"}).encode("utf-8"),
                    content_type="application/json",
                    session_id=sid,
                )
                st_b, _, b_body = _call_wsgi(app, "POST", f"/api/projects/{pid}/build", query="wait=1", session_id=sid)
                assert st_b.startswith("200"), b_body
                job = json.loads(b_body.decode())
                assert job["status"] == "completed", job
                return job["total_pages"]

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                pages = list(pool.map(run_user_flow, range(4)))
            self.assertEqual(len(pages), 4)
            self.assertTrue(all(p >= 1 for p in pages))

    def test_rate_limit_and_untrusted_tex_sanitizer(self):
        with mock.patch.dict(os.environ, {"CP2PDF_MAX_BUILDS_PER_MIN": "2"}):
            with tempfile.TemporaryDirectory() as td:
                app = create_app(data_dir=td)
                sid = "rate_limit_user_token"
                st, _, body = _call_wsgi(
                    app,
                    "POST",
                    "/api/projects",
                    body=json.dumps({"mode": "empty"}).encode("utf-8"),
                    content_type="application/json",
                    session_id=sid,
                )
                pid = json.loads(body.decode())["project_id"]
                for _ in range(2):
                    st_ok, _, _ = _call_wsgi(app, "POST", f"/api/projects/{pid}/build", query="wait=1", session_id=sid)
                    self.assertTrue(st_ok.startswith("200"))

                st_429, hdrs_429, _ = _call_wsgi(app, "POST", f"/api/projects/{pid}/build", query="wait=1", session_id=sid)
                self.assertTrue(st_429.startswith("429"))
                self.assertIn("Retry-After", hdrs_429)

        dirty = (
            "\\immediate\\write18{id}\n"
            "\\lstinputlisting{/etc/passwd}\n"
            "\\input{../../secret.tex}\n"
            "\\newcommand{\\myok}{1}\n"
        )
        cleaned = sanitize_untrusted_tex(dirty)
        self.assertNotIn("write18", cleaned)
        self.assertNotIn("/etc/passwd", cleaned)
        self.assertNotIn("../../secret.tex", cleaned)
        self.assertIn(r"\newcommand{\myok}{1}", cleaned)

    def test_dotenv_and_local_open_vs_web_bounded_timeouts(self):
        timeout_keys = (
            "CP2PDF_LOCAL_COMPILE_TIMEOUT_SEC",
            "CP2PDF_LOCAL_TOOL_TIMEOUT_SEC",
            "CP2PDF_WEB_COMPILE_TIMEOUT_SEC",
            "CP2PDF_COMPILE_TIMEOUT_SEC",
            "CP2PDF_WEB_PANDOC_TIMEOUT_SEC",
            "CP2PDF_WEB_SVG_TIMEOUT_SEC",
            "CP2PDF_WEB_RENDER_TIMEOUT_SEC",
            "CP2PDF_GITHUB_TIMEOUT_SEC",
        )
        with tempfile.TemporaryDirectory() as td:
            env_file = os.path.join(td, ".env")
            with open(env_file, "w", encoding="utf-8") as f:
                f.write(
                    "# comment\n"
                    "CP2PDF_LOCAL_COMPILE_TIMEOUT_SEC=0\n"
                    "CP2PDF_WEB_COMPILE_TIMEOUT_SEC='240'\n"
                    "CP2PDF_WEB_PANDOC_TIMEOUT_SEC=90\n"
                    "CP2PDF_WEB_SVG_TIMEOUT_SEC=45\n"
                    "CP2PDF_WEB_RENDER_TIMEOUT_SEC=90\n"
                    "export CP2PDF_TEST_QUOTED=\"hello world\"\n"
                )

            with mock.patch.dict(os.environ, {}, clear=False):
                for key in timeout_keys:
                    os.environ.pop(key, None)
                os.environ["CP2PDF_TEST_QUOTED"] = "preexisting"

                # Unset defaults: both local and web modes run with no timeout limits
                self.assertEqual(_resolve_mode_timeouts(is_web=False), (None, None, None))
                self.assertEqual(_resolve_mode_timeouts(is_web=True), (None, None, None))

                default_app = create_app(data_dir=os.path.join(td, "default_app"))
                try:
                    self.assertIsNone(default_app.manager.render_timeout_sec)
                    st, _, body = _call_wsgi(default_app, "GET", "/api/health")
                    self.assertTrue(st.startswith("200"))
                    health = json.loads(body.decode("utf-8"))
                    self.assertIsNone(health["queue"]["compile_timeout_sec"])
                finally:
                    default_app.manager.close()

                # Re-pop timeout keys loaded from repo .env, then load custom bounded overrides
                for key in timeout_keys:
                    os.environ.pop(key, None)

                loaded = load_dotenv(dotenv_path=env_file, override=False)
                self.assertEqual(loaded["CP2PDF_WEB_COMPILE_TIMEOUT_SEC"], "240")
                self.assertEqual(os.environ["CP2PDF_TEST_QUOTED"], "preexisting")

                self.assertEqual(_resolve_mode_timeouts(is_web=False), (None, None, None))
                self.assertEqual(_resolve_mode_timeouts(is_web=True), (240, 90, 45))

                app = create_app(data_dir=os.path.join(td, "override_app"))
                try:
                    self.assertEqual(app.manager.render_timeout_sec, 90)
                    st, _, body = _call_wsgi(app, "GET", "/api/health")
                    self.assertTrue(st.startswith("200"))
                    health = json.loads(body.decode("utf-8"))
                    self.assertEqual(health["queue"]["compile_timeout_sec"], 240)
                finally:
                    app.manager.close()

            self.assertIsNone(resolve_timeout(["NONEXISTENT_KEY"], default=None))

    def test_dev_vs_prod_failure_diagnostics_and_auto_cleanup(self):
        # 1. Production mode redacts internal server paths while keeping repo-relative file attribution
        with mock.patch.dict(os.environ, {"CP2PDF_ENV": "production", "CP2PDF_MAX_JOBS_PER_PROJECT": "1"}):
            with tempfile.TemporaryDirectory() as td:
                app = create_app(data_dir=td)
                try:
                    sid = "diag_prod_session_token"
                    files_payload = [{"path": "Broken/bad.tex", "content": "\\undefinedcontrolseqxyz\n\\input{nonexistent_missing_xyz}\n"}]
                    st, _, body = _call_wsgi(
                        app,
                        "POST",
                        "/api/projects",
                        body=json.dumps({"mode": "files", "files": files_payload}).encode("utf-8"),
                        content_type="application/json",
                        session_id=sid,
                    )
                    self.assertTrue(st.startswith("201"), body)
                    pid = json.loads(body.decode("utf-8"))["project_id"]

                    st_b, _, b_body = _call_wsgi(app, "POST", f"/api/projects/{pid}/build", query="wait=1", session_id=sid)
                    self.assertTrue(st_b.startswith("200"), b_body)
                    job = json.loads(b_body.decode("utf-8"))
                    self.assertEqual(job["status"], "failed")
                    self.assertTrue(any("Broken/bad.tex" in e for e in job["errors"]), job["errors"])
                    self.assertIn("Diagnostics (", job["compile_log"])
                    self.assertNotIn(td, job["compile_log"])
                    self.assertNotIn("Log Tail (development mode)", job["compile_log"])

                    # Superseded job pruning: run a second build, verify only 1 job dir remains on disk
                    st_b2, _, b_body2 = _call_wsgi(app, "POST", f"/api/projects/{pid}/build", query="wait=1", session_id=sid)
                    self.assertTrue(st_b2.startswith("200"))
                    jid2 = json.loads(b_body2.decode("utf-8"))["job_id"]
                    remaining_jobs = os.listdir(os.path.join(td, "jobs"))
                    self.assertEqual(remaining_jobs, [jid2])

                    # Expired project cleanup via run_maintenance
                    with app.manager.db._connect() as conn:
                        conn.execute("UPDATE projects SET updated_at = 0 WHERE project_id=?", (pid,))
                    stats = app.manager.run_maintenance()
                    self.assertGreaterEqual(stats["projects_removed"], 1)
                    self.assertFalse(os.path.isdir(os.path.join(td, "projects", pid)))
                    self.assertEqual(os.listdir(os.path.join(td, "jobs")), [])
                finally:
                    app.manager.close()

        # 2. Development mode retains full paths and verbose log tail
        with mock.patch.dict(os.environ, {"CP2PDF_ENV": "development"}):
            with tempfile.TemporaryDirectory() as td:
                app = create_app(data_dir=td)
                try:
                    sid = "diag_dev_session_token"
                    files_payload = [{"path": "Broken/bad.tex", "content": "\\undefinedcontrolseqxyz\n\\input{nonexistent_missing_xyz}\n"}]
                    st, _, body = _call_wsgi(
                        app,
                        "POST",
                        "/api/projects",
                        body=json.dumps({"mode": "files", "files": files_payload}).encode("utf-8"),
                        content_type="application/json",
                        session_id=sid,
                    )
                    pid = json.loads(body.decode("utf-8"))["project_id"]
                    st_b, _, b_body = _call_wsgi(app, "POST", f"/api/projects/{pid}/build", query="wait=1", session_id=sid)
                    self.assertTrue(st_b.startswith("200"))
                    job = json.loads(b_body.decode("utf-8"))
                    self.assertEqual(job["status"], "failed")
                    self.assertIn("Log Tail (development mode)", job["compile_log"])
                    self.assertIn(td, job["compile_log"])
                finally:
                    app.manager.close()

    def test_centralized_load_settings_overrides(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            for key in ("CP2PDF_MAX_UPLOAD_MB", "CP2PDF_MAX_DISK_MB", "CP2PDF_MD_CACHE_MAX_MB"):
                os.environ.pop(key, None)
            default_cfg = load_settings()
            self.assertEqual(default_cfg.max_upload_mb, 128)
            self.assertEqual(default_cfg.max_disk_mb, 4096)
            self.assertEqual(default_cfg.md_cache_max_mb, 128)

        with mock.patch.dict(
            os.environ,
            {
                "CP2PDF_ENV": "production",
                "CP2PDF_DEFAULT_UI": "gui",
                "CP2PDF_HOST": "0.0.0.0",
                "CP2PDF_PORT": "9090",
                "CP2PDF_MD_CACHE_MAX_MB": "128",
                "CP2PDF_RENDER_DPI": "150",
                "CP2PDF_TEX_EXTRA_MEM": "25000000",
                "CP2PDF_RETENTION_MINUTES": "45",
            },
            clear=False,
        ):
            cfg = load_settings()
            self.assertEqual(cfg.app_env, "production")
            self.assertEqual(cfg.default_ui, "gui")
            self.assertEqual(cfg.host, "0.0.0.0")
            self.assertEqual(cfg.port, 9090)
            self.assertEqual(cfg.md_cache_max_mb, 128)
            self.assertEqual(cfg.render_dpi, 150)
            self.assertEqual(cfg.tex_extra_mem, 25000000)
            self.assertEqual(cfg.retention_seconds, 45 * 60.0)

    def test_env_example_single_source_of_truth(self):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        test_keys = ("CP2PDF_TEST_S1", "CP2PDF_TEST_S2", "CP2PDF_TEST_S3")

        with tempfile.TemporaryDirectory() as td:
            ex_file = os.path.join(td, ".env.example")
            with open(ex_file, "w", encoding="utf-8") as f:
                f.write(
                    "CP2PDF_TEST_S1=from_example\n"
                    "CP2PDF_TEST_S2=from_example\n"
                    "CP2PDF_TEST_S3=from_example\n"
                )

            with mock.patch("os.getcwd", return_value=td):
                with mock.patch.dict(os.environ, {"CP2PDF_TEST_S3": "from_os_env"}, clear=False):
                    for k in ("CP2PDF_TEST_S1", "CP2PDF_TEST_S2"):
                        os.environ.pop(k, None)
                    loaded = load_dotenv()
                    self.assertEqual(loaded["CP2PDF_TEST_S1"], "from_example")
                    self.assertEqual(os.environ["CP2PDF_TEST_S1"], "from_example")
                    self.assertEqual(os.environ["CP2PDF_TEST_S2"], "from_example")
                    self.assertEqual(os.environ["CP2PDF_TEST_S3"], "from_os_env")

                with open(os.path.join(td, ".env"), "w", encoding="utf-8") as f:
                    f.write("CP2PDF_TEST_S2=from_dotenv\nCP2PDF_TEST_S3=from_dotenv\n")

                with mock.patch.dict(os.environ, {"CP2PDF_TEST_S3": "from_os_env"}, clear=False):
                    for k in ("CP2PDF_TEST_S1", "CP2PDF_TEST_S2"):
                        os.environ.pop(k, None)
                    loaded2 = load_dotenv()
                    self.assertEqual(loaded2["CP2PDF_TEST_S1"], "from_example")
                    self.assertEqual(loaded2["CP2PDF_TEST_S2"], "from_dotenv")
                    self.assertEqual(os.environ["CP2PDF_TEST_S1"], "from_example")
                    self.assertEqual(os.environ["CP2PDF_TEST_S2"], "from_dotenv")
                    self.assertEqual(os.environ["CP2PDF_TEST_S3"], "from_os_env")

            for k in test_keys:
                os.environ.pop(k, None)

        with open(os.path.join(repo_root, "Dockerfile"), "r", encoding="utf-8") as f:
            dockerfile = f.read()
        self.assertIn(".env.example", dockerfile)
        for dup in (
            "CP2PDF_WEB_COMPILE_TIMEOUT_SEC",
            "CP2PDF_MAX_UPLOAD_MB",
            "CP2PDF_RETENTION_HOURS",
            "CP2PDF_MD_CACHE_MAX_MB",
        ):
            self.assertNotIn(dup, dockerfile)

        with open(os.path.join(repo_root, "docker-compose.yml"), "r", encoding="utf-8") as f:
            compose = yaml.safe_load(f)
        env_files = compose["services"]["cp2pdf-web"]["env_file"]
        self.assertTrue(
            any(item == ".env.example" or (isinstance(item, dict) and item.get("path") == ".env.example") for item in env_files)
        )

        with open(os.path.join(repo_root, "render.yaml"), "r", encoding="utf-8") as f:
            render_cfg = yaml.safe_load(f)
        render_keys = {entry["key"] for entry in render_cfg["services"][0]["envVars"]}
        for dup in ("CP2PDF_WEB_COMPILE_TIMEOUT_SEC", "CP2PDF_MAX_UPLOAD_MB", "CP2PDF_RETENTION_HOURS"):
            self.assertNotIn(dup, render_keys)

    def test_build_resume_deduplication_and_serialized_queue(self):
        with mock.patch.dict(os.environ, {"CP2PDF_BUILD_THREADS": "1", "CP2PDF_MAX_ACTIVE_BUILDS_PER_USER": "1"}):
            with tempfile.TemporaryDirectory() as td:
                app = create_app(data_dir=td)
                try:
                    sid_a = "resume_user_alpha"
                    sid_b = "resume_user_bravo"

                    st_a, _, body_a = _call_wsgi(
                        app, "POST", "/api/projects",
                        body=json.dumps({"mode": "empty", "preset": "default"}).encode("utf-8"),
                        content_type="application/json", session_id=sid_a,
                    )
                    self.assertTrue(st_a.startswith("201"), body_a)
                    pid_a = json.loads(body_a.decode())["project_id"]

                    st_b, _, body_b = _call_wsgi(
                        app, "POST", "/api/projects",
                        body=json.dumps({"mode": "empty", "preset": "default"}).encode("utf-8"),
                        content_type="application/json", session_id=sid_b,
                    )
                    self.assertTrue(st_b.startswith("201"), body_b)
                    pid_b = json.loads(body_b.decode())["project_id"]

                    started_a = threading.Event()
                    release_a = threading.Event()
                    timeline = []
                    tl_lock = threading.Lock()

                    def fake_pipeline(profile, progress_callback=None, **_kwargs):
                        t0 = time.monotonic()
                        is_a = pid_a in profile.project.target_dir
                        if is_a:
                            started_a.set()
                            release_a.wait(timeout=5.0)
                        else:
                            time.sleep(0.05)
                        t1 = time.monotonic()
                        with tl_lock:
                            timeline.append((profile.project.target_dir, t0, t1))
                        return BuildResult(success=True, total_pages=1, total_files=1, total_lines=3, duration_seconds=0.1, log_text="ok")

                    with mock.patch("cp2pdf.web.storage.run_build_pipeline", side_effect=fake_pipeline):
                        st_b1, _, jb_a = _call_wsgi(
                            app, "POST", f"/api/projects/{pid_a}/build",
                            body=b"{}", content_type="application/json", session_id=sid_a,
                        )
                        self.assertTrue(st_b1.startswith("202"), jb_a)
                        job_a_id = json.loads(jb_a.decode())["job_id"]
                        self.assertTrue(started_a.wait(timeout=3.0))

                        # Reopening project/session exposes active build metadata
                        st_p, _, p_raw = _call_wsgi(app, "GET", f"/api/projects/{pid_a}", session_id=sid_a)
                        self.assertTrue(st_p.startswith("200"))
                        proj_a = json.loads(p_raw.decode())
                        self.assertIsNotNone(proj_a["latest_job"])
                        self.assertEqual(proj_a["latest_job"]["job_id"], job_a_id)
                        self.assertIn(proj_a["latest_job"]["status"], ("queued", "running"))
                        self.assertIn("created_at", proj_a["latest_job"])
                        self.assertIn("server_time", proj_a["latest_job"])

                        st_l, _, l_raw = _call_wsgi(app, "GET", "/api/projects", session_id=sid_a)
                        self.assertTrue(st_l.startswith("200"))
                        list_a = json.loads(l_raw.decode())
                        self.assertIsNotNone(list_a["active_job"])
                        self.assertEqual(list_a["active_job"]["job_id"], job_a_id)

                        st_lj, _, lj_raw = _call_wsgi(app, "GET", f"/api/projects/{pid_a}/jobs/latest", session_id=sid_a)
                        self.assertTrue(st_lj.startswith("200"))
                        self.assertEqual(json.loads(lj_raw.decode())["job"]["job_id"], job_a_id)

                        # Duplicate build on same workspace returns 429 with active_job_id
                        st_dup, _, dup_raw = _call_wsgi(
                            app, "POST", f"/api/projects/{pid_a}/build",
                            body=b"{}", content_type="application/json", session_id=sid_a,
                        )
                        self.assertTrue(st_dup.startswith("429"), dup_raw)
                        self.assertEqual(json.loads(dup_raw.decode())["active_job_id"], job_a_id)

                        # Deleting workspace while build is active must be rejected with 400
                        st_del_busy, _, _ = _call_wsgi(app, "DELETE", f"/api/projects/{pid_a}", session_id=sid_a)
                        self.assertTrue(st_del_busy.startswith("400"), st_del_busy)

                        # Second user's build queues behind the active slot without running simultaneously
                        st_b2, _, jb_b = _call_wsgi(
                            app, "POST", f"/api/projects/{pid_b}/build",
                            body=b"{}", content_type="application/json", session_id=sid_b,
                        )
                        self.assertTrue(st_b2.startswith("202"), jb_b)
                        job_b_id = json.loads(jb_b.decode())["job_id"]

                        queued_seen = False
                        for _ in range(30):
                            _, _, jb_poll = _call_wsgi(app, "GET", f"/api/jobs/{job_b_id}", session_id=sid_b)
                            jb_data = json.loads(jb_poll.decode())
                            if jb_data["status"] == "queued" and any("Waiting in build queue" in p for p in jb_data["progress"]):
                                self.assertGreaterEqual(jb_data["queue_position"], 1)
                                queued_seen = True
                                break
                            time.sleep(0.05)
                        self.assertTrue(queued_seen)
                        self.assertEqual(len(timeline), 0)

                        release_a.set()

                        for jid, sid in ((job_a_id, sid_a), (job_b_id, sid_b)):
                            done = False
                            for _ in range(80):
                                _, _, jr = _call_wsgi(app, "GET", f"/api/jobs/{jid}", session_id=sid)
                                if json.loads(jr.decode())["status"] == "completed":
                                    done = True
                                    break
                                time.sleep(0.05)
                            self.assertTrue(done, f"Job {jid} did not complete")

                    self.assertEqual(len(timeline), 2)
                    self.assertGreaterEqual(timeline[1][1], timeline[0][2])

                    _, _, l_after = _call_wsgi(app, "GET", "/api/projects", session_id=sid_a)
                    self.assertIsNone(json.loads(l_after.decode())["active_job"])
                    _, _, p_after = _call_wsgi(app, "GET", f"/api/projects/{pid_a}", session_id=sid_a)
                    self.assertEqual(json.loads(p_after.decode())["latest_job"]["status"], "completed")

                    st_del_done, _, _ = _call_wsgi(app, "DELETE", f"/api/projects/{pid_a}", session_id=sid_a)
                    self.assertTrue(st_del_done.startswith("200"), st_del_done)
                finally:
                    app.manager.close()


if __name__ == "__main__":
    unittest.main()
