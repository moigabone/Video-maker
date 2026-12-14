"""Export d'un moment : MP4 1080x1920 (ffmpeg + Remotion « Clip ») + fichier texte des légendes par plateforme."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from ..config import PROJECT_ROOT, RENDERER_DIR
from ..ffmpeg_utils import probe_video
from .align import TimedWord, align_line, transcript_words
from .reframe import OUT_FPS, Segment, build_vertical, is_vertical
from .schemas import Campaign, Moment, MomentList
from .workspace import ClipJob, read_json, write_json

Log = Callable[[str], None]

REPLAY_LABEL = "🔁 RALENTI"
PLATFORM_TITLES = {"tiktok": "TikTok", "instagram": "Instagram Reels", "youtube": "YouTube Shorts"}


class ExportError(RuntimeError):
    pass


def segments_for(m: Moment, campaign: Campaign) -> list[Segment]:
    if m.wants_loop(campaign.loop.enabled):
        # Boucle : [action → fin] · rembobinage · [début → action] ; la dernière image rejoint la première.
        lp, rw = campaign.loop, campaign.loop.rewind_sec
        a = m.action_start
        segs = [Segment(a, m.end)]
        if rw > 0:
            src = min(lp.rewind_src_max_sec, m.end - a)
            segs.append(Segment(m.end - src, m.end, src / rw, reverse=True))
        segs.append(Segment(m.start, a))
        return segs
    segs = [Segment(m.start, m.end)]
    if m.wants_replay(campaign.replay.enabled):
        r_end = min(m.action_end, m.action_start + campaign.replay.max_sec)
        segs.append(Segment(m.action_start, r_end, campaign.replay.speed))
    return segs


def _pieces(segs: list[Segment]) -> list[tuple[float, float, float]]:
    """(début source, fin source, début dans le clip) des morceaux joués à l'endroit et à vitesse normale."""
    out, t = [], 0.0
    for sg in segs:
        if not sg.reverse and sg.speed == 1:
            out.append((sg.src_start, sg.src_end, t))
        t += sg.out_duration
    return out


def caption_groups(m: Moment, campaign: Campaign, segs: list[Segment] | None = None,
                   heard: list[TimedWord] | None = None) -> list[dict]:
    """Sous-titres relus, calés mot par mot sur la voix (align.py), replacés dans l'ordre du clip et découpés en
    groupes de N mots (coupure aussi sur la ponctuation forte, les pauses et les changements de morceau)."""
    n = campaign.captions.words_per_group
    pieces = _pieces(segs or [Segment(m.start, m.end)])
    words: list[dict] = []  # temps dans le clip
    for li, line in enumerate(sorted(m.subtitles, key=lambda x: x.start)):
        timed = align_line(line.text, line.start, line.end, heard or [])
        for w in timed:
            for pi, (a, b, off) in enumerate(pieces):
                if a - 0.05 <= w.start < b:
                    # Whisper étire souvent le dernier mot avant une pause : affiché au plus 1 s
                    words.append({"text": w.text, "start": off + max(w.start, a) - a,
                                  "end": off + min(w.end, b, max(w.start, a) + 1.0) - a, "piece": pi, "line": li, "piece_end": off + b - a})
                    break
    words.sort(key=lambda w: w["start"])
    groups: list[list[dict]] = []
    for w in words:
        g = groups[-1] if groups else None
        if (g is None or len(g) >= n or w["piece"] != g[-1]["piece"] or w["line"] != g[-1]["line"]
                or w["start"] - g[-1]["end"] > 0.6 or g[-1]["text"].rstrip()[-1:] in ".!?…"):
            groups.append([w])
        else:
            g.append(w)
    out = []
    for k, g in enumerate(groups):
        nxt = groups[k + 1][0]["start"] if k + 1 < len(groups) else None
        g_end = g[-1]["end"] + 0.35  # le groupe reste un peu après le dernier mot…
        if nxt is not None:
            g_end = min(g_end if nxt - g[-1]["end"] > 0.6 else nxt, nxt)  # …sans déborder sur le suivant
        g_end = min(g_end, g[-1]["piece_end"])  # ni sur le rembobinage (format boucle)
        word_list = []
        for i, w in enumerate(g):
            w_end = g[i + 1]["start"] if i + 1 < len(g) else g_end  # surlignage continu jusqu'au mot suivant
            word_list.append({"text": w["text"], "start": round(w["start"], 3), "end": round(max(w_end, w["start"] + 0.05), 3)})
        g_end = min(max(g_end, g[0]["start"] + 0.2), g[-1]["piece_end"])
        if nxt is not None:
            g_end = min(g_end, nxt)
        out.append({"start": round(g[0]["start"], 3), "end": round(g_end, 3), "words": word_list})
    return out


