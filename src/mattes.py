"""Détourages pour les effets « sujet » : silhouette blanche, titre derrière la personne, clones sur plan fixe.

Sortie : séquences PNG RGBA à la taille de la composition (une image par frame de scène, même cadrage que
`object-fit: cover`), en cache dans workspace/mattes/<clé>/, liées dans render_public/mattes/<clé>/ et affichées
par Remotion (<Img>, une image par frame).

- personne : U2Net human segmentation (ONNX, onnxruntime CPU), modèle téléchargé une fois dans models/ (gitignoré) ;
- clones : différence avec un fond médian du plan fixe (la personne bouge, le décor non) — suppose un trépied —,
  multipliée par le masque de personne (seules les personnes qui bougent sont clonées, pas les voitures ni la pluie).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from .config import PROJECT_ROOT
from .ffmpeg_utils import ffmpeg_frames

Log = Callable[[str], None]

MODELS_DIR = PROJECT_ROOT / "models"
MODEL_FILE = MODELS_DIR / "u2net_human_seg.onnx"
MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx"
MATTE_VERSION = 2
DIFF_SCALE = 4          # masque de mouvement calculé à 1/4 de la résolution
DIFF_THRESHOLD = 28.0   # écart (0-255, max des canaux) au fond médian pour « ça a bougé »
MIN_BLOB = 0.002        # composantes < 0,2 % de l'image ignorées (bruit, feuilles)


def _noop(_: str) -> None:
    pass


class MatteError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------
# Lecture d'images au cadrage de la composition
# ---------------------------------------------------------------------------------------------


def _cover_filter(width: int, height: int) -> str:
    return f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=bicubic,crop={width}:{height},setsar=1"


def read_frames(src: str | Path, in_sec: float, speed: float, count: int, fps: int, width: int, height: int) -> Iterator[np.ndarray]:
    """`count` images RGB (HxWx3 uint8) : image k = instant in_sec + k*speed/fps du média (comme Remotion)."""
    rate = fps / max(1e-6, speed)
    args = [
        "-ss", f"{in_sec:.6f}", "-i", str(src),
        "-vf", f"fps={rate:.6f}:round=near,{_cover_filter(width, height)}",
        "-frames:v", str(count), "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    for buf in ffmpeg_frames(args, width, height, 3):
        yield np.frombuffer(buf, dtype=np.uint8).reshape(height, width, 3)


def sample_frames(src: str | Path, every: float, width: int, height: int, limit: int = 48) -> list[np.ndarray]:
    """Images régulièrement espacées sur tout le fichier (fond médian)."""
    args = ["-i", str(src), "-vf", f"fps={1.0 / every:.6f},{_cover_filter(width, height)}",
            "-frames:v", str(limit), "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    return [np.frombuffer(b, dtype=np.uint8).reshape(height, width, 3) for b in ffmpeg_frames(args, width, height, 3)]


# ---------------------------------------------------------------------------------------------
# Segmentation de personne (U2Net)
# ---------------------------------------------------------------------------------------------


def ensure_model(log: Log = _noop) -> Path:
    if MODEL_FILE.is_file() and MODEL_FILE.stat().st_size > 1_000_000:
        return MODEL_FILE
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    log("téléchargement du modèle de détourage U2Net (≈170 Mo, une seule fois)…")
    tmp = MODEL_FILE.with_suffix(".part")
    try:
        urllib.request.urlretrieve(MODEL_URL, tmp)  # noqa: S310 (URL fixe, https)
    except OSError as e:
        raise MatteError(f"Téléchargement du modèle impossible ({e}). Placez {MODEL_FILE.name} dans {MODELS_DIR}.") from e
    tmp.replace(MODEL_FILE)
    return MODEL_FILE


class PersonSegmenter:
    """Masque de personne 0-1 (U2Net human seg, entrée 320x320, prétraitement de rembg)."""

    SIZE = 320
    MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

    def __init__(self, log: Log = _noop):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(str(ensure_model(log)), opts, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name

    def __call__(self, rgb: np.ndarray) -> np.ndarray:
        h, w = rgb.shape[:2]
        x = np.asarray(Image.fromarray(rgb).resize((self.SIZE, self.SIZE), Image.Resampling.LANCZOS), dtype=np.float32)
        x = x / max(float(x.max()), 1e-6)
        x = ((x - self.MEAN) / self.STD).transpose(2, 0, 1)[None].astype(np.float32)
        pred = self.session.run(None, {self.input: x})[0][0, 0]
        pred = (pred - pred.min()) / max(float(pred.max() - pred.min()), 1e-6)
        m = Image.fromarray((pred * 255).astype(np.uint8)).resize((w, h), Image.Resampling.BILINEAR)
        return np.asarray(m, dtype=np.float32) / 255.0


_SEGMENTER: PersonSegmenter | None = None


def segmenter(log: Log = _noop) -> PersonSegmenter:
    global _SEGMENTER
    if _SEGMENTER is None:
        _SEGMENTER = PersonSegmenter(log)
    return _SEGMENTER


def _smooth_time(masks: list[np.ndarray]) -> list[np.ndarray]:
    """Lissage temporel léger (0.25/0.5/0.25) : évite le scintillement du contour d'une image à l'autre."""
    if len(masks) < 3:
        return masks
    out = [masks[0] * 0.75 + masks[1] * 0.25]
    for i in range(1, len(masks) - 1):
        out.append(masks[i - 1] * 0.25 + masks[i] * 0.5 + masks[i + 1] * 0.25)
    out.append(masks[-1] * 0.75 + masks[-2] * 0.25)
    return out


def _person_alpha(m: np.ndarray) -> np.ndarray:
    """Contraste du masque U2Net (bord net mais doux)."""
    return np.clip((m - 0.3) / 0.35, 0.0, 1.0)


# ---------------------------------------------------------------------------------------------
# Masque de mouvement (clones)
# ---------------------------------------------------------------------------------------------


def _small(rgb: np.ndarray) -> np.ndarray:
    h, w = rgb.shape[:2]
    img = Image.fromarray(rgb).resize((max(1, w // DIFF_SCALE), max(1, h // DIFF_SCALE)), Image.Resampling.BOX)
    return np.asarray(img.filter(ImageFilter.GaussianBlur(1.2)), dtype=np.float32)


def motion_mask(frame_small: np.ndarray, plate_small: np.ndarray, full_size: tuple[int, int]) -> np.ndarray:
    """Masque 0-1 (pleine résolution) de ce qui diffère du fond médian, nettoyé et adouci."""
    import cv2

    diff = np.abs(frame_small - plate_small).max(axis=2)
    mask = (diff > DIFF_THRESHOLD).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    keep = np.zeros(n, dtype=bool)
    min_area = MIN_BLOB * mask.size
    for i in range(1, n):
        keep[i] = stats[i, cv2.CC_STAT_AREA] >= min_area
    mask = keep[labels].astype(np.uint8)
    # trous intérieurs (vêtements de la couleur du fond) bouchés
    flood = mask.copy()
    ff = np.zeros((mask.shape[0] + 2, mask.shape[1] + 2), np.uint8)
    cv2.floodFill(flood, ff, (0, 0), 1)
    mask = mask | (1 - flood)
    mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))
    w, h = full_size
    big = cv2.resize(mask.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    return np.clip(cv2.GaussianBlur(big, (0, 0), sigmaX=DIFF_SCALE * 0.9), 0.0, 1.0)


# ---------------------------------------------------------------------------------------------
# Séquences PNG + cache
# ---------------------------------------------------------------------------------------------


def _file_id(path: str | Path) -> str:
    st = Path(path).stat()
    return f"{Path(path).resolve()}|{st.st_size}|{int(st.st_mtime)}"


def _key(*parts: object) -> str:
    return hashlib.sha256("|".join(str(p) for p in (MATTE_VERSION, *parts)).encode()).hexdigest()[:16]


def _write_rgba(rgb: np.ndarray, alpha: np.ndarray, path: Path) -> None:
    a = (np.clip(alpha, 0, 1) * 255).astype(np.uint8)
    rgba = np.dstack([rgb, a])
    rgba[a == 0, :3] = 0  # pixels transparents à zéro : PNG bien plus léger
    Image.fromarray(rgba, "RGBA").save(path, compress_level=1)


def _done(folder: Path, count: int) -> bool:
    meta = folder / "matte.json"
    if not meta.is_file():
        return False
    try:
        return json.loads(meta.read_text(encoding="utf-8")).get("count") == count
    except (OSError, json.JSONDecodeError):
        return False


def _finish(folder: Path, count: int, kind: str) -> None:
    (folder / "matte.json").write_text(json.dumps({"count": count, "kind": kind}), encoding="utf-8")


def frame_name(i: int) -> str:
    return f"{i:04d}.png"


def subject_matte(src: str | Path, in_sec: float, speed: float, count: int, fps: int, size: tuple[int, int],
                  cache_root: Path, log: Log = _noop) -> Path:
    """Personne détourée (couleurs du plan) image par image. Renvoie le dossier en cache."""
    w, h = size
    folder = cache_root / f"subject_{_key('subject', _file_id(src), round(in_sec, 6), round(speed, 6), count, fps, w, h)}"
    if _done(folder, count):
        return folder
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    seg = segmenter(log)
    frames, masks = [], []
    for rgb in read_frames(src, in_sec, speed, count, fps, w, h):
        frames.append(rgb)
        masks.append(seg(rgb))
    if not frames:
        raise MatteError(f"aucune image lue dans {src} à {in_sec:.2f}s")
    while len(frames) < count:  # fin de fichier : dernière image répétée
        frames.append(frames[-1])
        masks.append(masks[-1])
    for i, (rgb, m) in enumerate(zip(frames, _smooth_time(masks))):
        _write_rgba(rgb, _person_alpha(m), folder / frame_name(i))
    _finish(folder, count, "subject")
    log(f"détourage personne : {count} images ({Path(src).name} @ {in_sec:.2f}s)")
    return folder


def background_plate(sources: list[str | Path], size: tuple[int, int]) -> np.ndarray:
    """Fond médian (basse résolution) d'un plan fixe, à partir de tous ses segments."""
    w, h = size
    samples: list[np.ndarray] = []
    for src in sources:
        samples += [_small(f) for f in sample_frames(src, 0.33, w, h)]
    if not samples:
        raise MatteError("fond médian impossible : aucune image")
    return np.median(np.stack(samples), axis=0).astype(np.float32)


