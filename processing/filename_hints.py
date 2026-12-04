"""Indices gratuits tirés du nom d'un fichier audio.

Exemples rencontrés :
- « 20261201_093512.m4a », « Recording_20261201_093512.m4a » : date et heure de DÉBUT ;
- « AUD-20261201-WA0003.mp3 », « PTT-20261201-WA0003.opus » : date et ordre de
  RÉCEPTION sur WhatsApp (pas d'enregistrement) : indice faible ;
- « Voice 001.m4a », « Enregistrement 12.m4a » : ordre des fichiers d'un même téléphone ;
- « culte dimanche.mp3 » : renommé à la main, aucun indice.
"""
import datetime
import re
from dataclasses import dataclass
from pathlib import PurePath

DATETIME = "datetime"
WHATSAPP = "whatsapp"
NUMBERED = "numbered"
MANUAL = "manual"

_WHATSAPP_RE = re.compile(r"(?:AUD|PTT)-(\d{4})(\d{2})(\d{2})-WA(\d+)", re.IGNORECASE)
_DATETIME_RE = re.compile(
    r"(?<!\d)(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[ _T-]?(\d{2})[-_.:h]?(\d{2})[-_.:m]?(\d{2})(?!\d)"
)
_NUMBERED_RE = re.compile(
    r"^(?:voice|new recording|recording|enregistrement|nouvel enregistrement|rec|memo|audio)[ _-]*(\d{1,5})$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NameHints:
    pattern: str
    recorded_at: datetime.datetime | None = None
    received_on: datetime.date | None = None
    sequence: int | None = None


def parse(filename):
    stem = PurePath(filename).stem.strip()

    match = _WHATSAPP_RE.search(stem)
    if match:
        year, month, day, seq = (int(g) for g in match.groups())
        return NameHints(WHATSAPP, received_on=_safe_date(year, month, day), sequence=seq)

    match = _DATETIME_RE.search(stem)
    if match:
        recorded_at = _safe_datetime(*(int(g) for g in match.groups()))
        if recorded_at is not None:
            return NameHints(DATETIME, recorded_at=recorded_at)

    match = _NUMBERED_RE.match(stem)
    if match:
        return NameHints(NUMBERED, sequence=int(match.group(1)))

    return NameHints(MANUAL)


def _safe_date(year, month, day):
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


def _safe_datetime(year, month, day, hour, minute, second):
    try:
        return datetime.datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
