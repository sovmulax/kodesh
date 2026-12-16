# Suivi du projet : fait et reste à faire

État au **7 décembre 2026**, d'après le découpage en versions du [BRAINSTORM](BRAINSTORM.md) (section 11).
À tenir à jour à chaque session.

Légende : ✅ fait · 🟡 en partie · ⬜ à faire · ❌ abandonné

## En bref

- **Le circuit humain est prêt** : dépôt, écoute, regroupement en vidéos, fiche YouTube rédigée par l'IA, Shorts proposés, approbation, publication. Tout est testé de bout en bout.
- **L'étape 0 est lancée** : l'ordre des audios se règle à la main (formes d'onde, glisser-déposer) et la piste maîtresse est construite au bon volume. La détection parole/musique est abandonnée.
- **Toutes les vidéos se rendent en MP4 1080p**, qu'elles viennent d'audios (fond du modèle, forme d'onde) ou de rushes, et peuvent aller jusqu'à « À approuver » puis être publiées.
- **Les Shorts retenus se rendent** en vidéo verticale 1080×1920 : l'image entière sur la même image floutée, logo, titre et sous-titres synchronisés.
- **Nouvelle interface** : barre latérale, accueil en cartes, et chaque vidéo devient un parcours en cinq étapes (Fichiers → Fiche YouTube → Rendu → Shorts → Publication). Le rendu a sa page de suivi (avancement réel, étapes, temps restant). Les rushes ont leur propre page de dépôt.
- **Ce qui manque encore** : la détection des trous.

## Étape 0 : preuve de concept sur de vrais fichiers

Commencée le 6 décembre 2026. Décisions de la session : l'alignement se fait **à la main** au moment de préparer la vidéo, et la détection parole/musique est **abandonnée** (voir le [BRAINSTORM](BRAINSTORM.md), section 13).

| | Tâche | État |
|---|---|---|
| ✅ | Alignement : ordre des audios | Fait à la main sur la page de la vidéo : chaque fichier avec sa forme d'onde (clic = écouter à cet endroit), glisser-déposer ou flèches, case « dans la vidéo ». Les Shorts suivent leur fichier quand l'ordre change ; ceux d'un fichier retiré sont supprimés. Commande `formes_d_onde` pour les fichiers déjà déposés |
| ⬜ | Détection des trous et de leur couverture | Pas commencé (les cartes « trou » existent, mais rien ne crée de trou) |
| ❌ | Détection parole/musique et choix de la meilleure source | **Abandonné** : l'équipe choisit les fichiers gardés avec la case « dans la vidéo » |
| 🟡 | Chaîne audio complète, écoutée avant/après | Piste maîtresse : fichiers bout à bout (fondus de 0,15 s aux raccords), `loudnorm` en deux passes au volume cible du modèle, FLAC 48 kHz. Vérifiée sur de vrais M4A (−14,3 LUFS, crête −1 dB). Écoute avant (lecteur de chaque fichier) et après (lecteur de la piste). Pas de traitement propre à la parole (compression, réduction du bruit) |
| 🟡 | Vitesse de la transcription sur un CPU de VPS | faster-whisper fonctionne ; vitesse jamais mesurée sur un vrai VPS. La transcription rapide par OpenRouter contourne le problème si besoin |

## V0 : audios vers vidéos (le cœur)

| | Tâche | État |
|---|---|---|
| ✅ | Comptes, 2 rôles, approbation par l'administrateur | Groupes « Administrateur » et « Membre », permission d'approuver, circuit complet (à valider → à approuver → approuvée → publiée, renvoi pour corrections) |
| ✅ | Bibliothèque d'assets et modèles dans l'admin | Logo, fonds, intro, outro, jingles, musiques, polices, blocs de texte ; modèles avec profil audio, style visuel, gabarits, réglages des Shorts. **Nouveau** : liste des modèles et aperçu visuel (page « Modèles », et depuis chaque vidéo) |
| ✅ | Dépôt multiple | M4A, MP3, WAV, AAC, OGG, Opus, FLAC, AMR, 3GP ; journal en direct pendant l'analyse |
| ✅ | Alignement des deux téléphones, ordre, séparation par culte | **Séparation par culte faite** : un dépôt peut donner plusieurs vidéos, regroupées d'après les dates, les transcriptions puis l'IA, et corrigeables à la main. **Ordre** : proposé d'après les dates et les noms de fichiers, puis réglé à la main (glisser-déposer avec les formes d'onde) |
| 🟡 | Cartes « trou » : écouter, puis combler ou couper | Cartes et décisions faites ; détection des trous et écoute du passage à faire |
| 🟡 | Piste maîtresse : meilleure source par passage | Piste construite d'un clic depuis la page de la vidéo ; le choix des sources est fait par l'équipe (pas de choix automatique par passage) |
| 🟡 | Frise de contrôle, « écouter le raccord » | L'écran d'ordre sert de frise (formes d'onde, écoute de chaque fichier, puis de la piste maîtresse) ; pas encore d'écoute ciblée d'un raccord |
| ✅ | Coupe du début et de la fin | Saisie dans la fiche de la vidéo, appliquée au rendu (audios et rushes) |
| 🟡 | Traitement audio parole/musique, −14 LUFS | Normalisation au volume cible du modèle faite (piste maîtresse) ; pas de traitement distinct parole/musique (abandonné) |
| ✅ | Image fixe et forme d'onde | Rendu comme dans l'aperçu du modèle : fond (image fixe, ou vidéo jouée en boucle, ou fond uni s'il n'y en a pas), logo, forme d'onde blanche au centre si le style est « forme d'onde animée ». Vérifié sur un vrai enregistrement. Une image fixe se rend environ 13 fois plus vite que la durée de la vidéo, la forme d'onde 6 fois (mesuré sur ce Mac) |
| ✅ | Titre et description par gabarits (modifiables) | Gabarit de titre `{titre} \| {orateur} \| Culte du {date}`, pied de description, tags fixes |
| ✅ | Export MP4 et fiche à copier | Bouton « Lancer le rendu » : MP4 H.264/AAC 1080p (intro, partie principale, outro), lu sur la page, puis « À approuver » ; aide-mémoire YouTube Studio et téléchargement de la vidéo approuvée |

## V1 : IA et rushes

| | Tâche | État |
|---|---|---|
| ✅ | Transcription en français | Locale (faster-whisper) ou rapide par OpenRouter, au choix à chaque dépôt ; thème annoncé, références bibliques, mots-clés et orateur retrouvés automatiquement |
| ✅ | Titres, descriptions et tags par l'IA via OpenRouter | Modèles et consignes réglables dans l'admin, modèles de secours, suivi de la consommation, IA simulée pour le développement. **Nouveau** : relance d'une tâche en échec depuis l'historique |
| ✅ | Rushes 1080p : assemblage, intro, outro, logo, bandeaux | Dépôt de MP4, MOV, MKV… reconnus comme rushes (une pochette d'audio ne compte pas). Bouton « Lancer le rendu » : intro du modèle → rushes bout à bout dans l'ordre choisi, coupés au début et à la fin, en 1920×1080 à 30 images/s (bandes noires si besoin), logo en filigrane, bandeau nom et fonction de l'orateur de 5 à 15 s → outro. Son : même chaîne que la piste maîtresse. MP4 H.264/AAC, lu sur la page, puis « À approuver ». Échec : retour « À valider » avec « Relancer ». Le bandeau demande ffmpeg avec `drawtext` (présent dans l'image Docker, absent du ffmpeg Homebrew de base) |

## V2 : Shorts

| | Tâche | État |
|---|---|---|
| ✅ | Extraits proposés par l'IA, validés par l'équipe | 3 à 5 extraits de 30 à 60 s (réglables), à retenir ou écarter |
| ✅ | Correction du texte, puis rendu vertical avec sous-titres incrustés | Bouton « Créer le Short » sur chaque extrait retenu, ou « Créer les Shorts retenus » d'un coup (aussi après l'approbation de la vidéo). MP4 1080×1920 : l'image de la vidéo en 16:9 au centre (rushes, ou fond du modèle et forme d'onde), la même image agrandie et floutée derrière, logo en haut, titre du Short au-dessus de l'image, sous-titres en dessous. Les sous-titres reprennent le texte corrigé, coupé en phrases de 7 mots au plus et calé sur les mots de la transcription. Son : piste maîtresse si elle existe, sinon les fichiers, au volume du modèle. Environ 7 s de calcul pour un extrait de 38 s (mesuré sur ce Mac). Titre et sous-titres demandent `drawtext` (Docker) : sans lui, le Short est rendu sans texte et la carte le signale. **Vidéo d'audios** : le fond vertical du modèle (s'il y en a un) remplit l'écran ; sur fond fixe (image), pas de titre incrusté et sous-titres au centre de l'écran. Rushes et fonds vidéo inchangés |
| 🟡 | Titre et description propres à chaque Short | Titre proposé par l'IA ; description prévue dans la base mais pas encore rédigée |

## Plus tard, si besoin

| | Tâche |
|---|---|
| ⬜ | Sous-titres SRT |
| ⬜ | Chapitres |
| ⬜ | Miniatures |
| ⬜ | Publication via l'API YouTube |

## Fait en dehors de la feuille de route

- ✅ Déploiement `docker compose` (web, workers par file, PostgreSQL, Redis, nginx qui sert les fichiers après vérification de la connexion).
- ✅ **Déploiement sur le VPS des applis boafo** : derrière le reverse proxy partagé (boafo-proxy : nginx-proxy + acme-companion, HTTPS automatique), base dans le PostgreSQL de l'hôte, sauvegarde quotidienne de la base, healthchecks (`/health/` vérifie PostgreSQL et Redis) suivis par l'autoheal du VPS, processeur limité pour les rendus et la transcription, gros envois autorisés pour le seul sous-domaine de Kodesh. `.dockerignore` : ni `.env` ni médias dans l'image.
- ✅ Configuration par fichier `.env` avec django-environ.
- ✅ Test de bout en bout (`e2e/`) : un culte et une étude biblique fabriqués passent du dépôt à la publication.
- ✅ Regroupement des fichiers en vidéos (tâche d'IA « Regroupement des audios en vidéos », réglable dans l'admin) et déplacement d'un fichier vers une autre vidéo depuis la page du dépôt.
- ✅ Aperçu visuel des modèles : déroulé intro → culte → outro, écran 16:9, Short 9:16, fiche YouTube, assets (y compris les fonds vidéo).
- ✅ **Refonte de l'interface** (7 décembre 2026) : couleurs du logo de l'église, barre latérale (menu repliable sur téléphone), accueil avec compteurs et cartes de vidéos (vignette du modèle, statut, avancement du parcours, prochaine action). Page de la vidéo en étapes, chacune avec son résumé et son état ; elle s'ouvre sur la première étape à faire, et chaque formulaire ramène à son étape. Encart « Prochaine action » et historique sur le côté.
- ✅ **Page de suivi du rendu** : anneau d'avancement (lu dans ffmpeg avec `-progress`), étape en cours (mesure du volume, réglage du volume, encodage), temps écoulé et restant, mise à jour toutes les 2 s ; prévient si aucun worker ne prend le rendu. À la fin, la vidéo s'y lit directement.
- ✅ **Dépôt de rushes séparé** (« Déposer des rushes ») ; chaque page de dépôt n'accepte que ses formats et renvoie vers l'autre en cas d'erreur.
- ✅ **Écran de montage** (étape « Rendu » → « Ouvrir le montage ») : moniteur qui prévisualise le résultat (intro, rushes ou fond du modèle, logo, bandeau, outro) et frise à deux pistes, image (vignettes des rushes, `processing/filmstrip.py`) et son (forme d'onde). Début, fin et passages retirés se règlent à la souris ; la lecture saute ce qui est retiré ; annuler/rétablir, zoom, raccourcis. Les passages retirés au milieu (`Video.cuts`, `productions/editing.py`) sont appliqués au rendu. Les vignettes des rushes déjà déposés se calculent à la première ouverture du montage. La saisie au clavier du début et de la fin reste disponible.
- ✅ **Thèmes clair et sombre, style logiciel de création** (gris neutres, accent orange, bleu des sélections, angles peu arrondis, icônes plus fines) : le thème suit l'ordinateur ou se choisit avec le bouton de la barre latérale (même réglage que l'admin). **Couleur principale réglable** par chacun (8 couleurs proposées ou une couleur libre) ; ses nuances sont calculées pour rester lisibles sur les deux thèmes. Réglages gardés dans le navigateur.
- ✅ **Audio de l'intro et de l'outro** : dans le modèle, un jingle ou une musique (assets « Jingle » ou « Musique de fond ») peut accompagner la vidéo d'intro et celle d'outro. Au rendu, il remplace leur son : coupé à leur durée, mis au volume cible du modèle, fondu d'une seconde à la fin. L'aperçu du modèle, l'étape « Rendu » et l'écran de montage le montrent (et le jouent).
- ✅ **Mode manuel au dépôt des rushes** : ni transcription ni regroupement, tous les fichiers forment une seule vidéo, « à valider » aussitôt. La fiche YouTube se remplit à la main ; une transcription collée permet à l'IA de rédiger titre, description et tags (pas de Shorts proposés sans transcription horodatée).
- ✅ **Statistiques** (Administration → « Statistiques », administrateurs) : sur une période au choix (ce mois-ci, 3 mois, 12 mois, depuis le début), vidéos créées et publiées par mois, durée des enregistrements déposés, délai médian entre dépôt et publication, taux de réussite des rendus, état des vidéos ; consommation de l'IA : dépense (coût renvoyé par OpenRouter), dépense du mois et projection, budget mensuel facultatif (`AI_MONTHLY_BUDGET`), dépense par mois et par tâche, détail par tâche (requêtes, tokens, audio transcrit), par modèle, vidéos qui ont coûté le plus, échecs. L'IA simulée n'est pas comptée.
- ✅ **Espace disque** (Administration → « Espace disque », administrateurs seulement) : disque du serveur (libre, occupé, alerte sous 10 Go ou 10 %, rappelée sur l'accueil) et place prise par dossier. Libération de place, toujours définitive et confirmée par une case à cocher : travail des vidéos publiées (fichiers déposés, vignettes, piste maîtresse ; la vidéo rendue et les Shorts restent), vidéos rendues et Shorts publiés depuis plus de 1, 3, 6 ou 12 mois, fichiers orphelins de plus d'un jour (rendus interrompus, anciens rendus), et vidéo par vidéo au choix. Une vidéo non publiée garde toujours ses fichiers ; la bibliothèque n'est jamais touchée. Chaque libération est notée (historique de la vidéo et liste « Dernières libérations ») ; les pages de la vidéo indiquent ce qui a été supprimé.
- ✅ **Réception depuis un canal Telegram** (16 décembre 2026, app `telegram_ingest`) : un bot administrateur du canal note chaque audio posté (fichier audio, note vocale, document audio), le télécharge par le serveur Bot API auto-hébergé (`telegram-bot-api` en mode `--local`, jusqu'à 2 Go), puis crée un dépôt analysé comme les autres quand rien n'est arrivé depuis le délai réglé (30 min par défaut). Réglages et suivi dans l'admin, action « Créer le dépôt maintenant », annonce facultative dans le canal, vérification par `telegram_listen --check`. Services Docker facultatifs (`COMPOSE_PROFILES=telegram`). Testé avec un faux serveur Bot API ; **reste à essayer sur le VPS avec un vrai canal**.
- ✅ Médias lus sous `runserver` même avec `MEDIA_USE_X_ACCEL=1` (Django n'en laisse l'envoi à nginx que si nginx est devant), avec lecture par plages (avancer dans une vidéo, Safari).

## Autre chantier : vidéos à thème en motion design

⬜ Au stade du brainstorm seulement : voir [BRAINSTORM-MOTION.md](BRAINSTORM-MOTION.md).

## Questions encore ouvertes

1. **Fichiers réels des deux téléphones** : utiles pour régler la détection des trous.
2. **Hébergeur** à choisir, dans l'enveloppe de 20 à 50 € par mois.
3. **Vrais services** : refaire le test de bout en bout avec faster-whisper et OpenRouter réels, sur de vrais enregistrements.

## Prochaines étapes suggérées

1. Détection des trous (fin de l'étape 0).
2. Premier rendu complet d'un vrai culte et de ses Shorts sur le serveur Docker : vérifier le bandeau de l'orateur, le titre et les sous-titres des Shorts (`drawtext`), et la durée du rendu.
3. Description propre à chaque Short (rédigée par l'IA).
4. Shorts créés à la main depuis l'écran de montage (sélection sur la frise → Short), utile surtout en mode manuel.
