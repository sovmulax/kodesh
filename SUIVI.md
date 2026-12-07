# Suivi du projet : fait et reste à faire

État au **6 décembre 2026**, d'après le découpage en versions du [BRAINSTORM](BRAINSTORM.md) (section 11).
À tenir à jour à chaque session.

Légende : ✅ fait · 🟡 en partie · ⬜ à faire · ❌ abandonné

## En bref

- **Le circuit humain est prêt** : dépôt, écoute, regroupement en vidéos, fiche YouTube rédigée par l'IA, Shorts proposés, approbation, publication. Tout est testé de bout en bout.
- **L'étape 0 est lancée** : l'ordre des audios se règle à la main (formes d'onde, glisser-déposer) et la piste maîtresse est construite au bon volume. La détection parole/musique est abandonnée.
- **Ce qui manque encore pour fabriquer la vidéo** : la détection des trous et le rendu MP4.
- Conséquence visible aujourd'hui : une vidéo reste « À valider », car le bouton « Lancer le rendu » n'existe pas encore.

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
| 🟡 | Coupe du début et de la fin | Saisie dans la fiche de la vidéo ; appliquée au rendu, qui reste à faire |
| 🟡 | Traitement audio parole/musique, −14 LUFS | Normalisation au volume cible du modèle faite (piste maîtresse) ; pas de traitement distinct parole/musique (abandonné) |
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

1. **Fichiers réels des deux téléphones** : utiles pour régler la détection des trous.
2. **Hébergeur** à choisir, dans l'enveloppe de 20 à 50 € par mois.
3. **Vrais services** : refaire le test de bout en bout avec faster-whisper et OpenRouter réels, sur de vrais enregistrements.

## Prochaines étapes suggérées

1. Détection des trous (fin de l'étape 0).
2. Rendu MP4 minimal (image fixe ou fond vidéo, logo, intro, outro, à partir de la piste maîtresse), pour que les vidéos puissent enfin passer « À approuver ».
3. Rendu vertical des Shorts avec sous-titres incrustés.
