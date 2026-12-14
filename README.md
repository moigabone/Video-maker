# video-maker

Atelier vidéo piloté par IA : des rushs et une musique en entrée, un MP4 monté sur le rythme en sortie.
Trois sous-projets partagent le même moteur de rendu ([Remotion](https://www.remotion.dev/), React/TS) et ffmpeg :

| Sous-projet | Ce qu'il fait | Lancement |
|---|---|---|
| **Monteur** | montages de voyage courts (11–15 s) dans un style appris sur des montages d'exemple | `main.py`, ou `/monte` dans Claude Code |
| **Clipping** | découpe une vidéo longue (match, stream) en clips verticaux sous-titrés pour des campagnes de clipping | `clip.py` |
| **Dark fantasy** | courtes vidéos d'ambiance VHS (décor shader + phrase de lore) pour un compte TikTok | composition Remotion `DarkFantasy` |

## Installation

Prérequis : Python 3.13 (pas 3.15) + [uv](https://docs.astral.sh/uv/), Node ≥ 20, ffmpeg/ffprobe.

```bash
uv sync && (cd renderer && npm install)
uv run pytest -v          # tests sans clé API (vidéos synthétiques + vrai rendu Remotion)
```

## Monteur

1. **Analyse des rushs** : métadonnées, proxies 720p (LUT D-Log optionnelle), planches contact.
2. **Analyse musicale** (librosa) : BPM, temps, coups forts, sections, drop.
3. **Montage** : une timeline JSON, puis un **validateur déterministe** qui cale chaque coupe sur la musique
   (≤ 120 ms), sans trou noir ni chevauchement, et répare les erreurs.
4. **Rendu Remotion** : punch-in, filés, mosaïque 3x3, flashs et brûlures, négatif, silhouette blanche, titre
   derrière la personne (détourage U2Net), clones, fenêtres incrustées, titres animés, bruitages.

Deux façons d'écrire le montage :

- **Sans clé API (`/monte` dans Claude Code)** : Claude Code trie les rushs sur des planches, cale la musique,
  écrit un plan JSON, rend, relit le rendu image par image et livre avec la légende.
  Méthode : [.claude/skills/monte/SKILL.md](.claude/skills/monte/SKILL.md).

  ```bash
  uv run python main.py sheets --src "<rushs>" --out workspace/japon/sheets --lut luts/dlog_0907.cube
  uv run python main.py pick --sheets workspace/japon/sheets --input workspace/japon_input "#12" "#40"
  uv run python main.py -w workspace/japon analyze --input workspace/japon_input --lut luts/dlog_0907.cube --skip-vision
  uv run python main.py -w workspace/japon plan --plan workspace/japon/plan.json
  uv run python main.py -w workspace/japon render --quality high --output output/montages/japon/japon_v1.mp4
  ```

- **Avec une clé API Anthropic** (`cp .env.example .env`) : Claude Vision décrit les rushs et Claude écrit la
  timeline à partir d'un brief.

  ```bash
  uv run python main.py -w workspace/japon run --input workspace/japon_input --brief brief.txt \
    --style cinematic-travel --format 16:9 --output output/montages/japon/japon_v1.mp4
  ```

**Style** : `styles/cinematic-travel.json` regroupe les mesures (rythme, coupes sur les coups forts, flashs) et les
lectures de 12 montages d'exemple ; `learn-style` en ajoute. Les vidéos d'exemple ne sont jamais versionnées.
`styles/journal.md` garde une trace de chaque montage livré pour varier le suivant.

## Clipping

`clip.py prepare` (transcription Whisper au mot, pics sonores, changements de plan) → choix des moments →
`clip.py check` → `clip.py export` (recadrage 9:16 qui suit l'action, sous-titres, accroche, format boucle) →
`clip.py planning` (calendrier de publication local). Publication toujours manuelle.
Détails : [src/clipper/CLAUDE.md](src/clipper/CLAUDE.md).

## Dark fantasy

```bash
cd renderer && npx remotion render src/index.ts DarkFantasy ../output/dark-fantasy/test.mp4 --gl=angle
```

## Rangement

```
main.py  clip.py             CLI du monteur et du clipping
src/                         monteur (ingest, audio, validateur, rendu, montage_kit…) ; src/clipper/ = clipping
renderer/                    Remotion : compositions Main, Clip, DarkFantasy ; public/fonts (SIL OFL 1.1)
styles/  assets/sfx/         style appris + journal ; manifeste des bruitages (sons tiers non versionnés)
campagnes/                   campagnes de clipping (YAML)
workspace/<nom>/             un montage : catalogue, proxies, plan, caches (gitignoré)
workspace/<nom>_input/       ses rushs et sa musique (liens physiques, gitignoré)
output/montages/<nom>/       ses rendus ; output/clips/ (clipping) ; output/dark-fantasy/
```

Architecture, schémas, invariants du validateur et conventions : [CLAUDE.md](CLAUDE.md).