def clip_props(m: Moment, campaign: Campaign, video_name: str, layout: str, duration: float,
               segs: list[Segment], heard: list[TimedWord]) -> dict:
    c, h = campaign.captions, campaign.hook
    loop = m.wants_loop(campaign.loop.enabled)
    main_dur = segs[0].out_duration
    replay = rewind = None
    sfx: list[dict] = []
    cta_end = duration
    if loop:
        lp = campaign.loop
        rw_start = main_dur
        rw_end = rw_start + (segs[1].out_duration if len(segs) == 3 else 0.0)
        rewind = {"start": round(rw_start, 3), "end": round(min(duration, rw_end + lp.label_sec), 3),
                  "label": lp.label, "rewindEnd": round(rw_end, 3), "look": lp.look}
        if lp.sfx:
            # l'aspiration culmine pile au moment où l'histoire repart du début
            sfx.append({"src": SFX_FILE, "start": round(max(0.0, rw_end - lp.sfx_sec), 3), "volume": lp.sfx_volume})
        cta_end = rw_start  # CTA juste avant le rembobinage : la fin du clip reste propre pour la boucle
    elif duration - main_dur > 0.05:
        replay = {"start": round(main_dur, 3), "end": round(duration, 3), "label": REPLAY_LABEL}
    cta = None
    if campaign.cta.lines and campaign.cta.on_screen_sec > 0:
        cta = {"text": campaign.cta.lines[0], "start": round(max(h.duration_sec, cta_end - campaign.cta.on_screen_sec), 3),
               "end": round(cta_end, 3)}
    return {
        "video": video_name,
        "fps": OUT_FPS,
        "durationSec": round(duration, 3),
        "layout": layout,
        "hook": {"text": m.hook, "start": 0, "end": h.duration_sec, "fontSize": h.font_size, "color": h.color,
                 "background": h.background},
        "groups": caption_groups(m, campaign, segs, heard),
        "captions": {"fontSize": c.font_size, "color": c.color, "highlightColor": c.highlight_color,
                     "strokeColor": c.stroke_color, "uppercase": c.uppercase},
        "replay": replay,
        "rewind": rewind,
        "sfx": sfx,
        "cta": cta,
    }


SFX_FILE = "sfx/aspiration.wav"
SFX_SEC = 0.9


def write_aspiration_sfx(path: Path, sec: float = SFX_SEC, sr: int = 48000) -> Path:
    """Bruit d'aspiration (souffle qui monte puis s'arrête net), synthétisé : pas de musique, pas de droits."""
    import wave

    import numpy as np

    n = int(sec * sr)
    t = np.arange(n) / sr
    rng = np.random.default_rng(7)
    out = np.zeros((n, 2))
    for ch in range(2):
        noise = rng.standard_normal(n)
        # passe-bande résonant dont la fréquence monte (250 Hz → 5 kHz) : effet « on aspire »
        f = 250 * (5000 / 250) ** ((t / sec) ** 1.6)
        q = 2.2
        y = np.zeros(n)
        y1 = y2 = x1 = x2 = 0.0
        for i in range(n):
            w0 = 2 * np.pi * f[i] / sr
            alpha = np.sin(w0) / (2 * q)
            b0, b2 = alpha, -alpha
            a0, a1, a2 = 1 + alpha, -2 * np.cos(w0), 1 - alpha
            yi = (b0 * noise[i] + b2 * x2 - a1 * y1 - a2 * y2) / a0
            x2, x1 = x1, noise[i]
            y2, y1 = y1, yi
            y[i] = yi
        out[:, ch] = y
    env = (t / sec) ** 2.4  # montée progressive…
    env *= np.clip((sec - t) / 0.025, 0, 1)  # …et arrêt net
    out *= env[:, None]
    out /= np.abs(out).max() + 1e-9
    out *= 0.85
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((out * 32767).astype("<i2").tobytes())
    return path


def _dedupe(tags: list[str]) -> list[str]:
    seen, out = set(), []
    for t in tags:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out


def caption_text(m: Moment, campaign: Campaign) -> str:
    """Légende prête à copier-coller, une section par plateforme (mention propre à chaque plateforme)."""
    tags = " ".join(_dedupe([*campaign.required_hashtags, *m.hashtags, *campaign.hashtags]))
    cta = campaign.cta.lines[0] if (campaign.cta.lines and campaign.cta.in_caption) else ""
    out = [f"# Clip {m.id:02d} — {m.title}  (extrait {m.start:.1f}s → {m.end:.1f}s)", ""]
    if m.to_verify:
        out += ["⚠ À VÉRIFIER AVANT DE PUBLIER (ne pas copier) :", *[f"  - {v}" for v in m.to_verify], ""]
    platforms = campaign.platforms or []
    for p in platforms:
        out.append(f"===== {PLATFORM_TITLES[p.name]} =====")
        if p.name == "youtube":
            out.append(f"Titre : {m.hook}")
            out.append("Description :")
        # mention et hashtags sur UNE ligne séparés par des espaces : dans TikTok Studio, un retour à la ligne juste
        # après une mention colle la ligne suivante à la mention (ni la mention ni « #NBA » ne sont reconnus)
        tail = " ".join(x for x in [p.mention, *campaign.required_mentions, tags] if x)
        body = [m.caption, cta, tail]
        out.append("\n".join(x for x in body if x))
        out.append("")
    return "\n".join(out)


