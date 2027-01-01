FROM node:22-bookworm-slim AS frontend

WORKDIR /build/dashboard
COPY dashboard/package*.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ALICE_AGENT_STATIC_DIR=/app/dashboard/dist \
    ALICE_AGENT_DATA_DIR=/data \
    ALICE_AGENT_ROOT=/workspace

WORKDIR /app
LABEL org.opencontainers.image.licenses="LicenseRef-MITNC-1.1"

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .
COPY --from=frontend /build/dashboard/dist /app/dashboard/dist

RUN mkdir -p /data /workspace
VOLUME ["/data"]
EXPOSE 6185

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:6185/api/v1/health', timeout=5)"

CMD ["alice-agent", "run"]
