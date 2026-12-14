"""Pont Python → Remotion : préparation des médias (conform/LUT ou proxies), props, rendu et preview."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .config import RENDERER_DIR, Workspace
from .ffmpeg_utils import FFmpegError, ffprobe_json, lut3d_filter, run_ffmpeg
from .ingest import short_hash
from .schemas import MediaCatalog, Timeline, save_json
from .mattes import MatteError, clone_matte, link_matte, subject_matte
from .sfx_bank import available_sounds, sound_path

Log = Callable[[str], None]
Progress = Callable[[str, float], None]

QUALITY_PRESETS = ("draft", "medium", "high")
CONFORM_PAD_SEC = 0.5
CONFORM_MERGE_GAP_SEC = 2.0
# Le conform est réduit (lanczos) à la taille qui couvre le cadre × cette marge : en 16:9, un rush 4K devient
# 1920x1080. Mesuré sur la Corée (2026-12-14) : rendu 109 s → 45 s et image PLUS nette (le lanczos de ffmpeg bat la
# réduction 4K → 1080 de Chrome ; une marge de 1,25 ajoutait une 2e réduction dans Chrome : 58 s et 15 % de détail
# perdu). Seuls le punch-in (×1,05) et les filés (floutés) agrandissent un peu l'image.
CONFORM_COVER_MARGIN = 1.0


def _noop(*_: object) -> None:
    pass


class RenderError(RuntimeError):
    pass


def find_browser() -> str | None:
    """Chrome Headless Shell pour Remotion : env, puis installation Playwright locale, sinon None (téléchargement Remotion)."""
    env = os.environ.get("REMOTION_BROWSER_EXECUTABLE")
    if env and Path(env).exists():
        return env
    candidates = [Path("/opt/pw-browsers/chromium_headless_shell")]
    for root in (Path("/opt/pw-browsers"), Path.home() / ".cache/ms-playwright"):
        if root.is_dir():
            candidates += sorted(root.glob("chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"), reverse=True)
            candidates += sorted(root.glob("chromium_headless_shell-*/chrome-linux/headless_shell"), reverse=True)
    for c in candidates:
        if c.exists() and os.access(c.resolve(), os.X_OK):
            return str(c.resolve())
    return None


def node_available() -> bool:
    return shutil.which("node") is not None and (RENDERER_DIR / "node_modules" / "remotion").is_dir()


def _link(target: str | Path, link: Path) -> None:
    """Place `target` dans le dossier public Remotion.

    Hard link (instantané, sans duplication) : le serveur de fichiers de Remotion refuse de servir
    les symlinks (lstat → 404). Repli sur une copie si la cible est sur un autre volume.
    """
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or link.exists():
        link.unlink()
    src = Path(target).resolve()
    try:
        os.link(src, link)
    except OSError:
        shutil.copy2(src, link)


@dataclass
class _Range:
    start: float
    end: float


def _merge_ranges(ranges: list[_Range]) -> list[_Range]:
    merged: list[_Range] = []
    for r in sorted(ranges, key=lambda x: x.start):
        if merged and r.start - merged[-1].end <= CONFORM_MERGE_GAP_SEC:
            merged[-1].end = max(merged[-1].end, r.end)
        else:
            merged.append(_Range(r.start, r.end))
    return merged


def conform_size(
    width: int, height: int, frame_w: int, frame_h: int, margin: float = CONFORM_COVER_MARGIN
) -> tuple[int, int] | None:
    """Taille paire du conform : l'original réduit pour couvrir le cadre × `margin` ; None = garder la résolution native."""
    factor = max(frame_w * margin / width, frame_h * margin / height)
    if factor >= 1.0:
        return None
    return max(2, round(width * factor / 2) * 2), max(2, round(height * factor / 2) * 2)


