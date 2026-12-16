"""Réglages Django de Kodesh.

Toute la configuration propre à un déploiement passe par des variables
d'environnement (voir `.env.example`), lues avec django-environ. En local, le
fichier `.env` à la racine du projet est chargé s'il existe ; les variables déjà
définies dans l'environnement (Docker Compose, shell) restent prioritaires.
"""
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
if (BASE_DIR / ".env").is_file():
    environ.Env.read_env(BASE_DIR / ".env")


DEBUG = env.bool("DJANGO_DEBUG", default=False)

SECRET_KEY = env.str("DJANGO_SECRET_KEY", default="")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY doit être défini quand DJANGO_DEBUG est désactivé.")
    SECRET_KEY = "dev-only-insecure-key"

# Vides par défaut : l'image Docker se construit sans configuration (collectstatic), et un
# serveur mal configuré refuse toutes les requêtes plutôt que d'en accepter n'importe quel hôte.
# Avec DJANGO_DEBUG=1, Django accepte de toute façon localhost.
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
ALLOWED_ORIGINS = env.list("ALLOWED_ORIGINS", default=[])
CSRF_TRUSTED_ORIGINS = ALLOWED_ORIGINS.copy()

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
    "telegram_ingest",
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
DATABASES = {
    "default": {
        "ENGINE": env("SQL_ENGINE", default="django.db.backends.sqlite3"),
        "NAME": env("SQL_DATABASE", default=""),
        "USER": env("SQL_USER", default=""),
        "PASSWORD": env("SQL_PASSWORD", default=""),
        "HOST": env("SQL_HOST", default=""),
        "PORT": env("SQL_PORT", default=""),
        # Connexions persistantes. À 0, chaque requête HTTP rouvrait une
        # connexion Postgres — et le pipeline RAG en consomme 4 à 6 par
        # message. 60 s est un compromis sûr sans pooler externe ; passer
        # à PgBouncer (transaction pooling) si le nombre de connexions
        # devient contraignant côté serveur.
        "CONN_MAX_AGE": env.int("CONN_MAX_AGE", default=60),
        # Évite de servir une connexion coupée (redémarrage Postgres,
        # coupure réseau) après une période d'inactivité — sans cela une
        # connexion persistante peut renvoyer une erreur au premier usage.
        "CONN_HEALTH_CHECKS": True,
        "TEST": {
            "NAME": env("SQL_TEST_DATABASE", default=":memory:"),
        },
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
TIME_ZONE = env.str("TIME_ZONE", default="UTC")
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
MEDIA_ROOT = Path(env.str("MEDIA_ROOT", default=str(BASE_DIR / "media")))
MEDIA_USE_X_ACCEL = env.bool("MEDIA_USE_X_ACCEL", default=False)
MEDIA_X_ACCEL_PREFIX = "/protected-media/"

# Les gros fichiers sont écrits sur disque pendant l'envoi, jamais gardés en mémoire.
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Celery
CELERY_BROKER_URL = env.str("REDIS_URL", default="redis://localhost:6379/0")
CELERY_RESULT_BACKEND = None
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_DEFAULT_QUEUE = "analysis"
CELERY_TASK_ROUTES = {
    "processing.tasks.render_video": {"queue": "render"},
    "processing.tasks.render_short": {"queue": "render"},
    "processing.tasks.*": {"queue": "analysis"},
    "ai.tasks.transcribe_*": {"queue": "transcription"},
    "ai.tasks.*": {"queue": "ai"},
}
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=False)

# IA de rédaction : OpenRouter
OPENROUTER_API_KEY = env.str("OPENROUTER_API_KEY", default="")
OPENROUTER_BASE_URL = env.str("OPENROUTER_BASE_URL", default="https://openrouter.ai/api/v1")
OPENROUTER_DEFAULT_MODEL = env.str("OPENROUTER_DEFAULT_MODEL", default="")
OPENROUTER_APP_URL = env.str("OPENROUTER_APP_URL", default="")
OPENROUTER_APP_NAME = env.str("OPENROUTER_APP_NAME", default="Kodesh")
OPENROUTER_TIMEOUT_SECONDS = env.float("OPENROUTER_TIMEOUT_SECONDS", default=180)
# IA simulée (ai/simulation.py) : réponses tirées de la transcription, sans clé, sans réseau
# et sans frais. Pour le développement et les démonstrations, jamais pour publier.
OPENROUTER_SIMULATION = env.bool("OPENROUTER_SIMULATION", default=False)
# Budget mensuel de l'IA en crédits OpenRouter (dollars), suivi sur la page Statistiques ; 0 : aucun.
AI_MONTHLY_BUDGET = env.float("AI_MONTHLY_BUDGET", default=0)
if OPENROUTER_SIMULATION and not OPENROUTER_DEFAULT_MODEL:
    OPENROUTER_DEFAULT_MODEL = "simulation/redacteur"
# Transcription rapide par OpenRouter, au choix de l'équipe à chaque dépôt : l'audio est
# découpé aux silences en morceaux de 30 s au plus, transcrits en parallèle.
OPENROUTER_TRANSCRIPTION_MODEL = env.str("OPENROUTER_TRANSCRIPTION_MODEL", default="openai/whisper-large-v3")
OPENROUTER_TRANSCRIPTION_CONCURRENCY = env.int("OPENROUTER_TRANSCRIPTION_CONCURRENCY", default=6)
OPENROUTER_TRANSCRIPTION_CHUNK_SECONDS = env.float("OPENROUTER_TRANSCRIPTION_CHUNK_SECONDS", default=30)
# Au-delà, la transcription envoyée à l'IA est tronquée (≈ 3 h de parole).
AI_MAX_TRANSCRIPT_CHARS = env.int("AI_MAX_TRANSCRIPT_CHARS", default=200000)
# Après la transcription d'un dépôt, l'IA propose d'elle-même thème, titre et description
# (si une clé et un modèle sont configurés).
AI_AUTO_METADATA = env.bool("AI_AUTO_METADATA", default=True)

# Transcription locale (faster-whisper), exécutée par le worker « transcription ».
# Chaque fichier déposé est transcrit pour en retrouver le thème.
TRANSCRIPTION_ENABLED = env.bool("TRANSCRIPTION_ENABLED", default=True)
TRANSCRIPTION_BACKEND = env.str("TRANSCRIPTION_BACKEND", default="ai.transcription.transcribe")
WHISPER_MODEL = env.str("WHISPER_MODEL", default="small")
WHISPER_COMPUTE_TYPE = env.str("WHISPER_COMPUTE_TYPE", default="int8")
WHISPER_CPU_THREADS = env.int("WHISPER_CPU_THREADS", default=0)

# Réception des audios d'un canal Telegram (app telegram_ingest, service telegram-listener).
# Le canal, le modèle et le délai se règlent dans l'admin. En production, TELEGRAM_API_URL
# pointe vers le serveur Bot API auto-hébergé (fichiers jusqu'à 2 Go) ; l'API publique
# limite les téléchargements à 20 Mo.
TELEGRAM_BOT_TOKEN = env.str("TELEGRAM_BOT_TOKEN", default="")
TELEGRAM_API_URL = env.str("TELEGRAM_API_URL", default="https://api.telegram.org")

if not DEBUG:
    SESSION_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=True)
    CSRF_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=True)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env.str("LOG_LEVEL", default="INFO")},
    "loggers": {"httpx": {"level": "WARNING"}, "httpcore": {"level": "WARNING"}},
}
