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
| Rendu des Shorts retenus : vertical 1080×1920, image entière sur fond flouté, logo, titre, sous-titres synchronisés ; vidéo d'audios sur fond fixe : fond vertical du modèle en plein écran s'il y en a un, sans titre, sous-titres au centre | Fait (titre et sous-titres : ffmpeg avec `drawtext`) |
| Interface en parcours : barre latérale, accueil en cartes, vidéo en 5 étapes, page de suivi du rendu, dépôt séparé pour les rushes | Fait |
| Écran de montage : moniteur et frise (vignettes des rushes, forme d'onde), début, fin et passages retirés à la souris, appliqués au rendu | Fait |
| Thèmes clair et sombre, couleur principale réglable (barre latérale), admin comprise | Fait |
| Audio de l'intro et de l'outro choisi dans le modèle (jingle ou musique), à la place du son de ces vidéos | Fait |
| Mode manuel au dépôt des rushes : pas de transcription, une seule vidéo, fiche remplie à la main (transcription collée facultative) | Fait |
| Statistiques : production des vidéos et consommation de l'IA (coût par mois, par tâche, par modèle, par vidéo, budget mensuel) | Fait |
| Réception des audios d'un canal Telegram : bot et serveur Bot API auto-hébergé (jusqu'à 2 Go), dépôt créé quand le canal est calme | Fait (testé avec un faux serveur Bot API, pas encore avec le vrai) |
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

### Réception depuis un canal Telegram

Les audios postés dans un canal Telegram peuvent arriver tout seuls dans Kodesh. Un bot, administrateur du canal, voit passer chaque publication. Les fichiers audio, les notes vocales et les documents audio sont téléchargés au fil de l'eau. Quand aucun nouvel audio n'est arrivé depuis le délai choisi (30 minutes par défaut), ils forment **un dépôt**, analysé comme un dépôt fait à la main. Les deux téléphones peuvent donc poster l'un après l'autre ; un dépôt qui contient plusieurs cultes est séparé par le regroupement habituel. Les textes, photos et autres documents sont ignorés, et un même fichier reposté n'est reçu qu'une fois.

- **Serveur Bot API auto-hébergé** (`telegram-bot-api`) : l'API publique de Telegram ne laisse pas un bot télécharger plus de 20 Mo, trop peu pour un culte. Ce serveur, en mode `--local`, va jusqu'à 2 Go ; il écrit les fichiers sur un volume partagé avec `telegram-listener`, qui les déplace dans les médias puis les efface du volume.
- **Écoute** : `python manage.py telegram_listen` (service `telegram-listener`) tourne en continu. Les réglages sont relus à chaque tour : un changement dans l'admin s'applique sans redémarrer. `--check` vérifie le bot, le canal et les réglages, puis s'arrête.
- **Admin** (Telegram → Réglages Telegram) : activation, canal (identifiant `-100…` ou `@nom`), modèle, transcription, compte au nom duquel les dépôts sont faits, délai, annonce facultative dans le canal. La liste « Audios reçus de Telegram » suit chaque fichier ; ses actions créent le dépôt sans attendre ou relancent un téléchargement en échec (abandonné après 5 tentatives).
- La transcription rapide par OpenRouter, si elle est choisie mais pas disponible, laisse place à la transcription sur le serveur.

Mise en route :

