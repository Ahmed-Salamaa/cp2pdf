"""Multi-user workspace, upload security, quota/rate-limit, and SQLite-backed job manager."""

from __future__ import annotations

import base64
import io
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from cp2pdf.core.github_fetcher import fetch_github_repo
from cp2pdf.core.pipeline import BuildResult, generate_preview_tex_string, run_build_pipeline
from cp2pdf.core.profile import BuildProfile, get_preset_profile
from cp2pdf.core.scanner import flatten_selected_files, scan_directory, serialize_tree
from cp2pdf.env import resolve_timeout
from cp2pdf.resources import get_resource_path
from cp2pdf.web.db import StateDB

RENDER_DPI = "125"


class PathSecurityError(ValueError):
    """Raised when a requested path escapes the sandboxed project workspace."""


class RateLimitError(Exception):
    """Raised when a user or IP exceeds rate or concurrency limits."""

    def __init__(self, message: str, retry_after: int = 10):
        super().__init__(message)
        self.retry_after = retry_after


def safe_resolve_project_path(project_root: str, rel_path: str) -> str:
    """Resolve rel_path strictly inside project_root, blocking traversal and symlinks."""
    if not rel_path or os.path.isabs(rel_path):
        raise PathSecurityError("Path must be a non-empty relative path.")
    norm_rel = rel_path.replace("\\", "/").strip("/")
    if not norm_rel or ".." in norm_rel.split("/"):
        raise PathSecurityError("Path traversal ('..') is forbidden.")

    abs_root = os.path.realpath(project_root)
    candidate = os.path.abspath(os.path.join(abs_root, norm_rel))
    if os.path.commonpath([abs_root, candidate]) != abs_root:
        raise PathSecurityError("Resolved path escapes project root.")

    cur = abs_root
    for part in norm_rel.split("/"):
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            raise PathSecurityError("Symlinks are forbidden inside web workspaces.")
    return candidate


