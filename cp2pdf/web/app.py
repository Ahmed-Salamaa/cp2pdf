"""Multi-user PEP 3333 WSGI application with session isolation, rate limits, gzip, and ETags."""

from __future__ import annotations

import gzip
import hashlib
import json
import mimetypes
import os
import re
import secrets
import shutil
import sys
import traceback
from http.cookies import SimpleCookie
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs

from cp2pdf import __version__
from cp2pdf.core.profile import BUILTIN_PRESETS, BuildProfile, PROFILE_SCHEMA
from cp2pdf.env import env_bool, get_app_env, is_dev_mode, load_dotenv
from cp2pdf.resources import get_resource_path
from cp2pdf.web.storage import PathSecurityError, RateLimitError, WorkspaceManager

STATIC_DIR = get_resource_path("cp2pdf", "web", "static")
_COMPRESSIBLE_PREFIXES = ("application/json", "application/javascript", "text/")
_SESSION_COOKIE_NAME = "cp2pdf_sid"
_SID_RE = re.compile(r"^[A-Za-z0-9_-]{12,128}$")


class PayloadTooLargeError(ValueError):
    """Raised when an HTTP request body exceeds the configured upload limit."""


class CP2PDFWebApp:
    """WSGI callable serving the CP2PDF website and multi-user REST API."""

    def __init__(self, data_dir: Optional[str] = None):
        self.manager = WorkspaceManager(data_dir=data_dir)
        self._schema_json_bytes: Optional[bytes] = None

    def _resolve_session(self, environ: Dict[str, Any]) -> Tuple[str, str, bool]:
        header_sid = (environ.get("HTTP_X_CP2PDF_SESSION") or "").strip()
        if header_sid and _SID_RE.match(header_sid):
            owner_hash = hashlib.sha256(header_sid.encode("utf-8")).hexdigest()[:32]
            return header_sid, owner_hash, False

        raw_cookie = environ.get("HTTP_COOKIE") or ""
        if raw_cookie:
            c = SimpleCookie()
            try:
                c.load(raw_cookie)
                m = c.get(_SESSION_COOKIE_NAME)
                if m and _SID_RE.match(m.value):
                    sid = m.value
                    owner_hash = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:32]
                    return sid, owner_hash, False
            except Exception:
                pass

        sid = secrets.token_urlsafe(24)
        owner_hash = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:32]
        return sid, owner_hash, True

    def _client_ip(self, environ: Dict[str, Any]) -> str:
        if env_bool("CP2PDF_TRUST_PROXY", False):
            xff = environ.get("HTTP_X_FORWARDED_FOR") or ""
            if xff:
                return xff.split(",")[0].strip()
        return (environ.get("REMOTE_ADDR") or "local").strip()

    def _session_cookie_header(self, environ: Dict[str, Any], sid: str) -> tuple[str, str]:
        proto = (environ.get("HTTP_X_FORWARDED_PROTO") or environ.get("wsgi.url_scheme") or "http").lower()
        cookie = f"{_SESSION_COOKIE_NAME}={sid}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax"
        if proto == "https":
            cookie += "; Secure"
        return ("Set-Cookie", cookie)

    def __call__(self, environ: Dict[str, Any], start_response: Callable) -> Iterable[bytes]:
        method = (environ.get("REQUEST_METHOD") or "GET").upper()
        path = environ.get("PATH_INFO") or "/"
        query = parse_qs(environ.get("QUERY_STRING") or "")
        sid, owner_hash, is_new_session = self._resolve_session(environ)
        client_ip = self._client_ip(environ)
        sess_headers: List[tuple[str, str]] = [self._session_cookie_header(environ, sid)] if is_new_session else []

        try:
            if path.startswith("/api/"):
                self.manager.maybe_run_maintenance()
            if path == "/" or path == "/index.html":
                return self._serve_static(environ, start_response, "index.html", extra_headers=sess_headers)
            if path.startswith("/static/"):
                return self._serve_static(environ, start_response, path[len("/static/"):], extra_headers=sess_headers)
            if path == "/api/health" and method == "GET":
                return self._health(environ, start_response, extra_headers=sess_headers)
            if path == "/api/schema" and method == "GET":
                return self._schema(environ, start_response, extra_headers=sess_headers)
            if path == "/api/projects" and method == "GET":
                return self._json(
                    environ,
                    start_response,
                    "200 OK",
                    {
                        "projects": self.manager.list_projects(owner_hash),
                        "active_job": self.manager.get_latest_active_job_public(owner_hash),
                    },
                    extra_headers=sess_headers,
                )
            if path == "/api/projects" and method == "POST":
                return self._create_project(environ, start_response, owner_hash, client_ip, extra_headers=sess_headers)

            m_proj = re.fullmatch(r"/api/projects/([A-Za-z0-9_-]+)", path)
            if m_proj and method == "GET":
                return self._json(
                    environ,
                    start_response,
                    "200 OK",
                    self.manager.get_project(m_proj.group(1), owner_hash=owner_hash),
                    extra_headers=sess_headers,
                )
            if m_proj and method == "DELETE":
                return self._json(
                    environ,
                    start_response,
                    "200 OK",
                    self.manager.delete_project(m_proj.group(1), owner_hash=owner_hash),
                    extra_headers=sess_headers,
                )

            m_files = re.fullmatch(r"/api/projects/([A-Za-z0-9_-]+)/files", path)
            if m_files and method == "POST":
                payload = self._read_json_body(environ)
                files = payload.get("files")
                rescan = (query.get("rescan") or ["0"])[0] in ("1", "true", "yes")
                return self._json(
                    environ,
                    start_response,
                    "200 OK",
                    self.manager.add_files(m_files.group(1), owner_hash, files, rescan=rescan),
                    extra_headers=sess_headers,
                )

            m_prof = re.fullmatch(r"/api/projects/([A-Za-z0-9_-]+)/profile", path)
            if m_prof and method == "PUT":
                payload = self._read_json_body(environ)
                rescan = (query.get("rescan") or ["1"])[0] not in ("0", "false", "no")
                return self._json(
                    environ,
                    start_response,
                    "200 OK",
                    self.manager.update_profile(m_prof.group(1), owner_hash, payload, rescan=rescan),
                    extra_headers=sess_headers,
                )

            m_file = re.fullmatch(r"/api/projects/([A-Za-z0-9_-]+)/file", path)
            if m_file:
                pid = m_file.group(1)
                if method == "GET":
                    rel = (query.get("path") or [""])[0]
                    return self._json(
                        environ,
                        start_response,
                        "200 OK",
                        self.manager.read_file(pid, owner_hash, rel),
                        extra_headers=sess_headers,
                    )
                if method == "PUT":
                    payload = self._read_json_body(environ)
                    return self._json(
                        environ,
                        start_response,
                        "200 OK",
                        self.manager.write_file(pid, owner_hash, payload.get("path", ""), payload.get("content", "")),
                        extra_headers=sess_headers,
                    )
                if method == "DELETE":
                    rel = (query.get("path") or [""])[0]
                    return self._json(
                        environ,
                        start_response,
                        "200 OK",
                        self.manager.delete_file(pid, owner_hash, rel),
                        extra_headers=sess_headers,
                    )

            m_prev = re.fullmatch(r"/api/projects/([A-Za-z0-9_-]+)/preview-tex", path)
            if m_prev and method == "POST":
                payload = self._read_json_body(environ)
                raw_prof = payload.get("profile") if isinstance(payload, dict) else None
                return self._json(
                    environ,
                    start_response,
                    "200 OK",
                    self.manager.preview_tex(m_prev.group(1), owner_hash, raw_profile=raw_prof),
                    extra_headers=sess_headers,
                )

            m_scan = re.fullmatch(r"/api/projects/([A-Za-z0-9_-]+)/scan", path)
            if m_scan and method == "POST":
                payload = self._read_json_body(environ)
                raw_prof = payload.get("profile") if isinstance(payload, dict) else None
                return self._json(
                    environ,
                    start_response,
                    "200 OK",
                    self.manager.scan_project(m_scan.group(1), owner_hash, raw_profile=raw_prof),
                    extra_headers=sess_headers,
                )

            m_build = re.fullmatch(r"/api/projects/([A-Za-z0-9_-]+)/build", path)
            if m_build and method == "POST":
                wait = (query.get("wait") or ["0"])[0] in ("1", "true", "yes")
                payload = self._read_json_body(environ)
                raw_prof = payload.get("profile") if isinstance(payload, dict) else None
                return self._json(
                    environ,
                    start_response,
                    "202 Accepted" if not wait else "200 OK",
                    self.manager.start_build(
                        m_build.group(1),
                        owner_hash=owner_hash,
                        wait=wait,
                        raw_profile=raw_prof,
                        client_key=f"{owner_hash}:{client_ip}",
                    ),
                    extra_headers=sess_headers,
                )

            m_latest = re.fullmatch(r"/api/projects/([A-Za-z0-9_-]+)/jobs/latest", path)
            if m_latest and method == "GET":
                return self._json(
                    environ,
                    start_response,
                    "200 OK",
                    {"job": self.manager.get_latest_job_public(m_latest.group(1), owner_hash=owner_hash)},
                    extra_headers=sess_headers,
                )

            m_job = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)", path)
            if m_job and method == "GET":
                return self._json(
                    environ,
                    start_response,
                    "200 OK",
                    self.manager.get_job_public(m_job.group(1), owner_hash=owner_hash),
                    extra_headers=sess_headers,
                )

            m_page = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/page/([A-Za-z0-9_-]+)/(\d+)\.png", path)
            if m_page and method == "GET":
                png_path = self.manager.render_page_png(m_page.group(1), owner_hash, m_page.group(2), int(m_page.group(3)))
                with open(png_path, "rb") as f:
                    data = f.read()
                headers = [
                    ("Content-Type", "image/png"),
                    ("Content-Length", str(len(data))),
                    ("Cache-Control", "private, max-age=86400, immutable"),
                    ("X-Content-Type-Options", "nosniff"),
                ] + sess_headers
                start_response("200 OK", headers)
                return [data]

            m_inline = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/inline/([^/]+)", path)
            if m_inline and method == "GET":
                fname, ctype, data = self.manager.get_download_payload(m_inline.group(1), owner_hash, m_inline.group(2))
                headers = [
                    ("Content-Type", ctype),
                    ("Content-Length", str(len(data))),
                    ("Content-Disposition", f'inline; filename="{fname}"'),
                    ("Cache-Control", "private, max-age=86400, immutable"),
                    ("X-Content-Type-Options", "nosniff"),
                ] + sess_headers
                start_response("200 OK", headers)
                return [data]

            m_dl = re.fullmatch(r"/api/jobs/([A-Za-z0-9_-]+)/download/([^/]+)", path)
            if m_dl and method == "GET":
                fname, ctype, data = self.manager.get_download_payload(m_dl.group(1), owner_hash, m_dl.group(2))
                return self._send_bytes(
                    environ,
                    start_response,
                    "200 OK",
                    data,
                    ctype,
                    extra_headers=[("Content-Disposition", f'attachment; filename="{fname}"')] + sess_headers,
                )

            return self._json(environ, start_response, "404 Not Found", {"error": "Endpoint not found"}, extra_headers=sess_headers)

        except RateLimitError as exc:
            err_body: Dict[str, Any] = {"error": str(exc), "retry_after": exc.retry_after}
            if exc.active_job_id:
                err_body["active_job_id"] = exc.active_job_id
            return self._json(
                environ,
                start_response,
                "429 Too Many Requests",
                err_body,
                extra_headers=[("Retry-After", str(exc.retry_after))] + sess_headers,
            )
        except (PathSecurityError, PermissionError) as exc:
            return self._json(environ, start_response, "403 Forbidden", {"error": str(exc)}, extra_headers=sess_headers)
        except FileNotFoundError as exc:
            return self._json(environ, start_response, "404 Not Found", {"error": str(exc)}, extra_headers=sess_headers)
        except PayloadTooLargeError as exc:
            return self._json(environ, start_response, "413 Payload Too Large", {"error": str(exc)}, extra_headers=sess_headers)
        except ValueError as exc:
            return self._json(environ, start_response, "400 Bad Request", {"error": str(exc)}, extra_headers=sess_headers)
        except Exception as exc:
            if is_dev_mode():
                return self._json(
                    environ,
                    start_response,
                    "500 Internal Server Error",
                    {"error": str(exc), "traceback": traceback.format_exc()},
                    extra_headers=sess_headers,
                )
            traceback.print_exc(file=sys.stderr)
            return self._json(
                environ,
                start_response,
                "500 Internal Server Error",
                {"error": "Internal server error"},
                extra_headers=sess_headers,
            )

    def _read_body(self, environ: Dict[str, Any]) -> bytes:
        max_body = max(int(self.manager.max_upload_bytes * 1.5) + 2 * 1024 * 1024, 16 * 1024 * 1024)
        raw_cl = environ.get("CONTENT_LENGTH")
        stream = environ["wsgi.input"]

        if raw_cl not in (None, ""):
            try:
                length = int(raw_cl)
            except ValueError:
                length = 0
            if length <= 0:
                return b""
            if length > max_body:
                raise PayloadTooLargeError(
                    f"Request body exceeds maximum allowed size ({self.manager.max_upload_bytes // (1024 * 1024)} MB)."
                )
            chunks: List[bytes] = []
            remaining = length
            while remaining > 0:
                chunk = stream.read(min(remaining, 65536))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            return b"".join(chunks)

        transfer_enc = (environ.get("HTTP_TRANSFER_ENCODING") or "").lower()
        if "chunked" in transfer_enc:
            chunks = []
            total = 0
            while True:
                chunk = stream.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_body:
                    raise PayloadTooLargeError(
                        f"Request body exceeds maximum allowed size ({self.manager.max_upload_bytes // (1024 * 1024)} MB)."
                    )
                chunks.append(chunk)
            return b"".join(chunks)

        return b""

    def _read_json_body(self, environ: Dict[str, Any]) -> Dict[str, Any]:
        raw = self._read_body(environ)
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Invalid JSON request body.") from exc

    def _send_bytes(
        self,
        environ: Dict[str, Any],
        start_response: Callable,
        status: str,
        body: bytes,
        content_type: str,
        extra_headers: Optional[List[tuple[str, str]]] = None,
    ) -> List[bytes]:
        headers = list(extra_headers or [])
        accept_enc = (environ.get("HTTP_ACCEPT_ENCODING") or "").lower()
        should_gzip = (
            "gzip" in accept_enc
            and len(body) > 1024
            and any(content_type.startswith(p) for p in _COMPRESSIBLE_PREFIXES)
        )
        if should_gzip:
            body = gzip.compress(body, compresslevel=5)
            headers.append(("Content-Encoding", "gzip"))
            headers.append(("Vary", "Accept-Encoding"))

        headers.insert(0, ("Content-Type", content_type))
        headers.append(("X-Content-Type-Options", "nosniff"))
        headers.append(("X-Frame-Options", "SAMEORIGIN"))
        headers.append(("Referrer-Policy", "same-origin"))
        headers.append(("Content-Length", str(len(body))))
        start_response(status, headers)
        return [body]

    def _json(
        self,
        environ: Dict[str, Any],
        start_response: Callable,
        status: str,
        obj: Any,
        extra_headers: Optional[List[tuple[str, str]]] = None,
    ) -> List[bytes]:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        return self._send_bytes(
            environ,
            start_response,
            status,
            body,
            "application/json; charset=utf-8",
            extra_headers=[("Cache-Control", "no-store")] + list(extra_headers or []),
        )

    def _serve_static(
        self,
        environ: Dict[str, Any],
        start_response: Callable,
        rel_path: str,
        extra_headers: Optional[List[tuple[str, str]]] = None,
    ) -> List[bytes]:
        clean_rel = rel_path.lstrip("/")
        if ".." in clean_rel.split("/"):
            return self._json(environ, start_response, "403 Forbidden", {"error": "Invalid static path"})
        abs_static = os.path.realpath(STATIC_DIR)
        full = os.path.abspath(os.path.join(abs_static, clean_rel))
        if os.path.commonpath([abs_static, full]) != abs_static or not os.path.isfile(full):
            return self._json(environ, start_response, "404 Not Found", {"error": "Static file not found"})

        ctype, _ = mimetypes.guess_type(full)
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"

        with open(full, "rb") as f:
            data = f.read()

        etag = '"' + hashlib.sha1(data).hexdigest()[:16] + '"'
        if (environ.get("HTTP_IF_NONE_MATCH") or "").strip() == etag:
            hdrs = [("ETag", etag), ("Content-Length", "0"), ("Cache-Control", "no-cache")] + list(extra_headers or [])
            start_response("304 Not Modified", hdrs)
            return [b""]

        return self._send_bytes(
            environ,
            start_response,
            "200 OK",
            data,
            ctype,
            extra_headers=[("ETag", etag), ("Cache-Control", "no-cache")] + list(extra_headers or []),
        )

    def _health(
        self,
        environ: Dict[str, Any],
        start_response: Callable,
        extra_headers: Optional[List[tuple[str, str]]] = None,
    ) -> List[bytes]:
        tools = {
            t: bool(shutil.which(t))
            for t in ("pdflatex", "xelatex", "lualatex", "pandoc", "rsvg-convert", "pdftoppm")
        }
        stats = self.manager.get_server_stats()
        return self._json(
            environ,
            start_response,
            "200 OK",
            {
                "ok": True,
                "version": __version__,
                "mode": get_app_env(),
                "multi_user": True,
                "max_upload_mb": int(self.manager.max_upload_bytes // (1024 * 1024)),
                "retention_seconds": int(self.manager.retention_seconds),
                "job_retention_seconds": int(self.manager.job_retention_seconds),
                "tools": tools,
                "queue": stats,
            },
            extra_headers=extra_headers,
        )

    def _schema(
        self,
        environ: Dict[str, Any],
        start_response: Callable,
        extra_headers: Optional[List[tuple[str, str]]] = None,
    ) -> List[bytes]:
        if self._schema_json_bytes is None:
            presets = {
                k: {
                    "name": v["name"],
                    "description": v["description"],
                    "profile": v["profile"].to_dict(),
                }
                for k, v in BUILTIN_PRESETS.items()
            }
            payload = {
                "schema": PROFILE_SCHEMA,
                "presets": presets,
                "default_profile": BuildProfile().to_dict(),
            }
            self._schema_json_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        return self._send_bytes(
            environ,
            start_response,
            "200 OK",
            self._schema_json_bytes,
            "application/json; charset=utf-8",
            extra_headers=[("Cache-Control", "public, max-age=300")] + list(extra_headers or []),
        )

    def _create_project(
        self,
        environ: Dict[str, Any],
        start_response: Callable,
        owner_hash: str,
        client_ip: str,
        extra_headers: Optional[List[tuple[str, str]]] = None,
    ) -> List[bytes]:
        ctype = (environ.get("CONTENT_TYPE") or "").lower()
        query = parse_qs(environ.get("QUERY_STRING") or "")
        preset = (query.get("preset") or ["default"])[0]
        client_key = f"{owner_hash}:{client_ip}"

        if "application/zip" in ctype or "application/octet-stream" in ctype:
            raw = self._read_body(environ)
            source_name = (query.get("name") or [""])[0] or None
            proj = self.manager.create_project(
                owner_hash=owner_hash,
                mode="zip",
                preset=preset,
                zip_bytes=raw,
                client_key=client_key,
                source_name=source_name,
            )
            return self._json(environ, start_response, "201 Created", proj, extra_headers=extra_headers)

        payload = self._read_json_body(environ)
        mode = payload.get("mode", "demo")
        preset = payload.get("preset", preset)
        files = payload.get("files")
        github_url = payload.get("github_url")
        source_name = payload.get("source_name") or payload.get("title") or None
        proj = self.manager.create_project(
            owner_hash=owner_hash,
            mode=mode,
            preset=preset,
            files=files,
            github_url=github_url,
            client_key=client_key,
            source_name=source_name,
        )
        return self._json(environ, start_response, "201 Created", proj, extra_headers=extra_headers)


def create_app(data_dir: Optional[str] = None) -> CP2PDFWebApp:
    load_dotenv()
    return CP2PDFWebApp(data_dir=data_dir)
