FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
WORKDIR /app

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/ ./
RUN useradd --system --uid 1001 rayhr && chown -R rayhr /app
USER rayhr
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
# Apply migrations, then serve (development compose; the production stack runs a
# separate migrate job and its own server command).
CMD ["sh", "-c", "python -m app.manage migrate && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