def _dir_size_bytes(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


def _find_demo_repo_dir() -> Optional[str]:
    candidates = [
        get_resource_path("samples", "sample_repo"),
        os.path.abspath(os.path.join(os.getcwd(), "samples", "sample_repo")),
    ]
    for c in candidates:
        if os.path.isdir(c):
            return c
    return None


def _seed_fallback_demo(repo_dir: str) -> None:
    os.makedirs(os.path.join(repo_dir, "Math"), exist_ok=True)
    os.makedirs(os.path.join(repo_dir, "Strings"), exist_ok=True)
    with open(os.path.join(repo_dir, "Math", "modpow.cpp"), "w", encoding="utf-8") as f:
        f.write("long long modpow(long long a, long long b, long long m) {\n    long long r = 1 % m;\n    for (; b; b >>= 1, a = a * a % m) if (b & 1) r = r * a % m;\n    return r;\n}\n")
    with open(os.path.join(repo_dir, "Strings", "notes.md"), "w", encoding="utf-8") as f:
        f.write("# Hashing\nUse double 64-bit modular bases.\n")


class WorkspaceManager:
    """Manages per-user isolated workspaces, cross-worker SQLite state, and compilation jobs."""

    def __init__(self, data_dir: Optional[str] = None):
        self.data_dir = os.path.abspath(
            data_dir or os.environ.get("CP2PDF_DATA_DIR") or os.path.join(tempfile.gettempdir(), "cp2pdf_web_data")
        )
        self.projects_dir = os.path.join(self.data_dir, "projects")
        self.jobs_dir = os.path.join(self.data_dir, "jobs")
        os.makedirs(self.projects_dir, exist_ok=True)
        os.makedirs(self.jobs_dir, exist_ok=True)

        self.max_upload_bytes = int(os.environ.get("CP2PDF_MAX_UPLOAD_MB", "32")) * 1024 * 1024
        self.retention_seconds = float(os.environ.get("CP2PDF_RETENTION_HOURS", "24")) * 3600
        self.max_projects_per_user = int(os.environ.get("CP2PDF_MAX_PROJECTS_PER_USER", "20"))
        self.max_builds_per_min = int(os.environ.get("CP2PDF_MAX_BUILDS_PER_MIN", "12"))
        self.max_active_builds_per_user = int(os.environ.get("CP2PDF_MAX_ACTIVE_BUILDS_PER_USER", "2"))
        self.max_total_disk_bytes = int(os.environ.get("CP2PDF_MAX_DISK_MB", "2048")) * 1024 * 1024
        self.render_timeout_sec = resolve_timeout(["CP2PDF_WEB_RENDER_TIMEOUT_SEC"], default=60)
        build_threads = max(1, int(os.environ.get("CP2PDF_BUILD_THREADS", "2")))

        self.db = StateDB(os.path.join(self.data_dir, "state.sqlite3"))
        self._build_executor = ThreadPoolExecutor(max_workers=build_threads)
        self._render_executor = ThreadPoolExecutor(max_workers=2)

    def _validate_id(self, val: str, kind: str) -> str:
        if not val or not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", val):
            raise PathSecurityError(f"Invalid {kind} ID.")
        return val

    def _project_dir(self, project_id: str) -> str:
        self._validate_id(project_id, "project")
        return os.path.join(self.projects_dir, project_id)

    def _repo_dir(self, project_id: str) -> str:
        return os.path.join(self._project_dir(project_id), "repo")

    def _profile_path(self, project_id: str) -> str:
        return os.path.join(self._project_dir(project_id), "profile.json")

    def _aux_cache_dir(self, project_id: str) -> str:
        return os.path.join(self._project_dir(project_id), "aux_cache")

    def _assert_project_access(self, project_id: str, owner_hash: str) -> Dict[str, Any]:
        pdir = self._project_dir(project_id)
        if not os.path.isdir(pdir):
            raise FileNotFoundError(f"Project '{project_id}' not found.")
        meta = self.db.get_project_meta(project_id)
        if meta and meta["owner_hash"] != owner_hash:
            raise PermissionError("Access denied: workspace belongs to another user session.")
        return meta or {"project_id": project_id, "owner_hash": owner_hash, "source_repo": ""}

    def _assert_job_access(self, job_id: str, owner_hash: str) -> Dict[str, Any]:
        self._validate_id(job_id, "job")
        rec = self.db.get_job_record(job_id)
        if not rec:
            raise FileNotFoundError(f"Job '{job_id}' not found.")
        if rec["owner_hash"] != owner_hash:
            raise PermissionError("Access denied: build job belongs to another user session.")
        return rec

    def cleanup_expired(self, owner_hash: Optional[str] = None) -> None:
        evict_ids = self.db.collect_evictable_projects(
            ttl_sec=self.retention_seconds,
            max_per_owner=self.max_projects_per_user,
            owner_hash=owner_hash,
            max_total_bytes=self.max_total_disk_bytes,
        )
        for pid in evict_ids:
            shutil.rmtree(os.path.join(self.projects_dir, pid), ignore_errors=True)
            self.db.delete_project_meta(pid)

        # Clean old orphaned job directories
        import time
        now = time.time()
        try:
            for jname in os.listdir(self.jobs_dir):
                full = os.path.join(self.jobs_dir, jname)
                if os.path.isdir(full) and now - os.path.getmtime(full) > self.retention_seconds:
                    shutil.rmtree(full, ignore_errors=True)
        except OSError:
            pass

    def list_projects(self, owner_hash: str) -> List[Dict[str, Any]]:
        rows = self.db.list_owner_projects(owner_hash, limit=self.max_projects_per_user)
        return [r for r in rows if os.path.isdir(os.path.join(self.projects_dir, r["project_id"]))]

    def create_project(
        self,
        owner_hash: str,
        mode: str = "demo",
        preset: str = "default",
        files: Optional[List[Dict[str, str]]] = None,
        zip_bytes: Optional[bytes] = None,
        github_url: Optional[str] = None,
        client_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        rl_key = f"proj:{client_key or owner_hash}"
        allowed, retry_after = self.db.check_and_record_rate_limit(rl_key, max_events=30, window_sec=60.0)
        if not allowed:
            raise RateLimitError("Too many workspaces created recently. Please wait a moment.", retry_after=retry_after)

        self.cleanup_expired(owner_hash=owner_hash)
        project_id = secrets.token_urlsafe(9)
        pdir = self._project_dir(project_id)
        rdir = self._repo_dir(project_id)
        os.makedirs(rdir, exist_ok=True)
        source_repo_slug = ""

        if mode == "demo":
            demo_src = _find_demo_repo_dir()
            if demo_src:
                shutil.copytree(demo_src, rdir, dirs_exist_ok=True)
            else:
                _seed_fallback_demo(rdir)
        elif mode == "github":
            if not github_url:
                shutil.rmtree(pdir, ignore_errors=True)
                raise ValueError("GitHub repository URL is required.")
            try:
                spec = fetch_github_repo(github_url, rdir, max_bytes=self.max_upload_bytes, allow_shorthand=True)
                source_repo_slug = spec.slug
            except Exception:
                shutil.rmtree(pdir, ignore_errors=True)
                raise
        elif mode == "zip":
            if not zip_bytes or len(zip_bytes) > self.max_upload_bytes:
                shutil.rmtree(pdir, ignore_errors=True)
                raise ValueError(f"Zip payload missing or exceeds {self.max_upload_bytes // (1024 * 1024)} MB limit.")
            self._extract_zip_safely(zip_bytes, rdir)
        elif mode == "files":
            total_size = 0
            for item in files or []:
                rel = str(item.get("path", "")).strip()
                if not rel:
                    continue
                if "content_b64" in item:
                    raw = base64.b64decode(item["content_b64"])
                else:
                    raw = str(item.get("content", "")).encode("utf-8")
                total_size += len(raw)
                if total_size > self.max_upload_bytes:
                    shutil.rmtree(pdir, ignore_errors=True)
                    raise ValueError(f"Uploaded files exceed {self.max_upload_bytes // (1024 * 1024)} MB limit.")
                dest = safe_resolve_project_path(rdir, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as wf:
                    wf.write(raw)
        elif mode == "empty":
            os.makedirs(os.path.join(rdir, "Algorithms"), exist_ok=True)
            with open(os.path.join(rdir, "Algorithms", "template.cpp"), "w", encoding="utf-8") as f:
                f.write("// Add your CP templates here\n#include <bits/stdc++.h>\nusing namespace std;\n")
        else:
            shutil.rmtree(pdir, ignore_errors=True)
            raise ValueError(f"Unsupported project creation mode: {mode}")

        profile = get_preset_profile(preset) if preset else BuildProfile()
        if source_repo_slug:
            profile.cover.cover_subtitle = source_repo_slug
        profile.project.target_dir = rdir
        profile.project.output_dir = os.path.join(pdir, "out")
        profile.save_json(self._profile_path(project_id))

        sz = _dir_size_bytes(pdir)
        self.db.upsert_project(
            project_id=project_id,
            owner_hash=owner_hash,
            title=profile.cover.cover_title,
            preset=preset or "default",
            source_repo=source_repo_slug,
            size_bytes=sz,
        )
        return self.get_project(project_id, owner_hash=owner_hash)

    def _extract_zip_safely(self, zip_bytes: bytes, dest_root: str) -> None:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            members = zf.infolist()
            total_uncompressed = sum(m.file_size for m in members)
            if total_uncompressed > self.max_upload_bytes * 2:
                raise ValueError("Extracted archive size exceeds safety limit.")
            file_names = [m.filename for m in members if not m.is_dir() and not m.filename.startswith("__MACOSX/")]
            strip_prefix = ""
            if file_names and all("/" in fn for fn in file_names):
                first_parts = {fn.split("/", 1)[0] for fn in file_names}
                if len(first_parts) == 1:
                    strip_prefix = next(iter(first_parts)) + "/"

            for m in members:
                if m.is_dir() or m.filename.startswith("__MACOSX/"):
                    continue
                rel = m.filename[len(strip_prefix):] if strip_prefix and m.filename.startswith(strip_prefix) else m.filename
                rel = rel.strip("/")
                if not rel:
                    continue
                dest = safe_resolve_project_path(dest_root, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with zf.open(m, "r") as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)

    def get_project(self, project_id: str, owner_hash: str) -> Dict[str, Any]:
        meta = self._assert_project_access(project_id, owner_hash)
        rdir = self._repo_dir(project_id)
        profile = BuildProfile.load_json(self._profile_path(project_id))
        profile.project.target_dir = rdir
        tree = scan_directory(rdir, profile=profile)
        selected = flatten_selected_files(tree)
        out = {
            "project_id": project_id,
            "tree": serialize_tree(tree, rdir),
            "profile": profile.to_dict(),
            "selected_count": len(selected),
        }
        if meta.get("source_repo"):
            out["source_repo"] = meta["source_repo"]
        return out

    def update_profile(self, project_id: str, owner_hash: str, raw_profile: Dict[str, Any], rescan: bool = True) -> Dict[str, Any]:
        self._assert_project_access(project_id, owner_hash)
        pdir = self._project_dir(project_id)
        rdir = self._repo_dir(project_id)
        profile = BuildProfile.from_dict(raw_profile)
        profile.project.target_dir = rdir
        profile.project.output_dir = os.path.join(pdir, "out")
        profile.save_json(self._profile_path(project_id))
        self.db.touch_project(project_id, title=profile.cover.cover_title)
        if not rescan:
            return {"ok": True, "project_id": project_id}
        return self.get_project(project_id, owner_hash=owner_hash)

    def read_file(self, project_id: str, owner_hash: str, rel_path: str) -> Dict[str, Any]:
        self._assert_project_access(project_id, owner_hash)
        rdir = self._repo_dir(project_id)
        target = safe_resolve_project_path(rdir, rel_path)
        if not os.path.isfile(target):
            raise FileNotFoundError(f"File '{rel_path}' not found.")
        if target.lower().endswith(".pdf"):
            return {"path": rel_path, "binary": True, "content": "", "size": os.path.getsize(target)}
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            return {"path": rel_path, "binary": False, "content": f.read(), "size": os.path.getsize(target)}

    def write_file(self, project_id: str, owner_hash: str, rel_path: str, content: str) -> Dict[str, Any]:
        self._assert_project_access(project_id, owner_hash)
        rdir = self._repo_dir(project_id)
        target = safe_resolve_project_path(rdir, rel_path)
        encoded = content.encode("utf-8")
        if len(encoded) > self.max_upload_bytes:
            raise ValueError("File exceeds maximum allowed size.")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(encoded)
        self.db.touch_project(project_id, size_bytes=_dir_size_bytes(self._project_dir(project_id)))
        return self.get_project(project_id, owner_hash=owner_hash)

    def delete_file(self, project_id: str, owner_hash: str, rel_path: str) -> Dict[str, Any]:
        self._assert_project_access(project_id, owner_hash)
        rdir = self._repo_dir(project_id)
        target = safe_resolve_project_path(rdir, rel_path)
        if os.path.isdir(target):
            shutil.rmtree(target)
        elif os.path.isfile(target):
            os.unlink(target)
        else:
            raise FileNotFoundError(f"Path '{rel_path}' not found.")
        self.db.touch_project(project_id, size_bytes=_dir_size_bytes(self._project_dir(project_id)))
        return self.get_project(project_id, owner_hash=owner_hash)

    def preview_tex(self, project_id: str, owner_hash: str, raw_profile: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._assert_project_access(project_id, owner_hash)
        if raw_profile is not None:
            self.update_profile(project_id, owner_hash, raw_profile, rescan=False)
        profile = BuildProfile.load_json(self._profile_path(project_id))
        profile.project.target_dir = self._repo_dir(project_id)
        tex_src, stats = generate_preview_tex_string(profile, is_web=True)
        return {"tex": tex_src, "stats": stats}

    def _render_single_page(self, pdf_path: str, art_pages_dir: str, page_num: int) -> str:
        os.makedirs(art_pages_dir, exist_ok=True)
        cached = os.path.join(art_pages_dir, f"p-{page_num}.png")
        if os.path.exists(cached):
            return cached
        prefix = os.path.join(art_pages_dir, f"single_{page_num}_{os.getpid()}")
        subprocess.run(
            ["pdftoppm", "-png", "-r", RENDER_DPI, "-f", str(page_num), "-l", str(page_num), "-singlefile", pdf_path, prefix],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=self.render_timeout_sec,
            check=True,
        )
        out_png = prefix + ".png"
        if not os.path.exists(out_png):
            raise FileNotFoundError("Failed to render page PNG.")
        os.replace(out_png, cached)
        return cached

    def _batch_render_remaining(self, pdf_path: str, art_pages_dir: str, page_count: int) -> None:
        if page_count <= 1 or not shutil.which("pdftoppm"):
            return
        os.makedirs(art_pages_dir, exist_ok=True)
        prefix = os.path.join(art_pages_dir, "batch")
        try:
            subprocess.run(
                ["pdftoppm", "-png", "-r", RENDER_DPI, "-f", "2", "-l", str(page_count), pdf_path, prefix],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
            for fn in os.listdir(art_pages_dir):
                m = re.fullmatch(r"batch-(\d+)\.png", fn)
                if m:
                    pg = int(m.group(1))
                    dest = os.path.join(art_pages_dir, f"p-{pg}.png")
                    src = os.path.join(art_pages_dir, fn)
                    if not os.path.exists(dest):
                        os.replace(src, dest)
                    else:
                        os.unlink(src)
        except Exception:
            pass

    def start_build(
        self,
        project_id: str,
        owner_hash: str,
        wait: bool = False,
        raw_profile: Optional[Dict[str, Any]] = None,
        client_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        self._assert_project_access(project_id, owner_hash)

        # Enforce per-user rate limit & concurrent build quota
        rl_key = f"build:{client_key or owner_hash}"
        allowed, retry_after = self.db.check_and_record_rate_limit(
            rl_key, max_events=self.max_builds_per_min, window_sec=60.0
        )
        if not allowed:
            raise RateLimitError(
                f"Build rate limit reached ({self.max_builds_per_min}/min). Retry shortly.",
                retry_after=retry_after,
            )

        if self.db.count_active_jobs_for_owner(owner_hash) >= self.max_active_builds_per_user:
            raise RateLimitError(
                f"Maximum concurrent builds ({self.max_active_builds_per_user}) already running for your session.",
                retry_after=3,
            )

        if raw_profile is not None:
            self.update_profile(project_id, owner_hash, raw_profile, rescan=False)

        job_id = secrets.token_urlsafe(9)
        job_dir = os.path.join(self.jobs_dir, job_id)
        out_dir = os.path.join(job_dir, "out")
        pages_dir = os.path.join(job_dir, "pages")
        os.makedirs(out_dir, exist_ok=True)
        os.makedirs(pages_dir, exist_ok=True)

        profile = BuildProfile.load_json(self._profile_path(project_id))
        profile.project.target_dir = self._repo_dir(project_id)
        profile.project.output_dir = out_dir

        profile_path = os.path.join(job_dir, "cp2pdf.profile.json")
        profile.save_json(profile_path)
        self.db.create_job(
            job_id=job_id,
            project_id=project_id,
            owner_hash=owner_hash,
            job_dir=job_dir,
            out_dir=out_dir,
            pages_dir=pages_dir,
            profile_path=profile_path,
        )

        aux_cache_dir = self._aux_cache_dir(project_id)

        def _execute() -> None:
            self.db.set_job_running(job_id)

            res: BuildResult = run_build_pipeline(
                profile,
                progress_callback=lambda msg: self.db.append_job_progress(job_id, msg),
                safe_mode=True,
                aux_cache_dir=aux_cache_dir,
                is_web=True,
            )
            art_list: List[Dict[str, Any]] = []
            has_pdftoppm = bool(shutil.which("pdftoppm"))
            for idx, art in enumerate(res.artifacts):
                art_id = f"a{idx}"
                has_pdf = bool(art.pdf_path and os.path.exists(art.pdf_path))
                art_list.append({
                    "id": art_id,
                    "label": art.label,
                    "has_pdf": has_pdf,
                    "has_tex": bool(art.tex_path and os.path.exists(art.tex_path)),
                    "pdf_name": os.path.basename(art.pdf_path) if art.pdf_path else None,
                    "tex_name": os.path.basename(art.tex_path) if art.tex_path else None,
                    "pdf_path": art.pdf_path,
                    "tex_path": art.tex_path,
                    "page_count": art.page_count,
                    "errors": art.errors,
                })
                if has_pdf and has_pdftoppm and art.page_count >= 1:
                    art_pdir = os.path.join(pages_dir, art_id)
                    try:
                        self._render_single_page(art.pdf_path, art_pdir, 1)
                        if art.page_count > 1:
                            self._render_executor.submit(
                                self._batch_render_remaining, art.pdf_path, art_pdir, art.page_count
                            )
                    except Exception:
                        pass

            self.db.complete_job(
                job_id=job_id,
                status="completed" if res.success else "failed",
                artifacts=art_list,
                total_pages=res.total_pages,
                total_files=res.total_files,
                total_lines=res.total_lines,
                duration_seconds=res.duration_seconds,
                warnings=res.warnings,
                errors=res.errors,
                compile_log=res.log_text,
            )
            self.db.touch_project(project_id, size_bytes=_dir_size_bytes(self._project_dir(project_id)))

        if wait:
            _execute()
        else:
            self._build_executor.submit(_execute)

        return self.get_job_public(job_id, owner_hash=owner_hash)

    def get_job_public(self, job_id: str, owner_hash: str) -> Dict[str, Any]:
        rec = self._assert_job_access(job_id, owner_hash)
        return {
            "job_id": rec["job_id"],
            "project_id": rec["project_id"],
            "status": rec["status"],
            "progress": rec["progress"],
            "artifacts": [
                {
                    "id": a["id"],
                    "label": a["label"],
                    "has_pdf": a["has_pdf"],
                    "has_tex": a["has_tex"],
                    "pdf_name": a["pdf_name"],
                    "tex_name": a["tex_name"],
                    "page_count": a["page_count"],
                    "errors": a["errors"],
                }
                for a in rec["artifacts"]
            ],
            "total_pages": rec["total_pages"],
            "total_files": rec["total_files"],
            "total_lines": rec["total_lines"],
            "duration_seconds": rec["duration_seconds"],
            "warnings": rec["warnings"],
            "errors": rec["errors"],
            "compile_log": rec["compile_log"],
        }

    def render_page_png(self, job_id: str, owner_hash: str, artifact_id: str, page_num: int) -> str:
        rec = self._assert_job_access(job_id, owner_hash)
        art = next((a for a in rec["artifacts"] if a["id"] == artifact_id), None)
        if not art or not art.get("pdf_path") or not os.path.exists(art["pdf_path"]):
            raise FileNotFoundError("PDF artifact not found.")
        if page_num < 1 or page_num > max(1, art["page_count"]):
            raise FileNotFoundError("Requested page number out of range.")

        art_pages_dir = os.path.join(rec["pages_dir"], artifact_id)
        cached = os.path.join(art_pages_dir, f"p-{page_num}.png")
        if os.path.exists(cached):
            return cached
        if not shutil.which("pdftoppm"):
            raise RuntimeError("pdftoppm is not installed on the server.")
        return self._render_single_page(art["pdf_path"], art_pages_dir, page_num)

    def get_download_payload(self, job_id: str, owner_hash: str, target: str) -> tuple[str, str, bytes]:
        rec = self._assert_job_access(job_id, owner_hash)
        if target == "bundle.zip":
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                if os.path.exists(rec["profile_path"]):
                    zf.write(rec["profile_path"], "cp2pdf.profile.json")
                for a in rec["artifacts"]:
                    if a.get("pdf_path") and os.path.exists(a["pdf_path"]):
                        zf.write(a["pdf_path"], a["pdf_name"])
                    if a.get("tex_path") and os.path.exists(a["tex_path"]):
                        zf.write(a["tex_path"], a["tex_name"])
            return "cp2pdf_bundle.zip", "application/zip", buf.getvalue()

        for a in rec["artifacts"]:
            if target in (f"{a['id']}.pdf", a.get("pdf_name")) and a.get("pdf_path") and os.path.exists(a["pdf_path"]):
                with open(a["pdf_path"], "rb") as f:
                    return a["pdf_name"], "application/pdf", f.read()
            if target in (f"{a['id']}.tex", a.get("tex_name")) and a.get("tex_path") and os.path.exists(a["tex_path"]):
                with open(a["tex_path"], "rb") as f:
                    return a["tex_name"], "text/plain; charset=utf-8", f.read()

        raise FileNotFoundError(f"Artifact '{target}' not found.")

    def get_server_stats(self) -> Dict[str, Any]:
        stats: Dict[str, Any] = dict(self.db.get_queue_stats())
        stats["compile_timeout_sec"] = resolve_timeout(
            ["CP2PDF_WEB_COMPILE_TIMEOUT_SEC", "CP2PDF_COMPILE_TIMEOUT_SEC"], default=180
        )
        return stats
