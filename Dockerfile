# RepostKit — self-hosted Telegram bot
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data

# FFmpeg provides both ffmpeg and ffprobe.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# Includes the prebuilt Mini App frontend (app/web/static); Node.js is not needed at runtime.
COPY app ./app

# Unprivileged runtime user; /data is the persistent volume.
RUN useradd --create-home --uid 10001 repostkit \
    && mkdir -p /data \
    && chown repostkit:repostkit /data
USER repostkit
VOLUME ["/data"]
# Mini App web server (inactive unless MINI_APP_ENABLED=true).
EXPOSE 8080

HEALTHCHECK --interval=60s --timeout=10s --start-period=60s --retries=3 \
    CMD ["python", "-m", "app", "healthcheck"]

CMD ["python", "-m", "app"]
