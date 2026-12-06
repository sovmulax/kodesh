# Kodesh

Application web légère qui transforme les enregistrements des cultes en vidéos YouTube prêtes à publier : regroupement et alignement des audios des deux téléphones, son traité, habillage aux couleurs de l'organisation, titre et description proposés par l'IA, Shorts.

La conception complète, avec les décisions prises, est dans [BRAINSTORM.md](BRAINSTORM.md). Le chantier des vidéos animées (motion design) a son propre document : [BRAINSTORM-MOTION.md](BRAINSTORM-MOTION.md).

## Pile technique

- **Django 6** : application, admin aux couleurs de Kodesh (bibliothèque, modèles, réglages de l'IA), templates et **HTMX**
- **Celery et Redis** : tâches longues (analyse, transcription, rendus)
- **PostgreSQL** en production, SQLite en développement
- **ffmpeg** : lecture des fichiers et rendus
- **OpenRouter** : thème, titres, descriptions et propositions de Shorts
- **faster-whisper** : transcription locale, dans le worker uniquement

## Où en est le projet

| Partie | État |
|--------|------|
| Comptes et rôles (Administrateur, Membre), gestion des utilisateurs, circuit d'approbation | Fait |
| Bibliothèque d'assets, intervenants, modèles (admin) | Fait |
| Dépôt de plusieurs fichiers, lecture des indices (nom, durée, format), doublons | Fait |
| Écran vidéo : trous à combler ou couper, informations YouTube, Shorts, historique | Fait |
| Écoute des fichiers : transcription de chacun, thème annoncé, références bibliques, mots-clés, orateur, date du culte, fichiers écartés ou hors sujet | Fait (testé de bout en bout avec une transcription simulée) |
| Client OpenRouter : thème, titre, description et tags, propositions de Shorts | Fait (testé avec l'IA simulée, pas encore avec le vrai OpenRouter) |
| IA simulée (`OPENROUTER_SIMULATION=1`) : tout le circuit sans clé, sans réseau et sans frais | Fait |
| Transcription locale faster-whisper | Écrite, à essayer sur de vrais enregistrements |
| Alignement des deux téléphones, trous, piste maîtresse, parole/musique | **Étape 0** : attend de vrais enregistrements |
| Traitement audio, rendu vidéo, rendu des Shorts | Après l'étape 0 |

En attendant l'étape 0, un dépôt produit **une** vidéo, sans trou détecté.

### Retrouver le thème d'une vidéo

Après l'analyse, chaque fichier est transcrit (file `transcription`), puis Kodesh cherche dans le texte, sans IA :

- le **thème annoncé** (« le thème de ce matin, c'est… », « je voudrais vous parler de… ») ;
- les **références bibliques**, écrites ou dites (« Matthieu dix-huit, à partir du verset vingt et un », « première épître de Jean ») ;
- les **mots qui reviennent** le plus, et la part de parole du fichier (une louange est surtout de la musique) ;
- l'**orateur**, parmi les intervenants de la bibliothèque, et la **date du culte**.

Les fichiers datés d'avant le culte sont écartés, ceux qui ne partagent rien avec les autres sont signalés « hors sujet ». Les phrases fantômes que Whisper invente sur la musique (« Sous-titres réalisés par la communauté d'Amara.org ») sont retirées. Ces indices pré-remplissent le thème, les références et l'orateur, puis sont transmis à l'IA « à vérifier » : elle donne le thème quand il n'est pas annoncé, le titre, la description et les tags. Ses références ne remplacent celles du texte que si elles sont plus larges (Matthieu 6:5 devient Matthieu 6:5-13).

## Développement local

Prérequis : Python 3.12 ou plus et ffmpeg.

```bash
python -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt
```

Pour transcrire les enregistrements en local (faster-whisper, dépendance lourde), installez plutôt les dépendances du worker, qui incluent celles de base :

```bash
.venv/bin/pip install -r requirements-worker.txt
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
- Sans clé, `OPENROUTER_SIMULATION=1` fait répondre une **IA simulée** (`ai/simulation.py`). Les réponses ont la forme de celles d'OpenRouter, avec usage et coût fictif. Le thème, le titre, la description, les tags et les Shorts sont tirés de la transcription, sans modèle de langue : vraisemblables, à ne pas publier tels quels. Rien ne sort de la machine. Pour essayer les erreurs, choisissez dans l'admin un modèle `simulation/erreur-402` (ou 401, 408, 429, 502, 503) ; avec un modèle de secours, il prend le relais comme sur OpenRouter. Hors `DJANGO_DEBUG`, Django avertit au démarrage que l'IA est simulée.
- `TRANSCRIPTION_ENABLED=0` saute l'écoute des fichiers ; `AI_AUTO_METADATA=0` évite l'appel automatique à l'IA après la transcription (le bouton reste disponible).

Tests :

```bash
DJANGO_DEBUG=1 .venv/bin/python manage.py test
```

Le test de bout en bout (`e2e/`) fabrique de vrais fichiers audio et les fait traverser toute l'application, du dépôt à la publication. Il demande ffmpeg et les dépendances de développement, sinon il est sauté. Voir [e2e/README.md](e2e/README.md).

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
DJANGO_DEBUG=1 .venv/bin/python manage.py test e2e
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
ai/            transcription, recherche du thème (themes.py), écoute d'un dépôt (listening.py), client OpenRouter, IA simulée (simulation.py), consignes, services de rédaction
e2e/           test de bout en bout : scénario, fabrication des audios, doublures de Whisper et d'OpenRouter
deploy/        nginx, démarrage du serveur web
```
