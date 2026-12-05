"""Zero-dependency .env loader and timeout resolution for local vs. web execution."""

from __future__ import annotations

import os
import re
from typing import Dict, Iterable, List, Optional, Tuple

from cp2pdf.resources import get_resource_path

_UNLIMITED_TOKENS = {"0", "-1", "none", "null", "unlimited", "open", "inf", "infinite"}
_TMP_DIR_RE = re.compile(r"/tmp/tmp[A-Za-z0-9_]+")


def get_app_env() -> str:
    """Return 'production' when CP2PDF_ENV is production/prod, otherwise 'development'."""
    val = (os.environ.get("CP2PDF_ENV") or "development").strip().lower()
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


def _strip_quotes(val: str) -> str:
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        return val[1:-1]
    return val


def load_dotenv(dotenv_path: Optional[str] = None, override: bool = False) -> Dict[str, str]:
    """
    Load KEY=VALUE pairs from a .env file into os.environ.
    Searches: explicit dotenv_path -> CP2PDF_ENV_FILE -> cwd/.env -> repo_root/.env.
    """
    candidates = []
    if dotenv_path:
        candidates.append(dotenv_path)
    elif os.environ.get("CP2PDF_ENV_FILE"):
        candidates.append(os.environ["CP2PDF_ENV_FILE"])
    else:
        candidates.append(os.path.join(os.getcwd(), ".env"))
        candidates.append(get_resource_path(".env"))

    target = next((p for p in candidates if p and os.path.isfile(p)), None)
    if not target:
        return {}

    loaded: Dict[str, str] = {}
    try:
        with open(target, "r", encoding="utf-8", errors="replace") as f:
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
                val = _strip_quotes(val.strip())
                loaded[key] = val
                if override or key not in os.environ:
                    os.environ[key] = val
    except OSError:
        return {}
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
