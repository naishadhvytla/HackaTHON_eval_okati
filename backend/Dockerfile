# One image for the API, the worker and the daily clean-up; the command decides which one runs.
#   docker build -t dual-lens-backend backend
# Secrets come from the environment when the container starts, never from the image (SEC-05).

FROM ghcr.io/astral-sh/uv:0.12.1 AS uv

FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# The packages first, so that a change of the code does not install them again.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY worker ./worker
COPY scripts ./scripts
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm
# A user without rights of its own: student files are only ever read, never run (SEC-12).
RUN useradd --system --uid 10001 --home-dir /app dual_lens \
    && mkdir -p /data/files \
    && chown dual_lens /data/files
WORKDIR /app
COPY --from=build --chown=root:root /app /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    API_HOST=0.0.0.0 \
    PORT=8000
USER dual_lens
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)"]
CMD ["python", "-m", "app.api"]
