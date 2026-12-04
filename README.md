# Kodesh

Application web légère qui transforme les enregistrements des cultes en vidéos YouTube prêtes à publier : regroupement et alignement des audios des deux téléphones, son traité, habillage aux couleurs de l'organisation, titre et description proposés par l'IA, Shorts.

La conception complète, avec les décisions prises, est dans [BRAINSTORM.md](BRAINSTORM.md).

## Pile technique

- **Django 6** : application, admin aux couleurs de Kodesh (bibliothèque, modèles, réglages de l'IA), templates et **HTMX**
- **Celery et Redis** : tâches longues (analyse, transcription, rendus)
- **PostgreSQL** en production, SQLite en développement
- **ffmpeg** : lecture des fichiers et rendus
- **OpenRouter** : rédaction des titres, descriptions et propositions de Shorts
- **faster-whisper** : transcription locale, dans le worker uniquement

## Où en est le projet

| Partie | État |
|--------|------|
| Comptes et rôles (Administrateur, Membre), gestion des utilisateurs, circuit d'approbation | Fait |
| Bibliothèque d'assets, intervenants, modèles (admin) | Fait |
| Dépôt de plusieurs fichiers, lecture des indices (nom, durée, format), doublons | Fait |
| Écran vidéo : trous à combler ou couper, informations YouTube, Shorts, historique | Fait |
| Client OpenRouter, rédaction des titres et descriptions, propositions de Shorts | Fait (testé sans appel réel) |
| Transcription locale | Écrite, à tester avec le worker |
| Alignement des deux téléphones, trous, piste maîtresse, parole/musique | **Étape 0** : attend de vrais enregistrements |
| Traitement audio, rendu vidéo, rendu des Shorts | Après l'étape 0 |

En attendant l'étape 0, un dépôt produit **une** vidéo, sans trou détecté.

## Développement local

Prérequis : Python 3.12 ou plus et ffmpeg.

```bash
python -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt
```

```bash
export DJANGO_DEBUG=1 CELERY_TASK_ALWAYS_EAGER=1
```

```bash
.venv/bin/python manage.py migrate
```

```bash
.venv/bin/python manage.py createsuperuser
```

```bash
.venv/bin/python manage.py runserver
```

- Avec `CELERY_TASK_ALWAYS_EAGER=1`, les tâches s'exécutent directement dans le serveur de développement : pas besoin de Redis.
- Créez le premier compte avec `createsuperuser`. Ensuite, les administrateurs gèrent les comptes dans **Utilisateurs** (`/utilisateurs/`) : création avec un mot de passe provisoire, rôle **Administrateur** ou **Membre**, désactivation (un compte n'est jamais supprimé), nouveau mot de passe en cas d'oubli. Chacun change le sien dans **Mon mot de passe**. Les groupes des deux rôles sont créés par `migrate` ; seul un administrateur entre dans l'admin.
- Les icônes de l'admin sont recolorées avec la palette (`static/css/tokens.css`). Après une mise à jour de Django ou un changement de palette : `python manage.py recolor_admin_icons` (un test signale l'oubli).
- Pour essayer l'IA, renseignez `OPENROUTER_API_KEY` et `OPENROUTER_DEFAULT_MODEL` (voir `.env.example`).

Tests :

```bash
DJANGO_DEBUG=1 .venv/bin/python manage.py test
```

## Déploiement (VPS)

```bash
cp .env.example .env
```

Remplissez `.env` (clé secrète, mot de passe PostgreSQL, domaine, clé et modèle OpenRouter), puis :

```bash
docker compose up -d --build
```

```bash
docker compose exec web python manage.py createsuperuser
```

Services : `web` (Django), `worker` (analyse, IA, rendus), `worker-transcription` (une transcription à la fois), `postgres`, `redis`, `nginx`.

- **HTTPS** : nginx écoute en HTTP sur le port 80. Placez un terminateur TLS devant (Caddy, Traefik ou certbot), ou gardez `DJANGO_SECURE_COOKIES=0` tant que le site n'est pas en HTTPS.
- **Fichiers** : les audios et vidéos ne sont jamais publics. Django vérifie la connexion, puis nginx envoie le fichier (`X-Accel-Redirect`).

## Organisation du code

```
config/        réglages Django, Celery
accounts/      utilisateurs, rôles, écrans de gestion des comptes
library/       assets, intervenants, modèles (gabarits de titre), icônes de l'admin
productions/   dépôts, fichiers sources, vidéos, trous, passages, Shorts, circuit d'approbation, écrans
processing/    indices tirés des noms de fichiers, ffprobe, tâche d'analyse
ai/            client OpenRouter, consignes de l'IA, services de rédaction, transcription locale
deploy/        nginx, démarrage du serveur web
```
