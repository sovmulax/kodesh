# Brainstorm : mini-app web de montage pour YouTube

> Document de travail. On le complète au fil de la discussion.
> Les blocs **À trancher** et la section [Questions ouvertes](#9-questions-ouvertes) servent de support à nos échanges.

---

## 1. Vision en une phrase

Une application web **légère** qui transforme des audios et des rushes vidéo en **vidéos YouTube prêtes à publier** (titre, description et assets de l'organisation compris), avec un **son de bonne qualité**.

### Principe directeur : un pipeline, pas un logiciel de montage

L'outil n'est **pas** un Premiere ou un DaVinci allégé, avec une timeline libre. C'est une **chaîne de production par lots** :

```
Déposer → Analyser → Valider → Rendre → Publier
```

L'utilisateur ne monte pas : il **choisit un modèle**, **vérifie** ce que la machine propose et **valide**. C'est ce choix qui garde l'outil léger.

**Hors périmètre** (pour rester simple) :
- timeline multipiste libre
- transitions et effets complexes, étalonnage
- montage image par image

> **À trancher :** est-on d'accord sur ce principe ? Y a-t-il un cas où tu auras vraiment besoin de couper ou réarranger à la main ?

---

## 2. Les deux flux principaux

```mermaid
flowchart LR
    subgraph A[Flux A : audios vers vidéos]
        A1[Dépôt de N audios] --> A2[Regroupement et ordre automatiques]
        A2 --> A3[Validation humaine des groupes]
        A3 --> A4[Fusion et traitement audio]
        A4 --> A5[Habillage visuel par modèle]
    end
    subgraph B[Flux B : rushes vidéo]
        B1[Dépôt d'un rush] --> B2[Choix du modèle]
        B2 --> B3[Coupe début/fin, traitement audio]
        B3 --> B4[Intro, outro, logo, bandeaux]
    end
    A5 --> M[Titre, description, chapitres, miniature]
    B4 --> M
    M --> R[Rendu MP4 optimisé YouTube]
    R --> P[Export ou mise en ligne YouTube]
    L[(Bibliothèque d'assets de l'organisation)] -.-> A5
    L -.-> B4
    L -.-> M
```

### Flux A : audios vers vidéos (le cœur du besoin)
1. Je dépose plusieurs fichiers audio d'un coup (par glisser-déposer ou en sélectionnant un dossier).
2. L'outil **détecte quels fichiers vont ensemble** et **dans quel ordre**.
3. Je valide ou corrige les groupes.
4. Pour chaque groupe, l'outil produit **une vidéo** : audio fusionné et traité, habillage visuel, titre et description.
5. En sortie, j'ai une liste de vidéos prêtes à publier.

### Flux B : rushes vidéo plus assets
1. Je dépose un rush (ou plusieurs ?).
2. Je choisis un modèle (par ex. « Enseignement », « Annonce », « Live »).
3. L'outil ajoute l'intro, l'outro, le logo, les bandeaux nom/titre et les sous-titres, puis nettoie et normalise le son.
4. Titre, description, rendu.

---

## 3. Le problème difficile : regrouper et ordonner les audios

C'est la fonction la plus « intelligente » de l'outil et celle qui fait gagner le plus de temps. Proposition : une **cascade d'indices**, chacun ajoutant au **score de confiance** que deux fichiers vont ensemble.

| # | Indice | Exemple | Coût | Fiabilité |
|---|--------|---------|------|-----------|
| 1 | **Nom de fichier** | `Culte_partie1.mp3`, `pt2`, `_01`/`_02`, préfixe commun | Très faible | Bonne si les noms sont rigoureux |
| 2 | **Schémas des enregistreurs** | `ZOOM0001.WAV` puis sa suite, `REC_001`, `Voice 003` | Très faible | Très bonne pour un même appareil |
| 3 | **Horodatage** | fin de A ≈ début de B (écart < X min). Attention : la date de modification correspond souvent à la *fin* de l'enregistrement, donc début = date de modification − durée | Faible | Bonne si les dates sont conservées |
| 4 | **Tags ID3 et métadonnées** | album, numéro de piste, titre | Faible | Variable |
| 5 | **Signature technique** | même fréquence d'échantillonnage, même nombre de canaux, même débit : même appareil | Faible | Indice d'appui |
| 6 | **Continuité acoustique** | même bruit de fond, même niveau, phrase coupée net à la jonction | Moyen | Bonne |
| 7 | **Même voix** | empreinte du locuteur (*speaker embedding*) | Moyen | Bonne pour séparer des orateurs |
| 8 | **Transcription et IA** | la fin de A et le début de B forment une phrase continue ; même sujet ; un LLM juge « B est la suite de A » | Élevé | Très bonne |

**Logique proposée :**
- confiance haute : groupe créé automatiquement (mais toujours visible) ;
- confiance moyenne : groupe **proposé**, à confirmer ;
- confiance faible : fichier laissé seul.

**Interface de validation** (indispensable) :
- des colonnes « Vidéo 1 », « Vidéo 2 »… avec les fichiers en cartes, à déplacer par glisser-déposer ;
- un bouton **« Écouter la jonction »** qui lit les 5 dernières secondes de A puis les 5 premières de B. On vérifie l'ordre en 10 secondes sans tout réécouter ;
- la détection des **doublons** (même fichier déposé deux fois).

**Fusion :**
- les fichiers coupés par l'enregistreur s'enchaînent **sans fondu** (aucun blanc) ;
- les enregistrements distincts reçoivent un **court fondu** ou un silence ;
- les silences de début et de fin sont coupés automatiquement (avec un seuil réglable).

> **À trancher :** pour le MVP, on commence par les indices 1 à 5 (rapides, sans IA) et on ajoute 6 à 8 ensuite ? Il me faut **des exemples réels de noms de fichiers** pour calibrer.

---

## 4. Qualité audio : la priorité

Objectif : **un seul encodage avec perte** à la toute fin. Tout le traitement intermédiaire se fait en WAV, sans perte.

### Chaîne de traitement proposée (configurable par modèle)
1. Conversion en WAV 48 kHz, 24 bits (format de travail).
2. Filtre passe-haut vers 80 Hz pour supprimer les grondements et les bruits de manipulation (option).
3. **Réduction de bruit** (option, plus ou moins forte) avec RNNoise ou DeepFilterNet.
4. Légère compression ou nivellement de la voix pour lisser les écarts entre parties.
5. **Normalisation du volume (loudness) en 2 passes** : cible **−14 LUFS** intégré et **−1 dBTP** en crête réelle (true peak). C'est la référence de normalisation de YouTube : une vidéo trop forte est baissée, une vidéo trop faible paraît faible.
6. Encodage final : **AAC-LC, 384 kb/s, 48 kHz, stéréo** (recommandation officielle de YouTube).

### Bonus « son de qualité »
- **Synchronisation d'un son externe** (flux B) : si la caméra capte mal le son mais qu'un enregistreur ou la table de mixage a un bon son, l'outil aligne automatiquement le bon son sur la vidéo par corrélation des formes d'onde.
- **Mesure avant/après** affichée : LUFS, crêtes, détection de saturation (clipping). Un indicateur rouge si l'audio source sature.

> **À trancher :** la réduction de bruit est-elle activée par défaut ou au cas par cas ? Les sources sont-elles plutôt propres (table de mixage) ou bruitées (téléphone dans la salle) ?

---

## 5. Habillage visuel

### Pour les vidéos issues d'audio (flux A)
Plusieurs styles possibles, chacun défini dans un **modèle** :

| Style | Description | Coût de rendu |
|-------|-------------|---------------|
| Image fixe | fond de l'organisation, titre, orateur, date, logo | Très rapide (encodage optimisé pour image fixe) |
| Forme d'onde animée | image fixe avec une onde ou un spectre qui bouge | Moyen |
| Sous-titres dynamiques | texte transcrit affiché en direct | Moyen (demande la transcription) |
| Diaporama | plusieurs images qui défilent | Moyen |

### Pour les rushes (flux B)
- intro et outro (clips vidéo de l'organisation) ;
- logo en filigrane (position et opacité réglables) ;
- **bandeau** nom et fonction de l'intervenant (*lower third*) à un moment choisi ;
- sous-titres incrustés ou fichier SRT séparé (meilleur pour le référencement) ;
- coupe du début et de la fin (le seul « montage » manuel autorisé ?).

---

## 6. Bibliothèque d'assets de l'organisation

Un espace central où l'organisation charge **une fois** ses éléments, réutilisés automatiquement ensuite.

**Types d'assets :**
- logos (PNG transparents, variantes claire et sombre) ;
- images de fond et modèles de miniature ;
- clips d'intro et d'outro ;
- jingles et musiques de fond ;
- polices et palette de couleurs (charte graphique) ;
- **blocs de texte** : pied de description (liens, réseaux sociaux, contacts, dons), mentions légales ;
- listes : orateurs ou intervenants (nom, fonction, photo), séries ou thèmes, playlists.

**Le concept clé : le modèle (*template*)**

Un modèle combine des assets et des règles. Exemple :

> **Modèle « Prédication du dimanche »**
> - Fond : `fond_dimanche.png` · Logo en haut à droite · Style : forme d'onde
> - Intro : `intro_2026.mp4` · Outro : `outro_abonnez-vous.mp4`
> - Audio : réduction de bruit douce, −14 LUFS
> - Titre : `{Série} – {Titre} | {Orateur}`
> - Description : `{Résumé}` + `{Chapitres}` + bloc « Pied de description standard »
> - Playlist : « Prédications 2026 » · Visibilité : non répertoriée

Une fois les modèles en place, produire une vidéo se résume à : **déposer, choisir le modèle, valider**.

> **À trancher :** une seule organisation (une chaîne) ou plusieurs (multi-organisation, multi-chaîne) ?

---

## 7. Titre, description et métadonnées

Pour chaque vidéo produite :

| Champ | Source possible |
|-------|-----------------|
| **Titre** | gabarit du modèle et variables saisies, ou proposé par l'IA à partir de la transcription |
| **Description** | résumé IA, chapitres et pied de description de l'organisation |
| **Chapitres** | horodatages générés depuis la transcription. Règles YouTube : premier chapitre à 0:00, au moins 3 chapitres, 10 s minimum chacun |
| **Tags et mots-clés** | IA et tags fixes du modèle |
| **Miniature** | modèle de miniature, titre et photo de l'orateur (1280×720) |
| **Sous-titres** | fichier SRT issu de la transcription (accessibilité et référencement) |
| **Réglages YouTube** | playlist, catégorie, langue, visibilité, date de publication programmée |

**Toujours modifiable à la main avant export** : l'IA propose, l'humain décide.

> **À trancher :** sans IA au départ (gabarits et saisie manuelle), ou avec transcription et IA dès le MVP ?

---

## 8. Architecture technique (pistes)

### Trois options

| | A. Tout dans le navigateur | B. Serveur léger auto-hébergé | C. App locale (interface web servie sur le PC) |
|---|---|---|---|
| Moteur | ffmpeg.wasm | ffmpeg natif et workers | ffmpeg natif |
| Fichiers longs (1 h et plus) | Problématique (limites mémoire, 10 à 20 fois plus lent) | OK | OK |
| Transcription locale | Difficile | OK (GPU si disponible) | Dépend du PC |
| Accès à plusieurs | Oui | **Oui** | Non |
| Installation | Aucune | Docker sur un VPS ou un mini-PC | Installer sur chaque poste |
| Confidentialité | Excellente | Bonne (chez soi) | Excellente |

**Recommandation initiale : option B**, un petit serveur auto-hébergé.

### Pile technique envisagée
- **Backend :** Python (FastAPI), l'écosystème audio et IA y est le meilleur : ffmpeg, librosa, faster-whisper, pyannote.
- **Moteur de rendu :** ffmpeg natif, piloté par des gabarits de commandes générés depuis les modèles.
- **File de tâches :** simple au départ (SQLite et un worker), puis Redis et RQ si besoin.
- **Stockage :** disque local (ou compatible S3), avec purge automatique des fichiers intermédiaires.
- **Frontend :** application monopage légère (Svelte ou Vue), ou rendu serveur avec HTMX pour rester ultra simple.
- **Transcription :** faster-whisper en local, ou API externe (plus rapide, mais coût et confidentialité à peser).
- **Rédaction IA (titres, résumés, chapitres) :** API d'un LLM, avec repli sur les gabarits si indisponible.
- **YouTube :** YouTube Data API v3 (OAuth). Attention au **quota** : par défaut 10 000 unités par jour, et le calculateur officiel compte 1 600 unités par mise en ligne, soit **environ 6 vidéos par jour** sans demande d'augmentation. Une page Google plus récente parle d'un quota séparé pour les mises en ligne : **à vérifier** avant de s'engager.
- **Déploiement :** `docker compose up`, un seul conteneur applicatif et un worker.

### Modèle de données (première esquisse)
```
Organisation ─┬─ Asset (type, fichier, tags, défaut?)
              ├─ Modèle (assets + règles audio + gabarits texte + réglages YT)
              ├─ Intervenant (nom, fonction, photo)
              └─ Lot (dépôt d'un ensemble de fichiers)
                    └─ Vidéo (modèle, statut, métadonnées)
                          └─ Segment (fichier source, ordre, début/fin)
```

### Statuts d'une vidéo
`brouillon → en analyse → à valider → en rendu → prête → publiée` (et `erreur`)

---

## 9. Questions ouvertes

### Usage et contenu
1. **Quel type de contenu ?** (prédications, enseignements, podcasts, musique, réunions…) Dans quelle(s) langue(s) ?
2. **Quel volume ?** Combien d'audios et de vidéos par semaine ? Quelle durée moyenne ?
3. **D'où viennent les audios ?** (enregistreur Zoom ou Tascam, téléphone, table de mixage, WhatsApp…) Peux-tu partager **quelques vrais noms de fichiers** ?
4. Aujourd'hui, **comment un humain sait-il** que deux audios vont ensemble ? (c'est ce qu'on doit automatiser)
5. Pour les rushes : un seul fichier par vidéo, ou plusieurs à assembler ? Le son vient-il de la caméra ou d'une source séparée ?

### Rendu
6. Quel **style visuel** pour les vidéos issues d'audio ? (image fixe, forme d'onde, sous-titres…)
7. Besoin de **Shorts** ou de format vertical (extraits courts) ?
8. Faut-il générer des **miniatures** ?

### Organisation et technique
9. **Qui utilise l'outil ?** Une personne ou une équipe ? Quel niveau technique ?
10. **Où l'héberger ?** Sur un PC de l'organisation, un serveur, dans le cloud ?
11. **Mise en ligne YouTube directe** ou simple export de fichiers (vidéo et métadonnées en texte) ?
12. **Budget IA :** tout en local (gratuit mais plus lent) ou API payantes (rapide, quelques centimes par vidéo) ?
13. Une ou plusieurs **chaînes YouTube** ou organisations ?

---

## 10. Proposition de découpage (à discuter)

### V0 : MVP « audios vers vidéos »
- [ ] Dépôt multiple d'audios
- [ ] Regroupement et ordre par nom de fichier et métadonnées (indices 1 à 5)
- [ ] Écran de validation des groupes avec « écouter la jonction »
- [ ] Fusion, nettoyage audio et normalisation −14 LUFS
- [ ] Vidéo « image fixe » à partir d'un modèle
- [ ] Bibliothèque d'assets minimale (fonds, logos, pied de description)
- [ ] Titre et description par gabarits, modifiables
- [ ] Export MP4 et fichier texte des métadonnées

### V1 : intelligence et rushes
- [ ] Transcription, puis titre, description, chapitres et SRT générés par IA
- [ ] Regroupement avancé (continuité acoustique, voix, IA)
- [ ] Flux B : rushes avec intro, outro, logo et bandeaux
- [ ] Styles visuels supplémentaires (forme d'onde, sous-titres)
- [ ] Modèles complets

### V2 : publication et confort
- [ ] Mise en ligne directe sur YouTube (programmation, playlists, miniatures)
- [ ] Synchronisation automatique d'un son externe sur un rush
- [ ] Génération de miniatures
- [ ] Extraits courts (Shorts)
- [ ] Multi-utilisateurs avec rôles

---

## 11. Notes de discussion

*(à remplir au fil des échanges)*

-
