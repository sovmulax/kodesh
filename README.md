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
| Transcription rapide par OpenRouter, au choix lors du dépôt | Fait (testé de bout en bout avec un OpenRouter simulé, pas encore avec le vrai) |
| Écran d'attente : avancement et journal en direct de l'analyse | Fait |
| Regroupement des fichiers d'un dépôt en vidéos (un culte = une vidéo) : dates, transcriptions, puis IA ; correction à la main depuis la page du dépôt | Fait (testé avec l'IA simulée) |
| Aperçu visuel des modèles (déroulé, écran 16:9, Short 9:16, fiche YouTube, assets), seul ou rempli avec une vidéo | Fait |
| Ordre des audios à la main : formes d'onde, glisser-déposer, case « dans la vidéo » ; les Shorts suivent leur fichier | Fait |
| Piste maîtresse : fichiers mis bout à bout dans l'ordre choisi, normalisés au volume du modèle (`loudnorm` en deux passes, FLAC) | Fait (vérifié sur de vrais M4A : −14 LUFS) |
| Détection des trous | À faire |
| Détection parole/musique, meilleure source automatique | Abandonné : l'équipe choisit les fichiers gardés |
| Rushes vidéo (MP4, MOV, MKV…) : rendu 1080p avec intro, outro, logo en filigrane, bandeau de l'orateur, coupe du début et de la fin, son normalisé | Fait (bandeau : ffmpeg avec `drawtext`) |
| Rendu des vidéos issues d'audios : piste maîtresse sur le fond du modèle (image fixe ou vidéo en boucle), forme d'onde animée si le modèle la demande, mêmes intro, outro, logo et bandeau | Fait (environ 13 fois plus rapide que la durée de la vidéo avec une image fixe, 6 fois avec la forme d'onde) |
| Rendu des Shorts retenus : vertical 1080×1920, image entière sur fond flouté, logo, titre, sous-titres synchronisés | Fait (titre et sous-titres : ffmpeg avec `drawtext`) |
| Interface en parcours : barre latérale, accueil en cartes, vidéo en 5 étapes, page de suivi du rendu, dépôt séparé pour les rushes | Fait |
| Écran de montage : moniteur et frise (vignettes des rushes, forme d'onde), début, fin et passages retirés à la souris, appliqués au rendu | Fait |
| Thèmes clair et sombre, couleur principale réglable (barre latérale), admin comprise | Fait |
| Audio de l'intro et de l'outro choisi dans le modèle (jingle ou musique), à la place du son de ces vidéos | Fait |
| Mode manuel au dépôt des rushes : pas de transcription, une seule vidéo, fiche remplie à la main (transcription collée facultative) | Fait |
| Statistiques : production des vidéos et consommation de l'IA (coût par mois, par tâche, par modèle, par vidéo, budget mensuel) | Fait |
| Espace disque : place prise par dossier, alerte quand le disque se remplit, suppression des fichiers des vidéos publiées, des anciens rendus et des orphelins (`productions/storage.py`) | Fait |

Un dépôt peut contenir plusieurs cultes : après l'écoute, ses fichiers sont regroupés en autant de vidéos (voir `ai/grouping.py`). Un fichier que rien ne rattache reste « non classé » ; l'équipe le place depuis la page du dépôt. Sur la page de la vidéo, l'équipe range les fichiers dans l'ordre voulu (glisser-déposer ou flèches, avec la forme d'onde de chacun) et décoche ceux à laisser de côté ; la piste maîtresse se construit ensuite d'un clic. Les formes d'onde des fichiers déposés avant cette version se calculent avec `python manage.py formes_d_onde`. Aucune vidéo n'a encore de trou détecté. Le détail de ce qui est fait et de ce qui reste est dans [SUIVI.md](SUIVI.md).

### Retrouver le thème d'une vidéo

Après l'analyse, chaque fichier est transcrit (sur le serveur, file `transcription` ; ou par OpenRouter, voir plus bas), puis Kodesh cherche dans le texte, sans IA :

- le **thème annoncé** (« le thème de ce matin, c'est… », « je voudrais vous parler de… ») ;
- les **références bibliques**, écrites ou dites (« Matthieu dix-huit, à partir du verset vingt et un », « première épître de Jean ») ;
- les **mots qui reviennent** le plus, et la part de parole du fichier (une louange est surtout de la musique) ;
- l'**orateur**, parmi les intervenants de la bibliothèque, et la **date du culte**.

Les fichiers datés d'avant le culte sont écartés, ceux qui ne partagent rien avec les autres sont signalés « hors sujet ». Les phrases fantômes que Whisper invente sur la musique (« Sous-titres réalisés par la communauté d'Amara.org ») sont retirées. Ces indices pré-remplissent le thème, les références et l'orateur, puis sont transmis à l'IA « à vérifier » : elle donne le thème quand il n'est pas annoncé, le titre, la description et les tags. Ses références ne remplacent celles du texte que si elles sont plus larges (Matthieu 6:5 devient Matthieu 6:5-13).

### Transcription rapide par OpenRouter (option au dépôt)

Sur le serveur, faster-whisper transcrit sur processeur, un fichier à la fois : compter souvent plus que la durée de l'audio. Au dépôt, l'équipe peut choisir **« Rapide, avec OpenRouter »** : le choix est retenu pour le dépôt suivant. L'option n'apparaît que si OpenRouter est configuré (clé, ou IA simulée) et que la tâche « Transcription rapide des audios » est activée dans l'admin.

- Kodesh repère les pauses de chaque fichier (ffmpeg), le découpe aux pauses en morceaux de 30 s au plus (`OPENROUTER_TRANSCRIPTION_CHUNK_SECONDS`), en MP3 mono 16 kHz, et envoie 6 morceaux à la fois (`OPENROUTER_TRANSCRIPTION_CONCURRENCY`), tous fichiers du dépôt confondus : de nombreux messages vocaux courts vont aussi vite qu'un long enregistrement. Chaque fichier est enregistré dès qu'il est fini. Un dépôt passe par la file `ai`, pas par la file `transcription`.
- Un morceau en erreur passagère (réseau, 429, panne d'un fournisseur) est renvoyé deux fois, puis confié aux modèles de secours de la tâche. Un morceau perdu n'arrête pas le reste : le fichier est marqué « Transcription incomplète », avec les passages manquants. Clé refusée ou crédit épuisé : tout s'arrête aussitôt.
- Le modèle se règle dans l'admin (Intelligence artificielle → Tâches d'IA → Transcription rapide des audios), sinon `OPENROUTER_TRANSCRIPTION_MODEL` (`openai/whisper-large-v3` par défaut ; aussi `openai/whisper-large-v3-turbo`, `openai/whisper-1`…). La consommation (secondes d'audio, coût) est comptée par fichier, comme celle de la rédaction.
- OpenRouter rend du texte sans horodatage : chaque phrase est datée à l'intérieur de son morceau, à proportion de sa longueur. Les pauses sont exactes ; les phrases et les mots sont approximatifs, et la part de parole d'un fichier est affichée « environ ». C'est suffisant pour le thème et le choix des Shorts.
- **L'audio quitte le serveur** : chaque requête demande des fournisseurs qui ne conservent pas les données (`data_collection: deny`). Sans cette option, rien d'autre que du texte n'est envoyé à OpenRouter.

### Écran d'attente

Après le dépôt, une barre suit l'envoi des fichiers. Puis la page du dépôt affiche, jusqu'à la fin de l'analyse et de la rédaction par l'IA, l'avancement d'ensemble et le **journal** de ce que fait Kodesh, mis à jour toutes les 2 secondes : lecture de chaque fichier (durée, format, date), doublons, fichiers en attente puis transcription de chacun (pourcentage écouté, ou passages transcrits), thème et références trouvés, fichiers écartés, rédaction par l'IA, erreurs. On peut fermer la page et revenir. Une fois l'analyse finie, le journal reste consultable sous le résultat.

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
- Sans clé, `OPENROUTER_SIMULATION=1` fait répondre une **IA simulée** (`ai/simulation.py`). Les réponses ont la forme de celles d'OpenRouter, avec usage et coût fictif. Le thème, le titre, la description, les tags et les Shorts sont tirés de la transcription, sans modèle de langue : vraisemblables, à ne pas publier tels quels. Rien ne sort de la machine. Pour essayer les erreurs, choisissez dans l'admin un modèle `simulation/erreur-402` (ou 401, 408, 429, 502, 503) ; avec un modèle de secours, il prend le relais comme sur OpenRouter. Hors `DJANGO_DEBUG`, Django avertit au démarrage que l'IA est simulée.
- **Rendus** (vidéos et Shorts) : les tâches passent par la file `render`. Un worker local doit l'écouter (`celery -A config worker -Q analysis,ai,render`), sauf avec `CELERY_TASK_ALWAYS_EAGER=1`. Le bandeau de l'orateur demande un ffmpeg avec le filtre `drawtext` (`ffmpeg -filters | grep drawtext`) ; celui de l'image Docker l'a. Sans lui, la vidéo est rendue sans bandeau et l'historique le signale.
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
- **Place sur le disque** : les rushes prennent vite des dizaines de gigaoctets. La page « Espace disque » (administrateurs) montre ce qui reste et libère la place prise par les vidéos déjà publiées. Les suppressions sont définitives : gardez une sauvegarde des originaux si vous voulez pouvoir refaire un rendu.

## Organisation du code

```
config/        réglages Django, Celery
accounts/      utilisateurs, rôles, écrans de gestion des comptes
library/       assets, intervenants, modèles (gabarits de titre), aperçu visuel des modèles (preview.py), icônes de l'admin
productions/   dépôts, fichiers sources, vidéos, trous, passages, Shorts, circuit d'approbation, écrans
processing/    indices tirés des noms de fichiers, ffprobe, tâche d'analyse
ai/            transcription locale ou rapide (remote_transcription.py), recherche du thème (themes.py), écoute d'un dépôt (listening.py), regroupement en vidéos (grouping.py), client OpenRouter, IA simulée (simulation.py), consignes, services de rédaction
e2e/           test de bout en bout : scénario, fabrication des audios, doublures de Whisper et d'OpenRouter
deploy/        nginx, démarrage du serveur web
```
