"""Safe GitHub repository URL parser and downloader (HTTPS zipball + shallow git fallback)."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from typing import Optional

from cp2pdf.env import resolve_timeout

_OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_GITHUB_HOSTS = {"github.com", "www.github.com"}
_ALLOWED_ARCHIVE_HOSTS = {"github.com", "www.github.com", "codeload.github.com"}


@dataclass
class GitHubRepoSpec:
    owner: str
    repo: str
    ref: str = ""
    subpath: str = ""

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}"

    @property
    def canonical_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}"


def is_github_url(value: str) -> bool:
    """Return True if value looks like a GitHub repository URL."""
    s = (value or "").strip().lower()
    return s.startswith(("https://github.com/", "http://github.com/", "https://www.github.com/", "http://www.github.com/", "github.com/", "git@github.com:"))


def _validate_segment(val: str, kind: str) -> str:
    v = (val or "").strip()
    if not v or v in (".", "..") or not _OWNER_REPO_RE.match(v):
        raise ValueError(f"Invalid GitHub {kind}: '{val}'")
    return v


def _validate_ref(ref: str) -> str:
    r = (ref or "").strip()
    if not r:
        return ""
    if r.startswith("-") or ".." in r or any(ch.isspace() or ord(ch) < 32 for ch in r):
        raise ValueError(f"Invalid GitHub branch/tag ref: '{ref}'")
    return r


def _validate_subpath(subpath: str) -> str:
    sp = (subpath or "").strip().strip("/")
    if not sp:
        return ""
    parts = [p for p in sp.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise ValueError(f"Invalid repository subpath: '{subpath}'")
    return "/".join(parts)


def parse_github_spec(raw: str, allow_shorthand: bool = True) -> GitHubRepoSpec:
    """
    Parse GitHub repo references into GitHubRepoSpec:
      - https://github.com/owner/repo
      - https://github.com/owner/repo.git
      - https://github.com/owner/repo/tree/<ref>[/<subpath>]
      - git@github.com:owner/repo.git
      - github.com/owner/repo
      - owner/repo (when allow_shorthand=True)
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("GitHub repository URL is empty.")

    if text.startswith("git@github.com:"):
        rest = text[len("git@github.com:"):].strip("/")
        parts = [p for p in rest.split("/") if p]
        if len(parts) < 2:
            raise ValueError(f"Invalid GitHub SSH URL: '{raw}'")
        owner = _validate_segment(parts[0], "owner")
        repo = _validate_segment(parts[1][:-4] if parts[1].endswith(".git") else parts[1], "repository")
        return GitHubRepoSpec(owner=owner, repo=repo)

    if allow_shorthand and "://" not in text and not text.lower().startswith(("github.com/", "www.github.com/")):
        parts = [p for p in text.strip("/").split("/") if p]
        if len(parts) == 2:
            owner = _validate_segment(parts[0], "owner")
            repo = _validate_segment(parts[1][:-4] if parts[1].endswith(".git") else parts[1], "repository")
            return GitHubRepoSpec(owner=owner, repo=repo)
        raise ValueError(f"Expected GitHub URL or 'owner/repo', got: '{raw}'")

    normalized = text if "://" in text else f"https://{text}"
    parsed = urllib.parse.urlparse(normalized)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("https", "http") or host not in _GITHUB_HOSTS:
        raise ValueError("Only github.com repository URLs are supported.")

    segs = [urllib.parse.unquote(s) for s in parsed.path.split("/") if s]
    if len(segs) < 2:
        raise ValueError(f"GitHub URL must include owner and repository: '{raw}'")

    owner = _validate_segment(segs[0], "owner")
    repo_raw = segs[1][:-4] if segs[1].endswith(".git") else segs[1]
    repo = _validate_segment(repo_raw, "repository")

    ref = ""
    subpath = ""
    if len(segs) >= 4 and segs[2] in ("tree", "blob"):
        ref = _validate_ref(segs[3])
        if len(segs) > 4:
            subpath = _validate_subpath("/".join(segs[4:]))

    return GitHubRepoSpec(owner=owner, repo=repo, ref=ref, subpath=subpath)


