FROM python:3.12-slim

# Shared defaults (timeouts, upload/disk caps, retention, DPI, TeX mem) load automatically
# from .env.example at startup. Only container-specific overrides live here.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CP2PDF_ENV=production \
    CP2PDF_DATA_DIR=/data/cp2pdf_workspaces \
    CP2PDF_TRUST_PROXY=1 \
    PORT=8000

RUN apt-get update && apt-get install -y --no-install-recommends \
    pandoc \
    librsvg2-bin \
    poppler-utils \
    pango1.0-tools \
    fontconfig \
    texlive-latex-base \
    texlive-latex-recommended \
    texlive-latex-extra \
    texlive-fonts-recommended \
    lmodern \
    texlive-xetex \
    texlive-luatex \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md run.py .env.example ./
COPY cp2pdf ./cp2pdf
COPY samples ./samples

RUN pip install --no-cache-dir . gunicorn \
    && mkdir -p /data/cp2pdf_workspaces /usr/local/share/fonts/cp2pdf \
    && cp /app/cp2pdf/fonts/*.ttf /usr/local/share/fonts/cp2pdf/ \
    && fc-cache -f

EXPOSE 8000

CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT:-8000} --workers ${CP2PDF_WEB_WORKERS:-1} --threads ${CP2PDF_WEB_THREADS:-8} --timeout 360 cp2pdf.web.wsgi:app"]
