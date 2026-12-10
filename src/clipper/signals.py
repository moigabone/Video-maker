"""Signaux sans IA : excitation sonore (public, commentateur), mouvement, changements de plan, planches d'images.

Pour le sport, le meilleur indicateur d'une action forte est une montée du son par rapport au niveau
ambiant du moment (le public explose, le commentateur crie), juste après un mouvement rapide à l'image.
"""

from __future__ import annotations

import subprocess
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from ..ffmpeg_utils import FFmpegError, probe_video
from .workspace import ClipJob, fmt_time, write_json

Log = Callable[[str], None]

AUDIO_HOP_SEC = 0.1
VIDEO_FPS = 4                     # images analysées par seconde
ANALYSIS_W, ANALYSIS_H = 384, 216
STORYBOARD_EVERY_SEC = 3.0
STORYBOARD_COLS, STORYBOARD_ROWS = 6, 5
CUT_THRESHOLD = 0.35              # différence d'histogramme au-delà de laquelle on considère un changement de plan


def _smooth(x: np.ndarray, win: int) -> np.ndarray:
    if win <= 1 or len(x) < win:
        return x.copy()
    k = np.hanning(win + 2)[1:-1]
    k /= k.sum()
    return np.convolve(np.pad(x, (win // 2, win - 1 - win // 2), mode="edge"), k, mode="valid")


def _rolling_median(x: np.ndarray, win: int) -> np.ndarray:
    """Médiane glissante approchée (par blocs) : niveau sonore « ambiant » local."""
    step = max(1, win // 6)
    idx = np.arange(0, len(x), step)
    meds = np.array([np.median(x[max(0, i - win // 2): i + win // 2 + 1]) for i in idx])
    return np.interp(np.arange(len(x)), idx, meds)


def audio_excitement(wav_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Renvoie (temps, excitation) : volume (dB) au-dessus du niveau ambiant des 30 s autour."""
    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        y = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    hop = int(sr * AUDIO_HOP_SEC)
    n = len(y) // hop
    frames = y[: n * hop].reshape(n, hop)
    rms_db = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-6)
    loud = _smooth(rms_db, int(1.0 / AUDIO_HOP_SEC))          # lissé sur 1 s
    ambient = _rolling_median(loud, int(30 / AUDIO_HOP_SEC))  # niveau de fond local
    exc = np.clip(loud - ambient, 0, None)
    times = (np.arange(n) + 0.5) * AUDIO_HOP_SEC
    return times, exc


def find_peaks(times: np.ndarray, values: np.ndarray, *, min_gap_sec: float, top: int, min_value: float) -> list[tuple[float, float]]:
    """Maxima locaux les plus hauts, espacés d'au moins min_gap_sec."""
    order = np.argsort(values)[::-1]
    picked: list[tuple[float, float]] = []
    for i in order:
        v = float(values[i])
        if v < min_value or len(picked) >= top:
            break
        t = float(times[i])
        if all(abs(t - pt) >= min_gap_sec for pt, _ in picked):
            picked.append((t, v))
    return sorted(picked)


def scan_video(video: Path, job: ClipJob, log: Log = print) -> dict:
    """Une seule lecture de la vidéo (4 images/s, basse définition) : mouvement, changements de plan, planches."""
    from PIL import Image, ImageDraw

    probe = probe_video(video)
    portrait = probe.height > probe.width
    aw, ah = (ANALYSIS_H, ANALYSIS_W) if portrait else (ANALYSIS_W, ANALYSIS_H)
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", str(video), "-an",
        "-vf", f"fps={VIDEO_FPS},scale={aw}:{ah}:flags=area",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    frame_bytes = aw * ah * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None

    job.storyboard_dir.mkdir(parents=True, exist_ok=True)
    for old in job.storyboard_dir.glob("*.jpg"):
        old.unlink()
    thumb_w, thumb_h = (180, 320) if portrait else (320, 180)
    cols = STORYBOARD_COLS + 4 if portrait else STORYBOARD_COLS
    per_sheet = cols * STORYBOARD_ROWS
    sheet = None
    sheet_idx, in_sheet = 0, 0
    every = int(round(STORYBOARD_EVERY_SEC * VIDEO_FPS))

    motion: list[float] = []
    motion_x: list[float] = []     # centre horizontal du mouvement (0–1), pour le recadrage « suivi »
    cuts: list[float] = []
    prev_gray = None
    prev_hist = None
    i = 0

    def flush_sheet() -> None:
        nonlocal sheet, sheet_idx, in_sheet
        if sheet is not None and in_sheet:
            sheet.save(job.storyboard_dir / f"sheet_{sheet_idx:02d}.jpg", quality=82)
            sheet_idx += 1
        sheet, in_sheet = None, 0

    while True:
        buf = proc.stdout.read(frame_bytes)
        if len(buf) < frame_bytes:
            break
        t = i / VIDEO_FPS
        rgb = np.frombuffer(buf, dtype=np.uint8).reshape(ah, aw, 3)
        gray = rgb.mean(axis=2).astype(np.float32)
        hist = np.histogram(gray, bins=32, range=(0, 255))[0].astype(np.float32)
        hist /= hist.sum() + 1e-6
        if prev_gray is not None:
            diff = np.abs(gray - prev_gray)
            motion.append(float(diff.mean()))
            col = diff.mean(axis=0)
            motion_x.append(float((col * np.arange(len(col))).sum() / (col.sum() + 1e-6) / len(col)))
            if 0.5 * np.abs(hist - prev_hist).sum() > CUT_THRESHOLD:
                cuts.append(round(t, 2))
        else:
            motion.append(0.0)
            motion_x.append(0.5)
        prev_gray, prev_hist = gray, hist

        if i % every == 0:
            if sheet is None:
                sheet = Image.new("RGB", (cols * thumb_w, STORYBOARD_ROWS * thumb_h), "black")
            img = Image.fromarray(rgb).resize((thumb_w, thumb_h))
            d = ImageDraw.Draw(img)
            label = fmt_time(t)
            d.rectangle((0, 0, 8 + 9 * len(label), 22), fill="black")
            d.text((4, 4), label, fill="yellow")
            sheet.paste(img, ((in_sheet % cols) * thumb_w, (in_sheet // cols) * thumb_h))
            in_sheet += 1
            if in_sheet == per_sheet:
                flush_sheet()
        i += 1
        if i % (VIDEO_FPS * 120) == 0:
            log(f"… image {fmt_time(t)} / {fmt_time(probe.duration)}")
    flush_sheet()
    proc.wait()
    if proc.returncode not in (0, None) and i == 0:
        raise FFmpegError(proc.stderr.read().decode(errors="replace")[-800:] if proc.stderr else "ffmpeg a échoué")
    log(f"Vidéo analysée : {i} images, {len(cuts)} changements de plan, {sheet_idx} planches")
    return {
        "fps_analysis": VIDEO_FPS,
        "width": probe.width,
        "height": probe.height,
        "duration": probe.duration,
        "motion": [round(m, 2) for m in motion],
        "motion_x": [round(x, 3) for x in motion_x],
        "cuts": cuts,
        "storyboard_every_sec": STORYBOARD_EVERY_SEC,
    }


def compute_signals(video: Path, job: ClipJob, content_type: str, log: Log = print) -> dict:
    times, exc = audio_excitement(job.audio_wav)
    gap = 8.0 if content_type == "sport" else 20.0
    peaks = find_peaks(times, exc, min_gap_sec=gap, top=30, min_value=3.0)
    log(f"Pics sonores : {len(peaks)}")
    vid = scan_video(video, job, log)
    data = {
        "audio_hop_sec": AUDIO_HOP_SEC,
        "excitement_db": [round(float(v), 2) for v in exc[:: int(0.5 / AUDIO_HOP_SEC)]],  # 1 valeur / 0,5 s
        "excitement_step_sec": 0.5,
        "audio_peaks": [{"t": round(t, 1), "db": round(v, 1)} for t, v in peaks],
        **vid,
    }
    write_json(job.signals, data)
    return data
