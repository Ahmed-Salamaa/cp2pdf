"""Centralized environment configuration, .env loader, and path redaction for CP2PDF."""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from cp2pdf.resources import get_resource_path

_UNLIMITED_TOKENS = {"0", "-1", "none", "null", "unlimited", "open", "inf", "infinite"}
_TRUE_TOKENS = {"1", "true", "yes", "on"}
_FALSE_TOKENS = {"0", "false", "no", "off"}
_TMP_DIR_RE = re.compile(r"/tmp/tmp[A-Za-z0-9_]+")


def env_str(key: str, default: str = "") -> str:
    raw = os.environ.get(key)
    if raw is None:
        return default
    val = raw.strip()
    return val if val else default


def env_int(key: str, default: int, minimum: Optional[int] = None) -> int:
    raw = os.environ.get(key)
    if raw is None or not raw.strip():
        val = default
    else:
        try:
            val = int(raw.strip())
        except ValueError:
            val = default
    if minimum is not None:
        val = max(minimum, val)
    return val


def env_float(key: str, default: float, minimum: Optional[float] = None) -> float:
    raw = os.environ.get(key)
    if raw is None or not raw.strip():
        val = default
    else:
        try:
            val = float(raw.strip())
        except ValueError:
            val = default
    if minimum is not None:
        val = max(minimum, val)
    return val


def env_bool(key: str, default: bool = False) -> bool:
    raw = os.environ.get(key)
    if raw is None or not raw.strip():
        return default
    low = raw.strip().lower()
    if low in _TRUE_TOKENS:
        return True
    if low in _FALSE_TOKENS:
        return False
    return default


def get_app_env() -> str:
    """Return 'production' when CP2PDF_ENV is production/prod, otherwise 'development'."""
    val = env_str("CP2PDF_ENV", "development").lower()
    if val in ("production", "prod"):
        return "production"
    return "development"


def is_dev_mode() -> bool:
    """Return True when running in development mode (verbose paths and tracebacks)."""
    return get_app_env() == "development"


def redact_server_paths(text: str, replacements: Optional[List[Tuple[str, str]]] = None) -> str:
    """Replace internal server filesystem paths with clean placeholders in production mode."""
    if not text or is_dev_mode():
        return text
    out = text
    if replacements:
        expanded: List[Tuple[str, str]] = []
        for raw, label in replacements:
            if not raw:
                continue
            expanded.append((raw, label))
            norm = raw.replace("\\", "/")
            if norm != raw:
                expanded.append((norm, label))
        expanded.sort(key=lambda item: len(item[0]), reverse=True)
        for prefix, label in expanded:
            out = out.replace(prefix, label)
    out = _TMP_DIR_RE.sub("<build>", out)
    return out


@dataclass(frozen=True)
class AppSettings:
    """Live runtime settings resolved from environment variables / .env."""

    app_env: str
    default_ui: str
    host: str
    port: int
    trust_proxy: bool
    data_dir: str
    max_upload_mb: int
    max_disk_mb: int
    max_projects_per_user: int
    max_builds_per_min: int
    max_active_builds_per_user: int
    retention_seconds: float
    job_retention_seconds: float
    max_jobs_per_project: int
    cleanup_interval_sec: float
    md_cache_max_mb: int
    build_threads: int
    prerender_pages: int
    render_dpi: int
    tex_extra_mem: int
    tectonic_offline: bool


