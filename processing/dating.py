"""Date d'un enregistrement et date du culte, d'après les indices gratuits."""
from collections import Counter

from django.utils import timezone


def recorded_on(source):
    """Jour où le fichier a été enregistré : nom du fichier, sinon métadonnées."""
    for moment in (source.name_recorded_at, source.tag_creation_time):
        if moment is not None:
            return timezone.localtime(moment).date() if timezone.is_aware(moment) else moment.date()
    return None


def source_date(source):
    """Jour d'enregistrement, ou à défaut jour de réception sur WhatsApp (au plus tard ce jour-là)."""
    return recorded_on(source) or source.name_received_on


def guess_event_date(sources):
    """Le jour le plus représenté parmi les enregistrements datés ; sinon parmi les réceptions."""
    sources = [s for s in sources if s.duplicate_of_id is None]
    for dates in ([recorded_on(s) for s in sources], [s.name_received_on for s in sources]):
        counts = Counter(d for d in dates if d is not None)
        if counts:
            best = max(counts.values())
            return max(d for d, n in counts.items() if n == best)
    return None
