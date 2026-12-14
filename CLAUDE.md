# AI Video Editor — pipeline de montage automatique piloté par IA

Éditeur agentique : analyse des rushs (ffprobe + VLM Claude sur planches contact) → analyse musicale
(librosa : BPM, beats, onsets, sections d'énergie) → génération de `timeline.json` par LLM (Claude,
Structured Outputs) → **validateur déterministe** → rendu motion graphics Remotion (React/TS) en MP4.

## Sous-projets du dépôt

Trois chaînes partagent `src/ffmpeg_utils.py`, le projet Remotion `renderer/` (une composition chacune) et les polices.

| Sous-projet | Lancement | Code | Sorties | Doc |
|---|---|---|---|---|
| **Monteur** : montages de voyage `cinematic-travel` | `main.py`, `/monte` | `src/*.py`, composition `Main` | `output/montages/<nom>/` | ce fichier |
| **Clipping** : vidéo longue → clips 9:16 (NBA France) | `clip.py` | `src/clipper/`, `campagnes/`, composition `Clip` | `output/clips/` | `src/clipper/CLAUDE.md` |
| **Dark fantasy** : compte TikTok d'ambiance VHS | `npx remotion render` | `renderer/src/darkfantasy/`, composition `DarkFantasy` | `output/dark-fantasy/` | section « Dark fantasy » |

## Commandes

```bash
uv sync                                   # deps Python (.venv)
(cd renderer && npm install)              # deps Remotion

uv run python main.py analyze --input ./input [--lut ./luts/dlogm.cube] [--skip-vision] [--force-vision]
uv run python main.py direct  --brief ./brief.txt --format 9:16 [--fps 30] [--duration 30] [--offline] [--style cinematic-travel]
uv run python main.py validate                       # re-valide workspace/timeline.json
uv run python main.py preview                        # Remotion Studio sur la timeline courante (proxies)
uv run python main.py render  --quality high --output ./output/final.mp4 [--no-conform]
uv run python main.py run     --input ./input --brief ./brief.txt --output ./output/final.mp4 [--style cinematic-travel]
uv run python main.py learn-style --name cinematic-travel --video a.mp4 [--video b.mp4 …] [--replace] [--skip-vision] [--sheets DIR] [--remeasure]  # crée ou complète un style
uv run python main.py styles                         # liste les styles appris (styles/*.json)
uv run python main.py sfx                            # banque de bruitages (assets/sfx/bank.json), fichiers présents ou absents
uv run python main.py sfx-add --video v.mp4 --from 1.7 --to 2.2 --name camera_click --kind click [-d "usage"]  # extrait un son

uv run pytest -v                                     # smoke test e2e (sans clé API, ~1 min, rendu Remotion réel → tests/smoke_output.mp4)
(cd renderer && npx tsc --noEmit)                    # typecheck du renderer
```

Option globale : `--workspace DIR` (défaut `./workspace`) : **un workspace par montage**, toujours
`-w workspace/<nom>` (placé avant la commande) avec ses entrées dans `workspace/<nom>_input/{videos,audio}`.
`--offline` = brouillon heuristique sans API.

## Rangement (dans le dépôt et sur le PC)

- `workspace/<nom>/` (catalogue, proxies, conform, détourages, plan, relectures) + `workspace/<nom>_input/` (liens
  physiques vers les rushs et la musique : aucune copie) ; `workspace/clips/` = clipping. Tout est gitignoré et
  régénérable, sauf `plan.json` (à garder). Montages actuels : `coree` (Corée « KOREA », publié), `seoul` (essais v1–v7).
- `output/montages/<nom>/<nom>_vN.mp4` (on garde toutes les versions), `output/clips/` (clipping), `output/dark-fantasy/`.
- `input/` ne sert plus qu'au clipping (`input/nba/`) et au mode `run --input ./input` ; pour un montage, `pick`
  remplit `workspace/<nom>_input`.