def conform_segment(
    src: str,
    start: float,
    end: float,
    out: Path,
    lut: str | None,
    log: Log = _noop,
    size: tuple[int, int] | None = None,
) -> Path:
    """Extrait [start, end] de l'original (fps natif, réduit à `size` si donné, + LUT), intermédiaire H.264 quasi sans perte."""
    if out.exists() and out.stat().st_size > 0:
        return out
    scale = f"scale={size[0]}:{size[1]}:flags=lanczos" if size else None  # avant la LUT : moins de pixels à étalonner
    filters = [f for f in (scale, lut3d_filter(lut), "format=yuv420p") if f]
    tmp = out.with_suffix(".tmp.mp4")
    log(f"conform {Path(src).name} [{start:.2f}-{end:.2f}s]{f' {size[0]}x{size[1]}' if size else ''}{' + LUT' if lut else ''}")
    run_ffmpeg([
        "-ss", f"{start:.3f}", "-i", src, "-t", f"{end - start:.3f}",
        "-map", "0:v:0", "-vf", ",".join(filters),
        "-c:v", "libx264", "-preset", "fast", "-crf", "12", "-an",
        "-movflags", "+faststart", str(tmp),
    ])
    tmp.replace(out)
    return out


def prepare_render(
    timeline: Timeline,
    catalog: MediaCatalog,
    ws: Workspace,
    *,
    mode: Literal["final", "preview"] = "final",
    conform: bool = True,
    lut: str | None = None,
    log: Log = _noop,
) -> Path:
    """Construit workspace/render_public (hard links) + workspace/render_props.json pour Remotion.

    - preview : proxies 720p (déjà étalonnés si l'ingest avait une LUT) ;
    - final   : originaux ; avec `conform` (défaut) seuls les segments utilisés sont extraits en qualité
      quasi sans perte (LUT appliquée à ce moment), sinon liens directs vers les originaux.
    """
    lut = lut or catalog.lut
    if mode == "final" and lut and not conform:
        log("LUT demandée : conform activé automatiquement (Remotion ne sait pas appliquer une LUT)")
        conform = True
    media_dir = ws.render_public / "media"
    if media_dir.exists():
        shutil.rmtree(media_dir)
    media_dir.mkdir(parents=True)
    click = Path(__file__).resolve().parent.parent / "assets" / "sfx" / "click.wav"
    if click.is_file():
        _link(str(click), media_dir / "sfx_click.wav")  # clics d'obturateur (SingleScene.clicks)

    data = timeline.model_dump(mode="json")
    refs = []  # dicts ClipRef de la copie JSON (modifiés en place : src + in/out recalés)
    for scene in data["scenes"]:
        if scene["type"] == "single":
            refs.extend([scene["clip"]] + ([scene["alt"]] if scene.get("alt") else []))
            refs.extend(c["clip"] for c in scene.get("clones") or [])
        else:
            refs.extend(scene["cells"])
    for ov in data["overlays"]:
        if ov["type"] == "inset":
            refs.append(ov["clip"])  # fenêtre d'un autre plan

    by_clip: dict[str, list[dict]] = {}
    for ref in refs:
        by_clip.setdefault(ref["clip_id"], []).append(ref)

    for clip_id, clip_refs in by_clip.items():
        asset = catalog.video(clip_id)
        if asset is None:
            raise RenderError(f"clip_id inconnu dans la timeline : {clip_id} (relancez `direct` ou `validate`)")
        if mode == "preview":
            src = asset.proxy_path if asset.proxy_path and Path(asset.proxy_path).exists() else asset.path
            name = f"{clip_id}{Path(src).suffix.lower()}"
            _link(src, media_dir / name)
            for ref in clip_refs:
                ref["src"] = f"media/{name}"
            continue
        if not conform:
            name = f"{clip_id}{Path(asset.path).suffix.lower()}"
            _link(asset.path, media_dir / name)
            for ref in clip_refs:
                ref["src"] = f"media/{name}"
            continue
        ranges = _merge_ranges([
            _Range(max(0.0, r["in_sec"] - CONFORM_PAD_SEC), min(asset.duration, r["out_sec"] + CONFORM_PAD_SEC)) for r in clip_refs
        ])
        lut_tag = f"_lut{short_hash(str(Path(lut).resolve()))}" if lut else ""
        size = conform_size(asset.width, asset.height, timeline.width, timeline.height)
        size_tag = f"_{size[0]}x{size[1]}" if size else ""
        for rg in ranges:
            seg_name = f"{clip_id}_{int(rg.start * 1000)}_{int(rg.end * 1000)}{size_tag}{lut_tag}.mp4"
            seg = conform_segment(asset.path, rg.start, rg.end, ws.conform / seg_name, lut, log, size=size)
            _link(seg, media_dir / seg_name)
            for ref in clip_refs:
                if rg.start - 1e-6 <= ref["in_sec"] and ref["out_sec"] <= rg.end + 1e-6:
                    ref["in_sec"] = round(ref["in_sec"] - rg.start, 6)
                    ref["out_sec"] = round(ref["out_sec"] - rg.start, 6)
                    ref["src"] = f"media/{seg_name}"

    # bruitages : un lien par son utilisé (le validateur a déjà écarté ceux absents de la banque)
    sounds = available_sounds()
    for ov in data["overlays"]:
        if ov["type"] != "sfx":
            continue
        snd = sounds.get(ov["sound"])
        if snd is None:
            raise RenderError(f"Bruitage introuvable : {ov['sound']} (relancez `validate`)")
        name = f"sfx_{snd.name}{sound_path(snd).suffix.lower()}"
        if not (media_dir / name).exists():
            _link(str(sound_path(snd)), media_dir / name)
        ov["src"] = f"media/{name}"

    missing = [r["clip_id"] for r in refs if "src" not in r]
    if missing:
        raise RenderError(f"Média non résolu pour : {sorted(set(missing))}")

    _prepare_mattes(data, ws, log)

    if data.get("audio"):
        a = data["audio"]
        asset = catalog.audio_asset(audio_id=a.get("audio_id"), path=a.get("path"))
        path = asset.path if asset else a.get("path")
        if path and Path(path).is_file():
            name = f"{(asset.audio_id if asset else 'music')}{Path(path).suffix.lower()}"
            _link(path, media_dir / name)
            a["src"] = f"media/{name}"
        else:
            log("musique introuvable : rendu sans audio")
            data["audio"] = None

    save_json({"timeline": data, "previewMode": mode == "preview"}, ws.render_props)
    return ws.render_props


