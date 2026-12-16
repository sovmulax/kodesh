"""Écoute le canal Telegram et crée les dépôts : `python manage.py telegram_listen`.

Tourne en continu dans son propre conteneur (service `telegram-listener`). Les
réglages (canal, modèle, délai…) sont relus à chaque tour : un changement dans
l'admin s'applique sans redémarrer. `--check` vérifie la configuration et s'arrête.
"""
import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from telegram_ingest import ingest
from telegram_ingest.client import TelegramClient, TelegramError
from telegram_ingest.models import TelegramSettings

logger = logging.getLogger("telegram_ingest")
IDLE_SLEEP = 60  # secondes entre deux vérifications quand la réception est désactivée
ERROR_SLEEP = 15


class Command(BaseCommand):
    help = "Écoute le canal Telegram réglé dans l'admin et dépose ses audios dans Kodesh."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Vérifie la configuration puis s'arrête.")
        parser.add_argument("--wait", type=int, default=50, help="Attente maximale d'un appel à Telegram (s).")

    def handle(self, *args, check=False, wait=50, **options):
        if not settings.TELEGRAM_BOT_TOKEN:
            if check:
                raise CommandError("TELEGRAM_BOT_TOKEN n'est pas défini.")
            self.stderr.write("TELEGRAM_BOT_TOKEN n'est pas défini : la réception Telegram reste à l'arrêt.")
            while True:  # le conteneur reste en vie sans redémarrer en boucle
                time.sleep(3600)
        client = TelegramClient(settings.TELEGRAM_BOT_TOKEN, settings.TELEGRAM_API_URL)
        if check:
            return self.check(client)
        try:
            me = client.get_me()
        except TelegramError as exc:
            raise CommandError(f"Le bot ne répond pas : {exc}") from None
        self.stdout.write(f"Bot @{me.get('username')} connecté à {settings.TELEGRAM_API_URL}.")
        self.loop(client, wait)

    def loop(self, client, wait):
        while True:
            close_old_connections()
            config = TelegramSettings.load()
            if not config.is_enabled or config.missing:
                time.sleep(IDLE_SLEEP)
                continue
            try:
                ingest.poll_once(client, config, wait=wait)
            except TelegramError as exc:
                logger.warning("Telegram : %s", exc)
                TelegramSettings.objects.filter(pk=config.pk).update(last_error=str(exc)[:2000])
                time.sleep(ERROR_SLEEP)
            except Exception as exc:  # une erreur inattendue ne doit pas arrêter l'écoute
                logger.exception("Telegram : erreur pendant l'écoute")
                TelegramSettings.objects.filter(pk=config.pk).update(last_error=str(exc)[:2000])
                time.sleep(ERROR_SLEEP)

    def check(self, client):
        config = TelegramSettings.load()
        try:
            me = client.get_me()
        except TelegramError as exc:
            raise CommandError(f"Le bot ne répond pas : {exc}") from None
        self.stdout.write(f"Bot : @{me.get('username')} ({settings.TELEGRAM_API_URL})")
        if config.channel:
            try:
                chat = client.call("getChat", chat_id=config.channel)
                member = client.call("getChatMember", chat_id=chat["id"], user_id=me["id"])
            except TelegramError as exc:
                self.stderr.write(f"Canal {config.channel} : inaccessible ({exc}). Le bot en est-il administrateur ?")
            else:
                self.stdout.write(f"Canal : {chat.get('title')} (identifiant {chat['id']}), bot {member.get('status')}")
                if member.get("status") != "administrator":
                    self.stderr.write("Le bot doit être administrateur du canal pour voir les publications.")
        for item in config.missing:
            self.stderr.write(f"À régler : {item}.")
        self.stdout.write("Réception " + ("activée." if config.is_enabled else "désactivée dans l'admin."))
