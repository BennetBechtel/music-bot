FROM python:3.13-slim

# ffmpeg decodes the streams (and brings libopus for Discord voice).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# yt-dlp needs a JavaScript runtime to solve YouTube's challenges; Deno is its default.
COPY --from=docker.io/denoland/deno:bin-2.9.8 /deno /usr/local/bin/deno

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY musicbot ./musicbot

# nobody has no writable home: point the yt-dlp and Deno caches at /tmp.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/.cache \
    DENO_DIR=/tmp/.deno
USER nobody
# PORT (health check) is set by fleet.services.apps on the host
CMD ["python", "-m", "musicbot"]
