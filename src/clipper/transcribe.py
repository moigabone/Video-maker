"""Transcription locale faster-whisper (CPU int8), horodatage au mot, mise en cache."""

from __future__ import annotations

import os
import time
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from ..ffmpeg_utils import run_ffmpeg
from .workspace import ClipJob, fmt_time, read_json, write_json

Log = Callable[[str], None]

DEFAULT_WHISPER_MODEL = "small"


def whisper_model_name() -> str:
    return os.environ.get("WHISPER_MODEL") or DEFAULT_WHISPER_MODEL


def extract_audio(video: Path, wav: Path) -> None:
    """Audio mono 16 kHz (format attendu par Whisper, réutilisé pour l'analyse du volume)."""
    if wav.is_file() and wav.stat().st_mtime >= video.stat().st_mtime:
        return
    run_ffmpeg(["-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])


def load_wav_16k(wav: Path) -> np.ndarray:
    with wave.open(str(wav), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(job: ClipJob, fingerprint: dict, language: str = "auto", log: Log = print) -> dict:
    model_name = whisper_model_name()
    cached = read_json(job.transcript)
    if cached and cached.get("source") == fingerprint and cached.get("model") == model_name:
        log(f"Transcription en cache ({len(cached['segments'])} phrases)")
        return cached

    from faster_whisper import WhisperModel

    log(f"Chargement de Whisper « {model_name} » (CPU, int8) — téléchargé une seule fois")
    model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    t0 = time.monotonic()
    # Audio déjà décodé en WAV 16 kHz : on passe le tableau directement (évite le décodeur PyAV de faster-whisper).
    segments_iter, info = model.transcribe(
        load_wav_16k(job.audio_wav),
        language=None if language in ("", "auto") else language,
        word_timestamps=True,
        vad_filter=True,
        beam_size=int(os.environ.get("WHISPER_BEAM") or 1),  # 1 = décodage glouton, ~2x plus rapide sur CPU
        condition_on_previous_text=False,  # évite les boucles de répétition sur le bruit du public
    )
    log(f"Langue détectée : {info.language} ({info.language_probability:.0%}), durée {fmt_time(info.duration)}")
    segments = []
    for seg in segments_iter:
        words = [
            {"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word.strip(), "p": round(w.probability, 2)}
            for w in (seg.words or [])
        ]
        segments.append({"start": round(seg.start, 2), "end": round(seg.end, 2), "text": seg.text.strip(), "words": words})
        if len(segments) % 20 == 0:
            log(f"… {fmt_time(seg.end)} / {fmt_time(info.duration)}")
    elapsed = time.monotonic() - t0
    data = {
        "source": fingerprint,
        "model": model_name,
        "language": info.language,
        "language_probability": round(info.language_probability, 3),
        "duration": round(info.duration, 2),
        "elapsed_sec": round(elapsed, 1),
        "segments": segments,
    }
    write_json(job.transcript, data)
    log(f"Transcription : {len(segments)} phrases en {elapsed:.0f} s")
    return data


def write_transcript_txt(transcript: dict, path: Path) -> None:
    lines = [f"# langue={transcript['language']} durée={fmt_time(transcript['duration'])}"]
    for s in transcript["segments"]:
        lines.append(f"[{fmt_time(s['start'])}–{fmt_time(s['end'])}] {s['text']}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
