# Multi-User Production Deployment Guide

CP2PDF v2.1 ships as a WSGI web application (`cp2pdf.web.wsgi:app`) backed by **SQLite WAL** (`state.sqlite3`), browser-saved styles (`localStorage`), file-only workspace storage, and automatic background self-cleaning. Multiple Gunicorn workers share state cleanly with zero external Redis or database service required.

---

## 1. Environment Variables & `.env`

[.env.example](../.env.example) is the single source of truth for shared runtime defaults across local runs, Docker, Docker Compose, Render, and standalone binaries, loaded automatically with precedence `os.environ` > `.env` > `.env.example` (or via `CP2PDF_ENV_FILE`). Edit [.env.example](../.env.example) to change defaults everywhere at once, or copy it to `.env` for environment-specific overrides:

| Variable | Default | Description |
|---|---|---|
| `CP2PDF_ENV` | `development` | Set to `production` to redact internal server paths and stack traces from API/log responses |
| `CP2PDF_DEFAULT_UI` | `auto` | Default UI on zero-arg launch (`auto`, `gui`, `tui`, `web`) |
| `CP2PDF_HOST` | `127.0.0.1` | Default web server bind host (`cp2pdf web`) |
| `CP2PDF_PORT` | `8000` | Default web server bind port (also honors `PORT`) |
| `CP2PDF_LOCAL_COMPILE_TIMEOUT_SEC` | `0` (unlimited) | Local CLI/TUI/GUI LaTeX timeout (`0` = no limit; set positive seconds to cap) |
| `CP2PDF_LOCAL_TOOL_TIMEOUT_SEC` | `0` (unlimited) | Local CLI/TUI/GUI `pandoc`/`rsvg-convert` timeout (`0` = no limit) |
| `CP2PDF_WEB_COMPILE_TIMEOUT_SEC` | `0` (unlimited) | Per-pass LaTeX timeout on Web (`0` = no limit) |
| `CP2PDF_WEB_PANDOC_TIMEOUT_SEC` | `0` (unlimited) | `pandoc` Markdown conversion timeout on Web (`0` = no limit) |
| `CP2PDF_WEB_SVG_TIMEOUT_SEC` | `0` (unlimited) | `rsvg-convert` timeout on Web (`0` = no limit) |
| `CP2PDF_WEB_RENDER_TIMEOUT_SEC` | `0` (unlimited) | Page PNG preview renderer timeout on Web (`0` = no limit) |
| `CP2PDF_GITHUB_TIMEOUT_SEC` | `0` (unlimited) | GitHub archive download / `git clone` timeout (`0` = no limit) |
| `CP2PDF_DATA_DIR` | `/tmp/cp2pdf_web_data` | Persistent storage for `state.sqlite3`, workspaces, and jobs |
| `CP2PDF_TRUST_PROXY` | `0` | Set to `1` behind Nginx/Render/Cloudflare to trust `X-Forwarded-For` and `X-Forwarded-Proto` |
| `CP2PDF_MAX_UPLOAD_MB` | `128` | Max `.zip`, folder upload, or GitHub archive size in MB |
| `CP2PDF_MAX_BUILDS_PER_MIN` | `12` | Sliding-window compile limit per user session/IP (`429 Retry-After`) |
| `CP2PDF_MAX_ACTIVE_BUILDS_PER_USER` | `2` | Max concurrent queued/running builds per user |
| `CP2PDF_MAX_PROJECTS_PER_USER` | `20` | Max stored workspaces per user session |
| `CP2PDF_MAX_DISK_MB` | `4096` | Global workspace disk cap (oldest workspaces are LRU-evicted) |
| `CP2PDF_RETENTION_HOURS` | `2` | Uploaded workspace file TTL before automatic self-cleanup (or use `CP2PDF_RETENTION_MINUTES`) |
| `CP2PDF_JOB_RETENTION_MINUTES` | `30` | Completed/failed job artifact TTL before automatic cleanup |
| `CP2PDF_MAX_JOBS_PER_PROJECT` | `2` | Max retained job artifacts per workspace (older builds are pruned immediately) |
| `CP2PDF_CLEANUP_INTERVAL_SEC` | `120` | Background janitor interval for automatic self-cleaning |
| `CP2PDF_MD_CACHE_MAX_MB` | `128` | Max disk size in MB for the Pandoc/SVG fragment cache |
| `CP2PDF_PRERENDER_PAGES` | `3` | Pages pre-rendered to PNG after build (remaining pages render on demand) |
| `CP2PDF_RENDER_DPI` | `125` | PNG preview resolution in DPI |
| `CP2PDF_BUILD_THREADS` | `2` | Worker thread pool size per Gunicorn worker |
| `CP2PDF_TEX_EXTRA_MEM` | `20000000` | Extra TeX memory words (`extra_mem_bot` / `extra_mem_top`) for large 1,000+ file repos |

