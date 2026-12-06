import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.resources import get_resource_path


class TestArchPackaging(unittest.TestCase):
    def test_arch_assets_and_release_workflow(self):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        arch_dir = os.path.join(repo_root, "packaging", "arch")

        pkgbuild = os.path.join(arch_dir, "PKGBUILD")
        desktop = os.path.join(arch_dir, "cp2pdf.desktop")
        icon = os.path.join(arch_dir, "cp2pdf.svg")
        script = os.path.join(arch_dir, "build_arch_pkg.sh")

        for path in (pkgbuild, desktop, icon, script):
            self.assertTrue(os.path.isfile(path), f"Missing Arch asset: {path}")

        self.assertTrue(os.access(script, os.X_OK), "build_arch_pkg.sh must be executable")

        with open(pkgbuild, "r", encoding="utf-8") as f:
            pb_text = f.read()
        for expected in (
            "pkgname=cp2pdf",
            "pkgver=2.1.1",
            "arch=('any')",
            "pandoc-cli",
            "python-pyqt5",
            "texlive-latexextra",
        ):
            self.assertIn(expected, pb_text)

        with open(desktop, "r", encoding="utf-8") as f:
            dt_text = f.read()
        self.assertIn("[Desktop Entry]", dt_text)
        self.assertIn("Exec=cp2pdf-gui", dt_text)
        self.assertIn("Icon=cp2pdf", dt_text)

        with open(icon, "r", encoding="utf-8") as f:
            svg_text = f.read()
        self.assertIn("<svg", svg_text)

        rel_path = os.path.join(repo_root, ".github", "workflows", "release-binaries.yml")
        with open(rel_path, "r", encoding="utf-8") as f:
            rel = yaml.safe_load(f)
        self.assertIn("arch-package", rel["jobs"])
        self.assertIn("arch-package", rel["jobs"]["release"]["needs"])

        for aur_name in ("cp2pdf", "cp2pdf-git"):
            aur_dir = os.path.join(repo_root, "packaging", "aur", aur_name)
            aur_pkgbuild = os.path.join(aur_dir, "PKGBUILD")
            aur_srcinfo = os.path.join(aur_dir, ".SRCINFO")
            self.assertTrue(os.path.isfile(aur_pkgbuild), f"Missing {aur_pkgbuild}")
            self.assertTrue(os.path.isfile(aur_srcinfo), f"Missing {aur_srcinfo}")
            with open(aur_srcinfo, "r", encoding="utf-8") as f:
                srcinfo_text = f.read()
            self.assertIn(f"pkgbase = {aur_name}", srcinfo_text)
            self.assertIn(f"pkgname = {aur_name}", srcinfo_text)

    def test_system_prefix_resource_resolution(self):
        with tempfile.TemporaryDirectory() as fake_root:
            share_dir = os.path.join(fake_root, "share", "cp2pdf", "samples", "sample_repo")
            os.makedirs(share_dir, exist_ok=True)
            with mock.patch("cp2pdf.resources.get_bundle_root", return_value=os.path.join(fake_root, "missing_bundle")):
                with mock.patch("cp2pdf.resources.os.path.exists", side_effect=lambda p: p == share_dir):
                    with mock.patch.object(sys, "prefix", fake_root):
                        resolved = get_resource_path("samples", "sample_repo")
                        self.assertEqual(resolved, share_dir)

    @unittest.skipUnless(shutil.which("makepkg"), "makepkg not installed on host")
    def test_makepkg_builds_valid_arch_package(self):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        script = os.path.join(repo_root, "packaging", "arch", "build_arch_pkg.sh")
        with tempfile.TemporaryDirectory() as out_dir:
            env = os.environ.copy()
            env["MAKEPKG_FLAGS"] = "-fd"
            proc = subprocess.run(
                ["bash", script, out_dir],
                cwd=repo_root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, f"build_arch_pkg.sh failed:\n{proc.stdout}\n{proc.stderr}")

            pkgs = sorted(glob.glob(os.path.join(out_dir, "cp2pdf-*.pkg.tar.*")))
            pkgs = [p for p in pkgs if not p.endswith(".sha256") and not p.endswith(".sig")]
            self.assertEqual(len(pkgs), 1, f"Expected single .pkg.tar.* artifact, got: {pkgs}")
            pkg_path = pkgs[0]
            self.assertTrue(os.path.isfile(pkg_path + ".sha256"))

            pkginfo = subprocess.check_output(["tar", "-xOf", pkg_path, ".PKGINFO"], text=True)
            self.assertIn("pkgname = cp2pdf", pkginfo)
            self.assertIn("depend = pandoc-cli", pkginfo)
            self.assertIn("depend = python-pyqt5", pkginfo)
            self.assertIn("depend = texlive-latexextra", pkginfo)

            entries = subprocess.check_output(["tar", "-tf", pkg_path], text=True).splitlines()
            for required_entry in (
                "usr/bin/cp2pdf",
                "usr/bin/cp2pdf-gui",
                "usr/bin/cp2pdf-web",
                "usr/share/applications/cp2pdf.desktop",
                "usr/share/icons/hicolor/scalable/apps/cp2pdf.svg",
                "usr/share/cp2pdf/.env.example",
                "usr/share/licenses/cp2pdf/LICENSE",
            ):
                self.assertIn(required_entry, entries)

            self.assertTrue(any(e.endswith("cp2pdf/web/static/index.html") for e in entries))
            self.assertTrue(any(e.startswith("usr/share/cp2pdf/samples/sample_repo/") for e in entries))


if __name__ == "__main__":
    unittest.main()
