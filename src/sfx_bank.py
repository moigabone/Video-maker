"""Banque de bruitages : sons courts (riser, clic, impact…) posés sur la timeline via l'overlay `sfx`.

Manifeste versionné `assets/sfx/bank.json` (nom, fichier, type, durée, point d'impact). Les fichiers audio extraits
de vidéos tierces restent hors du dépôt (`assets/sfx/bank/`, gitignoré : licence inconnue) ; seuls les sons générés
par le projet (ex. `click.wav`, numpy) sont versionnés. Un son absent de la machine est ignoré au rendu.

`hit_sec` = instant fort du son (impact d'un riser, attaque d'un clic) : c'est lui qu'on cale sur la coupe / le beat.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import PROJECT_ROOT
from .ffmpeg_utils import ffmpeg_stdout
from .schemas import SfxBank, SfxSound, load_model, save_model

SFX_DIR = PROJECT_ROOT / "assets" / "sfx"
BANK_FILE = SFX_DIR / "bank.json"
BANK_AUDIO_DIR = SFX_DIR / "bank"
SR = 48000
SILENCE_DB = -50.0


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "sfx"


def load_bank(path: Path = BANK_FILE) -> SfxBank:
    return load_model(path, SfxBank) if path.is_file() else SfxBank()


def sound_path(sound: SfxSound, root: Path = SFX_DIR) -> Path:
    return root / sound.file


def available_sounds(bank: SfxBank | None = None, root: Path = SFX_DIR) -> dict[str, SfxSound]:
    """Sons du manifeste dont le fichier est présent sur cette machine."""
    bank = bank or load_bank()
    return {s.name: s for s in bank.sounds if sound_path(s, root).is_file()}


def _read_pcm(path: Path, start: float | None = None, end: float | None = None) -> np.ndarray:
    args: list[str] = []
    if start is not None:
        args += ["-ss", f"{start:.4f}"]
    args += ["-i", str(path)]
    if end is not None:
        args += ["-t", f"{max(0.01, end - (start or 0.0)):.4f}"]
    args += ["-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"]
    return np.frombuffer(ffmpeg_stdout(args), np.float32).reshape(-1, 2).copy()


def _rms_db(x: np.ndarray, hop: int = 480) -> np.ndarray:
    mono = x.mean(axis=1)
    n = max(1, len(mono) // hop)
    frames = mono[: n * hop].reshape(n, hop)
    return 20 * np.log10(np.sqrt((frames**2).mean(axis=1)) + 1e-9)


def hit_point(x: np.ndarray, kind: str, hop: int = 480) -> float:
    """Instant fort : pic d'énergie pour un riser (il monte jusqu'à l'impact), sinon l'attaque (50 % du pic)."""
    db = _rms_db(x, hop)
    if kind == "riser":
        return round(float(np.argmax(db)) * hop / SR, 3)
    lin = 10 ** (db / 20)
    k = int(np.argmax(lin >= 0.5 * lin.max()))
    return round(k * hop / SR, 3)


def extract_sound(video: Path, start: float, end: float, out: Path, *, fade_out: float = 0.015) -> tuple[float, np.ndarray]:
    """Découpe [start, end] de la bande-son, retire le silence de bord (< -50 dBFS), fondus courts, pic à -1 dBFS."""
    x = _read_pcm(video, start, end)
    db = _rms_db(x, hop=96)
    loud = np.flatnonzero(db > SILENCE_DB)
    if len(loud) == 0:
        raise ValueError(f"aucun son entre {start:.2f}s et {end:.2f}s")
    a, b = max(0, loud[0] * 96 - 96), min(len(x), (loud[-1] + 1) * 96 + 96)
    x = x[a:b]
    fi, fo = int(0.003 * SR), min(len(x) // 2, int(fade_out * SR))
    x[:fi] *= np.linspace(0, 1, fi)[:, None]
    if fo:
        x[-fo:] *= np.linspace(1, 0, fo)[:, None]
    x *= 10 ** (-1 / 20) / max(1e-6, float(np.abs(x).max()))
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(out, x, SR, subtype="PCM_16")
    return round(start + a / SR, 3), x


def add_sound(video: Path, start: float, end: float, name: str, kind: str, description: str = "", *,
              fade_out: float = 0.015, bank_file: Path = BANK_FILE) -> SfxSound:
    """Extrait un son d'une vidéo dans `assets/sfx/bank/<nom>.wav` et l'inscrit (ou le remplace) dans le manifeste."""
    name = slug(name)
    out = BANK_AUDIO_DIR / f"{name}.wav"
    src_start, x = extract_sound(Path(video), start, end, out, fade_out=fade_out)
    sound = SfxSound(name=name, file=f"bank/{name}.wav", kind=kind, duration=round(len(x) / SR, 3),
                     hit_sec=hit_point(x, kind), description=description,
                     source=f"{Path(video).name} @ {src_start:.2f}s", versioned=False)
    bank = load_bank(bank_file)
    bank.sounds = [s for s in bank.sounds if s.name != name] + [sound]
    bank.sounds.sort(key=lambda s: (s.kind, s.name))
    save_model(bank, bank_file)
    return sound
