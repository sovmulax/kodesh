"""Montage d'une vidéo : ce qui est gardé de la piste (début, fin, passages retirés).

Tous les temps sont en secondes sur la piste de la vidéo : les fichiers gardés, mis bout à
bout dans l'ordre choisi (la piste maîtresse pour des audios, les rushes pour une vidéo filmée).

    piste      |------------------------------------------------------------|
    début/fin       [trim_start                                 trim_end]
    coupes                    xxxxxx           xxxx
    gardé           [--------]      [---------]    [-------------]
"""

MIN_CUT = 0.1  # une coupe plus courte est ignorée
MIN_KEPT = 1.0  # il doit rester au moins une seconde


class EditError(ValueError):
    pass


def clean_cuts(cuts, total):
    """Coupes rangées, fusionnées si elles se chevauchent, ramenées dans la piste."""
    ranges = []
    for cut in cuts or []:
        try:
            start, end = float(cut["start"]), float(cut["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise EditError("Coupe illisible.") from exc
        start, end = max(0.0, min(start, end)), min(total, max(start, end))
        if end - start >= MIN_CUT:
            ranges.append([start, end])
    ranges.sort()
    merged = []
    for start, end in ranges:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [{"start": round(s, 3), "end": round(e, 3)} for s, e in merged]


def kept_ranges(total, trim_start=0.0, trim_end=None, cuts=()):
    """Les plages gardées, dans l'ordre : [(début, fin), …]."""
    start = max(0.0, trim_start or 0.0)
    end = total if trim_end is None else min(trim_end, total)
    ranges, cursor = [], start
    for cut in clean_cuts(cuts, total):
        if cut["end"] <= cursor or cut["start"] >= end:
            continue
        if cut["start"] > cursor:
            ranges.append((cursor, cut["start"]))
        cursor = max(cursor, cut["end"])
    if end > cursor:
        ranges.append((cursor, end))
    return [(round(a, 3), round(b, 3)) for a, b in ranges if b - a >= 0.05]


def kept_length(ranges):
    return sum(b - a for a, b in ranges)


def validate(total, trim_start, trim_end, cuts):
    """Vérifie un montage envoyé par l'écran de montage ; renvoie les valeurs nettoyées."""
    try:
        trim_start = max(0.0, float(trim_start or 0))
        trim_end = None if trim_end in (None, "") else float(trim_end)
    except (TypeError, ValueError) as exc:
        raise EditError("Début ou fin illisible.") from exc
    if trim_end is not None and trim_end >= total - 0.05:
        trim_end = None  # jusqu'au bout
    if trim_start >= total:
        raise EditError("Le début dépasse la durée de la vidéo.")
    if trim_end is not None and trim_end <= trim_start:
        raise EditError("La fin doit être après le début.")
    cuts = clean_cuts(cuts, total)
    if kept_length(kept_ranges(total, trim_start, trim_end, cuts)) < MIN_KEPT:
        raise EditError("Il ne resterait presque rien de la vidéo.")
    return round(trim_start, 3), None if trim_end is None else round(trim_end, 3), cuts
