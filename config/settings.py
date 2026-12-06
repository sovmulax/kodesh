"""Réglages Django de Kodesh.

Toute la configuration propre à un déploiement passe par des variables
d'environnement (voir `.env.example`).
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY doit être défini quand DJANGO_DEBUG est désactivé.")
    SECRET_KEY = "dev-only-insecure-key"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts",
    "library",
    "productions",
    "processing",
    "ai",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

if not DEBUG:
    # En production, WhiteNoise sert les fichiers statiques réunis par collectstatic.
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Base de données : PostgreSQL en production, SQLite si POSTGRES_DB n'est pas défini
# (développement local et tests).
if env("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("POSTGRES_DB"),
            "USER": env("POSTGRES_USER", "kodesh"),
            "PASSWORD": env("POSTGRES_PASSWORD", ""),
            "HOST": env("POSTGRES_HOST", "postgres"),
            "PORT": env("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "productions:dashboard"
LOGOUT_REDIRECT_URL = "login"

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = env("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

# Fichiers déposés (audios, assets, rendus). Ils ne sont jamais servis publiquement :
# la vue `protected_media` vérifie la connexion, puis nginx envoie le fichier
# (X-Accel-Redirect) quand MEDIA_USE_X_ACCEL est activé.
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
MEDIA_USE_X_ACCEL = env_bool("MEDIA_USE_X_ACCEL", False)
MEDIA_X_ACCEL_PREFIX = "/protected-media/"

# Les gros fichiers sont écrits sur disque pendant l'envoi, jamais gardés en mémoire.
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Celery
CELERY_BROKER_URL = env("REDIS_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = None
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_DEFAULT_QUEUE = "analysis"
CELERY_TASK_ROUTES = {
    "processing.tasks.*": {"queue": "analysis"},
    "ai.tasks.transcribe_*": {"queue": "transcription"},
    "ai.tasks.*": {"queue": "ai"},
}
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", False)

# IA de rédaction : OpenRouter
OPENROUTER_API_KEY = env("OPENROUTER_API_KEY", "")
OPENROUTER_BASE_URL = env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_DEFAULT_MODEL = env("OPENROUTER_DEFAULT_MODEL", "")
OPENROUTER_APP_URL = env("OPENROUTER_APP_URL", "")
OPENROUTER_APP_NAME = env("OPENROUTER_APP_NAME", "Kodesh")
OPENROUTER_TIMEOUT_SECONDS = float(env("OPENROUTER_TIMEOUT_SECONDS", "180"))
# IA simulée (ai/simulation.py) : réponses tirées de la transcription, sans clé, sans réseau
# et sans frais. Pour le développement et les démonstrations, jamais pour publier.
OPENROUTER_SIMULATION = env_bool("OPENROUTER_SIMULATION", False)
if OPENROUTER_SIMULATION and not OPENROUTER_DEFAULT_MODEL:
    OPENROUTER_DEFAULT_MODEL = "simulation/redacteur"
# Transcription rapide par OpenRouter, au choix de l'équipe à chaque dépôt : l'audio est
# découpé aux silences en morceaux de 30 s au plus, transcrits en parallèle.
OPENROUTER_TRANSCRIPTION_MODEL = env("OPENROUTER_TRANSCRIPTION_MODEL", "openai/whisper-large-v3")
OPENROUTER_TRANSCRIPTION_CONCURRENCY = int(env("OPENROUTER_TRANSCRIPTION_CONCURRENCY", "6"))
OPENROUTER_TRANSCRIPTION_CHUNK_SECONDS = float(env("OPENROUTER_TRANSCRIPTION_CHUNK_SECONDS", "30"))
# Au-delà, la transcription envoyée à l'IA est tronquée (≈ 3 h de parole).
AI_MAX_TRANSCRIPT_CHARS = int(env("AI_MAX_TRANSCRIPT_CHARS", "200000"))
# Après la transcription d'un dépôt, l'IA propose d'elle-même thème, titre et description
# (si une clé et un modèle sont configurés).
AI_AUTO_METADATA = env_bool("AI_AUTO_METADATA", True)

# Transcription locale (faster-whisper), exécutée par le worker « transcription ».
# Chaque fichier déposé est transcrit pour en retrouver le thème.
TRANSCRIPTION_ENABLED = env_bool("TRANSCRIPTION_ENABLED", True)
TRANSCRIPTION_BACKEND = env("TRANSCRIPTION_BACKEND", "ai.transcription.transcribe")
WHISPER_MODEL = env("WHISPER_MODEL", "small")
WHISPER_COMPUTE_TYPE = env("WHISPER_COMPUTE_TYPE", "int8")
WHISPER_CPU_THREADS = int(env("WHISPER_CPU_THREADS", "0"))

if not DEBUG:
    SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", True)
    CSRF_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", True)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {"httpx": {"level": "WARNING"}, "httpcore": {"level": "WARNING"}},
}
