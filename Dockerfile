# ProjectBEA — one image that carries the engine, the dashboard and the Discord bot.
#
#   make docker        # build, then answer five questions
#   make docker-up     # http://127.0.0.1:8000, sign-in required
#   make docker-update # the new version, on the host, keeping what is yours
#
# To put her on the internet behind https, see docs/security/online.md.
#
# What works in a container: the dashboard, memory, Discord (voice included, it
# travels over the network), Telegram, Twitch, Minecraft.
# Her voice: the dashboard's companion screen can play it in the browser. Speaking
# out of the host's speakers needs a real audio device — on Linux, uncomment the
# `devices:` block in compose; on macOS and Windows, Docker Desktop cannot pass
# one through, so run natively for streaming.
#
# every base image is pinned to a version and a digest: raise both together

FROM ghcr.io/astral-sh/uv:0.11.19@sha256:b46b03ddfcfbf8f547af7e9eaefdf8a39c8cebcba7c98858d3162bd28cf536f6 AS uv

FROM node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS node

# --- 1. the dashboard -------------------------------------------------------

FROM node AS dashboard

WORKDIR /build
COPY src/web/frontend/package.json src/web/frontend/package-lock.json ./
RUN npm ci
COPY src/web/frontend/ ./
RUN npm run build

# --- 2. the discord bot's dependencies --------------------------------------
# built on the node the runtime ships, so the native modules match its ABI

FROM node AS botdeps

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 build-essential ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /bot
COPY src/core/skills/voice/bot/package.json src/core/skills/voice/bot/package-lock.json ./
RUN npm ci --omit=dev

# --- 3. the python environment ----------------------------------------------

FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS pydeps

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app

# dependencies resolve in their own layer, so editing source does not re-install them
COPY pyproject.toml uv.lock README.md LICENSE NOTICE ./
RUN uv sync --locked --no-dev --no-install-project
COPY src/ ./src/
RUN uv sync --locked --no-dev

# --- 4. the runtime ---------------------------------------------------------

FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

# libportaudio2: sounddevice fails to import without it, device or no device
# libsndfile1:   decodes the mp3 EdgeTTS produces
# ffmpeg:        @discordjs/voice transcodes through it
RUN apt-get update && apt-get install -y --no-install-recommends \
        libportaudio2 \
        libsndfile1 \
        ffmpeg \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 bea \
    && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin bea

COPY --from=node /usr/local/bin/node /usr/local/bin/node

WORKDIR /app

# the code belongs to root and she runs as somebody else: she cannot rewrite herself
COPY --from=pydeps /app/.venv ./.venv
COPY --from=pydeps /app/src ./src
COPY pyproject.toml README.md main.py config.example.json ./
COPY data/prompts/ ./data/prompts/
COPY --from=dashboard /build/dist ./src/web/frontend/dist
COPY --from=botdeps /bot/node_modules ./src/core/skills/voice/bot/node_modules

# the only places she writes
RUN mkdir -p data state temp temp_discord && chown -R bea:bea data state temp temp_discord

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TOKENIZERS_PARALLELISM=false \
    HOME=/tmp \
    HF_HOME=/app/data/models/huggingface \
    BEA_CONFIG_FILE=/app/state/config.json \
    BEA_ENV_FILE=/app/state/.env

USER 1000:1000

# everything she remembers, and the config and keys
VOLUME ["/app/data", "/app/state"]

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# binding every interface inside the container is what turns sign-in on
ENTRYPOINT ["bea"]
CMD ["--web", "--host", "0.0.0.0"]
