# Suivi du projet : fait et reste à faire

État au **6 décembre 2026**, d'après le découpage en versions du [BRAINSTORM](BRAINSTORM.md) (section 11).
À tenir à jour à chaque session.

Légende : ✅ fait · 🟡 en partie · ⬜ à faire

## En bref

- **Le circuit humain est prêt** : dépôt, écoute, regroupement en vidéos, fiche YouTube rédigée par l'IA, Shorts proposés, approbation, publication. Tout est testé de bout en bout.
- **Ce qui manque, c'est la fabrication de la vidéo** : alignement des téléphones, trous, piste maîtresse, traitement du son, rendu MP4. Tout cela dépend de l'**étape 0**, qui attend de vrais enregistrements des deux téléphones.
- Conséquence visible aujourd'hui : une vidéo reste « À valider », car le bouton « Lancer le rendu » n'existe pas encore.

## Étape 0 : preuve de concept sur de vrais fichiers

Bloquée tant que les fichiers d'un ou deux vrais cultes, enregistrés par **les deux téléphones**, ne sont pas disponibles.

| | Tâche | État |
|---|---|---|
| ⬜ | Alignement des deux téléphones (le point le plus important) | Pas commencé |
| ⬜ | Détection des trous et de leur couverture | Pas commencé (les cartes « trou » existent, mais rien ne crée de trou) |
| ⬜ | Détection parole/musique et choix de la meilleure source | Une estimation de la part de parole existe par fichier, rien de plus |
| ⬜ | Chaîne audio complète, écoutée avant/après | Pas commencé |
| 🟡 | Vitesse de la transcription sur un CPU de VPS | faster-whisper fonctionne ; vitesse jamais mesurée sur un vrai VPS. La transcription rapide par OpenRouter contourne le problème si besoin |

## V0 : audios vers vidéos (le cœur)

| | Tâche | État |
|---|---|---|
| ✅ | Comptes, 2 rôles, approbation par l'administrateur | Groupes « Administrateur » et « Membre », permission d'approuver, circuit complet (à valider → à approuver → approuvée → publiée, renvoi pour corrections) |
| ✅ | Bibliothèque d'assets et modèles dans l'admin | Logo, fonds, intro, outro, jingles, musiques, polices, blocs de texte ; modèles avec profil audio, style visuel, gabarits, réglages des Shorts. **Nouveau** : liste des modèles et aperçu visuel (page « Modèles », et depuis chaque vidéo) |
| ✅ | Dépôt multiple | M4A, MP3, WAV, AAC, OGG, Opus, FLAC, AMR, 3GP ; journal en direct pendant l'analyse |
| 🟡 | Alignement des deux téléphones, ordre, séparation par culte | **Séparation par culte faite** : un dépôt peut donner plusieurs vidéos, regroupées d'après les dates, les transcriptions puis l'IA, et corrigeables à la main. Ordre : d'après les dates et les noms de fichiers. **Alignement : à faire** (étape 0) |
| 🟡 | Cartes « trou » : écouter, puis combler ou couper | Cartes et décisions faites ; détection des trous et écoute du passage à faire |
| ⬜ | Piste maîtresse : meilleure source par passage | Étape 0 |
| ⬜ | Frise de contrôle, « écouter le raccord » | Étape 0 |
| 🟡 | Coupe du début et de la fin | Saisie dans la fiche de la vidéo ; appliquée au rendu, qui reste à faire |
| ⬜ | Traitement audio parole/musique, −14 LUFS | Réglages dans le modèle (volume cible, crête) ; traitement à faire |
| 🟡 | Image fixe et forme d'onde | Choix dans le modèle et aperçu visuel ; rendu à faire |
| ✅ | Titre et description par gabarits (modifiables) | Gabarit de titre `{titre} \| {orateur} \| Culte du {date}`, pied de description, tags fixes |
| 🟡 | Export MP4 et fiche à copier | Aide-mémoire YouTube Studio (playlist, visibilité) et téléchargement de la vidéo approuvée ; le rendu MP4 lui-même est à faire |

## V1 : IA et rushes

| | Tâche | État |
|---|---|---|
| ✅ | Transcription en français | Locale (faster-whisper) ou rapide par OpenRouter, au choix à chaque dépôt ; thème annoncé, références bibliques, mots-clés et orateur retrouvés automatiquement |
| ✅ | Titres, descriptions et tags par l'IA via OpenRouter | Modèles et consignes réglables dans l'admin, modèles de secours, suivi de la consommation, IA simulée pour le développement. **Nouveau** : relance d'une tâche en échec depuis l'historique |
| ⬜ | Rushes 1080p : assemblage, intro, outro, logo, bandeaux | Pas commencé |

## V2 : Shorts

| | Tâche | État |
|---|---|---|
| ✅ | Extraits proposés par l'IA, validés par l'équipe | 3 à 5 extraits de 30 à 60 s (réglables), à retenir ou écarter |
| 🟡 | Correction du texte, puis rendu vertical avec sous-titres incrustés | Correction du texte faite ; rendu vertical à faire |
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
- ✅ Configuration par fichier `.env` avec django-environ.
- ✅ Test de bout en bout (`e2e/`) : un culte et une étude biblique fabriqués passent du dépôt à la publication.
- ✅ Regroupement des fichiers en vidéos (tâche d'IA « Regroupement des audios en vidéos », réglable dans l'admin) et déplacement d'un fichier vers une autre vidéo depuis la page du dépôt.
- ✅ Aperçu visuel des modèles : déroulé intro → culte → outro, écran 16:9, Short 9:16, fiche YouTube, assets (y compris les fonds vidéo).

## Autre chantier : vidéos à thème en motion design

⬜ Au stade du brainstorm seulement : voir [BRAINSTORM-MOTION.md](BRAINSTORM-MOTION.md).

## Questions encore ouvertes

1. **Fichiers réels des deux téléphones** pour l'étape 0 : c'est ce qui débloque presque tout ce qui reste.
2. **Hébergeur** à choisir, dans l'enveloppe de 20 à 50 € par mois.
3. **Vrais services** : refaire le test de bout en bout avec faster-whisper et OpenRouter réels, sur de vrais enregistrements.

## Prochaines étapes suggérées

1. Récupérer de vrais enregistrements des deux téléphones et lancer l'étape 0 (alignement d'abord).
2. Rendu MP4 minimal (image fixe ou fond vidéo, logo, intro, outro, son normalisé), pour que les vidéos puissent enfin passer « À approuver ».
3. Rendu vertical des Shorts avec sous-titres incrustés.