> **Note (Public Hosting):** Timeouts default to `0` (unlimited) and upload/disk limits are sized generously so huge templates (1,000+ files) finish cleanly when running locally or for a trusted team. If you expose Web Studio publicly to untrusted users, set bounded limits in `.env` (for example `CP2PDF_WEB_COMPILE_TIMEOUT_SEC=300`, `CP2PDF_WEB_PANDOC_TIMEOUT_SEC=90`, `CP2PDF_WEB_SVG_TIMEOUT_SEC=45`, `CP2PDF_WEB_RENDER_TIMEOUT_SEC=90`, `CP2PDF_GITHUB_TIMEOUT_SEC=60`).

---

## 2. Docker & Docker Compose

```bash
docker compose up --build -d
```

The included [Dockerfile](../Dockerfile) bundles Python 3.12, `pandoc`, `librsvg2-bin`, `poppler-utils`, `texlive-latex-extra`, `lmodern`, `texlive-xetex`, `texlive-luatex`, and `gunicorn`, persisting workspaces on `/data/cp2pdf_workspaces`. Note that because CP2PDF requires system TeX/Pandoc binaries and persistent SQLite/workspace storage, it requires a container or VM host (not serverless platforms like Vercel).

---

## 3. One-Click Cloud Hosting (Render / Railway / Fly.io)

1. Push the repository to GitHub.
2. On **Render**, create a **Blueprint** or **Web Service** using [render.yaml](../render.yaml) (Docker runtime, health check `/api/health`).
3. On **Fly.io** / **Railway**, point the service to the `Dockerfile` and mount a persistent volume at `/data/cp2pdf_workspaces` (`CP2PDF_DATA_DIR=/data/cp2pdf_workspaces`).
4. Update the **Live Web Studio** link at the top of [README.md](../README.md) with your public URL.

---

## 4. Ubuntu / Debian VPS (Gunicorn + systemd + Nginx)

```bash
sudo apt-get update && sudo apt-get install -y \
  pandoc librsvg2-bin poppler-utils \
  texlive-latex-base texlive-latex-recommended texlive-latex-extra texlive-fonts-recommended \
  python3-venv nginx

sudo mkdir -p /opt/cp2pdf /var/lib/cp2pdf
git clone https://github.com/Ahmed-Salamaa/cp2pdf.git /opt/cp2pdf
python3 -m venv /opt/cp2pdf/.venv
/opt/cp2pdf/.venv/bin/pip install "/opt/cp2pdf[web]"
```

Create `/etc/systemd/system/cp2pdf.service`:
```ini
[Unit]
Description=CP2PDF Multi-User Web Studio
After=network.target

[Service]
User=www-data
WorkingDirectory=/opt/cp2pdf
Environment=CP2PDF_DATA_DIR=/var/lib/cp2pdf
Environment=CP2PDF_TRUST_PROXY=1
Environment=CP2PDF_MAX_DISK_MB=4096
ExecStart=/opt/cp2pdf/.venv/bin/gunicorn --bind 127.0.0.1:8000 --workers 2 --threads 4 --timeout 120 cp2pdf.web.wsgi:app
Restart=always

[Install]
WantedBy=multi-user.target
```

Nginx reverse-proxy site (`/etc/nginx/sites-available/cp2pdf`):
```nginx
server {
    listen 80;
    server_name your-domain.example.com;
    client_max_body_size 130M;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }
}
```

---

## 5. Multi-User Security Model

- **Session Isolation**: Workspaces and build jobs are bound to a `SHA-256` hash of the user's `cp2pdf_sid` `HttpOnly; SameSite=Lax` cookie (`403 Forbidden` on cross-user access).
- **LaTeX Hardening**: Compilers always run with `-interaction=nonstopmode -no-shell-escape`, and `sanitize_untrusted_tex()` blocks `\write18`, `\openin`, `\openout`, and absolute/traversal file inclusion (`\input{/etc/...}`, `\lstinputlisting{../...}`).
- **Filesystem Jailing**: All repository read/write/delete operations and `.zip`/GitHub archive extractions enforce `os.path.commonpath` checks and reject symlinks.
- **SSRF & Git Flag Injection Defense**: GitHub imports allow only `github.com` / `codeload.github.com` over HTTPS and reject refs starting with `-`.