def _to_frame(t: float, fps: int) -> int:
    return math.floor(t * fps + 0.5)  # = Math.round côté renderer


def _prepare_mattes(data: dict, ws: Workspace, log: Log) -> None:
    """Détourages des scènes à effets « sujet » (silhouette, titre derrière la personne, clones).

    Les images sont lues dans les médias déjà placés dans render_public (mêmes couleurs, même cadrage que la vidéo).
    Échec d'un détourage → effet retiré de la scène (le rendu continue).
    """
    mattes_dir = ws.render_public / "mattes"
    if mattes_dir.exists():
        shutil.rmtree(mattes_dir)
    fps, size = int(data["fps"]), (int(data["width"]), int(data["height"]))
    cache = ws.root / "mattes"
    for k, scene in enumerate(data["scenes"]):
        if scene["type"] != "single":
            continue
        n = _to_frame(scene["end"], fps) - _to_frame(scene["start"], fps)
        clip = scene["clip"]
        if scene.get("subject_front") or scene.get("silhouettes"):
            try:
                folder = subject_matte(ws.render_public / clip["src"], clip["in_sec"], clip["speed"], n, fps, size, cache, log)
                scene["subject_matte"] = link_matte(folder, ws.render_public, _link)
            except (MatteError, FFmpegError, OSError) as e:
                log(f"scene[{k}] : détourage impossible ({e}) → titre devant / silhouette retirés")
                scene["subject_front"], scene["silhouettes"] = False, []
        clones = scene.get("clones") or []
        if clones:
            same = [r for r in [clip] + [c["clip"] for c in clones] if r["clip_id"] == clip["clip_id"]]
            plate_sources = sorted({str(ws.render_public / r["src"]) for r in same})
            kept = []
            for j, c in enumerate(clones):
                ref = c["clip"]
                count = n - _to_frame(c["at"], fps)
                try:
                    plates = plate_sources if ref["clip_id"] == clip["clip_id"] else [str(ws.render_public / ref["src"])]
                    folder = clone_matte(ws.render_public / ref["src"], ref["in_sec"], ref["speed"], count, fps, size,
                                         plates, cache, log)
                    c["matte"] = link_matte(folder, ws.render_public, _link)
                    kept.append(c)
                except (MatteError, FFmpegError, OSError) as e:
                    log(f"scene[{k}].clone[{j}] : détourage impossible ({e}) → clone retiré")
            scene["clones"] = kept


