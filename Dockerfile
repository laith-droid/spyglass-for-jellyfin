# One image: compiled PWA + FastAPI.
FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/app ./app
COPY --from=ui /ui/dist ./static
ENV PATH="/app/.venv/bin:$PATH" GL_STATIC_DIR=/app/static GL_DATABASE_PATH=/data/spyglass.sqlite3
# A new named volume copies this owner, so the app can write to it.
RUN mkdir /data && chown 1000:1000 /data
VOLUME /data
EXPOSE 8000
USER 1000:1000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