- Rushs de l'utilisateur hors du dépôt, rangés `<Voyage Année>/<AAAA-MM-JJ>_<Ville>[_<Moment>]/` (date locale).
  Le nom `DJI_AAAAMMJJhhmmss_…` est à l'heure de l'horloge de la caméra (fuseau dans la mémoire), le `creation_time`
  ffprobe en UTC → recalculer l'heure locale pour ranger un voyage dans un autre fuseau.
- Machine sans GPU NVIDIA (Intel Iris Xe, i5-1334U, 12 threads, 32 Go) : tout le calcul est sur CPU.

## Architecture

```
main.py                 CLI typer + rich (analyze/direct/validate/preview/render/run)
src/config.py           chemins, .env, modèles (VISION_MODEL / DIRECTOR_MODEL), constantes
src/schemas.py          Pydantic v2 strict (extra=forbid) : MediaCatalog, AudioAnalysis, Timeline, TimelineDraft
src/ffmpeg_utils.py     ffprobe JSON, run ffmpeg, échappement filtre lut3d
src/ingest.py           scan input/videos + input/audio, SHA-256, ffprobe, proxies 720p30 (LUT optionnelle)
src/audio_analyzer.py   librosa → workspace/audio_analysis.json
src/video_indexer.py    keyframes (intervalle 1–1.5s ou scenedetect) → planche contact → Claude Vision → cache SHA-256
src/llm.py              client Anthropic + appel structuré (stream, output_config.format, fallbacks serveur)
src/director.py         brief + catalogue + audio → TimelineDraft (LLM) → Timeline → validate_timeline()
src/style_learner.py    montages d'exemple → StyleProfile agrégé (coupes + coupes cachées sous flash, BPM, coups forts, look,
                        effets : flashs et couleur, clignotements ; lectures Claude/manuelles + synthèse) → styles/
src/sfx_bank.py         banque de bruitages : extraction (silences retirés, normalisé), point d'impact `hit_sec`, manifeste
src/mattes.py           détourages PNG RGBA par frame (personne : U2Net ONNX ; clones : différence au fond médian × personne)
src/montage_kit.py      outils du montage écrit par Claude Code (/monte) : planches de tri, sélection, calage musical,
                        bandes horodatées, plan JSON → timeline, planches de relecture du rendu
src/render.py           conform des originaux (réduits pile à la taille du cadre, lanczos, +LUT) / proxies
                        → render_public (hard links) + render_props.json → node
src/clipper/            sous-projet clipping (voir src/clipper/CLAUDE.md) ; clip.py = sa CLI
renderer/               projet Remotion 4 (TS + React 19)
  src/Root.tsx            compositions Main (monteur), Clip (clipping), DarkFantasy + calculateMetadata
  src/clip/ src/darkfantasy/  compositions des deux autres sous-projets
  public/fonts/           Montserrat (Clip) et Grenze Gotisch (DarkFantasy), SIL OFL 1.1 (licences à côté), versionnées
  src/MainComposition.tsx scènes + <Audio> (audio_start_offset) + calques d'overlays
  src/components/         SingleClip (+ filés, clones, silhouette, SubjectFront), NineGridScene, CameraHudOverlay,
                          ShutterFlash, KineticTitle, InsetWindow
  scripts/render.mjs      bundle + selectComposition + renderMedia (h264/aac), progression JSON sur stdout
styles/                 styles appris versionnés (cinematic-travel : style unique de l'utilisateur, complété au fil des exemples)
tests/test_smoke_e2e.py fixtures ffmpeg → ingest → audio → validateur (mock) → rendu Remotion → ffprobe → learn-style
```

## Fichiers d'un workspace (`workspace/<nom>/`, gitignoré)

