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

L'équipe ne monte pas : elle **choisit un modèle**, **vérifie** ce que la machine propose et **valide**. Les seuls gestes manuels sont la **coupe du début et de la fin** et la décision de **combler ou non un trou**.

**Hors périmètre** (pour rester simple) :
- timeline multipiste libre
- coupes au milieu, transitions et effets complexes, étalonnage
- publication automatique sur YouTube (la mise en ligne se fait à la main dans YouTube Studio)

---

## 2. Ce qu'on a décidé

### Contenus et sources
| Sujet | Décision | Conséquence pour l'outil |
|-------|----------|--------------------------|
| Contenus | Prédications et enseignements, podcasts et émissions, musique et louange | Plusieurs profils audio, voir [section 5](#5-qualité-audio--la-priorité) |
| Vidéo type | Souvent un **culte complet** de **2 à 3 h**, musique et parole mêlées | Détection parole/musique ; fichiers de travail volumineux |
| Volume | 5 à 20 fichiers audio par semaine | Un petit serveur suffit |
| Sources | **Deux téléphones** : un **posé dans la salle** (principal) et un **près de l'orateur** (secours) | Deux prises de son différentes à aligner et à combiner |
| Double enregistrement | Les deux téléphones captent **souvent le même moment** | Choix de la meilleure source par passage, trous comblés par l'autre |
| Noms de fichiers | Tous les styles : `Voice 001.m4a`, `20261201_093512.m4a`, `AUD-20261201-WA0003`, renommés à la main | Le nom aide parfois, mais on ne peut jamais compter dessus |
| Regroupement | Aujourd'hui, **il faut écouter** pour savoir | Analyse du son lui-même |
| Coupures | Quelqu'un **arrête puis relance** l'enregistrement | Il y a un **vrai trou** entre deux fichiers |
| Raison des arrêts | **Les deux** : parfois pour sauter un passage à ne pas publier, parfois par accident | Par défaut, l'outil **demande toujours** : une carte « Combler / Laisser couper » par trou |
| Transfert | Copie directe **et** WhatsApp/Drive | Les dates sont parfois perdues |

### Rendu
| Sujet | Décision | Conséquence pour l'outil |
|-------|----------|--------------------------|
| Visuel des vidéos audio | Image fixe **ou** forme d'onde animée | Choix par modèle |
| Rushes | Un fichier, ou plusieurs à assembler, filmés en **1080p** | Export en 1080p |
| Extras | **Shorts** uniquement | Miniatures, chapitres et SRT ne sont pas demandés pour l'instant |
| Shorts | L'IA propose **3 à 5 extraits de 30 à 60 s** par culte, l'humain valide, **sous-titres incrustés toujours** | Transcription horodatée au mot |
| Coupe manuelle | Début et fin seulement | Pas de timeline de montage |
| Langue | Français uniquement | |

### Organisation et technique
| Sujet | Décision | Conséquence pour l'outil |
|-------|----------|--------------------------|
| Rôles | **2 rôles** : Administrateur et Membre | Voir [section 9](#9-équipe-rôles-et-validation) |
| Approbation | **L'administrateur approuve** avant l'export | Circuit de validation |
| Assets | Logo, intro/outro vidéo et charte graphique **existent déjà** | On commence par les importer dans la bibliothèque |
| Chaînes | Une seule | Une seule bibliothèque |
| Framework | **Django** | Admin Django pour le back-office, templates et HTMX pour l'interface |
| Hébergement | Serveur / VPS | Accessible par navigateur depuis n'importe où |
| Publication | **Export uniquement** | Pas d'API YouTube, donc pas de quota ni de connexion au compte |
| Délai | **Quelques heures** entre le dépôt et l'export | Ordre des tâches optimisé, voir [section 10](#10-architecture-technique) |
| IA | Transcription **en local avec un modèle léger** ; rédaction via **OpenRouter** | Transcription gratuite ; choix libre du modèle de rédaction, changeable sans toucher au code |
| Budget | **~20 à 50 €/mois validé** | Détail en [section 10](#estimation-du-budget-mensuel) |

---

## 3. Les deux flux principaux

```mermaid
flowchart LR
    subgraph A[Flux A : audios vers vidéos]
        A1[Dépôt des audios<br/>téléphone salle et téléphone pupitre] --> A2[Regroupement par culte]
        A2 --> A3[Alignement des deux téléphones]
        A3 --> A4[Validation : ordre et trous à combler]
        A4 --> A5[Piste maîtresse<br/>meilleure source par passage]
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
    M --> AP[Approbation par l'administrateur]
    S --> AP
    AP --> E[Export : MP4 et fiche à copier]
    L[(Bibliothèque d'assets)] -.-> A7
    L -.-> B3
    L -.-> M
```

---

## 4. Le cœur du problème : regrouper, ordonner et aligner les audios

### Ce qu'on sait
- Deux téléphones enregistrent souvent le même culte : le **téléphone de salle** (principal) et le **téléphone pupitre** (près de l'orateur, en secours).
- Chaque téléphone peut produire **plusieurs fichiers**, parce que quelqu'un arrête puis relance l'enregistrement. **Entre deux fichiers, il manque donc un passage.**
- Ce passage manquant est parfois **voulu** (annonces, offrande, moment privé) et parfois **accidentel**.
- Les noms de fichiers et les dates aident quand ils existent, mais ne sont jamais garantis.

### Étape 1 : lire tous les indices gratuits
| Indice | Ce qu'il apporte |
|--------|------------------|
| `20261201_093512.m4a` | La date et l'**heure de début** de l'enregistrement, si le fichier n'a pas été renommé |
| `Voice 001`, `Voice 002`… | L'ordre des fichiers **d'un même téléphone** |
| `AUD-20261201-WA0003` | La date et l'ordre de **réception** sur WhatsApp, pas d'enregistrement : indice faible |
| Date du fichier, si conservée | La fin de l'enregistrement (début = date − durée) |
| Signature technique (format, fréquence d'échantillonnage, débit) | De quel téléphone vient le fichier, si les deux modèles diffèrent |

### Étape 2 : aligner les deux téléphones (la clé)
L'outil compare les formes d'onde pour trouver **où chaque fichier se place par rapport aux autres** dans le temps. C'est le même principe que les outils qui synchronisent le son d'une caméra et celui d'un enregistreur.

Ce que ça apporte :
- les fichiers sont **ordonnés sans aucune date**, à la milliseconde près ;
- on sait quel fichier vient de **quel téléphone**, même si les deux modèles sont identiques : deux fichiers qui couvrent le même moment viennent forcément de deux appareils ;
- on voit **chaque trou** de chaque téléphone, et si l'autre l'a couvert ;
- les fichiers de cultes différents se séparent tout seuls, puisqu'ils ne s'alignent pas entre eux.

Comme les deux téléphones sont rarement arrêtés au même moment, chacun sert de « règle graduée » pour placer les fichiers de l'autre.

> **Premier point à vérifier sur vos fichiers :** les deux téléphones entendent la salle différemment (l'un près de l'orateur, l'autre dans l'assemblée). L'alignement fonctionne en général malgré tout, car la sonorisation et les voix sont audibles des deux côtés, mais c'est le premier test du prototype.

### Étape 3 : décider des trous (avec l'équipe)
Pour chaque trou d'un téléphone, trois cas :

| Situation | Ce que fait l'outil |
|-----------|---------------------|
| L'autre téléphone **couvre** le passage | Il **propose de combler**, avec un bouton pour écouter le passage manquant (début, milieu, fin). L'équipe choisit **« Combler »** ou **« Laisser couper »** |
| **Aucun** téléphone ne couvre le passage | C'est sans doute un saut volontaire (les deux ont été arrêtés) : la coupure est gardée, avec un fondu court pour éviter un raccord brutal |
| Le passage comblé contient de la musique ou une annonce | Il l'indique (« passage de musique », « parole ») pour aider à décider vite |

Règle retenue : **toujours demander**. Aucun trou n'est comblé sans décision humaine, pour qu'aucun passage privé ne soit publié par erreur.

### Étape 4 : construire la piste maîtresse (meilleure source par passage)
Les deux téléphones ont des forces différentes :
- le **téléphone pupitre** capte une **voix plus directe**, avec moins d'écho et de bruit d'assemblée : il est souvent meilleur pour la **prédication** ;
- le **téléphone de salle** capte un **meilleur équilibre** de l'ensemble : il est souvent meilleur pour la **louange**.

L'outil choisit donc automatiquement la meilleure source **passage par passage**, en s'appuyant sur la détection parole/musique et sur des mesures (bruit, saturation, écho). Si le téléphone pupitre **sature** quand l'orateur crie, l'outil bascule sur l'autre téléphone pour ce passage. Chaque changement de source se fait avec un ajustement du niveau et du timbre et un fondu court. Tout reste visible et modifiable.

### Interface de validation
- Une **frise de contrôle** par culte (ce n'est pas une timeline de montage) : une ligne par téléphone, les fichiers placés, les trous, les passages parole et musique en couleur, la source retenue en surbrillance.
- **Une carte par trou** : écouter, puis « Combler » ou « Laisser couper ».
- **« Écouter le raccord »** sur chaque changement de source et chaque coupure.
- Un indicateur de confiance : vert (automatique), orange (à vérifier), rouge (fichier non placé).
- Des corrections par glisser-déposer si l'outil s'est trompé.

---

## 5. Qualité audio : la priorité

Règle de base : on décode une seule fois, tout le traitement se fait en WAV sans perte, et on encode **une seule fois** à la fin. Les fichiers des téléphones sont déjà compressés (M4A, MP3) : il ne faut pas ajouter de pertes.

### Les défis
- **Culte complet** : de la musique forte (louange) et de la parole plus faible (prédication) dans la même vidéo.
- **Prise de son au téléphone** : écho de la salle, bruit de l'assemblée, saturation quand l'orateur est proche et parle fort. Beaucoup d'applications ajustent aussi le volume toutes seules, ce qui fait « pomper » le niveau.

### Chaîne de traitement proposée
1. Conversion en WAV 48 kHz, 24 bits (format de travail).
2. **Détection automatique parole/musique** : des outils existent, par exemple inaSpeechSegmenter de l'INA, conçu sur des contenus en français. Le résultat sert aussi au choix de la source (section 4, étape 4).
3. **Choix de la meilleure source** par passage, et réparation légère des saturations quand l'autre source ne peut pas prendre le relais.
4. **Passages de parole** : filtre passe-haut vers 80 Hz, réduction de bruit douce, réduction d'écho légère, nivellement de la voix.
5. **Passages de musique** : ni réduction de bruit ni nivellement agressif ; on respecte la dynamique.
6. **Équilibrage entre passages** : la prédication ne doit pas paraître beaucoup plus faible que la louange. Les changements de gain se font en douceur aux transitions.
7. **Normalisation du volume en 2 passes** : cible **−14 LUFS** intégré et **−1 dBTP** en crête réelle. C'est la référence de YouTube.
8. Encodage final : **AAC-LC, 384 kb/s, 48 kHz, stéréo** (recommandation officielle de YouTube).

Des mesures avant/après sont affichées (LUFS, crêtes), avec une alerte quand la source sature.

### Profils audio (choisis dans le modèle)
- **Culte complet** : parole et musique détectées automatiquement.
- **Prédication / enseignement** : traitement de la parole sur tout l'enregistrement.
- **Louange / musique** : traitement minimal et respect de la dynamique.
- **Podcast / émission** : parole à plusieurs voix, avec un nivellement qui égalise les intervenants.

---

## 6. Habillage visuel

### Vidéos longues issues d'un audio
- **Image fixe** : fond de l'organisation, titre, orateur, date, logo. Rendu très rapide, quelques minutes même pour 3 h.
- **Forme d'onde animée** : même base, avec une onde qui bouge au rythme du son. Sur 3 h, le rendu est plus long, de l'ordre de plusieurs dizaines de minutes à mesurer ; on peut l'accélérer en réduisant la zone animée ou le nombre d'images par seconde.

### Rushes vidéo (1080p)
- Assemblage bout à bout si l'enregistrement est en plusieurs fichiers.
- Coupe du début et de la fin.
- Intro et outro de l'organisation, logo en filigrane, bandeau nom et fonction de l'intervenant.
- Même chaîne de traitement audio que les audios.

### Shorts
- Format vertical 1080×1920, 3 minutes maximum (limite YouTube).
- **L'IA propose 3 à 5 extraits de 30 à 60 secondes** par culte, à partir de la transcription : une idée complète, un début et une fin propres. **L'équipe valide** et ajuste le début et la fin. Ces réglages restent modifiables dans le modèle.
- **Sous-titres incrustés, toujours**, mot par mot, dans le style de la charte. Comme la transcription vient d'un modèle léger, l'écran du Short permet de **corriger le texte** avant le rendu.
- Short issu d'un audio : fond vertical, forme d'onde, sous-titres et logo.
- Short issu d'un rush : recadrage vertical (au centre ou sur une position choisie) et sous-titres.
- Un titre et une description propres à chaque Short, proposés par l'IA.

---

## 7. Bibliothèque d'assets et modèles

Une seule chaîne, donc **une seule bibliothèque**, gérée par l'administrateur. **Logo, intro/outro et charte existent déjà** : la première étape sera de les importer.

**Types d'assets :**
- logos (PNG transparents, variantes claire et sombre) ;
- images de fond, horizontales et **verticales** (pour les Shorts) ;
- clips d'intro et d'outro ;
- jingles et musiques de fond ;
- polices, palette de couleurs, **style des sous-titres des Shorts** (tirés de la charte) ;
- blocs de texte : pied de description (liens, réseaux sociaux, contacts, dons) ;
- listes : orateurs et intervenants (nom, fonction, photo), séries et thèmes.

**Le concept clé : le modèle (*template*).** Il combine des assets et des règles. Exemple :

> **Modèle « Culte du dimanche »**
> - Profil audio : culte complet (parole et musique détectées, meilleure source par passage)
> - Trous : toujours demander
> - Visuel : forme d'onde sur `fond_dimanche.png`, logo en haut à droite
> - Titre : `{Titre} | {Orateur} | Culte du {Date}`
> - Description : `{Résumé IA}` et le bloc « Pied de description standard »
> - Shorts : fond `fond_vertical.png`, sous-titres au style de la charte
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

Tout reste **modifiable**, puis passe par l'approbation de l'administrateur.

**Export** (pas de publication automatique) :
- le MP4 de chaque vidéo et de chaque Short ;
- une **fiche** par vidéo avec des boutons « copier le titre », « copier la description », « copier les tags » ;
- un téléchargement groupé (zip) pour les Shorts.

**Non retenus pour l'instant :** miniatures, chapitres, fichiers SRT, publication via l'API YouTube.
*Remarque : une fois la transcription en place, les SRT et les chapitres ne coûtent presque rien à ajouter.*

---

## 9. Équipe, rôles et validation

### Rôles
| Rôle | Peut… |
|------|-------|
| **Administrateur** | gérer les comptes, la bibliothèque d'assets et les modèles ; **approuver ou renvoyer** une vidéo ; faire tout ce que fait un membre |
| **Membre** | déposer, valider l'ordre, décider des trous, couper le début et la fin, lancer les rendus, choisir les Shorts, rédiger ou corriger titres et descriptions, télécharger une vidéo approuvée |

### Cycle de vie d'une vidéo
```
déposée → en analyse → à valider → en rendu → à approuver → approuvée → publiée
                                                   ↘ renvoyée (retour au membre, avec un commentaire)
```
- Le statut « publiée » se coche à la main, éventuellement en collant le lien YouTube.
- Un historique garde la trace de qui a fait quoi.

---

## 10. Architecture technique

**Choix retenu :** un petit serveur auto-hébergé (VPS), **Django** pour l'application, **OpenRouter** pour l'IA de rédaction.

### Django
- **Version** : la dernière stable (6.x).
- **Comptes et rôles** : l'authentification de Django, avec deux groupes (« Administrateur » et « Membre ») et une permission « approuver une vidéo ».
- **Admin Django comme back-office** dès la V0 : bibliothèque d'assets, modèles, intervenants, prompts de l'IA, comptes. On gagne beaucoup de temps ; l'interface sur mesure est réservée au travail quotidien des membres.
- **Base de données** : PostgreSQL.
- **Fichiers** : stockage Django sur le disque du VPS (`MEDIA_ROOT`), avec purge automatique des fichiers intermédiaires après l'export.
- **Interface : templates Django et HTMX** (avec un peu d'Alpine.js), sans application monopage. Les *template partials* de Django 6 s'accordent bien avec HTMX. Seule la **frise de contrôle** demande un vrai composant JavaScript : wavesurfer.js (formes d'onde, zones, lecture).
- **Envoi des gros fichiers** : un culte de 3 h pèse de l'ordre de 100 à 200 Mo par téléphone en M4A, beaucoup plus en WAV. On les envoie **par morceaux, avec reprise** en cas de connexion instable.

### Tâches longues : Celery et Redis
Analyse, traitement audio, transcription et rendus durent de quelques minutes à plusieurs dizaines de minutes. Ils tournent hors des requêtes web, dans un **worker Celery**.
- Django 6 fournit une API de tâches (`django.tasks`), mais **pas de worker** pour les exécuter. Celery reste le choix éprouvé pour des tâches longues et gourmandes en calcul.
- **Files séparées** : une file « transcription » limitée à une tâche à la fois (elle occupe tout le processeur), une file « rendu », une file « analyse ».
- Reprise sur erreur, limite de durée, **progression affichée** dans l'interface (rafraîchie par HTMX).

### IA de rédaction : OpenRouter
OpenRouter donne accès à de nombreux modèles (Claude, GPT, Gemini, Mistral, Llama…) avec **une seule clé** et une API compatible OpenAI.
- **Modèle choisi par tâche** dans l'admin : par exemple un modèle économique pour les tags, un plus performant pour la description et le choix des Shorts. On peut en changer sans toucher au code.
- **Modèles de secours** : si un modèle ne répond pas, OpenRouter bascule sur le suivant de la liste.
- **Réponses structurées** (JSON) : titre, description, tags et extraits de Shorts (début, fin, raison du choix) arrivent sous une forme directement exploitable.
- **Prompts modifiables** dans l'admin, avec le ton et les consignes de l'organisation.
- **Suivi du coût** par vidéo et par mois, pour rester dans le budget.
- **Confidentialité** : pour la rédaction, seul le texte de la transcription est envoyé. Les réglages d'OpenRouter permettent d'exclure les fournisseurs qui conservent ou réutilisent les données.
- La clé est stockée dans une variable d'environnement du serveur, **jamais dans le dépôt**.
- La **transcription est locale** par défaut (faster-whisper). *Décision de décembre 2026* : pour aller plus vite, l'équipe peut choisir au dépôt la **transcription rapide par OpenRouter** (Whisper Large V3 par défaut). L'audio quitte alors le serveur, par morceaux de 30 s, vers des fournisseurs sans conservation des données : c'est un choix fait dépôt par dépôt, jamais imposé.

### Traitement audio et vidéo
- **Moteur de rendu** : ffmpeg natif, piloté par des gabarits de commandes générés depuis les modèles.
- **Alignement des sources** : corrélation des formes d'onde (numpy, scipy).
- **Détection parole/musique** : inaSpeechSegmenter ou équivalent.
- **Transcription locale, modèle léger** : faster-whisper avec une variante compacte ou distillée de Whisper (il en existe d'entraînées spécialement pour le français). On transcrit **une seule piste**, la piste maîtresse, et non les deux téléphones. Horodatage au mot pour les sous-titres des Shorts.
- **Sous-titres incrustés** : format ASS rendu par ffmpeg.

### Organisation du code
```
kodesh/
├── config/        réglages Django, configuration de Celery
├── accounts/      utilisateurs et rôles
├── library/       assets, modèles, intervenants
├── productions/   lots, fichiers sources, vidéos, passages, trous, Shorts, statuts et approbation
├── processing/    alignement, détection parole/musique, traitement audio, rendus ffmpeg
└── ai/            transcription locale, client OpenRouter, prompts
```

### Déploiement : `docker compose`
| Service | Rôle |
|---------|------|
| `web` | Django (Gunicorn) |
| `worker` | Celery, avec ffmpeg et le modèle de transcription |
| `postgres` | Base de données |
| `redis` | File de tâches de Celery |
| `nginx` | Fichiers statiques, envoi des gros fichiers, HTTPS |

### Tenir le délai de « quelques heures » pour un culte de 3 h
Les tâches sont enchaînées de façon à ce que l'équipe n'attende jamais longtemps :

| Étape | Durée estimée (à mesurer) | L'équipe peut… |
|-------|---------------------------|----------------|
| Analyse, alignement, détection parole/musique | quelques minutes | valider l'ordre et décider des trous |
| Traitement audio de la piste maîtresse | quelques minutes | |
| Rendu de la vidéo longue (image fixe ou onde) **en parallèle** de la transcription | de quelques minutes à plusieurs dizaines de minutes | |
| Transcription (modèle léger, CPU) | le poste le plus long, de l'ordre d'une fraction de la durée de l'audio | |
| Titre, description et Shorts proposés par l'IA | une à deux minutes | relire, choisir les Shorts, envoyer en approbation |
| Rendu des Shorts | quelques minutes | |

C'est **atteignable sur un VPS de 8 vCPU sans carte graphique**, à confirmer avec le prototype. Si ce n'est pas le cas, on prendra un modèle encore plus léger ou un serveur plus puissant.

### Estimation du budget mensuel
*Ordres de grandeur, à confirmer au moment de choisir l'hébergeur.*

| Poste | Estimation | Remarque |
|-------|-----------|----------|
| VPS 8 vCPU, 16 Go de RAM | ~15 à 35 €/mois | Selon l'hébergeur (offres européennes à bas prix) |
| Stockage supplémentaire (~200 Go) | ~5 à 15 €/mois | 3 h d'audio de travail pèsent environ 3 Go par téléphone ; purge automatique après l'export |
| Transcription | 0 € | En local |
| Rédaction IA via OpenRouter (titres, descriptions, Shorts) | quelques €/mois | Environ 40 000 mots de transcription par culte de 3 h ; le coût dépend du modèle choisi, quelques dizaines de centimes au plus par culte avec un modèle courant |
| **Total** | **~20 à 50 €/mois** | |

### Modèle de données (esquisse)
```
Organisation ─┬─ Utilisateur (rôle : administrateur ou membre)
              ├─ Asset (type, fichier, tags, défaut ?)
              ├─ Modèle (assets, profil audio, règle des trous, style visuel, gabarits de texte)
              ├─ Intervenant (nom, fonction, photo)
              └─ Lot (un dépôt de fichiers)
                    ├─ Fichier source (téléphone détecté, date, durée, signature, position sur la frise)
                    └─ Vidéo (modèle, statut, titre, description, commentaires d'approbation)
                          ├─ Passage (début, fin, source retenue, parole ou musique)
                          ├─ Trou (début, fin, couvert par l'autre téléphone ?, décision : combler ou couper)
                          └─ Short (début, fin, texte des sous-titres, titre, description, statut)
```

---

## 11. Découpage en versions (à discuter)

### Étape 0 : preuve de concept sur de vrais fichiers (sans interface)
Le risque du projet est dans l'**analyse audio**, pas dans l'interface. Dès que les fichiers d'un ou deux vrais cultes sont disponibles (les deux téléphones), un script teste :
- [x] l'alignement des deux téléphones (le point le plus important) : fait **à la main**, voir la section 13 ;
- [ ] la détection des trous et de leur couverture ;
- ~~la détection parole/musique et le choix de la meilleure source~~ : abandonné ;
- [ ] la chaîne audio complète, en écoutant le résultat avant/après ;
- [ ] la vitesse de la transcription avec un modèle léger sur un CPU de VPS.

*En attendant les fichiers, on peut avancer sur le projet Django : bibliothèque d'assets, modèles, comptes et squelette de l'interface.*

### V0 : audios vers vidéos (le cœur)
- [ ] Comptes, 2 rôles, approbation par l'administrateur
- [ ] Bibliothèque d'assets (import du logo, de l'intro, de l'outro et de la charte existants) et modèles, gérés dans l'admin Django
- [ ] Dépôt multiple (M4A, MP3, WAV)
- [ ] Alignement des deux téléphones, ordre, séparation par culte
- [ ] Cartes « trou » : écouter, puis combler ou couper
- [ ] Piste maîtresse : meilleure source par passage
- [ ] Frise de contrôle, « écouter le raccord »
- [x] Coupe du début et de la fin
- [ ] Traitement audio parole/musique, −14 LUFS
- [x] Image fixe et forme d'onde
- [ ] Titre et description par gabarits (modifiables)
- [x] Export MP4 et fiche à copier

### V1 : IA et rushes
- [ ] Transcription locale en français (modèle léger)
- [ ] Titres, descriptions et tags rédigés par l'IA via OpenRouter (modèle et prompts réglables dans l'admin)
- [x] Rushes 1080p : assemblage, intro, outro, logo, bandeaux

### V2 : Shorts
- [x] Extraits proposés par l'IA, validés par l'équipe
- [x] Correction du texte, puis rendu vertical avec sous-titres incrustés (par courtes phrases, pas mot par mot : choix de la session 11)
- [ ] Titre et description propres à chaque Short

### Plus tard, si besoin
SRT, chapitres, miniatures, publication via l'API YouTube.

---

## 12. Questions encore ouvertes

1. **Fichiers réels** : dès que possible, les fichiers d'un ou deux vrais cultes, **des deux téléphones**, pour l'étape 0. Pas dans le dépôt Git, trop lourd : un dossier Google Drive, par exemple.
2. **Hébergeur** : à choisir dans l'enveloppe de ~20 à 50 €/mois.

---

## 13. Notes de discussion

- **04/12/2026, session 1** : réponses aux questions de cadrage. Les nouveautés majeures sont le double enregistrement (section 4) et les cultes complets qui mêlent musique et parole (section 5).
- **04/12/2026, session 2** :
  - les deux sources sont des **téléphones** : un dans la salle, un près de l'orateur ;
  - les coupures viennent d'**arrêts et de relances**, donc il y a de vrais trous, parfois voulus : d'où les cartes « combler / couper » ;
  - choix de la **meilleure source par passage** (pupitre pour la parole, salle pour la musique) ;
  - **2 rôles** avec approbation par l'administrateur ;
  - les assets existent ; délai de **quelques heures** ; transcription locale avec un modèle léger ;
  - **estimation du budget** ajoutée.
- **04/12/2026, session 3** : budget de ~20 à 50 €/mois validé ; Shorts : 3 à 5 extraits de 30 à 60 s par culte ; trous : **toujours demander**.
- **04/12/2026, session 4** : choix techniques : **Django** (admin comme back-office, templates et HTMX, Celery et Redis pour les tâches longues) et **OpenRouter** pour l'IA de rédaction ; la transcription reste locale.
- **04/12/2026, session 5** : squelette du projet Django en place (voir le [README](README.md)) : rôles et approbation, bibliothèque et modèles dans l'admin, dépôt et lecture des indices, écran vidéo avec HTMX, client OpenRouter. L'alignement des téléphones et les rendus attendent de vrais enregistrements (étape 0).
- **04/12/2026, session 6** : chaque fichier déposé est **transcrit**, puis Kodesh y cherche le thème annoncé, les références bibliques, les mots qui reviennent, l'orateur et la date du culte ; ces indices pré-remplissent la fiche et guident l'IA, qui propose le thème quand il n'est pas annoncé. Un **test de bout en bout** (`e2e/`) fait passer un culte et une étude biblique fabriqués (voix de synthèse, musique, formats des deux téléphones) du dépôt à la publication. Whisper et OpenRouter y sont encore simulés : à refaire avec les vrais services et de vrais enregistrements.
- **04/12/2026, session 7** : ouverture d'un nouveau chantier, les **vidéos à thème en motion design** (citation avec la voix, verset, résumé du message, titre animé, annonces). Brainstorm à part : [BRAINSTORM-MOTION.md](BRAINSTORM-MOTION.md).
- **06/12/2026, session 8** : début de l'étape 0.
  - **Alignement à la main** : au moment de préparer la vidéo, l'équipe voit la liste des audios avec leur forme d'onde et les range par glisser-déposer ; elle décoche ceux à laisser de côté. Pas d'alignement automatique des deux téléphones.
  - **Détection parole/musique abandonnée**, et avec elle le choix automatique de la meilleure source par passage : c'est l'équipe qui choisit les fichiers gardés.
  - **Piste maîtresse** : les fichiers gardés, mis bout à bout dans l'ordre choisi, normalisés au volume cible du modèle.
- **07/12/2026, session 9** : **rushes vidéo** (fin de la V1). Un dépôt peut contenir des fichiers filmés ; une vidéo faite de rushes se rend en 1080p : intro, rushes bout à bout coupés au début et à la fin, logo en filigrane, bandeau nom et fonction de l'orateur, outro, son passé par la chaîne de la piste maîtresse. Un rendu qui échoue ramène la vidéo « à valider » au lieu de la bloquer en erreur.
- **07/12/2026, session 10** : **rendu des vidéos issues d'audios** : la piste maîtresse sur le fond du modèle (image fixe ou vidéo en boucle), avec la forme d'onde si le modèle la demande, et le même habillage que les rushes (intro, outro, logo, bandeau). Toutes les vidéos peuvent désormais aller jusqu'à la publication.
- **07/12/2026, session 11** : **interface et Shorts**.
  - **Interface en parcours** : barre latérale, accueil en cartes, et chaque vidéo devient un parcours par étapes (Fichiers → Fiche YouTube → Rendu → Shorts → Publication), l'étape suivante toujours mise en avant.
  - **Page de suivi du rendu** : on n'attend plus devant le bouton ; une page montre l'avancement réel, l'étape et le temps restant.
  - **Rushes** : entrée à part (« Déposer des rushes ») pour plusieurs fichiers filmés à assembler, avec la même fiche YouTube que pour les audios.
  - **Shorts** : visuel choisi, la **vidéo 16:9 entière sur fond flouté** (rien n'est coupé de l'image), sous-titres par courtes phrases sous l'image, titre au-dessus, logo en haut. Rendus d'un clic, un par un ou tous les retenus.
- **07/12/2026, session 12** : **écran de montage** et **mode manuel**.
  - **Montage visuel**, sur le modèle des logiciels de montage grand public : un moniteur qui montre la vidéo telle qu'elle sortira (intro, rushes ou fond du modèle, logo, bandeau, outro), et une frise avec une piste image (vignettes des rushes) et une piste son (forme d'onde). On coupe à la souris, sans saisir de chiffres : poignées dorées pour le début et la fin, sélection glissée puis « Retirer », bords d'un passage retiré à ajuster. La lecture saute les passages retirés. Annuler/rétablir, zoom, raccourcis clavier.
  - Les **passages retirés au milieu** sont appliqués au rendu, pour les rushes comme pour les audios (fondu très court à chaque raccord du son).
  - **Mode manuel** au dépôt des rushes : rien n'est transcrit, tous les rushes forment une seule vidéo, prête aussitôt. L'équipe remplit la fiche YouTube elle-même et peut coller une transcription, dont l'IA se sert alors pour rédiger titre, description et tags. Sans transcription horodatée, l'IA ne propose pas de Shorts.
  - **Audio de l'intro et de l'outro** : chaque modèle peut associer un jingle ou une musique à sa vidéo d'intro et à sa vidéo d'outro ; il remplace leur son au rendu.
  - **Apparence** : style inspiré des logiciels de création (gris neutres, accent orange), en thème clair et sombre ; chacun peut choisir sa couleur principale.
  - **Espace disque** : une page pour les administrateurs montre ce que Kodesh occupe sur le serveur et libère de la place, une fois les vidéos publiées : fichiers de travail, anciens rendus (déjà sur YouTube), fichiers orphelins, ou vidéo par vidéo. Rien n'est supprimé tant qu'une vidéo n'est pas publiée.
  - **Statistiques** : production des vidéos (créées, publiées, délais, rendus) et consommation de l'IA (dépense par mois et par tâche, par modèle, par vidéo), avec un budget mensuel facultatif pour suivre l'estimation de 20 à 50 € par mois.
