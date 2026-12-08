#!/bin/sh
set -e
python manage.py migrate --noinput
# Un dépôt de plusieurs centaines de Mo sur une connexion lente peut durer longtemps :
# le worker qui reçoit l'envoi ne doit pas être tué avant 2 h (GUNICORN_TIMEOUT, en secondes).
exec gunicorn config.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers "${GUNICORN_WORKERS:-3}" \
    --timeout "${GUNICORN_TIMEOUT:-7200}" \
    --access-logfile -
