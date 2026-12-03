# syntax=docker/dockerfile:1.7
# ProcureAI 2.0 backend image.
#   docker build -t procureai-backend -f backend/Dockerfile .
# Runs uvicorn on 0.0.0.0:8000. Honours STORAGE_ROOT for uploaded docs so a
# compose volume keeps them across restarts (Render Free was ephemeral by
# default — self-hosting fixes that).

FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# curl stays in the image so HEALTHCHECK can hit /health; libpq5 is dynamically
# linked by psycopg[binary] on some bases. Keep the apt list small — no build
# chain (all deps install from wheels).
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl libpq5 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt ./requirements.txt
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

# App code and migrations.
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./alembic.ini

# Containerised STORAGE_ROOT — compose mounts a named volume here.
ENV STORAGE_ROOT=/var/data/procureai
RUN mkdir -p ${STORAGE_ROOT}

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
