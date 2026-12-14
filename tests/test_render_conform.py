"""Conform réduit à la taille du cadre : calcul de la taille et extraction réelle (ffmpeg, < 2 s)."""

from __future__ import annotations

from pathlib import Path

from src.ffmpeg_utils import probe_video, run_ffmpeg
from src.render import conform_segment, conform_size


def test_conform_size_covers_frame() -> None:
    assert conform_size(3840, 2160, 1920, 1080) == (1920, 1080)  # 4K → 16:9 : pile la taille du cadre
    assert conform_size(2160, 3840, 1080, 1920) == (1080, 1920)  # 4K vertical → 9:16
    assert conform_size(3840, 2160, 1080, 1920) == (3414, 1920)  # 16:9 recadré en 9:16 : couvre la hauteur
    assert conform_size(1920, 1080, 1920, 1080) is None  # déjà à la bonne taille : rien à réduire
    assert conform_size(1280, 720, 1920, 1080) is None  # jamais d'agrandissement
    w, h = conform_size(4000, 3000, 1920, 1080)  # 4:3 : couvre le cadre en largeur ET en hauteur
    assert w >= 1920 and h >= 1080 and w % 2 == 0 and h % 2 == 0
    assert conform_size(3840, 2160, 1920, 1080, margin=1.25) == (2400, 1350)


def test_conform_segment_scales(tmp_path: Path) -> None:
    src = tmp_path / "src.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=1", "-pix_fmt", "yuv420p", str(src)])
    out = conform_segment(str(src), 0.2, 0.8, tmp_path / "seg.mp4", None, size=(320, 180))
    p = probe_video(out)
    assert (p.width, p.height) == (320, 180)
    assert abs(p.duration - 0.6) < 0.1
