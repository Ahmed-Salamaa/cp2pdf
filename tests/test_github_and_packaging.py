import importlib.util
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

import yaml

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.core import pdf_compiler, tools
from cp2pdf.core.github_fetcher import GitHubRepoSpec, fetch_github_repo, is_github_url, parse_github_spec
from cp2pdf.resources import get_resource_path
from cp2pdf.web.app import create_app
from tests.test_web import _call_wsgi

_BUILDER_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "packaging", "build_binary.py"))
_SPEC = importlib.util.spec_from_file_location("cp2pdf_build_binary", _BUILDER_PATH)
_BUILD_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_BUILD_MOD)
build_pyinstaller_args = _BUILD_MOD.build_pyinstaller_args
normalize_platform_tag = _BUILD_MOD.normalize_platform_tag


class _FakeResponse:
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeOpener:
    def __init__(self, zip_bytes: bytes):
        self.zip_bytes = zip_bytes
        self.last_url = None
        self.last_timeout = "UNSET"

    def open(self, req, timeout="UNSET"):
        self.last_url = req.full_url
        self.last_timeout = timeout
        return _FakeResponse(self.zip_bytes)


class TestGitHubAndPackaging(unittest.TestCase):
    def test_parse_github_specs_and_security(self):
        self.assertTrue(is_github_url("https://github.com/kth-competitive-programming/kactl"))
        self.assertTrue(is_github_url("git@github.com:user/repo.git"))
        self.assertFalse(is_github_url("./samples/sample_repo"))

        s1 = parse_github_spec("https://github.com/kth-competitive-programming/kactl.git")
        self.assertEqual((s1.owner, s1.repo, s1.ref, s1.subpath), ("kth-competitive-programming", "kactl", "", ""))

        s2 = parse_github_spec("https://github.com/user/cp-notes/tree/main/Graphs/Shortest")
        self.assertEqual((s2.owner, s2.repo, s2.ref, s2.subpath), ("user", "cp-notes", "main", "Graphs/Shortest"))

        s3 = parse_github_spec("git@github.com:alice/templates.git")
        self.assertEqual(s3.slug, "alice/templates")

        s4 = parse_github_spec("alice/templates", allow_shorthand=True)
        self.assertEqual(s4.slug, "alice/templates")

        for bad in (
            "https://evil.com/user/repo",
            "https://github.com/user/repo/tree/-oProxyCommand=evil",
            "https://github.com/user/repo/tree/main/../../etc",
            "https://github.com/../repo",
        ):
            with self.assertRaises(ValueError, msg=f"Should reject: {bad}"):
                parse_github_spec(bad)

    def test_fetch_github_repo_zipball_and_subpath(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("kactl-abc123/Math/gcd.cpp", "int gcd(int a, int b) { return b ? gcd(b, a % b) : a; }\n")
            zf.writestr("kactl-abc123/Strings/z.md", "# Z-func\nLinear string matching.\n")
        opener = _FakeOpener(buf.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            full_dest = os.path.join(tmp, "full")
            spec = fetch_github_repo("https://github.com/alice/kactl", full_dest, opener=opener)
            self.assertEqual(spec.slug, "alice/kactl")
            self.assertEqual(opener.last_url, "https://github.com/alice/kactl/archive/HEAD.zip")
            self.assertTrue(os.path.exists(os.path.join(full_dest, "Math", "gcd.cpp")))
            self.assertTrue(os.path.exists(os.path.join(full_dest, "Strings", "z.md")))

            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CP2PDF_GITHUB_TIMEOUT_SEC", None)
                sub_dest = os.path.join(tmp, "sub")
                spec_sub = fetch_github_repo("https://github.com/alice/kactl/tree/main/Math", sub_dest, opener=opener)
                self.assertEqual(spec_sub.ref, "main")
                self.assertEqual(opener.last_url, "https://codeload.github.com/alice/kactl/zip/main")
                self.assertEqual(opener.last_timeout, "UNSET")
                self.assertTrue(os.path.exists(os.path.join(sub_dest, "gcd.cpp")))
                self.assertFalse(os.path.exists(os.path.join(sub_dest, "Strings")))

            with mock.patch.dict(os.environ, {"CP2PDF_GITHUB_TIMEOUT_SEC": "75"}, clear=False):
                fetch_github_repo("https://github.com/alice/kactl", os.path.join(tmp, "bounded"), opener=opener)
                self.assertEqual(opener.last_timeout, 75)

            with self.assertRaises(ValueError):
                fetch_github_repo("https://github.com/alice/kactl", os.path.join(tmp, "too_big"), max_bytes=10, opener=opener)

    def test_web_api_github_project_creation(self):
        with tempfile.TemporaryDirectory() as td:
            app = create_app(data_dir=td)

            def fake_fetch(url, dest_dir, **_kwargs):
                os.makedirs(os.path.join(dest_dir, "DP"), exist_ok=True)
                with open(os.path.join(dest_dir, "DP", "knapsack.cpp"), "w", encoding="utf-8") as f:
                    f.write("int dp[100];\n")
                return GitHubRepoSpec(owner="demo", repo="cp-repo")

            with mock.patch("cp2pdf.web.storage.fetch_github_repo", side_effect=fake_fetch):
                body = json.dumps({"mode": "github", "github_url": "demo/cp-repo", "preset": "default"}).encode("utf-8")
                st, _, resp = _call_wsgi(app, "POST", "/api/projects", body=body, content_type="application/json")
                self.assertTrue(st.startswith("201"), resp)
                data = json.loads(resp.decode("utf-8"))
                self.assertEqual(data["selected_count"], 1)
                self.assertEqual(data.get("source_repo"), "demo/cp-repo")
                self.assertEqual(data["profile"]["cover"]["cover_subtitle"], "demo/cp-repo")

    def test_frozen_resource_resolution(self):
        static_p = get_resource_path("cp2pdf", "web", "static")
        self.assertTrue(os.path.isdir(static_p))

        with tempfile.TemporaryDirectory() as fake_meipass:
            os.makedirs(os.path.join(fake_meipass, "samples", "sample_repo"))
            with mock.patch.object(sys, "_MEIPASS", fake_meipass, create=True):
                resolved = get_resource_path("samples", "sample_repo")
                self.assertEqual(resolved, os.path.join(fake_meipass, "samples", "sample_repo"))

    def test_packaging_args_and_github_workflows(self):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

        self.assertEqual(normalize_platform_tag("Linux", "x86_64"), "linux-x86_64")
        self.assertEqual(normalize_platform_tag("Linux", "aarch64"), "linux-arm64")
        self.assertEqual(normalize_platform_tag("Windows", "AMD64"), "windows-x86_64")
        self.assertEqual(normalize_platform_tag("Darwin", "arm64"), "macos-arm64")

        win_args = build_pyinstaller_args(
            repo_root,
            "cp2pdf-windows-x86_64-offline",
            target_os="Windows",
            tectonic_cache="tools_cache/tectonic_cache.tar.gz",
        )
        self.assertTrue(any(";" in a for a in win_args if "web/static" in a))
        self.assertTrue(any("cp2pdf/fonts" in a for a in win_args))
        self.assertTrue(any(".env.example" in a for a in win_args))
        self.assertTrue(any("tectonic_cache.tar.gz" in a for a in win_args))
        self.assertIn("unicurses", win_args)

        lin_args = build_pyinstaller_args(
            repo_root,
            "cp2pdf-linux-x86_64-offline",
            target_os="Linux",
            tectonic_cache="tools_cache/tectonic_cache.tar.gz",
        )
        self.assertTrue(any(":" in a for a in lin_args if "web/static" in a))
        self.assertTrue(any("cp2pdf/fonts" in a for a in lin_args))
        self.assertTrue(any(".env.example" in a for a in lin_args))
        self.assertTrue(any("tectonic_cache.tar.gz" in a for a in lin_args))
        self.assertIn("cp2pdf.web.wsgi", lin_args)

        ci_path = os.path.join(repo_root, ".github", "workflows", "ci.yml")
        rel_path = os.path.join(repo_root, ".github", "workflows", "release-binaries.yml")
        with open(ci_path, "r", encoding="utf-8") as f:
            ci = yaml.safe_load(f)
        self.assertIn("full-suite-ubuntu", ci["jobs"])
        self.assertIn("cross-os-core", ci["jobs"])

        with open(rel_path, "r", encoding="utf-8") as f:
            rel = yaml.safe_load(f)
        matrix_items = rel["jobs"]["build"]["strategy"]["matrix"]["include"]
        artifact_names = {item["artifact_name"] for item in matrix_items}
        self.assertEqual(
            artifact_names,
            {
                "cp2pdf-linux-x86_64", "cp2pdf-linux-x86_64-full", "cp2pdf-linux-x86_64-offline",
                "cp2pdf-windows-x86_64", "cp2pdf-windows-x86_64-full", "cp2pdf-windows-x86_64-offline",
                "cp2pdf-macos-arm64", "cp2pdf-macos-arm64-full", "cp2pdf-macos-arm64-offline",
            },
        )
        self.assertIn("release", rel["jobs"])

        e2e_path = os.path.join(repo_root, ".github", "workflows", "real-repos-e2e.yml")
        with open(e2e_path, "r", encoding="utf-8") as f:
            e2e = yaml.safe_load(f)
        self.assertIn("e2e-real-repos", e2e["jobs"])
        self.assertEqual(
            {m["target"] for m in e2e["jobs"]["e2e-real-repos"]["strategy"]["matrix"]["include"]},
            {"salamaa", "faraj"},
        )

        for dep in ("pypdfium2", "svglib", "reportlab", "lxml"):
            self.assertIn(dep, _BUILD_MOD.FULL_COLLECT_ALL)

    def test_tectonic_offline_cache_seeding_and_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            good_tar = os.path.join(tmp, "tectonic_cache.tar.gz")
            with tarfile.open(good_tar, "w:gz") as tf:
                payload = b"cached-fmt-bytes"
                ti = tarfile.TarInfo("formats/default.fmt")
                ti.size = len(payload)
                tf.addfile(ti, io.BytesIO(payload))

            cache_dir = os.path.join(tmp, "cache")
            seeded_dir = tools.ensure_tectonic_cache(cache_dir_override=cache_dir, archive_override=good_tar)
            self.assertEqual(seeded_dir, cache_dir)
            fmt_path = os.path.join(cache_dir, "formats", "default.fmt")
            self.assertTrue(os.path.isfile(fmt_path))

            # Idempotency: marker prevents re-extracting or overwriting user files
            with open(fmt_path, "wb") as uf:
                uf.write(b"user-modified")
            tools.ensure_tectonic_cache(cache_dir_override=cache_dir, archive_override=good_tar)
            with open(fmt_path, "rb") as uf:
                self.assertEqual(uf.read(), b"user-modified")

            # Traversal entries must be rejected
            bad_tar = os.path.join(tmp, "bad.tar.gz")
            with tarfile.open(bad_tar, "w:gz") as tf:
                ti_bad = tarfile.TarInfo("../evil.txt")
                ti_bad.size = 4
                tf.addfile(ti_bad, io.BytesIO(b"evil"))
            with self.assertRaises(ValueError):
                tools.ensure_tectonic_cache(cache_dir_override=os.path.join(tmp, "c2"), archive_override=bad_tar)

            # Verify _compile_with_tectonic passes --only-cached and TECTONIC_CACHE_DIR when offline=1
            tex_p = os.path.join(tmp, "sample.tex")
            with open(tex_p, "w", encoding="utf-8") as tf_tex:
                tf_tex.write("\\documentclass{article}\\begin{document}ok\\end{document}")

            captured = {}

            def fake_run(cmd, **kwargs):
                captured["cmd"] = cmd
                captured["env"] = kwargs.get("env")
                return mock.Mock(returncode=1, stdout="")

            with mock.patch.dict(os.environ, {"CP2PDF_TECTONIC_OFFLINE": "1"}, clear=False):
                with mock.patch("cp2pdf.core.tools.ensure_tectonic_cache", return_value=cache_dir):
                    with mock.patch("cp2pdf.core.pdf_compiler.subprocess.run", side_effect=fake_run):
                        pdf_compiler._compile_with_tectonic(tex_p, None, None)

            self.assertIn("--only-cached", captured["cmd"])
            self.assertEqual(captured["env"]["TECTONIC_CACHE_DIR"], cache_dir)


if __name__ == "__main__":
    unittest.main()
