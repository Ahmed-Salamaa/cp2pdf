FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CP2PDF_ENV=production \
    CP2PDF_DATA_DIR=/data/cp2pdf_workspaces \
    CP2PDF_TRUST_PROXY=1 \
    CP2PDF_WEB_COMPILE_TIMEOUT_SEC=180 \
    CP2PDF_WEB_PANDOC_TIMEOUT_SEC=60 \
    CP2PDF_WEB_SVG_TIMEOUT_SEC=30 \
    CP2PDF_WEB_RENDER_TIMEOUT_SEC=60 \
    CP2PDF_MAX_BUILDS_PER_MIN=12 \
    CP2PDF_MAX_ACTIVE_BUILDS_PER_USER=2 \
    CP2PDF_MAX_DISK_MB=2048 \
    CP2PDF_RETENTION_HOURS=2 \
    CP2PDF_JOB_RETENTION_MINUTES=30 \
    CP2PDF_MAX_JOBS_PER_PROJECT=2 \
    CP2PDF_CLEANUP_INTERVAL_SEC=120 \
    CP2PDF_PRERENDER_PAGES=3 \
    CP2PDF_MD_CACHE_MAX_MB=64 \
    PORT=8000

RUN apt-get update && apt-get install -y --no-install-recommends \
    pandoc \
    librsvg2-bin \
    poppler-utils \
    texlive-latex-base \
    texlive-latex-recommended \
    texlive-latex-extra \
    texlive-fonts-recommended \
    lmodern \
    texlive-xetex \
    texlive-luatex \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md run.py ./
COPY cp2pdf ./cp2pdf
COPY samples ./samples

RUN pip install --no-cache-dir . gunicorn \
    && mkdir -p /data/cp2pdf_workspaces

EXPOSE 8000

CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 4 --timeout 360 cp2pdf.web.wsgi:app"]