1. Créer le bot avec [@BotFather](https://t.me/BotFather) (`/newbot`) et garder son jeton.
2. Sur [my.telegram.org](https://my.telegram.org), rubrique « API development tools », créer une application pour obtenir `api_id` et `api_hash`.
3. Ajouter le bot au canal comme **administrateur** (le droit de publier n'est utile que pour l'annonce).
4. Dans `.env` : `COMPOSE_PROFILES=telegram`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`.
5. Une seule fois, déconnecter le bot de l'API publique pour qu'il reçoive ses messages par le serveur local (remplacer `<jeton>`) :

   ```bash
   curl https://api.telegram.org/bot<jeton>/logOut
   ```

6. Démarrer, puis vérifier :

   ```bash
   docker compose up -d --build
   ```

   ```bash
   docker compose exec telegram-listener python manage.py telegram_listen --check
   ```

7. Dans l'admin : créer un compte « Telegram » (rôle Membre), puis remplir les réglages Telegram et cocher « activé ».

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

Kodesh s'installe sur le VPS des applis boafo (boafo.io, app.boafo.io) et suit la même architecture :

- **HTTPS et routage** : le reverse proxy partagé (dépôt `boafo-proxy` : nginx-proxy + acme-companion) est le seul à publier les ports 80 et 443. Il repère le container `kodesh-nginx` grâce à `VIRTUAL_HOST` / `LETSENCRYPT_HOST` et obtient seul le certificat Let's Encrypt. Aucun service de Kodesh ne publie de port.
- **Base de données** : le PostgreSQL de l'hôte, comme boafo-dash-back, joint par `host.docker.internal`.
- **Propres à Kodesh** : Redis, `web` (Django + Gunicorn), `worker` (analyse, IA, rendus), `worker-transcription` (une transcription à la fois), `nginx`, `pgbackup` (sauvegarde quotidienne de la base, gardée 7 jours, 4 semaines, 6 mois).
- **Santé** : `/health/` vérifie PostgreSQL et Redis. Un container « unhealthy » est redémarré par l'autoheal de boafo-dash-back, qui surveille tout le VPS.
- **Partage du processeur** : les rendus et la transcription sont limités à `WORKER_CPUS` et `TRANSCRIPTION_CPUS` processeurs (2 par défaut), pour ne pas ralentir les autres applis.

### Prérequis

1. La stack `boafo-proxy` tourne (elle crée le réseau Docker `proxy`) : `docker network ls | grep proxy`.
2. Le DNS du sous-domaine de Kodesh (A/AAAA) pointe vers l'IP du VPS.
3. Une base et un utilisateur dans le PostgreSQL de l'hôte :

```bash
sudo -u postgres psql -c "CREATE ROLE kodesh LOGIN PASSWORD 'mot-de-passe-solide';"
```

```bash
sudo -u postgres createdb -O kodesh kodesh
```

4. Le réseau de Kodesh (`KODESH_SUBNET`, 172.30.10.0/24 par défaut) autorisé à joindre cette base. Ajoutez à `pg_hba.conf` :

```text
host    kodesh    kodesh    172.30.10.0/24    scram-sha-256
```

Puis rechargez PostgreSQL, et ouvrez le port 5432 à ce réseau seulement (le pare-feu bloque sinon les containers) :

```bash
sudo systemctl reload postgresql
```

```bash
sudo ufw allow from 172.30.10.0/24 to any port 5432 proto tcp
```

PostgreSQL doit aussi écouter sur l'interface Docker (`listen_addresses` dans `postgresql.conf`). C'est déjà le cas si boafo-dash-back joint sa base.

### Premier déploiement

```bash
cp .env.example .env
```

Remplissez `.env` : `DOMAIN`, `DJANGO_ALLOWED_HOSTS` et `ALLOWED_ORIGINS` (même domaine), la clé secrète, le mot de passe PostgreSQL, la clé et le modèle OpenRouter. Mettez `STAGING=true` pour les premiers essais (certificat de test), puis `false`.

nginx-proxy n'accepte par défaut que des envois de 1 Mo et coupe une requête après 60 s. Donnez-lui les réglages de Kodesh **avant** de démarrer la stack (fichier nommé d'après le domaine, suivi de `_location`) :

```bash
docker cp deploy/nginx-proxy-vhost_location.conf nginx-proxy:/etc/nginx/vhost.d/kodesh.example.org_location
```

Ce fichier reste dans le volume `vhost` de boafo-proxy et ne concerne que le sous-domaine de Kodesh. Démarrez ensuite Kodesh :

```bash
docker compose up -d --build
```

```bash
docker compose exec web python manage.py createsuperuser
```

### Vérifications

```bash
docker compose ps
```

```bash
curl https://kodesh.example.org/health/
```

```bash
docker logs -f nginx-proxy-acme
```

Le dernier suit l'obtention du certificat. Si le dépôt de gros fichiers échoue avec une erreur 413, le fichier `_location` n'a pas été pris en compte : recopiez-le, puis `docker compose restart nginx` (nginx-proxy regénère sa configuration).

### Mises à jour

```bash
git pull
```

```bash
docker compose up -d --build
```

Les migrations s'appliquent au démarrage de `web`.

- **Fichiers** : les audios et vidéos ne sont jamais publics. Django vérifie la connexion, puis nginx envoie le fichier (`X-Accel-Redirect`).
- **Place sur le disque** : les rushes prennent vite des dizaines de gigaoctets. La page « Espace disque » (administrateurs) montre ce qui reste et libère la place prise par les vidéos déjà publiées. Les suppressions sont définitives : gardez une sauvegarde des originaux si vous voulez pouvoir refaire un rendu.
- **Sauvegardes** : `pgbackup` ne sauvegarde que la base (volume `kodesh_pgbackup-data`). Les fichiers déposés et rendus (volume `kodesh_media`) sont à sauvegarder à part si besoin.

## Organisation du code

```
config/        réglages Django, Celery
accounts/      utilisateurs, rôles, écrans de gestion des comptes
library/       assets, intervenants, modèles (gabarits de titre), aperçu visuel des modèles (preview.py), icônes de l'admin
productions/   dépôts, fichiers sources, vidéos, trous, passages, Shorts, circuit d'approbation, écrans
processing/    indices tirés des noms de fichiers, ffprobe, tâche d'analyse
ai/            transcription locale ou rapide (remote_transcription.py), recherche du thème (themes.py), écoute d'un dépôt (listening.py), regroupement en vidéos (grouping.py), client OpenRouter, IA simulée (simulation.py), consignes, services de rédaction
telegram_ingest/ réception des audios d'un canal Telegram : client Bot API, écoute (telegram_listen), dépôt automatique
e2e/           test de bout en bout : scénario, fabrication des audios, doublures de Whisper et d'OpenRouter
deploy/        nginx, démarrage du serveur web
```
