"""Boîte à outils de /monte (src/montage_kit.py) : tri des rushs, sélection, calage musical, plan → timeline, relecture.

Indépendant de tests/workspace (dossiers temporaires) : l'ordre des fichiers de test n'a pas d'importance ici.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
import soxr
from typer.testing import CliRunner

from src.audio_analyzer import analyze_catalog_audio
from src.config import Workspace
from src.director import assert_timeline_invariants, validate_timeline
from src.ffmpeg_utils import probe_audio, run_ffmpeg
from src.ingest import ingest
from src.montage_kit import (
    load_sheet_index,
    match_audio,
    pick_rushes,
    plan_to_timeline,
    prepare_music,
    resolve_clip,
    resolve_picks,
    reused_rushes,
    review_sheets,
    rush_sheets,
    rush_strips,
)
from src.schemas import MediaCatalog, SingleScene, load_model


@pytest.fixture(scope="module")
def kit(fixtures_dir: Path, tmp_path_factory) -> dict:
    """Planches des 4 rushs de test, 3 retenus, musique x1.25, ingest + analyse audio dans un workspace temporaire."""
    root = tmp_path_factory.mktemp("kit")
    pages = rush_sheets(fixtures_dir / "input" / "videos", root / "sheets", per_page=2)
    pick_rushes(root / "sheets", ["#0", "life_orange", "bars"], root / "input")
    music = prepare_music(fixtures_dir / "input" / "audio" / "beat_120bpm.wav", root / "input", speed=1.25)
    ws = Workspace.at(root / "ws")
    catalog = ingest(root / "input", ws)
    audio = analyze_catalog_audio(catalog, ws)
    return {"root": root, "pages": pages, "music": music, "ws": ws, "catalog": catalog, "audio": audio}


def test_sheets_index_and_pick(kit: dict):
    assert [p.name for p in kit["pages"]] == ["page_00.jpg", "page_01.jpg"]
    entries = load_sheet_index(kit["root"] / "sheets")
    assert [e.index for e in entries] == [0, 1, 2, 3]
    assert entries[0].file.startswith("clip_a") and all(abs(e.duration - 3.0) < 0.1 for e in entries)
    assert len(list((kit["root"] / "sheets" / "th").glob("*.jpg"))) == 12  # 3 vignettes par rush
    linked = sorted(p.name for p in (kit["root"] / "input" / "videos").iterdir())
    assert linked == ["clip_a_testsrc_1080p60.mp4", "clip_c_bars_hevc10.mkv", "clip_d_life_orange.mp4"]
    with pytest.raises(ValueError, match="un seul rush"):
        resolve_picks(entries, ["clip_"])
    with pytest.raises(ValueError, match="hors des planches"):
        resolve_picks(entries, ["#9"])


def test_prepare_music_speed(kit: dict):
    assert kit["music"].name == "beat_120bpm_x1.25.wav"
    assert abs(probe_audio(kit["music"]).duration - 6.0 / 1.25) < 0.05
    assert len(kit["catalog"].audio) == 1 and len(kit["catalog"].videos) == 3


def _melody(sr: int, seconds: float, seed: int = 0) -> np.ndarray:
    """Suite de notes aléatoires (4 par seconde) + quinte : un « morceau » sans ambiguïté de hauteur ni de temps."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(sr * 0.25)) / sr
    notes = []
    for n in rng.integers(48, 76, size=int(seconds * 4)):
        f = 440 * 2 ** ((n - 69) / 12)
        notes.append((0.35 * np.sin(2 * np.pi * f * t) + 0.15 * np.sin(2 * np.pi * f * 1.5 * t)) * np.exp(-4 * t))
    return np.concatenate(notes).astype(np.float32)


def test_match_audio_finds_speed_and_start(tmp_path: Path):
    sr, speed, start = 22050, 1.15, 3.0
    track = _melody(sr, 40)
    sf.write(tmp_path / "track.wav", track, sr)
    # l'exemple : la version « sped up » (tempo et hauteur) qui démarre à 3 s du morceau, avec du bruit par-dessus
    fast = soxr.resample(track[int(start * sr):], sr * speed, sr)[: sr * 12]
    noise = 0.03 * np.random.default_rng(1).standard_normal(len(fast)).astype(np.float32)
    sf.write(tmp_path / "example.wav", fast + noise, sr)
    m = match_audio(tmp_path / "example.wav", tmp_path / "track.wav")
    assert abs(m.speed - speed) < 0.006, m
    assert abs(m.source_offset - start) < 0.06, m
    assert abs(m.offset - start / speed) < 0.06, m
    assert m.score > 0.8, m


