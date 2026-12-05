import gzip
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.web.app import create_app


def _call_wsgi(app, method, path, query="", body=b"", content_type="", extra_env=None, session_id="test_web_default_session"):
    environ = {}
    setup_testing_defaults(environ)
    environ["REQUEST_METHOD"] = method
    environ["PATH_INFO"] = path
    environ["QUERY_STRING"] = query
    environ["CONTENT_LENGTH"] = str(len(body))
    environ["wsgi.input"] = io.BytesIO(body)
    if session_id:
        environ["HTTP_X_CP2PDF_SESSION"] = session_id
    if content_type:
        environ["CONTENT_TYPE"] = content_type
    if extra_env:
        environ.update(extra_env)

    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    chunks = list(app(environ, start_response))
    return captured["status"], captured["headers"], b"".join(chunks)


class TestWebApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(data_dir=self.tmp.name)

    def tearDown(self):
        self.app.manager.close()
        self.tmp.cleanup()

    def test_static_health_gzip_and_etag(self):
        st, hdrs, body = _call_wsgi(self.app, "GET", "/", extra_env={"HTTP_ACCEPT_ENCODING": "gzip"})
        self.assertTrue(st.startswith("200"))
        self.assertEqual(hdrs.get("Content-Encoding"), "gzip")
        raw_html = gzip.decompress(body)
        self.assertIn(b"CP2PDF", raw_html)
        self.assertIn(b"https://github.com/Ahmed-Salamaa/cp2pdf", raw_html)
        etag = hdrs.get("ETag")
        self.assertTrue(etag)

        st304, _, body304 = _call_wsgi(self.app, "GET", "/", extra_env={"HTTP_IF_NONE_MATCH": etag})
        self.assertTrue(st304.startswith("304"))
        self.assertEqual(body304, b"")

        st, _, body = _call_wsgi(self.app, "GET", "/api/health")
        self.assertTrue(st.startswith("200"))
        data = json.loads(body.decode("utf-8"))
        self.assertTrue(data["ok"])
        self.assertTrue(data["tools"]["pdflatex"])

        st, _, body = _call_wsgi(self.app, "GET", "/api/schema")
        self.assertTrue(st.startswith("200"))
        schema = json.loads(body.decode("utf-8"))
        self.assertEqual(len(schema["schema"]), 9)
        self.assertIn("icpc_world_finals", schema["presets"])

    def test_demo_project_fast_profile_build_and_inline_pdf(self):
        payload = json.dumps({"mode": "demo", "preset": "icpc_world_finals"}).encode("utf-8")
        st, _, body = _call_wsgi(self.app, "POST", "/api/projects", body=payload, content_type="application/json")
        self.assertTrue(st.startswith("201"), body)
        proj = json.loads(body.decode("utf-8"))
        pid = proj["project_id"]
        self.assertEqual(proj["selected_count"], 5)

        st, _, _ = _call_wsgi(self.app, "GET", f"/api/projects/{pid}/file", query="path=../../etc/passwd")
        self.assertTrue(st.startswith("403"))

        prof = proj["profile"]
        prof["cover"]["team_name"] = "Fast Team"
        st, _, body = _call_wsgi(
            self.app,
            "PUT",
            f"/api/projects/{pid}/profile",
            query="rescan=0",
            body=json.dumps(prof).encode("utf-8"),
            content_type="application/json",
        )
        self.assertTrue(st.startswith("200"))
        self.assertTrue(json.loads(body.decode("utf-8"))["ok"])

        prof["cover"]["cover_title"] = "Single Trip Title"
        st, _, body = _call_wsgi(
            self.app,
            "POST",
            f"/api/projects/{pid}/preview-tex",
            body=json.dumps({"profile": prof}).encode("utf-8"),
            content_type="application/json",
        )
        self.assertTrue(st.startswith("200"))
        prev = json.loads(body.decode("utf-8"))
        self.assertIn("Single Trip Title", prev["tex"])

        st, _, body = _call_wsgi(
            self.app,
            "POST",
            f"/api/projects/{pid}/build",
            query="wait=1",
            body=json.dumps({"profile": prof}).encode("utf-8"),
            content_type="application/json",
        )
        self.assertTrue(st.startswith("200"), body)
        job1 = json.loads(body.decode("utf-8"))
        self.assertEqual(job1["status"], "completed", job1.get("compile_log"))
        self.assertGreaterEqual(job1["total_pages"], 1)

        st, _, body2 = _call_wsgi(
            self.app,
            "POST",
            f"/api/projects/{pid}/build",
            query="wait=1",
            body=json.dumps({"profile": prof}).encode("utf-8"),
            content_type="application/json",
        )
        self.assertTrue(st.startswith("200"), body2)
        job2 = json.loads(body2.decode("utf-8"))
        self.assertEqual(job2["status"], "completed")
        self.assertTrue(any("Converged after pass 1" in p for p in job2["progress"]))

        jid = job2["job_id"]
        art = job2["artifacts"][0]

        st, _, png = _call_wsgi(self.app, "GET", f"/api/jobs/{jid}/page/{art['id']}/1.png")
        self.assertTrue(st.startswith("200"))
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

        st, hdrs, inline_pdf = _call_wsgi(self.app, "GET", f"/api/jobs/{jid}/inline/{art['pdf_name']}")
        self.assertTrue(st.startswith("200"))
        self.assertTrue(hdrs.get("Content-Disposition", "").startswith("inline;"))
        self.assertTrue(inline_pdf.startswith(b"%PDF-"))

        st, _, zdata = _call_wsgi(self.app, "GET", f"/api/jobs/{jid}/download/bundle.zip")
        self.assertTrue(st.startswith("200"))
        with zipfile.ZipFile(io.BytesIO(zdata), "r") as zf:
            names = zf.namelist()
            self.assertIn("cp2pdf.profile.json", names)
            self.assertIn(art["pdf_name"], names)

    def test_zip_upload_and_zip_slip_rejection(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("repo/Math/gcd.cpp", "int gcd(int a, int b) { return b ? gcd(b, a % b) : a; }\n")
        st, _, body = _call_wsgi(
            self.app, "POST", "/api/projects", query="preset=default", body=buf.getvalue(), content_type="application/zip"
        )
        self.assertTrue(st.startswith("201"), body)
        proj = json.loads(body.decode("utf-8"))
        self.assertEqual(proj["selected_count"], 1)

        bad_buf = io.BytesIO()
        with zipfile.ZipFile(bad_buf, "w") as zf:
            zf.writestr("../../evil.txt", "pwned")
        st, _, _ = _call_wsgi(
            self.app, "POST", "/api/projects", body=bad_buf.getvalue(), content_type="application/zip"
        )
        self.assertTrue(st.startswith("403"))

    def test_stateless_project_scan_and_build_without_server_profile(self):
        payload = json.dumps({"mode": "demo", "preset": "default"}).encode("utf-8")
        st, _, body = _call_wsgi(self.app, "POST", "/api/projects", body=payload, content_type="application/json")
        self.assertTrue(st.startswith("201"), body)
        proj = json.loads(body.decode("utf-8"))
        pid = proj["project_id"]

        # File-only server storage: no profile.json created on disk
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "projects", pid, "profile.json")))

        prof = proj["profile"]
        prof["project"]["supported_extensions"] = [".cpp"]
        st_s, _, scan_b = _call_wsgi(
            self.app,
            "POST",
            f"/api/projects/{pid}/scan",
            body=json.dumps({"profile": prof}).encode("utf-8"),
            content_type="application/json",
        )
        self.assertTrue(st_s.startswith("200"), scan_b)
        scan_res = json.loads(scan_b.decode("utf-8"))
        self.assertEqual(scan_res["selected_count"], 3)

        # Cross-session access to /scan must be rejected
        st_403, _, _ = _call_wsgi(
            self.app,
            "POST",
            f"/api/projects/{pid}/scan",
            body=json.dumps({"profile": prof}).encode("utf-8"),
            content_type="application/json",
            session_id="different_session_token_999",
        )
        self.assertTrue(st_403.startswith("403"))

        st_b, _, b_body = _call_wsgi(
            self.app,
            "POST",
            f"/api/projects/{pid}/build",
            query="wait=1",
            body=json.dumps({"profile": prof}).encode("utf-8"),
            content_type="application/json",
        )
        self.assertTrue(st_b.startswith("200"), b_body)
        job = json.loads(b_body.decode("utf-8"))
        self.assertEqual(job["status"], "completed")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "projects", pid, "profile.json")))


if __name__ == "__main__":
    unittest.main()
