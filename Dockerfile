FROM python:3.12-slim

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
