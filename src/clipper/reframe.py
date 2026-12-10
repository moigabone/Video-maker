"""Passage 16:9 → 9:16 (1080x1920) avec ffmpeg : extrait + ralenti, puis recadrage « suivi » ou « fond flouté ».

- blur  : la vidéo entière, centrée, sur une copie agrandie et floutée d'elle-même (on voit tout le terrain).
- native : source déjà verticale (9:16), simplement mise à 1080x1920, aucun recadrage.
- track : une fenêtre verticale qui suit l'action. Le mouvement des joueurs est mesuré après avoir compensé le
          panoramique de la caméra (corrélation de phase), puis lissé pour éviter les à-coups.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..ffmpeg_utils import escape_filter_path, probe_video, run_ffmpeg

Log = Callable[[str], None]

OUT_W, OUT_H, OUT_FPS = 1080, 1920, 30
TRACK_FPS = 10
TRACK_W = 480


@dataclass
class Segment:
    """Morceau de la vidéo source placé dans le clip : [src_start, src_end] joué à la vitesse speed."""

    src_start: float
    src_end: float
    speed: float = 1.0
    reverse: bool = False  # joué à l'envers et sans son (effet « rembobinage » du format boucle)

    @property
    def out_duration(self) -> float:
        return (self.src_end - self.src_start) / self.speed


def _track_segment(video: Path, seg: Segment) -> tuple[np.ndarray, np.ndarray]:
    """Renvoie (temps source, centre horizontal 0–1) de l'action, échantillonné à TRACK_FPS."""
    import cv2

    cap = cv2.VideoCapture(str(video))
    cap.set(cv2.CAP_PROP_POS_MSEC, seg.src_start * 1000)
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, round(src_fps / TRACK_FPS))
    times, centers = [], []
    prev = None
    idx = 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        t = seg.src_start + idx / src_fps
        if t > seg.src_end:
            break
        if idx % step == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            small = cv2.resize(frame, (TRACK_W, int(TRACK_W * h / w)), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
            c = np.nan
            if prev is not None:
                # Panoramique de la caméra entre deux images → on recale l'image précédente avant de comparer.
                (dx, dy), _ = cv2.phaseCorrelate(prev, gray)
                m = np.float32([[1, 0, dx], [0, 1, dy]])
                warped = cv2.warpAffine(prev, m, (gray.shape[1], gray.shape[0]), borderMode=cv2.BORDER_REPLICATE)
                diff = np.abs(gray - warped)
                hh = diff.shape[0]
                band = diff[int(hh * 0.30): int(hh * 0.85)]  # le parquet : ni la tribune du haut, ni le score en bas
                band = np.where(band > 18, band, 0)
                col = band.sum(axis=0)
                if col.sum() > band.size * 0.6:
                    c = float((col * np.arange(len(col))).sum() / col.sum() / len(col))
                    if abs(dx) > gray.shape[1] * 0.2:  # changement de plan : mesure non fiable
                        c = np.nan
            times.append(t)
            centers.append(c)
            prev = gray
        idx += 1
    cap.release()
    return np.array(times), np.array(centers, dtype=np.float64)


def _smooth_centers(centers: np.ndarray, fps: float, tau_sec: float = 0.9) -> np.ndarray:
    """Comble les trous, tire légèrement vers le centre (la réalisation TV cadre déjà l'action), lisse sans retard."""
    c = centers.copy()
    if np.all(np.isnan(c)):
        return np.full_like(c, 0.5)
    idx = np.arange(len(c))
    good = ~np.isnan(c)
    c = np.interp(idx, idx[good], c[good])
    c = 0.5 + 0.75 * (c - 0.5)
    a = 1 - np.exp(-1 / (tau_sec * fps))
    fwd = c.copy()
    for i in range(1, len(c)):
        fwd[i] = fwd[i - 1] + a * (c[i] - fwd[i - 1])
    out = fwd.copy()
    for i in range(len(c) - 2, -1, -1):
        out[i] = out[i + 1] + a * (fwd[i] - out[i + 1])
    return out


def _track_commands(video: Path, segments: list[Segment], src_w: int, src_h: int, cmd_file: Path) -> None:
    """Fichier sendcmd : position x de la fenêtre de recadrage pour chaque image du clip."""
    crop_w = int(round(src_h * OUT_W / OUT_H / 2) * 2)
    lines = []
    t_out = 0.0
    for seg in segments:
        times, centers = _track_segment(video, seg)
        sm = _smooth_centers(centers, TRACK_FPS)
        n_frames = int(round(seg.out_duration * OUT_FPS))
        for k in range(n_frames):
            ts = (seg.src_end - (k / OUT_FPS) * seg.speed) if seg.reverse else (seg.src_start + (k / OUT_FPS) * seg.speed)
            cx = float(np.interp(ts, times, sm)) if len(times) else 0.5
            x = int(np.clip(cx * src_w - crop_w / 2, 0, src_w - crop_w))
            lines.append(f"{t_out + k / OUT_FPS:.4f} crop x {x};")
        t_out += seg.out_duration
    cmd_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def is_vertical(video: Path) -> bool:
    """True si la vidéo est déjà au format portrait (pas besoin de recadrer)."""
    pr = probe_video(video)
    return pr.height > pr.width


def build_vertical(video: Path, segments: list[Segment], mode: str, out: Path, work: Path, log: Log = print) -> Path:
    """Assemble les segments (ralenti compris) et produit un MP4 1080x1920 30 i/s avec le son."""
    probe = probe_video(video)
    args: list[str] = []
    for seg in segments:
        args += ["-ss", f"{seg.src_start:.3f}", "-t", f"{seg.src_end - seg.src_start:.3f}", "-i", str(video)]
    parts = []
    afmt = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
    for i, seg in enumerate(segments):
        if seg.reverse:
            # Rembobinage : images à l'envers, accélérées ; silence (le bruit d'aspiration est ajouté au rendu).
            v = f"[{i}:v]reverse,setpts={1 / seg.speed:.5f}*(PTS-STARTPTS),fps={OUT_FPS}[v{i}]"
            a = f"anullsrc=r=48000:cl=stereo,atrim=duration={seg.out_duration:.3f},asetpts=PTS-STARTPTS,{afmt}[a{i}]"
        else:
            v = f"[{i}:v]fps={OUT_FPS},setpts={1 / seg.speed:.4f}*(PTS-STARTPTS)[v{i}]"
            a = (f"[{i}:a]asetpts=PTS-STARTPTS" + (f",atempo={seg.speed:.3f},volume=0.7" if seg.speed != 1 else "")
                 + f",{afmt}[a{i}]")
        parts += [v, a]
    concat_in = "".join(f"[v{i}][a{i}]" for i in range(len(segments)))
    parts.append(f"{concat_in}concat=n={len(segments)}:v=1:a=1[cv][ca]")

    if mode == "native":
        # Source déjà verticale (ex. « Highlights » 9:16 fournis par la campagne) : simple mise à l'échelle.
        parts.append(
            f"[cv]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={OUT_W}:{OUT_H},setsar=1[outv]"
        )
    elif mode == "blur":
        parts.append(
            "[cv]split[bgsrc][fgsrc];"
            f"[bgsrc]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,crop={OUT_W}:{OUT_H},"
            "boxblur=24:2,eq=brightness=-0.12:saturation=1.1[bg];"
            f"[fgsrc]scale={OUT_W}:-2[fg];"
            "[bg][fg]overlay=0:(H-h)/2,setsar=1[outv]"
        )
    elif mode == "track":
        cmd_file = work / f"{out.stem}.sendcmd"
        log("Suivi de l'action (compensation du panoramique)")
        _track_commands(video, segments, probe.width, probe.height, cmd_file)
        crop_w = int(round(probe.height * OUT_W / OUT_H / 2) * 2)
        parts.append(
            f"[cv]sendcmd=f={escape_filter_path(cmd_file)},"
            f"crop=w={crop_w}:h={probe.height}:x={(probe.width - crop_w) // 2}:y=0,"
            f"scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1[outv]"
        )
    else:
        raise ValueError(f"mode de recadrage inconnu : {mode}")

    args += [
        "-filter_complex", ";".join(parts),
        "-map", "[outv]", "-map", "[ca]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        str(out),
    ]
    run_ffmpeg(args)
    return out
