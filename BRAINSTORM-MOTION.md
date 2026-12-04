# Brainstorm : vidéos à thème en motion design

> Document de travail, à compléter au fil de la discussion. Il prolonge [BRAINSTORM.md](BRAINSTORM.md) : même équipe, même serveur, même budget, même principe directeur.
> Les décisions prises sont en [section 2](#2-ce-quon-a-décidé), les points encore ouverts en [section 10](#10-questions-ouvertes).

---

## 1. L'idée en une phrase

À partir du **thème d'un message**, déjà retrouvé par Kodesh (thème, références, phrases fortes, orateur), ou d'une **saisie libre** (annonce, verset de la semaine), produire de **courtes vidéos animées** aux couleurs de l'église, prêtes à partager, sans logiciel de montage.

### Le principe directeur ne change pas

L'équipe ne fait pas de motion design. Elle **choisit un modèle animé**, **relit les textes et les images** que Kodesh propose, **regarde l'aperçu** et **valide**. Les animations sont dessinées une fois pour toutes dans les modèles ; chaque vidéo ne fait que les remplir.

**Hors périmètre** :
- un éditeur d'animation dans le navigateur (images clés, timeline) ;
- une vidéo entièrement inventée par une IA, sans modèle ;
- les compilations de plusieurs cultes sur un même thème (pas demandées).

---

## 2. Ce qu'on a décidé

| Sujet | Décision | Conséquence pour l'outil |
|-------|----------|--------------------------|
| Vidéos | Les quatre : **citation avec la voix** (A), **verset** (B), **résumé du message** (C), **titre animé YouTube** (D) | Un seul moteur, quatre familles de modèles ; voir [section 4](#4-les-vidéos) |
| Point de départ | Un **culte déposé**, et aussi une **saisie libre** (annonce, événement, fête, verset de la semaine) | Un nouvel écran « Nouvelle vidéo animée », sans dépôt d'audio |
| Formats | **Vertical 9:16** et **carré 1:1** pour les vidéos à partager ; le titre animé (D) en **16:9** seulement, puisqu'il ouvre la vidéo YouTube | Chaque modèle sait se mettre en page dans les deux formats |
| Modèles | **Kodesh les fournit**, aux couleurs de la charte | Modèles HTML et CSS, modifiables ensuite par quiconque connaît le web ; voir [section 5](#5-comment-fabriquer-lanimation) |
| Bible | **Louis Segond 1910** (domaine public), intégrée | Le texte des versets se remplit tout seul à partir des références trouvées |
| Musique | **Bibliothèque libre de droits**, morceaux téléchargés une fois et rangés dans Kodesh | Licence et crédit notés pour chaque morceau |
| Images | **Images générées par IA, scènes comprises** | Génération, validation humaine et réutilisation ; règles à fixer, voir [section 7](#7-images-générées-par-ia) |

---

## 3. Ce que Kodesh sait déjà

| Donnée | D'où elle vient | Ce qu'elle permet |
|--------|-----------------|-------------------|
| Thème du message | Annonce de l'orateur, IA | Titre animé, résumé |
| Références bibliques | Transcription | Verset animé, avec le texte de la Segond 1910 |
| Phrases fortes, **horodatées au mot** | Transcription | Texte qui s'écrit au rythme de la voix |
| Extraits proposés pour les Shorts | IA | Point de départ des citations animées |
| Orateur : nom, fonction, photo | Bibliothèque | Carton de l'orateur |
| Date, logo, fonds, polices, musiques | Dépôt, bibliothèque | Habillage |

**Ce qui manque encore :**
- le **texte de la Segond 1910** dans Kodesh ;
- la **charte** sous une forme exploitable : couleurs, polices, logos ;
- les **musiques** et leurs licences ;
- un **générateur d'images**, et les règles qui l'encadrent.

---

## 4. Les vidéos

| | Vidéo | Contenu | Durée | Formats | Départ |
|---|-------|---------|-------|---------|--------|
| **A** | **Citation avec la voix** | La phrase forte s'écrit mot à mot au rythme de la voix de l'orateur, sur un fond animé, avec son nom et la référence | 15 à 45 s | 9:16, 1:1 | Culte |
| **B** | **Verset** | Référence et texte du verset (Segond 1910) en typographie animée, sur une image, avec musique | 10 à 20 s | 9:16, 1:1 | Culte ou saisie libre |
| **C** | **Résumé du message** | 3 à 5 idées clés en scènes successives : thème, verset, idées, appel ; musique, un ou deux extraits de voix | 45 à 90 s | 9:16, 1:1 | Culte |
| **D** | **Titre animé** | Thème, orateur et date, juste après l'intro de l'église | 5 à 8 s | 16:9 | Culte |
| **E** | **Annonce** | Prochain culte (thème, orateur, date, heure), événement, fête | 10 à 20 s | 9:16, 1:1 | Saisie libre |

L'annonce (E) découle du choix « saisie libre ». Le titre animé (D) se rend comme un clip à part tant que le rendu des vidéos longues n'existe pas ; il sera inséré automatiquement après l'intro quand il existera (après l'étape 0).

---

## 5. Comment fabriquer l'animation

Rappel des contraintes : un VPS **sans carte graphique**, **20 à 50 €/mois**, une équipe de bénévoles, l'approbation de l'administrateur, un délai de quelques heures.

| Option | Pour | Contre |
|--------|------|--------|
| 1. ffmpeg seul | Déjà installé, rapide | Animations pauvres ; mise en page des textes longs pénible |
| 2. Python (Pillow) et ffmpeg | Aucune dépendance lourde | Chaque animation est du code ; faire « beau » coûte cher |
| 3. **Modèles HTML et CSS, rendus par Chromium sans écran** | Typographie excellente (accents, césure française, polices de la charte) ; **l'aperçu dans le navigateur est identique au rendu** ; un même modèle se met en page en 9:16, 1:1 et 16:9 | Chromium alourdit l'image Docker de quelques centaines de Mo ; vitesse à mesurer |
| 4. Remotion (React) | Outillage complet | Node.js en plus de Python ; licence gratuite pour les associations, à revérifier |
| 5. Lottie (After Effects) | Un graphiste dessine avec ses outils | Demande un graphiste ; le texte de longueur variable passe mal |
| 6. Service en ligne (Canva, Creatomate…) | Beau tout de suite | Payant ; contenus hors du serveur ; dépendance |
| 7. Vidéo générée par IA | Spectaculaire | Coût à la seconde, hors budget ; texte illisible ; imprévisible |

**Retenu : l'option 3.** Kodesh fournit les modèles, ce qui demande des modèles faciles à écrire et à retoucher. Les images générées par IA servent de **fonds**, animées par le modèle (zoom lent, panoramique, lumière, particules), et jamais de vidéo générée.

### Esquisse du moteur

- **Un modèle animé** est un petit dossier : une page HTML, sa feuille de style, éventuellement un peu de JavaScript. Il déclare :
  - ses **emplacements** : thème, citation, référence, texte du verset, orateur, photo, image de fond, logo, date ;
  - ses **scènes** et leur durée ;
  - ses **formats**. La mise en page s'adapte au format : une seule source pour 9:16 et 1:1.
- **Rendu déterministe.** Les animations sont en CSS. Kodesh les met en pause, les place à l'instant voulu, capture l'image, puis passe à l'image suivante (30 par seconde). Un modèle qui anime en JavaScript expose une fonction « aller à l'instant t ».
- **Assemblage.** Les images partent directement dans ffmpeg, qui ajoute le son (extrait de voix, musique, avec fondu et volume réglés) et encode en MP4 H.264, lisible partout, WhatsApp compris.
- **Texte au rythme de la voix** (vidéo A). Le modèle reçoit la liste des mots avec leurs instants, tirés de la transcription. Le texte corrigé par l'équipe garde les instants des mots d'origine.
- **File de tâches dédiée.** Une file Celery « motion », une vidéo à la fois, pour ne jamais ralentir le rendu des cultes.
- **Aperçu.** Dans l'écran de validation, la même page joue l'animation en direct : on relit sans attendre de rendu.
- **Charte.** Couleurs, polices et logos viennent de la bibliothèque. Les modèles n'utilisent que des variables (couleur principale, couleur d'accent, police des titres, police du texte).

**Ordre de grandeur, à mesurer :** 30 s à 30 images par seconde font 900 images. À quelques dizaines de millisecondes par capture, on compte une à quelques minutes par vidéo sur le VPS prévu, deux fois plus pour les deux formats.

---

## 6. Place dans le circuit

### Depuis un culte
- Les vidéos animées sont des **déclinaisons** d'une vidéo, comme les Shorts. Elles sont proposées, relues, rendues, approuvées par l'administrateur, puis téléchargées.
- Sur l'écran de la vidéo, une section « Vidéos animées » montre :
  - le modèle et les formats ;
  - les textes proposés, modifiables ;
  - l'image de fond, avec « Autre image » ;
  - l'aperçu ;
  - un bouton « Rendre ».
- **L'IA propose :**
  - la phrase forte, parmi les extraits des Shorts ou dans la transcription ;
  - 3 à 5 idées clés et un texte court par scène, d'environ 8 à 10 mots (vidéo C) ;
  - la description de l'image de fond à générer.
- L'**IA simulée** apprend les mêmes tâches et fournit des images de remplacement (dégradés aux couleurs de la charte, avec le thème écrit dessus), pour développer et faire des démonstrations sans clé.

### Saisie libre
- Un écran « Nouvelle vidéo animée » :
  - choisir le modèle (verset ou annonce) ;
  - remplir quelques champs : référence, ou titre, date, heure, lieu, orateur ;
  - choisir ou générer une image ;
  - regarder l'aperçu, rendre.
- Même circuit d'approbation que le reste.

---

## 7. Images générées par IA

**Décision :** oui, scènes comprises.

### Circuit proposé
1. L'IA de rédaction écrit une **description de l'image** à partir du thème et du verset.
2. Un modèle de génération d'images produit 2 ou 3 propositions. OpenRouter propose des modèles qui génèrent des images ; à confirmer au moment de choisir le modèle.
3. **Un membre choisit** une image, ou en redemande ; rien n'est utilisé sans validation humaine.
4. L'image retenue rejoint la **bibliothèque**, étiquetée par thème et par verset. Elle reste réutilisable, ce qui limite le coût et garde une cohérence d'une semaine à l'autre.

### Règles à fixer avec l'église
Elles deviennent la consigne permanente du générateur, modifiable dans l'admin comme les autres consignes d'IA.

- **Représenter Jésus et les personnages bibliques** : oui, non, ou seulement de dos, en silhouette, de loin ?
- **Style** : illustration, peinture, photo réaliste ? Une illustration évite qu'on prenne une image inventée pour une vraie photo.
- **Jamais de texte dans l'image** : le texte est posé par le modèle animé, lisible et sans faute.
- **Jamais de personnes réelles reconnaissables**, ni l'orateur, ni des membres.
- **Cohérence historique et culturelle** des scènes bibliques (vêtements, lieux).
- **Diversité des visages**, à l'image de l'assemblée.

### Budget
Quelques centimes par image selon le modèle. Avec 2 ou 3 propositions par vidéo et quelques vidéos par semaine, on reste à quelques euros par mois. Un **plafond mensuel** dans les réglages, compté dans l'usage de l'IA comme le reste, évite les surprises.

---

## 8. Bible, musique, polices : droits et précautions

- **Bible.** La Louis Segond 1910 est dans le domaine public. On intègre une version numérique libre, par exemple celle d'eBible.org, à vérifier au moment de l'import. Les références que Kodesh trouve donnent le texte directement ; le texte reste modifiable pour les versets longs, à couper.
- **Musique.** Pour chaque morceau rangé dans la bibliothèque, on note :
  - la **licence** et l'usage permis, en particulier hors de YouTube (WhatsApp, Facebook, Instagram) ;
  - le **crédit** à afficher. Kodesh l'ajoute à la description quand la licence l'exige.

  Les plateformes bloquent ou signalent les morceaux mal licenciés.
- **Polices.** Polices libres (licence OFL, comme celles de Google Fonts), ou achetées avec le droit de les utiliser en vidéo.
- **Voix des orateurs invités.** Faut-il leur accord pour diffuser des extraits sur les réseaux ?

---

## 9. Découpage proposé

- **M0, preuve de concept, sans interface.**
  - Un modèle de citation avec la voix, en 9:16 et 1:1, rendu sur les données du test de bout en bout.
  - On mesure le temps de rendu, et l'équipe juge le résultat.
- **M1.**
  - Le moteur, la charte dans la bibliothèque, la Segond 1910.
  - Les modèles du verset (B), de la citation (A) et du titre animé (D).
  - La section dans l'écran vidéo, l'aperçu, l'approbation.
  - Les musiques avec licence et crédit.
- **M2.**
  - Les images générées par IA : consignes, propositions, choix, bibliothèque, plafond.
  - L'écran de saisie libre et le modèle d'annonce (E).
- **M3.**
  - Le résumé du message (C) : idées clés par l'IA, scènes, transitions, extraits de voix.

---

## 10. Questions ouvertes

1. **Charte** : les fichiers de couleurs, de polices et de logos existants, pour dessiner les premiers modèles.
2. **Références visuelles** : des vidéos d'autres églises ou chaînes que l'équipe aime, pour viser un style.
3. **Règles des images** : représentation de Jésus et des personnages bibliques, style ([section 7](#7-images-générées-par-ia)).
4. **Saisie libre** : quelles annonces reviennent souvent (prochain culte, événements, fêtes) et quels champs elles demandent.
5. **Orateurs invités** : accord pour diffuser des extraits de leur voix.
6. **Bibliothèque musicale** : laquelle, et ses conditions hors de YouTube.

---

## 11. Notes de discussion

- **04/12/2026, session 1** :
  - ouverture du sujet ; les quatre vidéos sont retenues (citation avec la voix, verset, résumé, titre animé), au départ d'un culte ou d'une saisie libre ;
  - formats vertical et carré pour le partage, 16:9 pour le titre animé ;
  - modèles fournis par Kodesh aux couleurs de la charte, rendus par Chromium ;
  - Bible Louis Segond 1910 ; musique d'une bibliothèque libre de droits ;
  - images générées par IA, scènes comprises, avec validation humaine.
