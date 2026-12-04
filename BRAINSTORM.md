# Brainstorm : mini-app web de montage pour YouTube

> Document de travail. On le complète au fil de la discussion.
> Les décisions prises sont en [section 2](#2-ce-quon-a-décidé), les points encore ouverts en [section 12](#12-questions-encore-ouvertes).

---

## 1. Vision en une phrase

Une application web **légère** qui transforme des audios et des rushes vidéo en **vidéos YouTube prêtes à publier** (titre, description et assets de l'organisation compris), avec un **son de bonne qualité**.

### Principe directeur : un pipeline, pas un logiciel de montage

L'outil n'est **pas** un Premiere ou un DaVinci allégé, avec une timeline libre. C'est une **chaîne de production par lots** :

```
Déposer → Analyser → Valider → Rendre → Approuver → Exporter
```

L'équipe ne monte pas : elle **choisit un modèle**, **vérifie** ce que la machine propose et **valide**. Le seul geste de montage manuel est la **coupe du début et de la fin**.

**Hors périmètre** (pour rester simple) :
- timeline multipiste libre
- coupes au milieu, transitions et effets complexes, étalonnage
- publication automatique sur YouTube (la mise en ligne se fait à la main dans YouTube Studio)

---

## 2. Ce qu'on a décidé

| Sujet | Décision | Conséquence pour l'outil |
|-------|----------|--------------------------|
| Contenus | Prédications et enseignements, podcasts et émissions, musique et louange | Plusieurs profils audio, voir [section 5](#5-qualité-audio--la-priorité) |
| Vidéo type | Souvent un **culte complet**, musique et parole mêlées | Détection automatique parole/musique et traitement adapté à chaque passage |
| Volume | 5 à 20 fichiers audio par semaine | Un petit serveur suffit ; les traitements lourds tournent en tâche de fond |
| Sources | Enregistreur dédié et téléphone | Formats variés (WAV, MP3, M4A), qualité inégale |
| Double enregistrement | Le téléphone enregistre **souvent le même moment** en secours | Alignement des deux sources, choix de la meilleure, trous comblés par l'autre |
| Regroupement | Aujourd'hui, **il faut écouter** pour savoir | Le nom de fichier ne suffit pas : analyse du son lui-même |
| Nature des morceaux | Un **long enregistrement coupé** en plusieurs fichiers | Enchaînement sans blanc ; une phrase coupée net à la jonction est un indice très fort |
| Transfert | Copie directe **et** WhatsApp/Drive | Les dates sont parfois perdues : on ne peut pas compter uniquement sur elles |
| Visuel des vidéos audio | Image fixe **ou** forme d'onde animée | Choix par modèle |
| Rushes | Un fichier, ou plusieurs à assembler bout à bout | Même logique d'ordre que pour les audios |
| Extras | **Shorts** uniquement | Miniatures, chapitres et SRT ne sont pas demandés pour l'instant |
| Shorts | L'IA propose les extraits, l'humain valide, **sous-titres incrustés toujours** | Transcription horodatée au mot |
| IA | Mixte : transcription en local, rédaction via une API | Coût faible, fichiers audio jamais envoyés à l'extérieur |
| Langue | Français uniquement | La transcription en français est bien prise en charge |
| Coupe manuelle | Début et fin seulement | Pas de timeline de montage |
| Utilisateurs | Équipe avec **rôles** | Comptes, droits et circuit d'approbation |
| Hébergement | Serveur / VPS | Accessible par navigateur depuis n'importe où |
| Publication | **Export uniquement** | Pas d'API YouTube, donc pas de souci de quota ni de connexion au compte |
| Chaînes | Une seule | Une seule bibliothèque d'assets |

---

## 3. Les deux flux principaux

```mermaid
flowchart LR
    subgraph A[Flux A : audios vers vidéos]
        A1[Dépôt des audios<br/>enregistreur et téléphone] --> A2[Regroupement par événement]
        A2 --> A3[Ordre et alignement des sources]
        A3 --> A4[Validation humaine]
        A4 --> A5[Piste maîtresse<br/>meilleure source, trous comblés]
        A5 --> A6[Traitement audio<br/>parole et musique]
        A6 --> A7[Image fixe ou forme d'onde]
    end
    subgraph B[Flux B : rushes vidéo]
        B1[Dépôt d'un ou plusieurs rushes] --> B2[Assemblage, coupe début et fin]
        B2 --> B3[Intro, outro, logo, bandeaux]
    end
    A7 --> M[Titre et description proposés par l'IA]
    B3 --> M
    M --> S[Shorts proposés par l'IA]
    M --> AP[Approbation par le responsable]
    S --> AP
    AP --> E[Export : MP4 et fiche à copier]
    L[(Bibliothèque d'assets)] -.-> A7
    L -.-> B3
    L -.-> M
```

---

## 4. Le cœur du problème : regrouper, ordonner et aligner les audios

### Ce qu'on sait
- Les noms de fichiers ne disent rien d'utile : aujourd'hui, il faut écouter.
- Un enregistrement long est coupé en plusieurs fichiers, sans blanc entre eux.
- Deux appareils captent souvent **le même moment** : l'enregistreur (son principal) et le téléphone (secours).
- Les dates sont conservées quand on copie directement, souvent perdues via WhatsApp ou Drive.

### Étape 1 : séparer par appareil
La **signature technique** (format, fréquence d'échantillonnage, nombre de canaux, débit, style de nom comme `ZOOM0001` ou `Voice 003`) indique de quel appareil vient chaque fichier. C'est fiable et instantané.

### Étape 2 : ordonner les fichiers d'un même appareil
Plusieurs indices se cumulent dans un **score de confiance** :

| Indice | Ce qu'on regarde | Coût |
|--------|------------------|------|
| Numérotation de l'appareil | `ZOOM0001` avant `ZOOM0002` | Nul |
| Dates, si conservées | Début de B ≈ fin de A. Attention : la date de modification correspond souvent à la *fin* de l'enregistrement, donc début = date − durée | Nul |
| Continuité à la jonction | A s'arrête en plein son, B démarre en plein son, même bruit de fond, même niveau | Faible |
| Transcription des jonctions | Les 20 dernières secondes de A et les 20 premières de B forment une phrase continue. On ne transcrit que les bords : c'est rapide même sans carte graphique | Moyen |
| Position dans l'événement | Un fichier qui commence par du silence ou du brouhaha est sans doute le premier ; un fichier qui finit en plein son a forcément une suite | Faible |

### Étape 3 : aligner les appareils entre eux (la clé)
Quand le téléphone a enregistré le même moment, l'outil cherche **où chaque morceau de l'enregistreur se place dans l'enregistrement du téléphone**, en comparant les formes d'onde (corrélation). C'est le même principe que les outils qui synchronisent le son d'une caméra et celui d'un enregistreur.

Ce que ça apporte :
- les morceaux sont **ordonnés sans aucune date**, à la milliseconde près ;
- on voit les **trous** (enregistreur arrêté, carte pleine, batterie vide) ;
- on reconnaît que deux fichiers sont **le même moment** (un doublon) et pas une suite.

Le téléphone devient la « règle graduée » de l'événement, et inversement si c'est lui qui est découpé.

> **À vérifier sur vos fichiers :** le téléphone est souvent placé ailleurs dans la salle (autre distance, autre écho). L'alignement fonctionne en général malgré tout, mais c'est le premier point à tester dans le prototype.

### Étape 4 : construire la piste maîtresse
- **Source principale** : la meilleure qualité (souvent l'enregistreur), choisie automatiquement d'après des mesures (bruit, saturation, richesse du son) et modifiable à la main.
- **Trous comblés** par l'autre source, avec ajustement du niveau et du timbre et un fondu court, pour que le passage s'entende le moins possible. Ces passages sont signalés.
- **Trou sans aucune source** : signalé à l'équipe.
- Entre deux morceaux d'un même appareil : **ni blanc ni fondu**. Il faut décoder proprement les MP3 et M4A, qui ajoutent quelques millisecondes de silence au début et à la fin ; sinon on entend une micro-coupure à la jonction.

### Interface de validation
- Une **frise de contrôle** par événement (ce n'est pas une timeline de montage) : une ligne par appareil, les morceaux placés, les zones couvertes, les trous en rouge, la source retenue en surbrillance.
- Des corrections par glisser-déposer si l'outil s'est trompé.
- **« Écouter la jonction »** : 5 secondes avant et 5 secondes après chaque raccord, et chaque passage comblé par le téléphone.
- Un indicateur de confiance par groupe : vert (automatique), orange (à vérifier), rouge (fichier non placé).

---

## 5. Qualité audio : la priorité

Règle de base : tout le traitement se fait en WAV, sans perte, avec **un seul encodage avec perte** à la toute fin.

### Le défi du culte complet
Une même vidéo mélange de la **musique forte** (louange) et de la **parole plus faible** (prédication), parfois avec des passages venant du téléphone. Un traitement unique abîmerait l'un ou l'autre : une réduction de bruit sur la musique la dénature, et sans nivellement la prédication paraît trop faible.

### Chaîne de traitement proposée
1. Conversion en WAV 48 kHz, 24 bits (format de travail).
2. **Détection automatique parole/musique** : des outils existent, par exemple inaSpeechSegmenter de l'INA, conçu sur des contenus en français. Le résultat s'affiche en couleur sur la frise et reste corrigeable.
3. **Passages de parole** : filtre passe-haut vers 80 Hz, réduction de bruit douce (plus forte sur les passages venant du téléphone), nivellement de la voix.
4. **Passages de musique** : ni réduction de bruit ni nivellement agressif ; on respecte la dynamique.
5. **Équilibrage entre passages** : la prédication ne doit pas paraître beaucoup plus faible que la louange. Sinon l'auditeur monte le volume, puis sursaute quand la musique reprend. Les changements de gain se font en douceur aux transitions.
6. **Normalisation du volume en 2 passes** : cible **−14 LUFS** intégré et **−1 dBTP** en crête réelle. C'est la référence de YouTube.
7. Encodage final : **AAC-LC, 384 kb/s, 48 kHz, stéréo** (recommandation officielle de YouTube).

Des mesures avant/après sont affichées (LUFS, crêtes), avec une alerte si la source sature.

### Profils audio (choisis dans le modèle)
- **Culte complet** : parole et musique détectées automatiquement.
- **Prédication / enseignement** : traitement de la parole sur tout l'enregistrement.
- **Louange / musique** : traitement minimal et respect de la dynamique.
- **Podcast / émission** : parole à plusieurs voix, avec un nivellement qui égalise les intervenants.

---

## 6. Habillage visuel

### Vidéos longues issues d'un audio
- **Image fixe** : fond de l'organisation, titre, orateur, date, logo. Rendu très rapide.
- **Forme d'onde animée** : même base, avec une onde ou un spectre qui bouge au rythme du son.

### Rushes vidéo
- Assemblage bout à bout si la caméra a coupé l'enregistrement en plusieurs fichiers (même logique d'ordre qu'en [section 4](#4-le-cœur-du-problème--regrouper-ordonner-et-aligner-les-audios)).
- Coupe du début et de la fin.
- Intro et outro, logo en filigrane, bandeau nom et fonction de l'intervenant.
- Même chaîne de traitement audio que les audios.

### Shorts
- Format vertical 1080×1920, 3 minutes maximum (limite YouTube).
- **L'IA propose** des passages forts à partir de la transcription : une idée complète, un début et une fin propres. **L'équipe valide** et ajuste le début et la fin.
- **Sous-titres incrustés, toujours**, mot par mot, dans le style de l'organisation (police, couleurs, position).
- Short issu d'un audio : fond vertical, forme d'onde, sous-titres et logo.
- Short issu d'un rush : recadrage vertical (au centre ou sur une position choisie) et sous-titres.
- Un titre et une description propres à chaque Short, proposés par l'IA.

---

## 7. Bibliothèque d'assets et modèles

Une seule chaîne, donc **une seule bibliothèque**, gérée par l'administrateur.

**Types d'assets :**
- logos (PNG transparents, variantes claire et sombre) ;
- images de fond, horizontales et **verticales** (pour les Shorts) ;
- clips d'intro et d'outro ;
- jingles et musiques de fond ;
- polices, palette de couleurs, **style des sous-titres des Shorts** ;
- blocs de texte : pied de description (liens, réseaux sociaux, contacts, dons) ;
- listes : orateurs et intervenants (nom, fonction, photo), séries et thèmes.

**Le concept clé : le modèle (*template*).** Il combine des assets et des règles. Exemple :

> **Modèle « Culte du dimanche »**
> - Profil audio : culte complet (parole et musique détectées)
> - Visuel : forme d'onde sur `fond_dimanche.png`, logo en haut à droite
> - Titre : `{Titre} | {Orateur} | Culte du {Date}`
> - Description : `{Résumé IA}` et le bloc « Pied de description standard »
> - Shorts : fond `fond_vertical.png`, sous-titres au style « Shorts 2026 »
> - Aide-mémoire YouTube Studio : playlist « Cultes 2026 », visibilité publique

Une fois les modèles en place, produire une vidéo se résume à : **déposer, choisir le modèle, valider**.

---

## 8. Titre, description et export

| Élément | Source |
|---------|--------|
| **Titre** | proposé par l'IA à partir de la transcription, dans le cadre du gabarit du modèle |
| **Description** | résumé IA et pied de description de l'organisation |
| **Tags** | proposés par l'IA, plus les tags fixes du modèle |
| **Réglages YouTube** | aide-mémoire (playlist, visibilité, catégorie) à reporter dans YouTube Studio |

Tout reste **modifiable**, puis passe par l'approbation.

**Export** (pas de publication automatique) :
- le MP4 de chaque vidéo et de chaque Short ;
- une **fiche** par vidéo avec des boutons « copier le titre », « copier la description », « copier les tags » ;
- un téléchargement groupé (zip) pour les Shorts.

**Non retenus pour l'instant :** miniatures, chapitres, fichiers SRT, publication via l'API YouTube.
*Remarque : une fois la transcription en place, les SRT et les chapitres ne coûtent presque rien à ajouter.*

---

## 9. Équipe, rôles et validation

### Rôles proposés (à confirmer)
| Rôle | Peut… |
|------|-------|
| **Administrateur** | gérer les utilisateurs, la bibliothèque d'assets et les modèles |
| **Préparateur** | déposer, valider les groupes et l'ordre, couper début et fin, lancer les rendus, choisir les Shorts |
| **Responsable** | relire et modifier titres et descriptions, approuver ou renvoyer, télécharger, marquer comme publiée |

### Cycle de vie d'une vidéo
```
déposée → en analyse → groupes à valider → en rendu → à approuver → approuvée → publiée
                                                          ↘ renvoyée (retour au préparateur)
```
- Le statut « publiée » se coche à la main, éventuellement en collant le lien YouTube.
- Un historique garde la trace de qui a fait quoi.

---

## 10. Architecture technique

**Choix retenu :** un petit serveur auto-hébergé (VPS) et une interface web.

### Pile technique envisagée
- **Backend :** Python (FastAPI), l'écosystème audio et IA y est le meilleur.
- **Moteur de rendu :** ffmpeg natif, piloté par des gabarits de commandes générés depuis les modèles.
- **Alignement des sources :** corrélation des formes d'onde (numpy, scipy).
- **Détection parole/musique :** inaSpeechSegmenter ou équivalent.
- **Transcription locale :** faster-whisper, avec horodatage au mot (indispensable pour les sous-titres des Shorts).
- **Rédaction :** API d'un LLM pour les titres, les descriptions et le choix des extraits de Shorts. Seul du texte est envoyé, jamais l'audio.
- **Sous-titres incrustés :** format ASS rendu par ffmpeg.
- **File de tâches :** simple au départ (SQLite et un worker).
- **Frontend :** application monopage légère (Svelte ou Vue). La frise de contrôle est le seul composant un peu riche.
- **Déploiement :** `docker compose up`.

### Dimensionnement (ordre de grandeur, à mesurer)
- **Serveur :** 4 à 8 vCPU et 8 à 16 Go de RAM suffisent pour 5 à 20 fichiers par semaine, sans carte graphique.
- **Transcription sur CPU** : c'est l'étape la plus lente. Selon le modèle, compter de quelques dizaines de minutes jusqu'à environ la durée de l'audio. C'est acceptable en tâche de fond ; si c'est trop lent, on prend un modèle plus léger ou on transcrit via une API.
- **Stockage :** 1 heure d'audio de travail en WAV pèse environ 1 Go. Prévoir 100 à 200 Go, avec purge automatique des fichiers intermédiaires après l'export.

### Modèle de données (esquisse)
```
Organisation ─┬─ Utilisateur (rôle)
              ├─ Asset (type, fichier, tags, défaut ?)
              ├─ Modèle (assets, profil audio, style visuel, gabarits de texte)
              ├─ Intervenant (nom, fonction, photo)
              └─ Lot (un dépôt de fichiers)
                    ├─ Fichier source (appareil détecté, date, durée, signature)
                    └─ Vidéo (modèle, statut, titre, description)
                          ├─ Segment (fichier, position sur la frise, début/fin, principal ou secours)
                          ├─ Zone audio (parole ou musique)
                          └─ Short (début, fin, titre, description, statut)
```

---

## 11. Découpage en versions (à discuter)

### Étape 0 : preuve de concept sur vos vrais fichiers (sans interface)
Le risque du projet est dans l'**analyse audio**, pas dans l'interface. Avant de construire quoi que ce soit, un script teste sur 2 ou 3 vrais événements :
- [ ] la séparation par appareil et l'ordre sans dates ;
- [ ] l'alignement enregistreur/téléphone ;
- [ ] la détection parole/musique ;
- [ ] la chaîne audio complète, en écoutant le résultat avant/après.

### V0 : audios vers vidéos (le cœur)
- [ ] Comptes, 3 rôles et circuit d'approbation
- [ ] Bibliothèque d'assets et modèles
- [ ] Dépôt multiple (WAV, MP3, M4A)
- [ ] Regroupement, ordre et alignement des sources
- [ ] Piste maîtresse : meilleure source et trous comblés
- [ ] Frise de contrôle, « écouter la jonction »
- [ ] Coupe du début et de la fin
- [ ] Traitement audio parole/musique, −14 LUFS
- [ ] Image fixe et forme d'onde
- [ ] Titre et description par gabarits (modifiables)
- [ ] Export MP4 et fiche à copier

### V1 : IA et rushes
- [ ] Transcription locale en français
- [ ] Titres, descriptions et tags rédigés par l'IA
- [ ] Ordre renforcé par la transcription des jonctions
- [ ] Rushes : assemblage, intro, outro, logo, bandeaux

### V2 : Shorts
- [ ] Extraits proposés par l'IA, validés par l'équipe
- [ ] Rendu vertical avec sous-titres incrustés mot par mot
- [ ] Titre et description propres à chaque Short

### Plus tard, si besoin
SRT, chapitres, miniatures, publication via l'API YouTube.

---

## 12. Questions encore ouvertes

1. **Des fichiers réels** : quelques noms de fichiers de l'enregistreur et du téléphone, leurs formats et la durée typique d'un enregistrement complet. Idéalement, **les fichiers d'un ou deux vrais événements** pour le prototype.
2. **Les appareils** : quel modèle d'enregistreur et quel téléphone ? Où sont-ils placés dans la salle ? L'enregistreur est-il branché sur la table de mixage ?
3. **Les rôles** proposés en [section 9](#9-équipe-rôles-et-validation) correspondent-ils à votre organisation ?
4. **Les assets existants** : avez-vous déjà un logo, une intro, une outro, une charte graphique, ou faut-il les créer ?
5. **Les rushes** : quelle caméra, quelle résolution ? Un export en 1080p suffit-il ?
6. **Les Shorts** : combien par vidéo longue, de quelle durée ?
7. **Le délai** : entre le dépôt et l'export, qu'est-ce qui est acceptable (le soir même, le lendemain) ? Cela dimensionne le serveur.
8. **Le budget mensuel** acceptable (serveur et API IA) ?

---

## 13. Notes de discussion

- **04/12/2026, session 1** : réponses aux questions de cadrage, reportées en section 2. Les nouveautés majeures sont le double enregistrement enregistreur/téléphone (section 4, étape 3) et les cultes complets qui mêlent musique et parole (section 5).