def _run_remotion(props_file: Path, public_dir: Path, out: Path, quality: str, log: Log) -> None:
    if shutil.which("node") is None or not (RENDERER_DIR / "node_modules" / "remotion").is_dir():
        raise ExportError("Node ou les dépendances Remotion manquent : (cd renderer && npm install)")
    cmd = ["node", str(RENDERER_DIR / "scripts" / "render.mjs"), "--composition", "Clip", "--props", str(props_file),
           "--public-dir", str(public_dir), "--output", str(out), "--quality", quality]
    proc = subprocess.Popen(cmd, cwd=RENDERER_DIR, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace")
    assert proc.stdout is not None
    last = -10
    for line in proc.stdout:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("event") == "progress" and ev.get("stage") == "rendering":
            pct = int(ev["progress"] * 100)
            if pct >= last + 25:
                log(f"   rendu {pct} %")
                last = pct
    err = proc.stderr.read() if proc.stderr else ""
    if proc.wait() != 0:
        raise ExportError(f"Rendu Remotion échoué :\n{err[-1500:]}")


def export_moment(video: Path, m: Moment, campaign: Campaign, job: ClipJob, layout: str, out_dir: Path,
                  quality: str = "medium", suffix: str = "", log: Log = print) -> Path:
    segs = segments_for(m, campaign)
    public = job.path("render_public")
    (public / "fonts").mkdir(parents=True, exist_ok=True)
    font = RENDERER_DIR / "public" / "fonts" / "Montserrat.ttf"
    if font.is_file() and not (public / "fonts" / font.name).is_file():
        shutil.copy2(font, public / "fonts" / font.name)
    if m.wants_loop(campaign.loop.enabled) and campaign.loop.sfx:  # réécrit à chaque fois : la durée est réglable
        write_aspiration_sfx(public / SFX_FILE, campaign.loop.sfx_sec)
    heard = transcript_words(read_json(job.transcript)) if job.transcript.is_file() else []
    reframe_mode = "native" if is_vertical(video) else layout
    base_name = f"base_{m.id:02d}_{reframe_mode}.mp4"
    log(f"Clip {m.id:02d} ({reframe_mode}) : découpe" + ("" if reframe_mode == "native" else " + recadrage"))
    build_vertical(video, segs, reframe_mode, public / base_name, job.root, log)
    duration = probe_video(public / base_name).duration
    # Une source verticale occupe tout l'écran : mêmes positions de textes que le mode « suivi ».
    props = clip_props(m, campaign, base_name, "track" if reframe_mode == "native" else layout, duration, segs, heard)
    props_file = job.path(f"props_{m.id:02d}_{layout}.json")
    write_json(props_file, props)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{m.id:02d}_{m.title}{suffix}.mp4"
    log(f"Clip {m.id:02d} ({layout}{', boucle' if m.wants_loop(campaign.loop.enabled) else ''}) : "
        f"sous-titres, accroche, CTA ({duration:.1f} s)")
    _run_remotion(props_file, public, out, quality, log)
    (out_dir / f"{m.id:02d}_{m.title}.txt").write_text(caption_text(m, campaign), encoding="utf-8")
    (public / base_name).unlink(missing_ok=True)
    return out


def export_all(job: ClipJob, moments: MomentList, campaign: Campaign, *, only: set[int] | None, mode: str,
               quality: str, log: Log = print) -> list[Path]:
    video = Path(moments.video)
    if not video.is_absolute():
        video = PROJECT_ROOT / video
    if not video.is_file():
        raise ExportError(f"Vidéo source introuvable : {video}")
    layouts = ["track", "blur"] if mode == "both" and not is_vertical(video) else [mode if mode != "both" else "track"]
    out_dir = PROJECT_ROOT / "output" / "clips" / job.slug
    done = []
    for m in moments.moments:
        if m.status == "rejected" or (only and m.id not in only):
            continue
        for layout in layouts:
            suffix = f"_{layout}" if mode == "both" else ""
            done.append(export_moment(video, m, campaign, job, layout, out_dir, quality, suffix, log))
    return done
