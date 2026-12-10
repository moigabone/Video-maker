"""Étape « prepare » : transcription + signaux + résumé lisible pour choisir les moments."""

from __future__ import annotations

import bisect
from collections.abc import Callable
from pathlib import Path

from .schemas import Campaign
from .signals import compute_signals
from .transcribe import extract_audio, transcribe, write_transcript_txt
from .workspace import ClipJob, fmt_time, read_json, source_fingerprint, write_json

Log = Callable[[str], None]


def _text_around(transcript: dict, t: float, before: float = 6.0, after: float = 4.0) -> str:
    parts = [s["text"] for s in transcript["segments"] if s["end"] >= t - before and s["start"] <= t + after]
    return " ".join(parts)[:220]


def write_summary(job: ClipJob, campaign: Campaign, transcript: dict, signals: dict) -> None:
    cuts = signals["cuts"]
    lines = [
        f"# {job.slug} — campagne {campaign.name} ({campaign.content_type})",
        f"durée {fmt_time(signals['duration'])}, langue audio {transcript['language']}, "
        f"{len(transcript['segments'])} phrases, {len(cuts)} changements de plan",
        "",
        "## Pics sonores (excitation = dB au-dessus du niveau ambiant), du plus fort au moins fort",
    ]
    for p in sorted(signals["audio_peaks"], key=lambda p: -p["db"]):
        t = p["t"]
        k = bisect.bisect_left(cuts, t)
        prev_cut = cuts[k - 1] if k > 0 else 0.0
        next_cut = cuts[k] if k < len(cuts) else signals["duration"]
        lines.append(
            f"- {fmt_time(t)}  +{p['db']:.1f} dB  plan {fmt_time(prev_cut)}→{fmt_time(next_cut)}  | {_text_around(transcript, t)}"
        )
    lines += ["", f"## Planches : storyboard/sheet_XX.jpg (une image toutes les {signals['storyboard_every_sec']:.0f} s)"]
    job.summary.write_text("\n".join(lines) + "\n", encoding="utf-8")


def prepare(video: Path, campaign: Campaign, campaign_file: Path, log: Log = print) -> ClipJob:
    job = ClipJob.for_video(video)
    fp = source_fingerprint(video)
    write_json(job.source, {**fp, "campaign": campaign.name, "campaign_file": str(campaign_file.resolve())})
    log("Extraction de l'audio")
    extract_audio(video, job.audio_wav)
    transcript = transcribe(job, fp, campaign.language, log)
    write_transcript_txt(transcript, job.transcript_txt)
    signals = read_json(job.signals)
    if signals and signals.get("source") == fp and job.storyboard_dir.is_dir():
        log("Signaux audio et vidéo en cache")
    else:
        log("Analyse des signaux audio et vidéo")
        signals = compute_signals(video, job, campaign.content_type, log)
        signals["source"] = fp
        write_json(job.signals, signals)
    write_summary(job, campaign, transcript, signals)
    return job
