# syntax=docker/dockerfile:1
FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Run as an unprivileged user; state lives in volumes under /app/state.
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/state/chroma_db /app/state/phoenix_traces /app/state/uploads \
    && chown -R app:app /app/state
USER app

ENV CHROMA_PERSIST_DIR=/app/state/chroma_db \
    PHOENIX_TRACE_DIR=/app/state/phoenix_traces \
    UPLOAD_DIR=/app/state/uploads

EXPOSE 8000 6006

HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

# One worker on purpose: Phoenix runs in-process and must be started once.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
