ARG PYTHON_IMAGE=python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY config ./config
COPY schemas ./schemas
COPY agents ./agents
COPY orchestrator ./orchestrator
COPY tests ./tests
COPY docs/openapi.json ./docs/openapi.json

RUN useradd --create-home --uid 10001 orchestrator \
    && mkdir -p /app/state /app/results /app/logs \
    && chown -R orchestrator:orchestrator /app

USER orchestrator

EXPOSE 8765

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3)"

CMD ["python", "-m", "orchestrator.main", "dashboard", "--demo", "--host", "127.0.0.1", "--port", "8765"]
