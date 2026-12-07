"""Le parcours d'une vidéo, en étapes : Fichiers → Fiche YouTube → Rendu → Shorts → Publication.

Chaque étape est « faite », « en cours » (une tâche tourne), « en attente » (de quelqu'un d'autre)
ou « à faire ». La page de la vidéo s'ouvre sur la première étape qui demande une action,
et l'accueil affiche la prochaine action de chaque vidéo.
"""
from dataclasses import dataclass

from .models import Short, Video

FILES, SHEET, RENDER, SHORTS, PUBLISH = "fichiers", "fiche", "rendu", "shorts", "publication"
LABELS = {
    FILES: "Fichiers",
    SHEET: "Fiche YouTube",
    RENDER: "Rendu",
    SHORTS: "Shorts",
    PUBLISH: "Publication",
}
ORDER = list(LABELS)
DONE, WORKING, WAITING, TODO = "done", "working", "waiting", "todo"
Status = Video.Status


@dataclass(frozen=True)
class Step:
    key: str
    label: str
    number: int
    state: str
    summary: str  # une ligne sous le nom de l'étape
    active: bool = False


def _files(video, kept, pending_gaps, is_rush):
    if video.status == Status.ANALYZING:
        return WORKING, "Analyse en cours"
    if not kept:
        return TODO, "Aucun fichier gardé"
    if pending_gaps:
        return TODO, f"{pending_gaps} trou{'s' if pending_gaps > 1 else ''} à décider"
    if not is_rush and not video.master_audio:
        return TODO, "Piste maîtresse à construire"
    return DONE, f"{kept} fichier{'s' if kept > 1 else ''}"


def _sheet(video):
    if video.title and video.description:
        return DONE, "Titre et description prêts"
    if not video.transcript and video.status == Status.ANALYZING:
        return WORKING, "Transcription en cours"
    return TODO, "Titre et description à rédiger"


def _render(video):
    if video.status == Status.RENDERING:
        return WORKING, f"En cours · {video.render_progress_percent} %"
    if video.output:
        return DONE, "Vidéo prête"
    return TODO, "À lancer"


def _shorts(shorts):
    accepted = [s for s in shorts if s.status in (Short.Status.ACCEPTED, Short.Status.RENDERING, Short.Status.RENDERED)]
    proposed = [s for s in shorts if s.status == Short.Status.PROPOSED]
    if any(s.status == Short.Status.RENDERING for s in shorts):
        return WORKING, "Création en cours"
    if proposed:
        return TODO, f"{len(proposed)} extrait{'s' if len(proposed) > 1 else ''} à trier"
    if accepted:
        rendered = sum(1 for s in accepted if s.output)
        if rendered == len(accepted):
            return DONE, f"{rendered} Short{'s' if rendered > 1 else ''} prêt{'s' if rendered > 1 else ''}"
        return TODO, f"{len(accepted)} retenu{'s' if len(accepted) > 1 else ''}, {rendered} rendu{'s' if rendered > 1 else ''}"
    return TODO, "Facultatif"


def _publish(video):
    return {
        Status.TO_APPROVE: (WAITING, "Relecture par un administrateur"),
        Status.APPROVED: (TODO, "À mettre en ligne"),
        Status.PUBLISHED: (DONE, "Publiée"),
        Status.SENT_BACK: (TODO, "Renvoyée pour corrections"),
    }.get(video.status, (TODO, "Après le rendu"))


def video_steps(video, *, kept, pending_gaps, is_rush, shorts, active=None):
    states = {
        FILES: _files(video, kept, pending_gaps, is_rush),
        SHEET: _sheet(video),
        RENDER: _render(video),
        SHORTS: _shorts(shorts),
        PUBLISH: _publish(video),
    }
    active = active if active in states else default_step(video, states)
    return [Step(key, LABELS[key], i, *states[key], active=key == active) for i, key in enumerate(ORDER, 1)]


def default_step(video, states):
    """La première étape qui demande une action, selon où en est la vidéo."""
    if video.status == Status.RENDERING:
        return RENDER
    if video.status in (Status.TO_APPROVE, Status.APPROVED, Status.PUBLISHED):
        return PUBLISH
    for key in (FILES, SHEET, RENDER):
        if states[key][0] != DONE:
            return key
    return PUBLISH if video.status == Status.SENT_BACK else SHORTS


ACTIONS = {
    FILES: "Vérifier les fichiers",
    SHEET: "Rédiger la fiche YouTube",
    RENDER: "Lancer le rendu",
}


def next_action(video, journey=None):
    """La prochaine action : (texte, étape).

    Sans `journey` (accueil), elle se déduit du statut et de la fiche, sans calcul coûteux ;
    avec, elle suit la première étape à faire (page de la vidéo).
    """
    if journey and video.status in (Status.TO_VALIDATE, Status.SENT_BACK):
        for step in journey:
            if step.key in ACTIONS and step.state != DONE:
                text = ACTIONS[step.key] if step.key != FILES else step.summary
                return text, step.key
    if video.status == Status.ANALYZING:
        return "Analyse des fichiers en cours", FILES
    if video.status == Status.RENDERING:
        return f"Rendu en cours · {video.render_progress_percent} %", RENDER
    if video.status == Status.TO_APPROVE:
        return "À relire et approuver", PUBLISH
    if video.status == Status.APPROVED:
        return "À mettre en ligne sur YouTube", PUBLISH
    if video.status == Status.PUBLISHED:
        return "Publiée", PUBLISH
    if video.status == Status.ERROR:
        return "Erreur : à vérifier", FILES
    if video.status == Status.SENT_BACK:
        return "Corrections demandées", SHEET
    if not video.title or not video.description:
        return "Rédiger la fiche YouTube", SHEET
    if not video.output:
        return "Lancer le rendu", RENDER
    return "À renvoyer en approbation", PUBLISH


def journey_progress(video):
    """Avancement du parcours, en étapes faites sur 5, pour la carte de l'accueil."""
    order = {Status.ANALYZING: 0, Status.TO_VALIDATE: 1, Status.SENT_BACK: 2, Status.RENDERING: 2,
             Status.TO_APPROVE: 3, Status.APPROVED: 4, Status.PUBLISHED: 5, Status.ERROR: 0}
    done = order.get(video.status, 0)
    if video.status == Status.TO_VALIDATE and video.title and video.description:
        done = 2
    return done