PLAN = {
    "name": "test-plan",
    "title": "TEST",
    "format": "9:16",
    "audio": {"offset": 0.0, "fade_out": 0.3},
    "scenes": [
        {"end": 1.5, "clip": "testsrc", "in": 0.2, "note": "accroche"},
        {"end": 2.5, "clip": "life_orange", "in": 0.5, "whip_in": True, "clones": [{"in": 1.5, "at": 0.3}]},
        {"end": 3.5, "clip": "bars", "in": 0.0, "alt": {"in": 1.0}, "switches": [0.2, 0.5], "clicks": [0.2], "silhouettes": [0.0]},
        {"end": 4.0, "clip": "testsrc", "in": 2.0},
    ],
    "overlays": [
        {"type": "shutter_flash", "at": 1.5, "frames": 2, "color": "negative"},
        {"type": "inset", "start": 2.6, "end": 3.4, "clip": "life_orange", "in": 0.1, "x": 0.7, "y": 0.3, "width": 0.4},
        {"type": "kinetic_title", "start": 0.2, "end": 1.4, "text": "TEST", "style": "giant"},
    ],
}


def test_plan_to_timeline(kit: dict):
    catalog: MediaCatalog = kit["catalog"]
    tl = plan_to_timeline(PLAN, catalog)
    assert [(s.start, s.end) for s in tl.scenes] == [(0.0, 1.5), (1.5, 2.5), (2.5, 3.5), (3.5, 4.0)]
    assert tl.duration_sec == 4.0 and tl.generator == "claude-code:test-plan"
    s1, s2 = tl.scenes[1], tl.scenes[2]
    assert isinstance(s1, SingleScene) and isinstance(s2, SingleScene)
    orange = resolve_clip(catalog, "life_orange").clip_id
    assert s1.clip.clip_id == orange and (s1.clip.in_sec, s1.clip.out_sec) == (0.5, 1.5)
    assert s1.clones[0].clip.clip_id == orange and s1.clones[0].clip.out_sec == pytest.approx(1.5 + 0.7)
    assert s2.alt is not None and s2.alt.clip_id == s2.clip.clip_id and s2.alt.out_sec == pytest.approx(2.0)
    inset = next(o for o in tl.overlays if o.type == "inset")
    assert inset.clip.clip_id == orange and inset.clip.out_sec == pytest.approx(0.1 + 0.8)
    assert tl.audio is not None and tl.audio.path == catalog.audio[0].path

    reused = reused_rushes(tl)
    testsrc = resolve_clip(catalog, "testsrc").clip_id
    assert reused[testsrc] == ["scène 0", "scène 3"]
    assert reused[orange] == ["scène 1", "fenêtre 2.60s"]  # clone du même rush dans la scène : pas compté

    valid, _ = validate_timeline(tl, catalog, kit["audio"])
    assert_timeline_invariants(valid, catalog)

    with pytest.raises(ValueError, match="ambigu"):
        plan_to_timeline({**PLAN, "scenes": [{"end": 1.0, "clip": "clip_"}]}, catalog)
    with pytest.raises(ValueError, match="trop près de la fin"):
        plan_to_timeline({**PLAN, "scenes": [{"end": 1.0, "clip": "bars", "clones": [{"in": 1.0, "at": 0.95}]}]}, catalog)


def test_cli_plan_strips_and_review(kit: dict, tmp_path: Path):
    import main

    ws: Workspace = kit["ws"]
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(PLAN), encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(main.app, ["--workspace", str(ws.root), "plan", "--plan", str(plan_path)])
    assert result.exit_code == 0, result.output
    assert "rush réutilisé" in result.output and ws.timeline.exists()

    result = runner.invoke(main.app, ["--workspace", str(ws.root), "strips", "bars", "testsrc"])
    assert result.exit_code == 0, result.output
    assert sorted(p.name for p in (ws.root / "strips").glob("*.jpg")) == ["clip_a_testsrc_1080p60.jpg", "clip_c_bars_hevc10.jpg"]

    # relecture sur une vidéo de la durée de la timeline (le rendu Remotion est couvert par le smoke test)
    video = tmp_path / "render.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-t", "4", "-pix_fmt", "yuv420p", str(video)])
    from src.schemas import Timeline

    made = review_sheets(video, tmp_path / "review", load_model(ws.timeline, Timeline))
    assert [p.name for p in made] == ["overview.jpg", "scenes.jpg", "moments.jpg"]
    assert all(p.stat().st_size > 5000 for p in made)


def test_strips_unknown_clip(kit: dict, tmp_path: Path):
    with pytest.raises(ValueError, match="aucun rush"):
        rush_strips(kit["catalog"], ["introuvable"], tmp_path)
