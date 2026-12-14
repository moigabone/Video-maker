"""Boîte à outils du montage écrit par Claude Code (commande /monte, sans clé API).

Claude Code regarde les images et décide ; ces fonctions font le travail mécanique :
- `rush_sheets`  : planches de tri d'un dossier entier de rushs (3 vignettes par rush, LUT appliquée) + `index.json` ;
- `pick_rushes`  : liens physiques des rushs retenus vers `<input>/videos` ;
- `match_audio`  : vitesse et départ d'une musique dans un montage d'exemple (versions sped up / slowed) ;
- `example_cut_grid` : coupes du montage d'exemple (banque de style si l'exemple y est, sinon détection) ;
- `prepare_music`: la musique à la bonne vitesse dans `<input>/audio` ;
- `rush_strips`  : bandes horodatées des rushs du catalogue (proxies) pour choisir les points d'entrée ;
- `plan_to_timeline` : plan JSON compact → `Timeline` (le validateur fait le reste) ;
- `review_sheets`: planches de relecture du rendu (vue d'ensemble, un plan par case, moments à effet).
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import tempfile
import unicodedata
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import TypeAdapter

from .config import PROJECT_ROOT, VIDEO_EXTENSIONS
from .ffmpeg_utils import FFmpegError, ffmpeg_stdout, ffprobe_json, lut3d_filter, run_ffmpeg
from .ingest import sha256_file, short_hash
from .schemas import (
    AudioTrackRef,
    ClipRef,
    CloneLayer,
    MediaCatalog,
    NineGridScene,
    Overlay,
    SingleScene,
    StyleProfile,
    Timeline,
    VideoAsset,
    load_model,
)

Log = Callable[[str], None]

SHEET_INDEX = "index.json"
THUMB_W, THUMB_H = 240, 135
THUMB_POSITIONS = (0.15, 0.5, 0.85)
LABEL_H = 18
MATCH_SR = 11025
MATCH_HOP = 256
_OVERLAY = TypeAdapter(Overlay)


def _noop(_: str) -> None:
    pass


def slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_text.lower()).strip("_") or "piste"


# --------------------------------------------------------------------------------------------- images

_FONT_CANDIDATES = (
    PROJECT_ROOT / "renderer" / "public" / "fonts" / "Montserrat.ttf",
    Path("C:/Windows/Fonts/arial.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
)


def _font(size: int = 13) -> ImageFont.ImageFont:
    """Police TrueType avec accents si possible (celle par défaut de Pillow n'a pas « é »)."""
    for path in _FONT_CANDIDATES:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def _open(path: Path) -> Image.Image:
    with Image.open(path) as im:  # fermé tout de suite (Windows verrouille les fichiers ouverts)
        return im.convert("RGB")


def _tile(images: Sequence[Image.Image], labels: Sequence[str], cols: int) -> Image.Image:
    w = max(im.width for im in images)
    h = max(im.height for im in images)
    rows = math.ceil(len(images) / cols)
    sheet = Image.new("RGB", (cols * w, rows * (h + LABEL_H)), "black")
    draw, font = ImageDraw.Draw(sheet), _font()
    for k, (im, label) in enumerate(zip(images, labels)):
        x, y = (k % cols) * w, (k // cols) * (h + LABEL_H)
        sheet.paste(im, (x, y + LABEL_H))
        draw.text((x + 3, y + 2), label, fill="yellow", font=font)
    return sheet


def _stack(rows: Sequence[Image.Image]) -> Image.Image:
    sheet = Image.new("RGB", (max(r.width for r in rows), sum(r.height for r in rows)), "black")
    y = 0
    for r in rows:
        sheet.paste(r, (0, y))
        y += r.height
    return sheet


def _frames(video: str | Path, out_dir: Path, *, fps: float, width: int, start: float = 0.0,
            duration: float | None = None) -> list[Path]:
    """Images régulières d'une vidéo (`start` + k/fps), mises à l'échelle, en JPEG dans `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    args = (["-ss", f"{start:.3f}"] if start > 0 else []) + ["-i", str(video)]
    if duration:
        args += ["-t", f"{duration:.3f}"]
    run_ffmpeg([*args, "-vf", f"fps={fps:g},scale={width}:-2", "-q:v", "3", str(out_dir / "%04d.jpg")])
    return sorted(out_dir.glob("*.jpg"))


def _frame_at(video: str | Path, t: float, dst: Path, width: int, vf: str | None = None) -> Path | None:
    filters = f"scale={width}:-2" + (f",{vf}" if vf else "")
    try:
        run_ffmpeg(["-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1", "-vf", filters, "-q:v", "3", str(dst)])
    except FFmpegError:
        return None
    return dst if dst.exists() else None


# --------------------------------------------------------------------------------------------- tri des rushs

@dataclass
class RushEntry:
    index: int
    file: str
    path: str
    duration: float


def list_rushes(src: Path) -> list[Path]:
    """Vidéos d'un dossier (récursif, sans les .LRF de DJI), dans l'ordre des noms (= ordre de tournage chez DJI)."""
    found = [p for p in src.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS and not p.name.startswith(".")]
    return sorted(found, key=lambda p: (p.name.lower(), str(p)))


def _duration(path: Path) -> float:
    try:
        return float(ffprobe_json(path).get("format", {}).get("duration") or 0.0)
    except (FFmpegError, ValueError):
        return 0.0


def rush_sheets(src: str | Path, out: str | Path, *, lut: str | Path | None = None, per_page: int = 24, workers: int = 6,
                log: Log = _noop) -> list[Path]:
    """Planches de tri : `per_page` rushs par page, 3 vignettes chacun (15 / 50 / 85 %), numérotés #N → `index.json`."""
    src, out = Path(src), Path(out)
    rushes = list_rushes(src)
    if not rushes:
        raise FileNotFoundError(f"Aucune vidéo ({', '.join(sorted(VIDEO_EXTENSIONS))}) dans {src}")
    thumbs = out / "th"
    thumbs.mkdir(parents=True, exist_ok=True)
    log(f"{len(rushes)} rushs trouvés dans {src}")
    with ThreadPoolExecutor(workers) as ex:
        durations = list(ex.map(_duration, rushes))
    entries = [RushEntry(i, p.name, str(p.resolve()), round(d, 2)) for i, (p, d) in enumerate(zip(rushes, durations))]
    lut_vf = lut3d_filter(lut)

    def thumb_path(e: RushEntry, k: int) -> Path:
        return thumbs / f"{Path(e.file).stem}_{short_hash(e.path, 6)}_{k}.jpg"

    def make_thumb(job: tuple[RushEntry, int, float]) -> None:
        e, k, frac = job
        dst = thumb_path(e, k)
        if not dst.exists() and e.duration > 0:
            if _frame_at(e.path, e.duration * frac, dst, THUMB_W, lut_vf) is None:
                log(f"[yellow]vignette impossible : {e.file} à {e.duration * frac:.1f}s[/yellow]")

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(make_thumb, [(e, k, f) for e in entries for k, f in enumerate(THUMB_POSITIONS)]))

    block_w = len(THUMB_POSITIONS) * THUMB_W + 12
    font = _font(14)
    pages: list[Path] = []
    for p0 in range(0, len(entries), per_page):
        chunk = entries[p0:p0 + per_page]
        rows = math.ceil(len(chunk) / 2)
        page = Image.new("RGB", (2 * block_w, rows * (THUMB_H + LABEL_H + 4)), "black")
        draw = ImageDraw.Draw(page)
        for n, e in enumerate(chunk):
            x0, y0 = (n % 2) * block_w, (n // 2) * (THUMB_H + LABEL_H + 4)
            draw.text((x0 + 3, y0 + 2), f"#{e.index}  {Path(e.file).stem}  {e.duration:.0f}s", fill="yellow", font=font)
            for k in range(len(THUMB_POSITIONS)):
                f = thumb_path(e, k)
                if f.exists():
                    im = _open(f)
                    im.thumbnail((THUMB_W, THUMB_H))
                    page.paste(im, (x0 + k * THUMB_W + (THUMB_W - im.width) // 2, y0 + LABEL_H))
        dst = out / f"page_{p0 // per_page:02d}.jpg"
        page.save(dst, quality=82)
        pages.append(dst)
    (out / SHEET_INDEX).write_text(json.dumps({"source": str(src.resolve()), "lut": str(lut) if lut else None,
                                               "rushes": [asdict(e) for e in entries]}, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    log(f"{len(pages)} planche(s) → {out}")
    return pages


def load_sheet_index(sheets_dir: str | Path) -> list[RushEntry]:
    path = Path(sheets_dir) / SHEET_INDEX
    if not path.exists():
        raise FileNotFoundError(f"{path} absent : lancez d'abord `sheets`")
    return [RushEntry(**r) for r in json.loads(path.read_text(encoding="utf-8"))["rushes"]]


def resolve_picks(entries: Sequence[RushEntry], picks: Sequence[str]) -> list[RushEntry]:
    """`#12` = numéro sur les planches ; sinon un morceau unique du nom de fichier (ex. `0080`)."""
    chosen: list[RushEntry] = []
    for raw in picks:
        token = raw.strip()
        if not token:
            continue
        if token.startswith("#"):
            idx = int(token[1:])
            if not 0 <= idx < len(entries):
                raise ValueError(f"{token} : hors des planches (#0 à #{len(entries) - 1})")
            e = entries[idx]
        else:
            matches = [e for e in entries if token.lower() in e.file.lower()]
            if len(matches) != 1:
                found = ", ".join(m.file for m in matches[:5]) or "aucun"
                raise ValueError(f"« {token} » doit désigner un seul rush (trouvés : {found})")
            e = matches[0]
        if e not in chosen:
            chosen.append(e)
    return chosen


def pick_rushes(sheets_dir: str | Path, picks: Sequence[str], input_dir: str | Path, log: Log = _noop) -> list[Path]:
    """Lie (hard link, sinon copie) les rushs choisis dans `<input_dir>/videos`."""
    dest = Path(input_dir) / "videos"
    dest.mkdir(parents=True, exist_ok=True)
    linked: list[Path] = []
    for e in resolve_picks(load_sheet_index(sheets_dir), picks):
        target = dest / e.file
        if not target.exists():
            try:
                os.link(e.path, target)
            except OSError:
                shutil.copy2(e.path, target)
                log(f"[yellow]copie (lien physique impossible) : {e.file}[/yellow]")
        linked.append(target)
    log(f"{len(linked)} rush(s) dans {dest}")
    return linked


# --------------------------------------------------------------------------------------------- musique

def prepare_music(track: str | Path, input_dir: str | Path, *, speed: float = 1.0, log: Log = _noop) -> Path:
    """Musique (fichier audio ou vidéo) → `<input_dir>/audio/<nom>[_x<vitesse>].wav`.

    Vitesse ≠ 1 : rééchantillonnage (tempo ET hauteur), comme les versions « sped up » / « slowed » des réseaux.
    """
    if not 0.5 <= speed <= 2.0:
        raise ValueError(f"vitesse hors limites (0.5–2) : {speed}")
    track = Path(track)
    streams = [s for s in ffprobe_json(track).get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise ValueError(f"pas de piste audio dans {track}")
    sr = int(streams[0].get("sample_rate") or 44100)
    dest = Path(input_dir) / "audio"
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / (slug(track.stem) + ("" if abs(speed - 1) < 1e-9 else f"_x{speed:g}") + ".wav")
    af = "anull" if abs(speed - 1) < 1e-9 else f"asetrate={round(sr * speed)},aresample={sr}"
    run_ffmpeg(["-i", str(track), "-vn", "-af", af, "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out)])
    others = [p.name for p in dest.iterdir() if p.is_file() and p.resolve() != out.resolve()]
    if others:
        log(f"[yellow]autres pistes dans {dest} : {', '.join(others)} — analyze prend la 1re par ordre alphabétique,"
            " retirez-les[/yellow]")
    log(f"musique → {out}")
    return out


@dataclass
class AudioMatch:
    speed: float          # vitesse de lecture de la musique dans l'exemple (1.1625 = accélérée de 16 %)
    offset: float         # départ dans la musique à cette vitesse = `audio.offset` du plan
    source_offset: float  # départ dans le fichier d'origine
    score: float          # similarité chroma moyenne (≈ 1 : même morceau, même calage)


def _decode(path: str | Path, sr: int, duration: float | None = None) -> np.ndarray:
    args = ["-i", str(path), "-vn", "-ac", "1", "-ar", str(sr)] + (["-t", f"{duration:.3f}"] if duration else [])
    return np.frombuffer(ffmpeg_stdout([*args, "-f", "f32le", "-"]), dtype=np.float32).copy()


def _chroma(y: np.ndarray) -> np.ndarray:
    import librosa

    c = librosa.feature.chroma_stft(y=y, sr=MATCH_SR, hop_length=MATCH_HOP, n_fft=2048)
    norm = np.linalg.norm(c, axis=0, keepdims=True)
    return np.where(norm > 1e-6, c / np.maximum(norm, 1e-6), 0.0)


def _best_lag(ex: np.ndarray, tr: np.ndarray) -> tuple[float, int]:
    from scipy.signal import correlate

    n = ex.shape[1]
    if tr.shape[1] < n:
        return -1.0, 0
    corr = sum(correlate(tr[i], ex[i], mode="valid", method="fft") for i in range(ex.shape[0]))
    lag = int(np.argmax(corr))
    active = max(1, int((np.abs(ex).sum(axis=0) > 0).sum()))
    return float(corr[lag]) / active, lag


def match_audio(example: str | Path, track: str | Path, *, speed_range: tuple[float, float] = (0.7, 1.4),
                example_sec: float = 20.0, log: Log = _noop) -> AudioMatch:
    """Retrouve à quelle vitesse et à partir d'où `track` joue dans `example` (les bruitages de l'exemple gênent peu).

    Balaye la vitesse (pas de 1 % puis 0,25 %) ; à chaque vitesse, corrélation des chromas sur le décalage.
    """
    import soxr

    src_sr = 22050
    ex = _decode(example, MATCH_SR, example_sec)
    if len(ex) < 3 * MATCH_SR:
        raise ValueError(f"{example} : moins de 3 s de son")
    raw = _decode(track, src_sr)
    ex_c = _chroma(ex)
    cache: dict[float, tuple[float, int]] = {}

    def evaluate(r: float) -> tuple[float, int]:
        r = round(float(r), 4)
        if r not in cache:  # lire `raw` r fois plus vite = le considérer échantillonné à src_sr*r
            cache[r] = _best_lag(ex_c, _chroma(soxr.resample(raw, src_sr * r, MATCH_SR, quality="LQ")))
        return cache[r]

    lo, hi = speed_range
    log(f"balayage des vitesses {lo:g} → {hi:g}…")
    for r in np.arange(lo, hi + 1e-9, 0.01):
        evaluate(r)
    coarse = max(cache, key=lambda r: cache[r][0])
    for r in np.arange(coarse - 0.0125, coarse + 0.0126, 0.0025):
        if r > 0:
            evaluate(r)
    best = max(cache, key=lambda r: cache[r][0])
    score, lag = cache[best]
    offset = lag * MATCH_HOP / MATCH_SR
    return AudioMatch(speed=best, offset=round(offset, 3), source_offset=round(offset * best, 3), score=round(score, 3))


def example_cut_grid(example: str | Path, log: Log = _noop) -> tuple[list[float], str]:
    """Coupes du montage d'exemple : celles de la banque de style s'il y est (même SHA-256), sinon détectées."""
    from .style_learner import STYLES_DIR, detect_cuts

    digest = sha256_file(Path(example))
    for path in sorted(STYLES_DIR.glob("*.json")):
        try:
            profile = load_model(path, StyleProfile)
        except Exception:
            continue
        for ex in profile.examples:
            if ex.sha256 == digest and ex.cut_times:
                return list(ex.cut_times), f"banque de style ({path.stem} : {ex.source[:60]})"
    log("exemple absent de la banque : détection des coupes…")
    return detect_cuts(example, _duration(Path(example))), "détection (coupes cachées sous un flash non vues)"


# --------------------------------------------------------------------------------------------- rushs du catalogue

def resolve_clip(catalog: MediaCatalog, token: str) -> VideoAsset:
    """clip_id exact, sinon morceau unique du nom de fichier (ex. `0080`)."""
    found = catalog.video(token)
    if found:
        return found
    t = token.lower()
    matches = [v for v in catalog.videos if t in Path(v.rel_path).name.lower()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ValueError(f"aucun rush du catalogue ne correspond à « {token} »")
    raise ValueError(f"« {token} » est ambigu : {', '.join(Path(m.rel_path).name for m in matches[:5])}")


def rush_strips(catalog: MediaCatalog, tokens: Sequence[str], out: str | Path, *, width: int = 200, cols: int = 12,
                log: Log = _noop) -> list[Path]:
    """Une bande horodatée par rush (4 images/s jusqu'à 12 s, 2 jusqu'à 40 s, sinon 1), depuis les proxies (LUT comprise)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    videos = [resolve_clip(catalog, t) for t in tokens] if tokens else list(catalog.videos)
    made: list[Path] = []
    for v in videos:
        dst = out / f"{Path(v.rel_path).stem}.jpg"
        if not dst.exists():
            fps = 4 if v.duration <= 12 else 2 if v.duration <= 40 else 1
            with tempfile.TemporaryDirectory() as td:
                frames = _frames(v.proxy_path or v.path, Path(td), fps=fps, width=width)
                if not frames:
                    log(f"[yellow]aucune image pour {v.rel_path}[/yellow]")
                    continue
                _tile([_open(f) for f in frames], [f"{k / fps:.2f}" for k in range(len(frames))], cols).save(dst, quality=82)
        made.append(dst)
        log(f"{v.clip_id}  {Path(v.rel_path).name}  {v.duration:.1f}s → {dst.name}")
    return made


# --------------------------------------------------------------------------------------------- plan → timeline

def _ref(catalog: MediaCatalog, token: str, in_sec: float, span: float, speed: float) -> ClipRef:
    v = resolve_clip(catalog, token)
    return ClipRef(clip_id=v.clip_id, in_sec=in_sec, out_sec=in_sec + span * speed, speed=speed)


def plan_to_timeline(plan: dict[str, Any], catalog: MediaCatalog) -> Timeline:
    """Plan compact écrit par Claude Code → Timeline (à passer ensuite au validateur).

    Scène : `end` (et `start`, par défaut la fin de la précédente), `clip` (clip_id ou morceau du nom de fichier),
    `in`, `speed`, plus les champs de `SingleScene` (whip_in, subject_front, silhouettes, switches, clicks, zoom_punch,
    note, section). `alt: {"in": …}` et `clones: [{"in": …, "at": …}]` prennent le même rush par défaut.
    `type: "nine_grid"` + `cells: [{"clip", "in"}]`. Overlays : ceux de la Timeline ; `inset` prend `clip` + `in`.
    """
    scenes: list[SingleScene | NineGridScene] = []
    prev = 0.0
    for i, raw in enumerate(plan["scenes"]):
        s = dict(raw)
        start = float(s.pop("start", prev))
        end = float(s.pop("end"))
        span = end - start
        if span <= 0:
            raise ValueError(f"scène {i} : fin ({end}) avant le début ({start})")
        if s.pop("type", "single") == "nine_grid":
            cells = [_ref(catalog, c["clip"], float(c.get("in", 0.0)), span, float(c.get("speed", 1.0))) for c in s.pop("cells")]
            scenes.append(NineGridScene(start=start, end=end, cells=cells, **s))
        else:
            token = s.pop("clip")
            speed = float(s.pop("speed", 1.0))
            clip = _ref(catalog, token, float(s.pop("in", 0.0)), span, speed)
            alt = s.pop("alt", None)
            if alt is not None:
                s["alt"] = _ref(catalog, alt.get("clip", token), float(alt["in"]), span, float(alt.get("speed", speed)))
            clones = []
            for c in s.pop("clones", []):
                at = float(c["at"])
                if span - at <= 0.1:
                    raise ValueError(f"scène {i} : clone à {at}s, trop près de la fin ({span:.2f}s)")
                clones.append(CloneLayer(clip=_ref(catalog, c.get("clip", token), float(c["in"]), span - at,
                                                   float(c.get("speed", speed))), at=at))
            scenes.append(SingleScene(start=start, end=end, clip=clip, clones=clones, **s))
        prev = end

    overlays = []
    for raw in plan.get("overlays", []):
        o = dict(raw)
        if o.get("type") == "inset":
            o["clip"] = _ref(catalog, o.pop("clip"), float(o.pop("in", 0.0)), float(o["end"]) - float(o["start"]),
                             float(o.pop("speed", 1.0)))
        overlays.append(_OVERLAY.validate_python(o))

    a = plan.get("audio") or {}
    asset = catalog.audio_asset(path=a["file"]) if a.get("file") else (catalog.audio[0] if catalog.audio else None)
    if a.get("file") and asset is None:
        raise ValueError(f"piste audio « {a['file']} » absente du catalogue")
    audio = AudioTrackRef(audio_id=asset.audio_id, path=asset.path, audio_start_offset=float(a.get("offset", 0.0)),
                          volume=float(a.get("volume", 1.0)), fade_in_sec=float(a.get("fade_in", 0.0)),
                          fade_out_sec=float(a.get("fade_out", 0.6))) if asset else None
    return Timeline(title=plan.get("title", "Untitled edit"), format=plan.get("format", "9:16"), fps=int(plan.get("fps", 30)),
                    duration_sec=float(plan.get("duration", prev)), audio=audio, scenes=scenes, overlays=overlays,
                    generator=f"claude-code:{plan.get('name', 'plan')}")


def reused_rushes(tl: Timeline) -> dict[str, list[str]]:
    """Rushs utilisés à plusieurs endroits (règle : jamais deux fois le même rush ; clones/alt d'une scène exceptés)."""
    uses: dict[str, list[str]] = {}
    for i, s in enumerate(tl.scenes):
        for cid in dict.fromkeys(ref.clip_id for ref in s.clip_refs()):
            uses.setdefault(cid, []).append(f"scène {i}")
    for o in tl.overlays:
        if o.type == "inset":
            uses.setdefault(o.clip.clip_id, []).append(f"fenêtre {o.start:.2f}s")
    return {cid: where for cid, where in uses.items() if len(where) > 1}


# --------------------------------------------------------------------------------------------- relecture du rendu

def _effect_moments(tl: Timeline) -> list[tuple[float, str]]:
    moments: list[tuple[float, str]] = []
    for i, s in enumerate(tl.scenes):
        if not isinstance(s, SingleScene):
            continue
        moments += [(s.start + x, f"silhouette #{i}") for x in s.silhouettes]
        moments += [(s.start + c.at, f"clone #{i}") for c in s.clones]
        if s.whip_in:
            moments.append((s.start, f"filé #{i}"))
        if s.switches:
            moments.append((s.start + s.switches[0], f"clignotement #{i}"))
    for o in tl.overlays:
        if o.type == "shutter_flash":
            moments.append((o.at, f"flash {o.color}"))
        elif o.type == "kinetic_title":
            moments.append((o.start + min(0.5, (o.end - o.start) / 2), f"titre « {o.text} »"))
        elif o.type == "inset":
            moments.append((o.start, "fenêtre"))
    return sorted(moments)


def review_sheets(video: str | Path, out: str | Path, timeline: Timeline | None = None, *, fps: float = 4.0,
                  log: Log = _noop) -> list[Path]:
    """Planches de relecture : `overview` (fps images/s), `scenes` (milieu de chaque plan), `moments` (effets image par image)."""
    video, out = Path(video), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    with tempfile.TemporaryDirectory() as td:
        frames = _frames(video, Path(td) / "overview", fps=fps, width=320)
        per_page = 60
        for p0 in range(0, len(frames), per_page):
            chunk = frames[p0:p0 + per_page]
            dst = out / ("overview.jpg" if len(frames) <= per_page else f"overview_{p0 // per_page:02d}.jpg")
            _tile([_open(f) for f in chunk], [f"{(p0 + k) / fps:.2f}s" for k in range(len(chunk))], 6).save(dst, quality=82)
            made.append(dst)
        if timeline is not None:
            imgs, labels = [], []
            for i, s in enumerate(timeline.scenes):
                f = _frame_at(video, (s.start + s.end) / 2, Path(td) / f"scene_{i:03d}.jpg", 400)
                if f:
                    imgs.append(_open(f))
                    labels.append(f"#{i} {s.start:.2f}-{s.end:.2f}s {(s.note or '')[:34]}")
            if imgs:
                dst = out / "scenes.jpg"
                _tile(imgs, labels, 4).save(dst, quality=82)
                made.append(dst)
            rows = []
            for n, (t, label) in enumerate(_effect_moments(timeline)):
                start = max(0.0, t - 2 / timeline.fps)
                seq = _frames(video, Path(td) / f"moment_{n:03d}", fps=timeline.fps, width=240, start=start,
                              duration=10 / timeline.fps)
                if seq:
                    rows.append(_tile([_open(f) for f in seq],
                                      [f"{label} {t:.2f}s" if k == 0 else f"{start + k / timeline.fps:.2f}" for k in range(len(seq))],
                                      len(seq)))
            if rows:
                dst = out / "moments.jpg"
                _stack(rows).save(dst, quality=82)
                made.append(dst)
    log(f"relecture → {', '.join(p.name for p in made)} dans {out}")
    return made
