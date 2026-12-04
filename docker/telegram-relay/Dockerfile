# telegram-relay — owner-only Telegram ↔ gato_brain bridge (replaces OpenClaw, 2026-12-01)
FROM python:3.12-slim

RUN groupadd -g 1000 relay && useradd -m -u 1000 -g 1000 -s /usr/sbin/nologin relay

WORKDIR /home/relay
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY relay.py .

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER relay

CMD ["python3", "/home/relay/relay.py"]