class _GitHubOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in _ALLOWED_ARCHIVE_HOSTS:
            raise urllib.error.HTTPError(newurl, code, f"Blocked redirect to untrusted host: {parsed.hostname}", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _safe_extract_github_zip(zip_bytes: bytes, dest_dir: str, subpath: str, max_bytes: int) -> None:
    with tempfile.TemporaryDirectory(prefix="cp2pdf_gh_extract_") as stage_dir:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            members = zf.infolist()
            total_uncompressed = sum(m.file_size for m in members)
            if total_uncompressed > max_bytes * 4:
                raise ValueError("Extracted GitHub archive exceeds size safety limit.")

            abs_stage = os.path.realpath(stage_dir)
            for m in members:
                if m.is_dir():
                    continue
                rel = m.filename.lstrip("/")
                if not rel or ".." in rel.split("/"):
                    raise ValueError("Unsafe path entry inside GitHub archive.")
                target = os.path.abspath(os.path.join(abs_stage, rel))
                if os.path.commonpath([abs_stage, target]) != abs_stage:
                    raise ValueError("Archive path escapes staging root.")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(m, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)

        entries = os.listdir(stage_dir)
        # GitHub zipballs wrap files inside a single `<repo>-<sha>/` directory
        source_root = stage_dir
        if len(entries) == 1 and os.path.isdir(os.path.join(stage_dir, entries[0])):
            source_root = os.path.join(stage_dir, entries[0])

        if subpath:
            abs_src = os.path.realpath(source_root)
            sub_candidate = os.path.abspath(os.path.join(abs_src, subpath))
            if os.path.commonpath([abs_src, sub_candidate]) != abs_src or not os.path.isdir(sub_candidate):
                raise ValueError(f"Subpath '{subpath}' not found inside repository.")
            source_root = sub_candidate

        os.makedirs(dest_dir, exist_ok=True)
        shutil.copytree(source_root, dest_dir, dirs_exist_ok=True)


def _git_clone_fallback(spec: GitHubRepoSpec, dest_dir: str, timeout: Optional[int] = None) -> None:
    if not shutil.which("git"):
        raise RuntimeError("GitHub archive download failed and 'git' is not installed.")
    with tempfile.TemporaryDirectory(prefix="cp2pdf_gh_clone_") as clone_tmp:
        clone_target = os.path.join(clone_tmp, "repo")
        cmd = ["git", "clone", "--depth", "1", "--single-branch"]
        if spec.ref:
            cmd.extend(["--branch", spec.ref])
        cmd.extend([spec.canonical_url, clone_target])

        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout, check=False)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "git clone failed").strip()
            raise ValueError(f"Could not clone {spec.slug}: {err}")

        git_meta = os.path.join(clone_target, ".git")
        if os.path.exists(git_meta):
            shutil.rmtree(git_meta, ignore_errors=True)

        source_root = clone_target
        if spec.subpath:
            abs_root = os.path.realpath(clone_target)
            sub = os.path.abspath(os.path.join(abs_root, spec.subpath))
            if os.path.commonpath([abs_root, sub]) != abs_root or not os.path.isdir(sub):
                raise ValueError(f"Subpath '{spec.subpath}' not found in {spec.slug}.")
            source_root = sub

        os.makedirs(dest_dir, exist_ok=True)
        shutil.copytree(source_root, dest_dir, dirs_exist_ok=True)


def fetch_github_repo(
    raw_spec: str,
    dest_dir: str,
    max_bytes: int = 128 * 1024 * 1024,
    allow_shorthand: bool = True,
    opener: Optional[urllib.request.OpenerDirector] = None,
) -> GitHubRepoSpec:
    """
    Fetch a public GitHub repository (or branch/subpath) safely into dest_dir.
    Uses HTTPS zipball first (works without git), falling back to shallow `git clone` if needed.
    """
    spec = parse_github_spec(raw_spec, allow_shorthand=allow_shorthand)
    if spec.ref:
        encoded_ref = urllib.parse.quote(spec.ref, safe="")
        archive_url = f"https://codeload.github.com/{spec.owner}/{spec.repo}/zip/{encoded_ref}"
    else:
        archive_url = f"https://github.com/{spec.owner}/{spec.repo}/archive/HEAD.zip"

    http_opener = opener or urllib.request.build_opener(_GitHubOnlyRedirectHandler)
    req = urllib.request.Request(archive_url, headers={"User-Agent": "CP2PDF/2.0"})
    gh_timeout = resolve_timeout(["CP2PDF_GITHUB_TIMEOUT_SEC"], default=None)

    try:
        resp_cm = http_opener.open(req) if gh_timeout is None else http_opener.open(req, timeout=gh_timeout)
        with resp_cm as resp:
            buf = io.BytesIO()
            total = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"GitHub repository archive exceeds {max_bytes // (1024 * 1024)} MB limit.")
                buf.write(chunk)
        _safe_extract_github_zip(buf.getvalue(), dest_dir, spec.subpath, max_bytes=max_bytes)
        return spec
    except ValueError:
        raise
    except Exception as exc:
        if opener is None and shutil.which("git"):
            _git_clone_fallback(spec, dest_dir, timeout=gh_timeout)
            return spec
        raise ValueError(f"Failed to download GitHub repository '{spec.slug}': {exc}") from exc
