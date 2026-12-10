"""Dossier de travail d'une vidéo source : workspace/clips/<slug>/."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from ..config import PROJECT_ROOT


def slugify(text: str) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:60] or "video"


@dataclass(frozen=True)
class ClipJob:
    root: Path

    @classmethod
    def for_video(cls, video: Path, base: Path | None = None) -> "ClipJob":
        base = base or PROJECT_ROOT / "workspace" / "clips"
        job = cls(base / slugify(video.stem))
        job.root.mkdir(parents=True, exist_ok=True)
        return job

    @classmethod
    def from_slug(cls, slug: str, base: Path | None = None) -> "ClipJob":
        base = base or PROJECT_ROOT / "workspace" / "clips"
        return cls(base / slug)

    @property
    def slug(self) -> str:
        return self.root.name

    def path(self, name: str) -> Path:
        return self.root / name

    @property
    def source(self) -> Path:
        return self.root / "source.json"

    @property
    def audio_wav(self) -> Path:
        return self.root / "audio16k.wav"

    @property
    def transcript(self) -> Path:
        return self.root / "transcript.json"

    @property
    def transcript_txt(self) -> Path:
        return self.root / "transcript.txt"

    @property
    def signals(self) -> Path:
        return self.root / "signals.json"

    @property
    def storyboard_dir(self) -> Path:
        return self.root / "storyboard"

    @property
    def summary(self) -> Path:
        return self.root / "prepare.txt"

    @property
    def moments(self) -> Path:
        return self.root / "moments.json"


def source_fingerprint(video: Path) -> dict:
    st = video.stat()
    return {"path": str(video.resolve()), "size": st.st_size, "mtime": int(st.st_mtime)}


def read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def fmt_time(t: float) -> str:
    m, s = divmod(max(0.0, t), 60)
    return f"{int(m):02d}:{s:04.1f}"
