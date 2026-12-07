# Image commune : Python, ffmpeg et les dépendances de base.
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 app \
    && mkdir -p /app/media /home/app/.cache \
    && chown app:app /app/media /home/app/.cache
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# Application web (Django + Gunicorn).
FROM base AS web
COPY --chown=app:app . .
RUN DJANGO_DEBUG=0 DJANGO_SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput
USER app
EXPOSE 8000
CMD ["sh", "deploy/start-web.sh"]

# Worker Celery : ajoute la transcription locale (faster-whisper).
FROM base AS worker
COPY requirements-worker.txt .
RUN pip install -r requirements-worker.txt
COPY --chown=app:app . .
USER app
CMD ["celery", "-A", "config", "worker", "--loglevel=INFO"]