| Fichier | Produit par | Contenu |
|---|---|---|
| `media_catalog.json` | analyze | `MediaCatalog` : vidéos (original + proxy + analyse VLM), audios, `analysis_cache` par SHA-256 |
| `audio_analysis.json` | analyze | `AudioAnalysis` : bpm, beats, downbeats, strong_beats, onsets, sections, courbe RMS |
| `timeline.json` | direct | `Timeline` validée (source de vérité du montage) |
| `timeline.draft.json` | direct | sortie brute du LLM (`TimelineDraft`) pour debug |
| `validation_report.json` | direct/validate | corrections appliquées par le validateur (snaps, clamps, substitutions) |
| `proxies/` `contact_sheets/` `conform/` | analyze / render | médias dérivés |
| `mattes/` | render | détourages en cache (une séquence PNG par plan/moment, clé = média + plage + taille) |
| `render_public/` `render_props.json` | render/preview | dossier public Remotion (hard links : le serveur Remotion refuse les symlinks) + props |
| `plan.json` `music_match.json` | Claude Code / match-audio | plan compact du montage écrit par Claude Code (`/monte`), calage de la musique |
| `sheets/` `strips/` `review/` | sheets / strips / review | planches de tri, bandes horodatées, planches de relecture du rendu |

## Schémas clés (src/schemas.py)

- Temps toujours en **secondes (float)** côté Python ; le renderer convertit en frames (`Math.round(t*fps)`).
- `Timeline` : `format` (`9:16`→1080x1920, `16:9`→1920x1080), `fps` (30|60), `duration_sec`, `audio`
  (`AudioTrackRef` avec `audio_start_offset` = position dans la musique au temps 0), `scenes`, `overlays`.
- `scenes` : union discriminée par `type` — `single` (`clip`, `zoom_punch`) | `nine_grid` (`cells` ×9, `reveal` `all|beats`, `reveal_times`).
- `ClipRef` : `clip_id`, `in_sec`, `out_sec`, `speed`, `path` (original absolu, rempli par le validateur).
  Invariant : `out_sec - in_sec == (end - start) * speed`.
- `overlays` : `camera_hud` | `shutter_flash` (`at`, `frames` 2–4, `color` white|black|warm = light leak|red = voile rouge|
  negative = image inversée) |
  `kinetic_title` (`position` center|top|bottom|lower_third|split = deux mots écartés gauche/droite ; `style`
  minimal|bold|outline|giant = un mot sur toute la largeur ; `color` hex) | `inset` (fenêtre d'un autre plan : `clip`,
  centre `x`/`y`, `width` en fraction du cadre, même format que le cadre) |
  `sfx` (`at` = instant où tombe l'impact du son, `sound` = nom dans la banque, `volume` ; `hit_sec`/`duration` remplis
  par le validateur ; le son démarre à `at - hit_sec`). `single` peut aussi porter `alt` + `switches` (clignotement
  entre deux moments d'un plan fixe), `clicks` (clics synthétiques), `whip_in` (filé depuis le plan précédent : flou
  horizontal SVG + glissement, jamais sur la 1re scène), `subject_front` (la personne détourée repasse au-dessus des
  titres = titre derrière la personne), `silhouettes` (instants où la personne est remplie de blanc 3 images) et
  `clones` (`CloneLayer` : `clip` = même rush à un autre moment, `at` = apparition ; plage = (durée − at) × speed).
