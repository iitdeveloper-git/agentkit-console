FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY --from=ui /src/agentkit_console/static/dist ./src/agentkit_console/static/dist

RUN pip install --no-cache-dir ".[server,hq]" \
    && python3 -c "import google.auth" \
    && groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid 10001 --create-home --shell /bin/bash appuser

USER appuser
EXPOSE 3045

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3045/api/health', timeout=3)"

CMD ["agentkit-console", "--host", "0.0.0.0", "--port", "3045"]
