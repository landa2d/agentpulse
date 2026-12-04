# Gato Brain — Conversational intelligence middleware (FastAPI)

FROM python:3.12-slim

# System deps: procps (ps/pgrep for ops), git (/cto git over the read-only repo mount).
# Node.js + Claude CLI removed 2026-11-30 with the /code engine and /cto arch (A3 stage 2).
RUN apt-get update && apt-get install -y --no-install-recommends \
    procps git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Non-root runtime user (A3 stage 3, 2026-11-30). uid/gid pinned to 1000 = operator on the
# host, which owns the repo checkout; it is mounted :ro, so owning it grants no writes.
# config/.env on the host is root:600 → unreadable here (secrets arrive only via env_file).
RUN groupadd -g 1000 openclaw && useradd -m -u 1000 -g 1000 -s /usr/sbin/nologin openclaw

WORKDIR /home/openclaw

# Install Python dependencies
COPY requirements.txt /home/openclaw/requirements.txt
RUN pip install --no-cache-dir -r /home/openclaw/requirements.txt

# Copy application
COPY gato_brain.py /home/openclaw/gato_brain.py
COPY corpus_probe.py /home/openclaw/corpus_probe.py
COPY intent_router.py /home/openclaw/intent_router.py
COPY query_templates.py /home/openclaw/query_templates.py
COPY web_search.py /home/openclaw/web_search.py
COPY embed_pipeline.py /home/openclaw/embed_pipeline.py
COPY translation.py /home/openclaw/translation.py

# Copy CTO commands
COPY cto_commands.py /home/openclaw/cto_commands.py

# /cto git reads the repo through a read-only mount owned by another uid; git refuses
# "dubious ownership" without this. Baked into openclaw's ~/.gitconfig (the container
# filesystem is read-only at runtime, so nothing can be configured at start).
RUN printf '[safe]\n\tdirectory = /srv/bitcoin_bot\n' > /home/openclaw/.gitconfig \
    && chown openclaw:openclaw /home/openclaw/.gitconfig

# No entrypoint script since A3 stage 3: it only did mkdir + git config (both above/gone).
ENV PYTHONDONTWRITEBYTECODE=1
USER openclaw

EXPOSE 8100

# Health check — hit the /health endpoint
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8100/health')" || exit 1

CMD ["python3", "/home/openclaw/gato_brain.py"]
