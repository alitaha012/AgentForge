# AgentForge image. Hermes (the agents' runtime) is NOT inside it: use
# HERMES_TRANSPORT=http to reach a Hermes/OpenAI-compatible endpoint, or
# HERMES_TRANSPORT=mock for an offline demo. See docs/DEPLOY.md.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AGENTFORGE_DB=/data/agentforge.db \
    AGENTFORGE_TEAMS_DIR=/data/teams \
    AGENTFORGE_SECRETS_DIR=/data/secrets

WORKDIR /app
COPY requirements/base.txt requirements/base.txt
COPY requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend backend
COPY frontend frontend
COPY data data

RUN useradd --create-home --uid 10001 agentforge \
    && mkdir -p /data && chown -R agentforge /data
USER agentforge
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/', timeout=4).status==200 else 1)"

CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
