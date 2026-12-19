# Backend image: Python 3.12 + dependencies from uv.lock.
# Code is bind-mounted in development (see docker-compose.yml); it is also
# copied here so the image runs on its own.

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /usr/local/bin/uv

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first (cached layer; the uv cache mount avoids re-downloading
# packages when the lock file changes).
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./

EXPOSE 8000

# Bring the schema up to date, then serve. --reload is for development.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"]