def _node_cmd(props: Path, public_dir: Path, output: Path, quality: str, concurrency: int | None) -> list[str]:
    cmd = ["node", str(RENDERER_DIR / "scripts" / "render.mjs"),
           "--props", str(props), "--public-dir", str(public_dir), "--output", str(output), "--quality", quality]
    browser = find_browser()
    if browser:
        cmd += ["--browser", browser]
    if concurrency:
        cmd += ["--concurrency", str(concurrency)]
    return cmd


def run_remotion_render(
    ws: Workspace,
    output: str | Path,
    *,
    quality: str = "high",
    concurrency: int | None = None,
    on_progress: Progress = _noop,
    log: Log = _noop,
) -> dict:
    """Lance renderer/scripts/render.mjs et renvoie les infos ffprobe du MP4 produit."""
    if quality not in QUALITY_PRESETS:
        raise RenderError(f"qualité inconnue : {quality} (choix : {', '.join(QUALITY_PRESETS)})")
    if not node_available():
        raise RenderError("Remotion non installé : lancez `cd renderer && npm install`.")
    out = Path(output).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = _node_cmd(ws.render_props, ws.render_public, out, quality, concurrency)
    proc = subprocess.Popen(cmd, cwd=RENDERER_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    tail: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if not line:
            continue
        if line.startswith("{"):
            try:
                evt = json.loads(line)
            except json.JSONDecodeError:
                evt = None
            if evt and evt.get("event") == "progress":
                on_progress(evt.get("stage", "render"), float(evt.get("progress", 0)))
                continue
            if evt and evt.get("event") == "log":
                log(evt.get("message", ""))
                continue
        tail.append(line)
        tail = tail[-40:]
    code = proc.wait()
    if code != 0:
        raise RenderError("Le rendu Remotion a échoué :\n" + "\n".join(tail))
    return verify_video(out)


def verify_video(path: str | Path) -> dict:
    """Vérifie via ffprobe que le fichier est un MP4 lisible, non vide, avec un flux vidéo."""
    p = Path(path)
    if not p.exists() or p.stat().st_size == 0:
        raise RenderError(f"Fichier de sortie absent ou vide : {p}")
    info = ffprobe_json(p)
    streams = info.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise RenderError(f"Aucun flux vidéo dans {p}")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "path": str(p),
        "size_bytes": p.stat().st_size,
        "duration": float((info.get("format") or {}).get("duration") or 0),
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": video.get("avg_frame_rate"),
        "video_codec": video.get("codec_name"),
        "nb_frames": int(video.get("nb_frames") or 0),
        "audio_codec": audio.get("codec_name") if audio else None,
    }


def launch_studio(ws: Workspace, port: int | None = None) -> int:
    """Ouvre Remotion Studio sur render_props.json (bloquant jusqu'à Ctrl+C)."""
    if not node_available():
        raise RenderError("Remotion non installé : lancez `cd renderer && npm install`.")
    cmd = ["npx", "remotion", "studio", "src/index.ts", f"--props={ws.render_props}", f"--public-dir={ws.render_public}"]
    if port:
        cmd.append(f"--port={port}")
    browser = find_browser()
    env = dict(os.environ)
    if browser:
        env.setdefault("REMOTION_BROWSER_EXECUTABLE", browser)
    return subprocess.call(cmd, cwd=RENDERER_DIR, env=env)
