FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir ".[server]" \
    && useradd --create-home --shell /bin/bash appuser

USER appuser
EXPOSE 3045

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3045/api/health', timeout=3)"

CMD ["agentkit-console", "--host", "0.0.0.0", "--port", "3045"]