- `StyleProfile` v2 (styles/*.json) : un style = plusieurs `examples` (`StyleExample` : sha256, coupes,
  `pacing`, `look`, `reading` propres à chaque montage) + agrégats `pacing`/`look` + `reading` de synthèse
  (`summary`, `structure`, `title_style`, `transitions`, `color_grade`, `editing_rules`, `source`
  claude|manual|metrics) injectée dans le prompt du directeur via `--style` (section « STYLE REFERENCE »).
  `StyleExample.effects` / `StyleProfile.effects` (`StyleEffects`) : flashs (`at`, `frames`, couleur
  white|cream|warm|red|leak = brûlure rouge→crème|black), part des flashs sur une coupe, coupes cachées, part des
  coupes sur un coup fort de la musique (onset ≥ 60 % du 95e centile, ±100 ms), clignotements.
- `TimelineDraft` : projection *plate* de Timeline envoyée au LLM (tous champs requis, aucune union) pour
  rester dans les limites des Structured Outputs ; convertie par `draft_to_timeline()`.

## Invariants garantis par `validate_timeline()` (ne jamais les casser)

1. Chaque `clip_id`/fichier existe (sinon substitution + warning dans le rapport).
2. `0 <= in_sec < out_sec <= clip_duration` (marge d'une frame source).
3. Scènes contiguës : première à 0.0, `scene[i].end == scene[i+1].start`, dernière = `duration_sec` → ni trou noir ni chevauchement.
4. Chaque cut est snappé au beat/onset le plus proche si |Δ| ≤ 120 ms (priorité strong_beats/downbeats > beats > onsets), puis quantifié à la frame.
5. Overlays bornés à `[0, duration_sec]`, flashs snappés sur cut/strong beat ; bruitages snappés sur cut > strong beat >
   beat > onset, son absent de la banque (ou de la machine) supprimé (`sfx_dropped`).
6. Effets : `whip_in` faux sur la 1re scène ; silhouettes dans `[0, durée − 3 images]` ; clone trop près de la fin de
   scène supprimé (`clone_dropped`), clone pris dans un autre rush signalé (`clone_other_clip`) ; plage source des
   fenêtres (`inset`) et clones clampée comme celle des plans.

## Conventions

- Python 3.13 (3.11–3.14 acceptés, pas 3.15), typage complet, `from __future__ import annotations`, Pydantic v2 `extra="forbid"`.
- Toute nouvelle option de montage = champ dans `schemas.py` + type miroir dans `renderer/src/types.ts` + règle dans le validateur.
- Les binaires externes passent par `src/ffmpeg_utils.py` (jamais de `shell=True`).
- Modèles par défaut : `claude-opus-5-5` (surchargeables via `VISION_MODEL` / `DIRECTOR_MODEL`) ; les appels
  utilisent `output_config.format` (JSON schema via `anthropic.transform_schema`) + fallbacks serveur (`fallbacks="default"`).
- Le rendu final utilise les **originaux** (conform des segments utilisés, réduits pile à la taille du cadre, LUT appliquée à
  ce moment : rendu 2,4× plus rapide et plus net qu'en laissant Remotion réduire la 4K) ; la preview utilise les **proxies**.
- Remotion : toutes les dépendances `@remotion/*` à la même version exacte. Navigateur : `REMOTION_BROWSER_EXECUTABLE`
  sinon auto-détection (`/opt/pw-browsers`) sinon téléchargement Remotion.
- Messages CLI en français ; code et identifiants en anglais.
- Aucune clé dans le code ni dans un commit ; **aucun commit sans accord explicite** de l'utilisateur ; jamais de
  publication automatique sur les réseaux (il publie lui-même). Dépôt GitHub **public** : rien de personnel dans les
  fichiers versionnés (chemins du PC, noms de proches : dans la mémoire de Claude Code, pas ici).

## Styles (montages d'exemple)

- Ne jamais versionner les vidéos d'exemple (droits d'auteur, taille) : seules les fiches `styles/*.json` le sont.
- `learn-style` exclut automatiquement l'écran de fin TikTok/Reels (frames finales sombres et fixes) ; `--end` force la fin utile.
- Un style reproduit un *esprit* (rythme, titres, transitions, structure), jamais le contenu du montage source.
- L'utilisateur veut UN style unique (`cinematic-travel`) qui regroupe tous ses exemples : ajouter les nouveaux
  montages avec `learn-style --name cinematic-travel --video …` (doublons ignorés par SHA-256), ne pas créer un style par vidéo.
- Avec clé API : lecture Claude Vision par exemple + synthèse de tous les exemples. Sans clé : mesures seules,
  la lecture de synthèse existante (`manual`/`claude`) est conservée.
- **Sans clé API (cas actuel)**, Claude Code fait la lecture : `learn-style --skip-vision --sheets <dossier>` écrit une
  planche contact dense par exemple (1 image / 0,25 s, horodatée, nommée par les 8 premiers caractères du SHA-256) ;
  Claude Code les regarde, puis écrit `source` (description courte) et `reading` (`source: manual`) de chaque exemple
  et la synthèse dans `styles/cinematic-travel.json` (via un script qui charge/sauve le `StyleProfile`).
  `--remeasure` recalcule les mesures des exemples déjà présents en gardant leurs lectures.
- `cinematic-travel` : 12 exemples (le 2026-12-14), lectures et synthèse rédigées à la main (`manual`). Constats mesurés :
  ~75 % des coupes sur un coup fort de la musique (pas sur chaque beat), plan médian 0,6 s, flashs dans 6 exemples
  sur 10 mesurés (87 % sur une coupe, surtout brûlures rouge→crème et blancs), clignotement dans 2.
- Effets des exemples **dans le moteur** depuis le 2026-12-14 : image négative, silhouette blanche, titre derrière la
  personne, clones, fenêtres incrustées, filés. **Pas encore** : main devant l'objectif (à filmer), texte qui change de
  couleur sur un temps.

## Montage écrit par Claude Code (`/monte`, sans clé API)

Méthode complète dans `.claude/skills/monte/SKILL.md` (tri, musique, plan, rendu, relecture, livraison, variation).
Claude Code regarde les images et décide ; `src/montage_kit.py` fait le mécanique :

```bash
uv run python main.py sheets --src "<rushs>" --out workspace/x/sheets --lut luts/dlog_0907.cube  # planches #N (3 vignettes/rush) + index.json
uv run python main.py pick --sheets workspace/x/sheets --input workspace/x_input "#12" 0080     # liens physiques → x_input/videos
uv run python main.py -w workspace/x match-audio --example ex.mp4 --track musique.mp3           # vitesse + départ + grille de coupes de l'exemple
uv run python main.py music --track musique.mp3 --input workspace/x_input --speed 1.1625        # x_input/audio/<nom>_x1.1625.wav
uv run python main.py -w workspace/x strips [0080 0200 …]                                       # bandes horodatées (proxies, LUT comprise)
uv run python main.py -w workspace/x plan --plan workspace/x/plan.json                          # plan compact → timeline validée
uv run python main.py -w workspace/x review --video output/montages/x/x_v1.mp4                  # overview / scenes / moments.jpg
```

- `match-audio` : balayage de vitesse (rééchantillonnage, comme les versions sped up / slowed) × corrélation des
  chromas ; retrouve x1.1625 / départ 0,72 s sur l'exemple de la Corée. Départ = `audio.offset` du plan : un temps de
  l'exemple = le même temps de la timeline. Grille : coupes de la banque de style si l'exemple y est (même SHA-256).
- Plan JSON : scènes `end` (+ `start` facultatif), `clip` = clip_id ou morceau unique du nom de fichier, `in`, `speed`,
  champs de `SingleScene` ; `alt`/`clones` sur le même rush par défaut ; overlays de la Timeline (`inset` : `clip` + `in`).
  `plan` signale un rush utilisé deux fois (règle de l'utilisateur). Les plans restent dans `workspace/<nom>/plan.json`.
- `styles/journal.md` (versionné) : une entrée par montage livré (accroche, drop, effets, retours) ; `/monte` le lit
  pour varier d'un montage à l'autre tout en gardant le style.

## Détourages (`src/mattes.py`)

- Générés par `prepare_render` pour les scènes `subject_front` / `silhouettes` / `clones`, à partir des médias déjà
  placés dans `render_public` (mêmes couleurs, LUT comprise) : image k = instant `in_sec + k*speed/fps` (comme
  Remotion), cadrage `cover` à la taille de la composition. PNG RGBA (pixels transparents à zéro), cache
  `workspace/mattes/`, liens dans `render_public/mattes/` ; le renderer lit `subject_matte` / `clones[].matte`
  (`{dir, count}`). Échec → effet retiré de la scène, le rendu continue.
- Personne : U2Net human seg (`models/u2net_human_seg.onnx`, ≈170 Mo, **gitignoré**, téléchargé au premier besoin depuis
  les releases rembg), onnxruntime CPU, lissage temporel 3 images. Clones : écart au fond médian du plan (tous ses
  segments, 3 images/s) × masque de personne élargi → seules les personnes qui bougent sont clonées (pas les voitures ni
  la pluie). Il faut un plan sur trépied où la personne traverse le cadre ; > 35 % de l'image qui bouge = avertissement.
- Le calque « sujet devant » et les clones reprennent exactement le mouvement de la scène (`useSceneMotion` : punch-in
  et filés) pour rester superposés au pixel.

## Bruitages (`assets/sfx/`)

- `bank.json` (versionné) : `SfxBank` → `SfxSound` (`name`, `file` relatif à `assets/sfx/`, `kind`
  riser|impact|click|shutter|ding|whoosh|foley, `duration`, `hit_sec`, `description`, `source`, `versioned`).
- Fichiers extraits de vidéos tierces dans `assets/sfx/bank/` : **gitignorés** (licence inconnue), présents seulement sur
  le PC de l'utilisateur ; seuls les sons générés par le projet (`click.wav` → `shutter_synth`) sont versionnés.
  Les 10 sons actuels viennent de `exemple/ssstik.io_1797205742837.mp4` (timeline « Steal my favorite Sound Effects » :
  bornes lues sur les étiquettes et les silences).
- `hit_sec` : fin d'un riser (pic d'énergie), sinon attaque (50 % du pic). Un riser posé sur une coupe démarre donc avant.
- Le directeur LLM reçoit la liste (« SOUND EFFECTS ») et remplit `TimelineDraft.sound_effects` ; titre : `DraftTitle.color`.

## Clipping (`clip.py`, `src/clipper/`, `campagnes/`)

Documentation complète dans **`src/clipper/CLAUDE.md`** : la lire avant tout travail de clipping (déroulé sans clé
API, règles de la campagne NBA France, format boucle, sous-titres, planning). Ne jamais modifier le comportement du
monteur (`main.py`) pour le clipping.

## Dark fantasy (`renderer/src/darkfantasy/`)

Compte TikTok d'ambiance (tendance « 80s dark fantasy », VHS + dungeon synth), univers du Codex de l'utilisateur.
Composition `DarkFantasy` (1080x1920, 15 s) : décor shader rendu image par image (`ShaderScene.tsx`, décors dans
`scenes/`, ex. `codexSky.ts`) + passe VHS (`vhs.ts`) + phrase de lore révélée mot par mot en Grenze Gotisch.
Props : `text`, `textAt` (s), `vhs` (0–1), `osd` (« PLAY ▶ »). Exportée **sans musique** (son tendance ajouté dans
TikTok). Rendu (~1 min pour 15 s) :

```bash
cd renderer && npx remotion render src/index.ts DarkFantasy ../output/dark-fantasy/<nom>.mp4 --gl=angle \
  --props '{"text": "The castle never closes its eyes.", "textAt": 1.2, "vhs": 1, "osd": true}'
```

## Pièges connus

- **Python 3.13 obligatoire** (`.python-version`) : faster-whisper (ctranslate2) n'a pas de roue pour 3.15 ; `requires-python` est borné à `<3.15`.

- Le serveur de fichiers Remotion refuse les **symlinks** (404) : `render_public/media` contient des hard links (repli copie).
- `anthropic` ≥ 1.x embarque **httpx2** (pas httpx) : les tests simulent Claude via `httpx2.MockTransport` (`tests/conftest.py`).
- Le validateur cale `audio_start_offset` sur le beat le plus proche (≤ 120 ms) : la durée peut perdre quelques ms en fin de musique.
- Les tests partagent `tests/workspace` et dépendent de l'ordre du fichier : lancer la suite complète, pas un test isolé.
- Les avertissements « Memory reported by CGroup » de Remotion en conteneur sont sans conséquence.
