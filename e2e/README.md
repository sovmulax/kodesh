# Test de bout en bout

Deux dépôts réalistes traversent toute l'application, du dépôt par un membre à la publication, et le test vérifie que Kodesh retrouve **de quoi parle chaque fichier et chaque vidéo** à partir des transcriptions. Le culte est déposé une seconde fois avec la **transcription rapide par OpenRouter** : le thème doit être retrouvé de la même façon.

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
DJANGO_DEBUG=1 .venv/bin/python manage.py test e2e
```

Il faut ffmpeg. Les audios sont fabriqués au premier passage (une dizaine de secondes), puis gardés dans `e2e/.cache/` tant que le scénario ne change pas. Ce que le système a retrouvé est écrit dans `e2e/.cache/rapport.md`.

## Le scénario

`scenario.py` décrit les fichiers, phrase par phrase : ce qui est **dit** (pour la voix de synthèse) et ce qu'une transcription automatique en **entend** (fautes de reconnaissance, chiffres en toutes lettres, phrase fantôme sur la musique).

**Culte du dimanche 6 décembre**, six fichiers :

| Fichier | Contenu | Ce qui doit se passer |
|---|---|---|
| `20261206_095812.m4a` | Accueil et louange, surtout de la musique | Peu de parole signalée, phrase fantôme retirée |
| `20261206_101640.m4a` | Début de la prédication : thème annoncé, Matthieu 18:21-35 dit en toutes lettres | Thème et référence retrouvés |
| `20261206_103955.m4a` | Suite : Éphésiens 4:32, Colossiens 3:13 ; annonces | Références retrouvées, orateur nommé dans les annonces |
| `PTT-20261206-WA0007.opus` | Message vocal WhatsApp du pupitre, toute la prédication | Thème et trois références |
| `AUD-20261206-WA0008.opus` | Le même message, transféré une seconde fois | Doublon, pas transcrit |
| `PTT-20261205-WA0003.opus` | Rappel de la répétition de la chorale, la veille | Écarté : daté d'avant le culte |

Le téléphone de salle enregistre en AAC avec écho, bruit de fond et date dans les métadonnées ; le pupitre envoie de l'Opus 16 kHz sans date, comme WhatsApp.

**Étude biblique du mercredi 9 décembre**, deux fichiers `Enregistrement 12.m4a` et `13.m4a` : aucun thème annoncé, Matthieu 6:5 puis le Notre Père, Luc 5:16. Le thème doit venir de l'IA, et sa référence plus large (Matthieu 6:5-13) remplacer celle du texte.

Un troisième test coupe l'IA : le thème annoncé suffit à remplir la fiche, le titre reste vide.

## Ce qui est vérifié

- Pour chaque fichier : thème annoncé, références, mots-clés, part de parole, doublon, fichier écarté.
- Pour chaque vidéo : thème, références, orateur, date du culte, transcription assemblée dans l'ordre.
- La requête envoyée à l'IA : indices « à vérifier », réponse au format JSON imposé, fournisseurs sans conservation des données.
- Les Shorts : nombre et durées demandés par le modèle, extraits qui ne se chevauchent pas, sous-titres, un extrait retenu.
- Le circuit : rendu (simulé avec ffmpeg), renvoi pour corrections, approbation, téléchargement, publication, historique complet.
- La transcription rapide : faster-whisper n'est pas appelé, chaque fichier est découpé aux pauses et envoyé par morceaux (MP3, français, fournisseurs sans conservation des données), la phrase fantôme est retirée sans emporter la parole du même morceau, une consommation est comptée par fichier.
- Le journal du dépôt : lecture des fichiers, doublon, transcription de chaque fichier, vidéo prête, titre proposé par l'IA ; il reste consultable une fois l'analyse finie.

Les vérifications portent sur le sens (un mot de la famille de « pardon », une référence qui couvre Matthieu 18:21) plutôt que sur un texte exact : elles restent valables avec les vrais services.

## Doublures et vrais services

Par défaut, deux services sont remplacés (`fakes.py`) :

- **Whisper** : la transcription simulée reconnaît un fichier du scénario à son empreinte et rend ce qui y est « entendu », avec les instants de chaque phrase.
- **OpenRouter** : un faux serveur HTTP local reçoit les vraies requêtes du client et vérifie que Kodesh demande des fournisseurs sans conservation des données. Pour les métadonnées des deux dépôts du scénario, il rejoue la réponse qu'un bon modèle donnerait (`scenario.AI_ANSWERS`) ; le reste, Shorts compris, est écrit par l'OpenRouter simulé de l'application (`ai/simulation.py`).
- **Transcription rapide** : le faux serveur découpe d'avance les fichiers du scénario exactement comme Kodesh (mêmes pauses, même encodage, donc mêmes octets). Il reconnaît ainsi chaque morceau reçu à son empreinte et rend les phrases du scénario qui y tombent. Avec `KODESH_E2E_OPENROUTER=1`, c'est le vrai OpenRouter qui transcrit (modèle `OPENROUTER_TRANSCRIPTION_MODEL`).

Pour les vrais services, les mêmes vérifications s'appliquent :

```bash
KODESH_E2E_WHISPER=1 KODESH_E2E_OPENROUTER=1 DJANGO_DEBUG=1 .venv/bin/python manage.py test e2e
```

- `KODESH_E2E_WHISPER=1` demande faster-whisper et le modèle `WHISPER_MODEL`, téléchargé depuis Hugging Face au premier usage.
- `KODESH_E2E_OPENROUTER=1` demande `OPENROUTER_API_KEY` et `OPENROUTER_DEFAULT_MODEL`.

## Essayer à la main

Lancez le serveur avec l'IA simulée et la transcription simulée (le manifeste est dans le dossier de `e2e/.cache/` créé par le test) :

```bash
DJANGO_DEBUG=1 CELERY_TASK_ALWAYS_EAGER=1 OPENROUTER_SIMULATION=1 TRANSCRIPTION_BACKEND=e2e.fakes.transcribe KODESH_E2E_MANIFEST=e2e/.cache/<dossier>/manifest.json .venv/bin/python manage.py runserver
```

Déposez les fichiers du culte avec le modèle « Culte du dimanche ». Pour que l'orateur soit reconnu, ajoutez à la bibliothèque les intervenants Samuel Kouadio (Pasteur) et Paul Mensah (Diacre).

## Limites connues

- La transcription simulée est plus propre qu'un vrai Whisper sur un enregistrement de salle : le test montre que la chaîne fonctionne, pas la qualité réelle de la reconnaissance.
- Sans annonce et sans IA, on n'obtient que des mots-clés, pas une phrase de thème.
- La racinisation des mots-clés est grossière (« prier » et « pries » restent séparés).