def _grow(alpha: np.ndarray, width: int) -> np.ndarray:
    """Masque de personne élargi et adouci (le contour fin vient du masque de mouvement)."""
    import cv2

    r = max(3, int(width * 0.012))
    grown = cv2.dilate(alpha.astype(np.float32), np.ones((r, r), np.uint8))
    return np.clip(cv2.GaussianBlur(grown, (0, 0), sigmaX=r / 2) * 1.2, 0.0, 1.0)


def clone_matte(src: str | Path, in_sec: float, speed: float, count: int, fps: int, size: tuple[int, int],
                plate_sources: list[str | Path], cache_root: Path, log: Log = _noop, *, person_only: bool = False) -> Path:
    """Clone : ce qui bouge dans le plan fixe à cet autre moment (différence au fond médian).

    Si le modèle de détourage est présent (ou `person_only`), seules les personnes qui bougent sont gardées.
    """
    w, h = size
    plate_ids = sorted(_file_id(p) for p in plate_sources)
    use_person = MODEL_FILE.is_file() or person_only
    folder = cache_root / f"clone_{_key('clone', _file_id(src), round(in_sec, 6), round(speed, 6), count, fps, w, h, plate_ids, use_person)}"
    if _done(folder, count):
        return folder
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    plate = background_plate(plate_sources, size)
    seg = segmenter(log) if use_person else None
    frames, masks = [], []
    for rgb in read_frames(src, in_sec, speed, count, fps, w, h):
        frames.append(rgb)
        m = motion_mask(_small(rgb), plate, (w, h))
        if seg is not None:
            m = m * _grow(_person_alpha(seg(rgb)), w)
        masks.append(m)
    if not frames:
        raise MatteError(f"aucune image lue dans {src} à {in_sec:.2f}s")
    while len(frames) < count:
        frames.append(frames[-1])
        masks.append(masks[-1])
    coverage = float(np.mean([m.mean() for m in masks]))
    if coverage > 0.35:
        log(f"clone {Path(src).name} @ {in_sec:.2f}s : {coverage:.0%} de l'image bouge — plan pas fixe ?")
    for i, (rgb, m) in enumerate(zip(frames, _smooth_time(masks))):
        _write_rgba(rgb, m, folder / frame_name(i))
    _finish(folder, count, "clone")
    log(f"détourage clone : {count} images ({Path(src).name} @ {in_sec:.2f}s, {coverage:.1%} de l'image)")
    return folder


def link_matte(folder: Path, public_dir: Path, link: Callable[[Path, Path], None]) -> dict:
    """Lie les PNG d'un détourage dans render_public/mattes/<nom>/ → {"dir", "count"} pour le renderer."""
    meta = json.loads((folder / "matte.json").read_text(encoding="utf-8"))
    dest = public_dir / "mattes" / folder.name
    dest.mkdir(parents=True, exist_ok=True)
    for i in range(meta["count"]):
        target = dest / frame_name(i)
        if not target.exists():
            link(folder / frame_name(i), target)
    return {"dir": f"mattes/{folder.name}", "count": meta["count"]}
