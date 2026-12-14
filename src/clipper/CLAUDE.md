# Clipping — vidéo longue → clips verticaux (sous-projet de video-maker)

Chemins relatifs à la racine du dépôt. Monteur, renderer Remotion et conventions communes : `../../CLAUDE.md`.

Objectif : découper les meilleurs moments d'une vidéo longue (stream, podcast) en clips 9:16 sous-titrés pour des
campagnes de clipping (Content Rewards, payées au CPM). Module séparé `src/clipper/` + commande `clip.py` :
**ne jamais modifier le comportement du monteur (`main.py`) pour le clipping**.

**Sans clé API** (choix de l'utilisateur) : le choix des moments est fait par Claude Code dans la conversation, pas
par un appel API. Déroulé :
1. `uv run python clip.py prepare video.mp4 --campagne campagnes/x.yaml` → `workspace/clips/<slug>/` :
   `transcript.json` (faster-whisper, horodatage au mot, mis en cache), `transcript.txt` (lignes compactes
   `[début–fin] phrase` à lire par Claude Code), `signals.json` (pics de volume, changements de plan).
2. Claude Code lit `transcript.txt` + `signals.json` + la campagne et écrit `moments.json` (`MomentList`,
   `src/clipper/schemas.py`) : 5–10 moments, début/fin sur des phrases complètes, durée dans les bornes de la
   campagne, score, type, raison, accroche, légende, hashtags (+ mentions obligatoires de la campagne).
   Vérifier ensuite : `uv run python clip.py check <slug>` (durée finale avec ralenti, mots interdits, accroche).
   Sport (`content_type: sport`) : lire `prepare.txt` (pics sonores triés + contexte), regarder `storyboard/`
   puis des bandes d'images serrées autour des pics avant de choisir ; la transcription Whisper `small` écorche
   les noms → écrire des `subtitles` relus/corrigés par moment, ne jamais inventer un nom non confirmé
   (incrustation à l'écran, maillot, commentaire) : sinon le mettre dans `to_verify`. Temps en secondes
   source : recontrôler les conversions mm:ss → s avec le tableau de `check`.
   Règles de montage apprises (campagne NBA France, valables par défaut) : l'action la plus forte dans les
   **3 premières secondes** (`check` avertit sinon), pas d'intro ni de remplissage, légende terminée par une
   **question** (engagement ≥ 0,2 %), aucun nom non confirmé, pas de ralenti par défaut (`"replay": true` par
   clip), recadrage `track` par défaut. L'utilisateur ne vérifie pas lui-même : `to_verify` reste vide, Claude
   Code tranche (en cas de doute sur un nom, ne pas le citer). Objectif : publier un maximum de clips.
   Lot : `clip.py prepare input/nba/*.mp4 --campagne …` (transcription et signaux en cache, vidéo en erreur sautée).
   **Format boucle** (`loop:` dans le YAML, NBA France depuis le 2026-12-10, durée finale 15–25 s rembobinage
   compris) : `action_start` = point de bouclage. Ordre à l'écran : [action_start → end] · rembobinage accéléré
   inversé (0,7 s, sans son) + bruit d'aspiration synthétisé (`sfx/aspiration.wav`, numpy, ni musique ni droits) ·
   texte « ⏪ Comment ça s'est passé… » · [start → action_start] ; la dernière image rejoint la première quand la
   plateforme relance. CTA juste avant le rembobinage. Choisir `start` **après le dernier changement de plan** qui
   précède (`signals.json` → `cuts`), sinon la fin de l'action précédente apparaît après le ⏪ ; viser ≥ 3 s avant
   l'action et ≥ 4 s après (`check` avertit). Moment impossible à porter à 15 s proprement → `"status": "rejected"`.
   La détection de plans de `signals.json`/ffmpeg n'est PAS fiable (panoramiques pris pour des coupes, vraies coupes
   ratées) : choisir le début en regardant une bande d'images (2/s) avant l'action ; ralenti/gros plan sans tableau
   de score = pas du direct. Fin = le PREMIER endroit propre après 15 s (avant un changement de plan, fin de phrase ou
   pause), jamais plus loin : sinon le clip déborde sur l'action suivante. Si le plan en direct commence < 1,5 s
   avant l'action, avancer `action_start` (point de bouclage) juste avant le geste décisif.
   Sous-titres : `align.py` cale chaque mot relu sur l'horodatage Whisper (alignement global tolérant aux fautes),
   groupes bornés au morceau de vidéo (jamais sur le rembobinage). Tests : `tests/test_clipper_loop.py`.
   Le segment Whisper peut commencer bien avant ses mots (« Il » à 265,7 s, le reste à 273 s) : une ligne relue
   bornée sur ce segment défile sur un silence. `check` avertit « sous-titre sans paroles dessous » (< 30 % des mots
   entendus dans la fenêtre) → retirer la ligne ou la recaler sur les vrais mots.
3. `uv run python clip.py export <slug> [--only 1,3] [--mode track|blur|both] [--quality draft|medium|high]` →
   `output/clips/<slug>/NN_titre.mp4` (1080x1920, ffmpeg `reframe.py` puis composition Remotion « Clip »,
   `renderer/src/clip/`, police Montserrat dans `renderer/public/fonts`) + `NN_titre.txt` (légende par plateforme).
4. `uv run python clip.py planning [--debut AAAA-MM-JJ] [--par-jour 5] [--heures 18:00,18:10,…]` → `output/planning.html`
   (défaut : une séance par jour à 18h, clips à 10 min d'écart ; Content Rewards n'accepte un lien que dans les
   30 min après publication, depuis un compte relié) (page locale :
   checklist de mise en place des comptes + calendrier, meilleur clip de chaque match d'abord en alternant les matchs,
   boutons « copier la légende » par plateforme, cases « posté » en localStorage). Aucune publication automatique.
   Code : `src/clipper/planning.py`. À relancer après chaque nouvel export (les cases cochées sont conservées : clé = slug + n° de clip).
   Ordre : d'abord les matchs de `priority_matches` (YAML de campagne, « NEW HIGHLIGHTS (PRIORITY) » du Notion), puis les autres.
   Produit aussi la version téléphone : `output/planning_mobile.html` (gabarit `src/clipper/templates/planning_mobile.html`,
   publiée en page Claude « Planning NBA France », slug 9a50009c-0bea-4db3-80b7-7b252db8ea77, cases en db par utilisateur)
   et un **dossier par jour** dans `output/clips/` (`01 - jeudi 10 décembre/1 - 12h30 - titre.mp4` : liens physiques
   des clips dans l'ordre de publication + `légendes.txt` avec les textes à copier ; recréés à chaque `planning`, seuls
   les dossiers au format « NN - jour J mois » sont supprimés, jamais ceux des matchs).
5. Interface de validation locale (garder/jeter, ajuster début/fin/accroche, ré-export d'un clip) — plus prioritaire.

Pièces : `src/clipper/schemas.py` (`Campaign` chargée depuis YAML, `Moment` avec `subtitles`/`action_start`/`to_verify`, `MomentList`), `workspace.py`, `transcribe.py`, `signals.py`, `prepare.py`, `check.py`, `campagnes/*.yaml`
(une par campagne, `exemple.yaml` commenté). Recadrage `track` : centre du mouvement après compensation du
panoramique (OpenCV `phaseCorrelate`), lissé, appliqué par `sendcmd` ; `blur` : vidéo entière sur fond flouté.
Sources : uniquement les vidéos fournies par la campagne (NBA France : liens « Highlights » de la page Notion).
Source déjà verticale (le Notion NBA fournit pour chaque match une version 9:16 et une 16:9) : détectée par
`reframe.is_vertical`, mode `native` (mise à l'échelle seule, pas de recadrage) ; préférer la version verticale.

Règles impératives :
- Pas de publication automatique sur TikTok/Instagram/YouTube : l'utilisateur publie lui-même.
- Uniquement des sources autorisées par la campagne ou ses propres vidéos (`source_allowed: true` dans le YAML,
  sinon `clip.py` refuse) ; pas de téléchargement par URL en V1.
- Aucune clé dans le code ni dans un commit ; aucun commit sans accord explicite de l'utilisateur.
- Machine sans GPU NVIDIA (Intel Iris Xe, i5-1334U, 32 Go) : Whisper `small` en int8 sur CPU.
- Ordre de travail : transcription → moments → découpe 9:16 → sous-titres/accroche → validation → (après V1)
  tableau de bord des gains Next.js + Supabase.