def load_settings(data_dir: Optional[str] = None) -> AppSettings:
    """Resolve current AppSettings from os.environ (never cached across mock.patch calls)."""
    default_ui = env_str("CP2PDF_DEFAULT_UI", "auto").lower()
    if default_ui not in ("auto", "gui", "tui", "web"):
        default_ui = "auto"

    raw_port = os.environ.get("CP2PDF_PORT") or os.environ.get("PORT") or "8000"
    try:
        port = max(1, min(65535, int(str(raw_port).strip())))
    except ValueError:
        port = 8000

    if os.environ.get("CP2PDF_RETENTION_MINUTES"):
        retention_seconds = env_float("CP2PDF_RETENTION_MINUTES", 120.0, minimum=1.0) * 60.0
    else:
        retention_seconds = env_float("CP2PDF_RETENTION_HOURS", 2.0, minimum=0.05) * 3600.0

    resolved_data = os.path.abspath(
        data_dir or env_str("CP2PDF_DATA_DIR") or os.path.join(tempfile.gettempdir(), "cp2pdf_web_data")
    )

    return AppSettings(
        app_env=get_app_env(),
        default_ui=default_ui,
        host=env_str("CP2PDF_HOST", "127.0.0.1"),
        port=port,
        trust_proxy=env_bool("CP2PDF_TRUST_PROXY", False),
        data_dir=resolved_data,
        max_upload_mb=env_int("CP2PDF_MAX_UPLOAD_MB", 128, minimum=1),
        max_disk_mb=env_int("CP2PDF_MAX_DISK_MB", 4096, minimum=16),
        max_projects_per_user=env_int("CP2PDF_MAX_PROJECTS_PER_USER", 20, minimum=1),
        max_builds_per_min=env_int("CP2PDF_MAX_BUILDS_PER_MIN", 12, minimum=0),
        max_active_builds_per_user=env_int("CP2PDF_MAX_ACTIVE_BUILDS_PER_USER", 1, minimum=1),
        retention_seconds=retention_seconds,
        job_retention_seconds=env_float("CP2PDF_JOB_RETENTION_MINUTES", 30.0, minimum=1.0) * 60.0,
        max_jobs_per_project=env_int("CP2PDF_MAX_JOBS_PER_PROJECT", 2, minimum=1),
        cleanup_interval_sec=env_float("CP2PDF_CLEANUP_INTERVAL_SEC", 120.0, minimum=15.0),
        md_cache_max_mb=env_int("CP2PDF_MD_CACHE_MAX_MB", 128, minimum=4),
        build_threads=env_int("CP2PDF_BUILD_THREADS", 1, minimum=1),
        prerender_pages=env_int("CP2PDF_PRERENDER_PAGES", 3, minimum=1),
        render_dpi=env_int("CP2PDF_RENDER_DPI", 125, minimum=72),
        tex_extra_mem=env_int("CP2PDF_TEX_EXTRA_MEM", 20000000, minimum=1000000),
        tectonic_offline=env_bool("CP2PDF_TECTONIC_OFFLINE", False),
    )


def _strip_quotes(val: str) -> str:
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        return val[1:-1]
    return val


def _parse_dotenv_file(path: str) -> Dict[str, str]:
    parsed: Dict[str, str] = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[len("export "):].strip()
                if "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                if not key:
                    continue
                parsed[key] = _strip_quotes(val.strip())
    except OSError:
        return {}
    return parsed


def load_dotenv(
    dotenv_path: Optional[str] = None,
    override: bool = False,
    include_defaults: Optional[bool] = None,
) -> Dict[str, str]:
    """
    Load KEY=VALUE pairs into os.environ with precedence:
      os.environ > user .env > .env.example (when include_defaults is enabled).
    Searches user .env in: explicit dotenv_path -> CP2PDF_ENV_FILE -> cwd/.env -> resource .env.
    """
    if dotenv_path:
        defaults_enabled = False if include_defaults is None else include_defaults
        user_target = dotenv_path if os.path.isfile(dotenv_path) else None
    else:
        defaults_enabled = True if include_defaults is None else include_defaults
        user_candidates = [
            os.environ.get("CP2PDF_ENV_FILE"),
            os.path.join(os.getcwd(), ".env"),
            get_resource_path(".env"),
        ]
        user_target = next((p for p in user_candidates if p and os.path.isfile(p)), None)

    loaded: Dict[str, str] = {}
    defaults_target: Optional[str] = None
    if defaults_enabled:
        defaults_candidates = [
            os.path.join(os.getcwd(), ".env.example"),
            get_resource_path(".env.example"),
        ]
        defaults_target = next((p for p in defaults_candidates if p and os.path.isfile(p)), None)
        if defaults_target and (
            not user_target or os.path.realpath(defaults_target) != os.path.realpath(user_target)
        ):
            loaded.update(_parse_dotenv_file(defaults_target))

    if user_target:
        loaded.update(_parse_dotenv_file(user_target))

    for key, val in loaded.items():
        if override or key not in os.environ:
            os.environ[key] = val
    return loaded


def resolve_timeout(env_keys: Iterable[str], default: Optional[int]) -> Optional[int]:
    """
    Resolve a subprocess timeout in seconds from environment variables.
    Values '0', '-1', 'none', 'unlimited', 'open' return None (no timeout).
    """
    for key in env_keys:
        if key not in os.environ:
            continue
        raw = (os.environ.get(key) or "").strip().lower()
        if not raw:
            continue
        if raw in _UNLIMITED_TOKENS:
            return None
        try:
            parsed = int(raw)
            return None if parsed <= 0 else parsed
        except ValueError:
            continue
    return default
