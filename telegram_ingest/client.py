"""Client minimal de l'API des bots Telegram (https://core.telegram.org/bots/api).

En production, il parle au serveur Bot API auto-hébergé (`telegram-bot-api`, lancé
avec `--local`) : les fichiers vont jusqu'à 2 Go et `getFile` renvoie leur chemin sur
le disque de ce serveur, partagé avec Kodesh par un volume Docker. Avec l'API publique
(https://api.telegram.org), les fichiers sont téléchargés par HTTP, 20 Mo au plus.
"""
import shutil
from pathlib import Path

import httpx


class TelegramError(Exception):
    """L'API a refusé la requête, ou n'a pas pu être jointe."""


class TelegramClient:
    def __init__(self, token, base_url="https://api.telegram.org", *, timeout=30.0, transport=None):
        if not token:
            raise TelegramError("TELEGRAM_BOT_TOKEN n'est pas défini.")
        self._token = token
        self._base = base_url.rstrip("/")
        # Les longues attentes de getUpdates dépassent le délai ordinaire : il est passé à chaque appel.
        self._http = httpx.Client(timeout=timeout, transport=transport)

    def close(self):
        self._http.close()

    def call(self, method, *, http_timeout=None, **params):
        url = f"{self._base}/bot{self._token}/{method}"
        params = {key: value for key, value in params.items() if value is not None}
        try:
            response = self._http.post(url, json=params, timeout=http_timeout or httpx.USE_CLIENT_DEFAULT)
        except httpx.HTTPError as exc:
            raise TelegramError(f"{method} : Telegram injoignable ({type(exc).__name__}).") from None
        try:
            payload = response.json()
        except ValueError:
            raise TelegramError(f"{method} : réponse illisible (HTTP {response.status_code}).") from None
        if not payload.get("ok"):
            raise TelegramError(f"{method} : {payload.get('description') or f'HTTP {response.status_code}'}")
        return payload["result"]

    def get_me(self):
        return self.call("getMe")

    def get_updates(self, offset, wait=50):
        """Attend jusqu'à `wait` secondes les nouvelles publications des canaux (long polling)."""
        return self.call(
            "getUpdates", http_timeout=wait + 15, offset=offset, timeout=wait, allowed_updates=["channel_post"]
        )

    def send_message(self, chat_id, text):
        return self.call("sendMessage", chat_id=chat_id, text=text, disable_notification=True)

    def download(self, file_id, destination):
        """Copie le fichier `file_id` dans `destination` (un objet fichier ouvert en écriture binaire).

        Renvoie le chemin du fichier sur le serveur Bot API s'il a été lu sur le disque
        partagé (pour le supprimer ensuite), sinon None.
        """
        info = self.call("getFile", file_id=file_id)
        file_path = info.get("file_path")
        if not file_path:
            raise TelegramError("getFile : Telegram ne donne pas le chemin du fichier (trop gros pour l'API publique ?).")
        local = Path(file_path)
        if local.is_absolute():
            if not local.is_file():
                raise TelegramError(
                    f"Fichier introuvable sur le disque partagé avec le serveur Bot API : {file_path}"
                )
            with local.open("rb") as source:
                shutil.copyfileobj(source, destination, length=1024 * 1024)
            return local
        url = f"{self._base}/file/bot{self._token}/{file_path}"
        try:
            with self._http.stream("GET", url, timeout=httpx.Timeout(30.0, read=300.0)) as response:
                if response.status_code != 200:
                    raise TelegramError(f"Téléchargement refusé (HTTP {response.status_code}).")
                for chunk in response.iter_bytes(1024 * 1024):
                    destination.write(chunk)
        except httpx.HTTPError as exc:
            raise TelegramError(f"Téléchargement interrompu ({type(exc).__name__}).") from None
        return None
