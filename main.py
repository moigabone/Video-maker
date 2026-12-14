#!/usr/bin/env python3
"""CLI unifiée du pipeline de montage IA : analyze → direct → preview / render (ou run pour tout enchaîner)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn, TimeElapsedColumn
from rich.table import Table

from src.config import Workspace, director_model, has_api_credentials, vision_model

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    rich_markup_mode="rich",
    help="🎬 Montage vidéo automatique piloté par IA (rushs + beat sync + timeline LLM + Remotion).",
)
console = Console()
STATE: dict[str, Workspace] = {}


def ws() -> Workspace:
    return STATE["ws"]


def log(msg: str) -> None:
    console.print(f"  [dim]›[/dim] {msg}")


def fail(msg: str, code: int = 1) -> None:
    console.print(Panel(msg, title="Erreur", border_style="red"))
    raise typer.Exit(code)


@app.callback()
def _main(
    workspace: Path = typer.Option(Path("workspace"), "--workspace", "-w", help="Dossier de travail (catalogue, proxies, timeline…)"),
) -> None:
    STATE["ws"] = Workspace.at(workspace)


# ------------------------------------------------------------------------------------- analyze

def _analyze(input_dir: Path, lut: Optional[Path], skip_vision: bool, force_vision: bool, keyframes: str, workers: int) -> None:
    from src.audio_analyzer import analyze_catalog_audio
    from src.ingest import ingest
    from src.llm import LLMError
    from src.video_indexer import index_catalog

    console.rule("[bold cyan]1/3 Ingestion des rushs")
    catalog = ingest(input_dir, ws(), lut=lut, log=log)
    if not catalog.videos:
        fail(f"Aucune vidéo (.mp4/.mov/.mkv) trouvée dans {input_dir / 'videos'}")
    table = Table(show_header=True, header_style="bold")
    for col in ("clip_id", "fichier", "durée", "résolution", "fps", "codec"):
        table.add_column(col)
    for v in catalog.videos:
        table.add_row(v.clip_id, v.rel_path, f"{v.duration:.2f}s", f"{v.width}x{v.height}", f"{v.fps:g}", f"{v.codec} {v.bit_depth or ''}bit")
    console.print(table)

    console.rule("[bold cyan]2/3 Analyse musicale")
    audio = analyze_catalog_audio(catalog, ws(), log=log)
    if audio:
        labels = " → ".join(f"{s.label} [{s.start:.1f}-{s.end:.1f}s]" for s in audio.sections)
        console.print(f"  BPM [bold]{audio.bpm:.1f}[/bold] · {len(audio.beats)} beats · {len(audio.strong_beats)} strong · "
                      f"{len(audio.onsets)} onsets\n  {labels}")

    console.rule("[bold cyan]3/3 Indexation visuelle (VLM)")
    if skip_vision:
        log("indexation visuelle ignorée (--skip-vision)")
    elif not has_api_credentials():
        log("[yellow]pas de ANTHROPIC_API_KEY : indexation visuelle ignorée (le directeur utilisera les métadonnées)[/yellow]")
    else:
        try:
            index_catalog(catalog, ws(), force=force_vision, mode=keyframes, max_workers=workers, log=log)
        except LLMError as e:
            fail(str(e))
    console.print(f"[green]✓[/green] catalogue → {ws().catalog}")


@app.command()
def analyze(
    input: Path = typer.Option(Path("input"), "--input", "-i", help="Dossier contenant videos/ et audio/"),
    lut: Optional[Path] = typer.Option(None, "--lut", help="LUT .cube (ex: D-Log M → Rec.709) appliquée aux proxies et au rendu"),
    skip_vision: bool = typer.Option(False, "--skip-vision", help="Ne pas appeler le VLM"),
    force_vision: bool = typer.Option(False, "--force-vision", help="Ré-analyser même les rushs en cache"),
    keyframes: str = typer.Option("interval", "--keyframes", help="interval (1-1.5s) ou scene (PySceneDetect)"),
    workers: int = typer.Option(4, "--workers", help="Appels VLM en parallèle"),
) -> None:
    """Ingestion (ffprobe + proxies) + analyse audio (librosa) + indexation VLM des rushs."""
    if keyframes not in ("interval", "scene"):
        fail("--keyframes doit valoir 'interval' ou 'scene'")
    try:
        _analyze(input, lut, skip_vision, force_vision, keyframes, workers)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        fail(str(e))


# ------------------------------------------------------------------------------------- direct

def _load_inputs():
    from src.schemas import AudioAnalysis, MediaCatalog, load_model

    if not ws().catalog.exists():
        fail("Catalogue absent : lancez d'abord `python main.py analyze --input ./input`.")
    catalog = load_model(ws().catalog, MediaCatalog)
    audio = load_model(ws().audio_analysis, AudioAnalysis) if ws().audio_analysis.exists() else None
    return catalog, audio


def _print_report(timeline, report) -> None:
    table = Table(title=f"Timeline « {timeline.title} » — {timeline.format} {timeline.width}x{timeline.height} @ {timeline.fps}fps",
                  header_style="bold")
    for col in ("#", "type", "début", "fin", "clips", "section"):
        table.add_column(col)
    for i, s in enumerate(timeline.scenes):
        clips = s.clip.clip_id if s.type == "single" else f"9 cases ({s.reveal})"
        table.add_row(str(i), s.type + (" ⚡" if getattr(s, "zoom_punch", False) else ""), f"{s.start:.3f}", f"{s.end:.3f}", clips, s.section or "")
    console.print(table)
    if timeline.overlays:
        console.print("  overlays : " + ", ".join(
            f"{o.type}@{o.at:.2f}" if o.type in ("shutter_flash", "sfx") else f"{o.type}[{o.start:.2f}-{o.end:.2f}]"
            for o in timeline.overlays))
    console.print(f"  validateur : {report.snapped_cuts} cut(s) snappé(s) (max {report.max_snap_delta_ms:.0f} ms), "
                  f"{report.unsnapped_cuts} non snappé(s), {len(report.fixes)} correction(s) → {ws().validation_report}")


def _direct(brief: Path, fmt: str, fps: int, duration: Optional[float], offline: bool, style: Optional[str] = None) -> None:
    from src.director import TimelineValidationError, direct
    from src.llm import LLMError
    from src.style_learner import load_style

    if fmt not in ("9:16", "16:9"):
        fail("--format doit valoir 9:16 ou 16:9")
    if fps not in (30, 60):
        fail("--fps doit valoir 30 ou 60")
    if not brief.exists():
        fail(f"Brief introuvable : {brief} (voir brief.example.txt)")
    if not offline and not has_api_credentials():
        fail("ANTHROPIC_API_KEY absente : renseignez .env ou utilisez --offline pour un brouillon heuristique.")
    catalog, audio = _load_inputs()
    profile = None
    if style:
        try:
            profile = load_style(style)
        except FileNotFoundError as e:
            fail(str(e))
        log(f"style : {profile.name} ({len(profile.examples)} exemple(s)) — {profile.reading.summary[:120]}")
    console.rule("[bold cyan]Directeur (LLM) + validateur")
    try:
        timeline, report = direct(brief.read_text(encoding="utf-8"), catalog, audio, ws(), fmt=fmt, fps=fps,
                                  target_duration=duration, offline=offline, style=profile, log=log)
    except (LLMError, TimelineValidationError) as e:
        fail(str(e))
    _print_report(timeline, report)
    console.print(f"[green]✓[/green] timeline → {ws().timeline}")


@app.command()
def direct(
    brief: Path = typer.Option(Path("brief.txt"), "--brief", "-b", help="Brief créatif en texte libre"),
    format: str = typer.Option("9:16", "--format", "-f", help="9:16 (1080x1920) ou 16:9 (1920x1080)"),
    fps: int = typer.Option(30, "--fps", help="30 ou 60"),
    duration: Optional[float] = typer.Option(None, "--duration", "-d", help="Durée cible en secondes (défaut : 30s ou longueur de la musique)"),
    offline: bool = typer.Option(False, "--offline", help="Brouillon heuristique sans appel API"),
    style: Optional[str] = typer.Option(None, "--style", "-s", help="Style appris (nom dans styles/, voir `styles`)"),
) -> None:
    """Génère et valide workspace/timeline.json à partir du brief."""
    _direct(brief, format, fps, duration, offline, style)


@app.command()
def validate(
    timeline: Optional[Path] = typer.Option(None, "--timeline", "-t", help="Timeline à valider (défaut : workspace/timeline.json)"),
) -> None:
    """Re-passe le validateur déterministe sur une timeline (ex : éditée à la main)."""
    from src.director import TimelineValidationError, validate_timeline
    from src.schemas import Timeline, load_model, save_model

    path = timeline or ws().timeline
    if not path.exists():
        fail(f"Timeline introuvable : {path}")
    catalog, audio = _load_inputs()
    try:
        tl, report = validate_timeline(load_model(path, Timeline), catalog, audio, log=log)
    except (TimelineValidationError, ValueError) as e:
        fail(str(e))
    save_model(tl, ws().timeline)
    save_model(report, ws().validation_report)
    _print_report(tl, report)
    console.print(f"[green]✓[/green] timeline validée → {ws().timeline}")


# ------------------------------------------------------------------------------------- preview / render

def _load_timeline():
    from src.director import TimelineValidationError, validate_timeline
    from src.schemas import Timeline, load_model

    if not ws().timeline.exists():
        fail("timeline.json absente : lancez d'abord `python main.py direct --brief ./brief.txt`.")
    catalog, audio = _load_inputs()
    try:  # re-validation légère : les fichiers ont pu bouger depuis `direct`
        tl, _ = validate_timeline(load_model(ws().timeline, Timeline), catalog, audio)
    except TimelineValidationError as e:
        fail(f"Timeline invalide : {e}")
    return tl, catalog


@app.command()
def preview(port: Optional[int] = typer.Option(None, "--port", help="Port de Remotion Studio")) -> None:
    """Lance Remotion Studio sur la timeline courante (lecture fluide via les proxies 720p)."""
    from src.render import RenderError, launch_studio, prepare_render

    tl, catalog = _load_timeline()
    try:
        prepare_render(tl, catalog, ws(), mode="preview", log=log)
        console.print("[cyan]Remotion Studio[/cyan] — Ctrl+C pour quitter")
        launch_studio(ws(), port)
    except RenderError as e:
        fail(str(e))


def _render(output: Path, quality: str, lut: Optional[Path], conform: bool, concurrency: Optional[int]) -> dict:
    from src.ffmpeg_utils import FFmpegError
    from src.render import RenderError, prepare_render, run_remotion_render

    tl, catalog = _load_timeline()
    console.rule("[bold cyan]Rendu Remotion")
    try:
        prepare_render(tl, catalog, ws(), mode="final", conform=conform, lut=str(lut.resolve()) if lut else None, log=log)
        with Progress(SpinnerColumn(), TextColumn("{task.description}"), BarColumn(), TaskProgressColumn(), TimeElapsedColumn(),
                      console=console) as progress:
            task = progress.add_task("bundling", total=1.0)

            def on_progress(stage: str, value: float) -> None:
                progress.update(task, description=stage, completed=value)

            info = run_remotion_render(ws(), output, quality=quality, concurrency=concurrency, on_progress=on_progress, log=log)
    except (RenderError, FFmpegError) as e:
        fail(str(e))
    console.print(Panel(
        f"{info['path']}\n{info['width']}x{info['height']} · {info['duration']:.2f}s · {info['video_codec']}/{info['audio_codec']} · "
        f"{info['size_bytes'] / 1e6:.1f} Mo", title="✓ Rendu terminé", border_style="green"))
    return info


@app.command()
def render(
    quality: str = typer.Option("high", "--quality", "-q", help="draft | medium | high"),
    output: Path = typer.Option(Path("output/final.mp4"), "--output", "-o", help="Fichier MP4 de sortie"),
    lut: Optional[Path] = typer.Option(None, "--lut", help="LUT .cube (défaut : celle de l'ingest)"),
    conform: bool = typer.Option(True, "--conform/--no-conform", help="Extraire les segments utilisés des originaux (recommandé)"),
    concurrency: Optional[int] = typer.Option(None, "--concurrency", help="Onglets de rendu en parallèle"),
) -> None:
    """Rendu MP4 final sur les rushs originaux."""
    _render(output, quality, lut, conform, concurrency)


@app.command()
def run(
    input: Path = typer.Option(Path("input"), "--input", "-i"),
    brief: Path = typer.Option(Path("brief.txt"), "--brief", "-b"),
    output: Path = typer.Option(Path("output/final.mp4"), "--output", "-o"),
    format: str = typer.Option("9:16", "--format", "-f"),
    fps: int = typer.Option(30, "--fps"),
    duration: Optional[float] = typer.Option(None, "--duration", "-d"),
    quality: str = typer.Option("high", "--quality", "-q"),
    lut: Optional[Path] = typer.Option(None, "--lut"),
    skip_vision: bool = typer.Option(False, "--skip-vision"),
    offline: bool = typer.Option(False, "--offline", help="Sans API : pas de VLM, brouillon heuristique"),
    style: Optional[str] = typer.Option(None, "--style", "-s", help="Style appris (nom dans styles/)"),
) -> None:
    """Pipeline complet : analyze → direct → render."""
    console.print(Panel(f"vision : {vision_model()} · directeur : {director_model()} · workspace : {ws().root}", title="🎬 run"))
    try:
        _analyze(input, lut, skip_vision or offline, False, "interval", 4)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        fail(str(e))
    _direct(brief, format, fps, duration, offline, style)
    _render(output, quality, lut, True, None)


# ------------------------------------------------------------------------------------- styles

@app.command("learn-style")
def learn_style_cmd(
    video: list[Path] = typer.Option(..., "--video", "-v", help="Montage(s) d'exemple (option répétable)"),
    name: str = typer.Option(..., "--name", "-n", help="Nom du style (fichier styles/<nom>.json) ; créé ou complété"),
    end: Optional[float] = typer.Option(None, "--end", help="Fin utile en secondes, une seule vidéo (défaut : écran de fin détecté)"),
    skip_vision: bool = typer.Option(False, "--skip-vision", help="Mesures seules, sans lecture par Claude"),
    replace: bool = typer.Option(False, "--replace", help="Repartir de zéro au lieu d'ajouter au style existant"),
    sheets: Optional[Path] = typer.Option(None, "--sheets", help="Dossier où écrire une planche contact dense par exemple (lecture par Claude Code)"),
    remeasure: bool = typer.Option(False, "--remeasure", help="Recalculer les mesures des exemples déjà présents (lectures conservées)"),
) -> None:
    """Crée ou complète un style à partir d'un ou plusieurs montages d'exemple « dans le même délire »."""
    from src.llm import LLMError
    from src.style_learner import learn_style

    use_vision = not skip_vision and has_api_credentials()
    if not skip_vision and not use_vision:
        log("[yellow]pas de ANTHROPIC_API_KEY : mesures seules (sans lecture qualitative)[/yellow]")
    console.rule(f"[bold cyan]Apprentissage du style « {name} »")
    try:
        profile = learn_style(video, name, end=end, use_vision=use_vision, replace=replace, log=log,
                              sheets_dir=sheets, remeasure=remeasure)
    except (FileNotFoundError, LLMError, RuntimeError, ValueError) as e:
        fail(str(e))
    pc = profile.pacing
    console.print(Panel(
        f"{profile.reading.summary}\n\n"
        f"{len(profile.examples)} exemple(s) · {pc.shot_count} plans en {pc.content_duration:.1f}s · plan médian {pc.median_shot_sec:.2f}s"
        + (f" (≈ {pc.median_shot_beats:g} beat à {pc.bpm:.0f} BPM)" if pc.median_shot_beats and pc.bpm else "")
        + (f" · {pc.cuts_on_half_beat_ratio:.0%} des coupes sur beat/demi-beat" if pc.cuts_on_half_beat_ratio is not None else "")
        + f"\naccroche {pc.hook_shot_sec:.2f}s · {profile.look.flashes_per_10s:g} flash(s)/10s · chaleur {profile.look.warmth:+.3f}",
        title=f"✓ styles/{profile.name}.json", border_style="green"))


@app.command("styles")
def styles_cmd() -> None:
    """Liste les styles appris (dossier styles/)."""
    from src.style_learner import list_styles

    found = list_styles()
    if not found:
        console.print("Aucun style : `python main.py learn-style --video exemple.mp4 --name mon-style`")
        return
    table = Table(header_style="bold")
    for col in ("nom", "exemples", "plan médian", "BPM", "résumé"):
        table.add_column(col)
    for st in found:
        pc = st.pacing
        table.add_row(st.name, str(len(st.examples)), f"{pc.median_shot_sec:.2f}s", f"{pc.bpm:.0f}" if pc.bpm else "-", st.reading.summary[:70])
    console.print(table)


# ------------------------------------------------------------------------------------- bruitages

KINDS = "riser | impact | click | shutter | ding | whoosh | foley"


@app.command("sfx")
def sfx_cmd() -> None:
    """Liste la banque de bruitages (assets/sfx/bank.json) et signale les fichiers absents de cette machine."""
    from src.sfx_bank import BANK_FILE, available_sounds, load_bank

    bank = load_bank()
    if not bank.sounds:
        console.print(f"Banque vide : `python main.py sfx-add --video v.mp4 --from 1.2 --to 2.0 --name clic --kind click` ({BANK_FILE})")
        return
    present = available_sounds(bank)
    table = Table(header_style="bold")
    for col in ("nom", "type", "durée", "impact", "fichier", "description"):
        table.add_column(col)
    for s in bank.sounds:
        table.add_row(s.name, s.kind, f"{s.duration:.2f}s", f"{s.hit_sec:.2f}s",
                      "[green]ok[/green]" if s.name in present else "[red]absent[/red]", s.description[:60])
    console.print(table)


@app.command("sfx-add")
def sfx_add_cmd(
    video: Path = typer.Option(..., "--video", "-v", help="Vidéo ou fichier audio source"),
    start: float = typer.Option(..., "--from", help="Début du son (s)"),
    end: float = typer.Option(..., "--to", help="Fin du son (s)"),
    name: str = typer.Option(..., "--name", "-n", help="Nom du son dans la banque"),
    kind: str = typer.Option("foley", "--kind", "-k", help=KINDS),
    description: str = typer.Option("", "--description", "-d", help="À quoi il sert (aide au choix)"),
    fade_out: float = typer.Option(0.015, "--fade-out", help="Fondu de sortie (s), plus long si le son est coupé net"),
) -> None:
    """Extrait un bruitage d'une vidéo (silences de bord retirés, normalisé) et l'ajoute à la banque."""
    from src.sfx_bank import add_sound

    try:
        s = add_sound(video, start, end, name, kind, description, fade_out=fade_out)
    except (ValueError, OSError) as e:
        fail(str(e))
    log(f"[green]✓[/green] {s.name} ({s.kind}) : {s.duration:.2f}s, impact à {s.hit_sec:.2f}s → assets/sfx/{s.file}")


# ------------------------------------------------------------------------------------- montage écrit par Claude Code (/monte)

def _tokens(values: Optional[list[str]]) -> list[str]:
    """Accepte `#12 0080` comme `#12,0080`."""
    return [t for v in values or [] for t in v.replace(",", " ").split()]


@app.command("sheets")
def sheets_cmd(
    src: Path = typer.Option(..., "--src", help="Dossier de rushs (récursif)"),
    out: Path = typer.Option(..., "--out", "-o", help="Dossier des planches (pages + index.json)"),
    lut: Optional[Path] = typer.Option(None, "--lut", help="LUT .cube appliquée aux vignettes (rushs D-Log)"),
    per_page: int = typer.Option(24, "--per-page", help="Rushs par planche"),
) -> None:
    """Planches de tri d'un dossier entier de rushs : 3 vignettes par rush, numérotés #N (pour `pick`)."""
    from src.montage_kit import rush_sheets

    try:
        pages = rush_sheets(src, out, lut=lut, per_page=per_page, log=log)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        fail(str(e))
    for p in pages:
        console.print(f"  {p}")


@app.command("pick")
def pick_cmd(
    picks: list[str] = typer.Argument(..., help="#N (numéro sur les planches) ou morceau du nom de fichier (ex. 0080)"),
    sheets: Path = typer.Option(..., "--sheets", help="Dossier des planches (index.json)"),
    input: Path = typer.Option(..., "--input", "-i", help="Dossier d'entrée du montage (les rushs vont dans videos/)"),
) -> None:
    """Lie les rushs retenus dans <input>/videos (liens physiques : ni copie ni place en plus)."""
    from src.montage_kit import pick_rushes

    try:
        pick_rushes(sheets, _tokens(picks), input, log=log)
    except (FileNotFoundError, OSError, ValueError) as e:
        fail(str(e))


@app.command("match-audio")
def match_audio_cmd(
    example: Path = typer.Option(..., "--example", "-e", help="Montage d'exemple (vidéo) qui utilise la musique"),
    track: Path = typer.Option(..., "--track", "-t", help="La musique d'origine (fichier audio ou vidéo)"),
    min_speed: float = typer.Option(0.7, "--min", help="Vitesse minimale testée"),
    max_speed: float = typer.Option(1.4, "--max", help="Vitesse maximale testée"),
) -> None:
    """Vitesse + départ de la musique dans l'exemple, et grille de coupes de l'exemple (= temps de la timeline)."""
    from src.ffmpeg_utils import FFmpegError
    from src.montage_kit import example_cut_grid, match_audio
    from src.schemas import save_json

    try:
        m = match_audio(example, track, speed_range=(min_speed, max_speed), log=log)
        cuts, origin = example_cut_grid(example, log=log)
    except (FFmpegError, ValueError) as e:
        fail(str(e))
    sure = "[green]même morceau[/green]" if m.score >= 0.75 else "[yellow]correspondance faible : vérifier à l'oreille[/yellow]"
    console.print(Panel(
        f"vitesse [bold]x{m.speed:g}[/bold] · départ [bold]{m.offset:.3f}s[/bold] dans la musique à cette vitesse "
        f"({m.source_offset:.3f}s dans l'original) · score {m.score:.3f} → {sure}\n\n"
        f"1. music --track \"{track}\" --input <dossier d'entrée> --speed {m.speed:g}\n"
        f"2. plan : \"audio\": {{\"offset\": {m.offset:.3f}}}\n\n"
        f"Grille de coupes de l'exemple ({origin}) — mêmes temps sur la timeline :\n"
        + ", ".join(f"{c:.2f}" for c in cuts),
        title="Calage musical", border_style="cyan"))
    save_json({"example": str(example), "track": str(track), "speed": m.speed, "offset": m.offset,
               "source_offset": m.source_offset, "score": m.score, "example_cuts": cuts, "cuts_origin": origin},
              ws().root / "music_match.json")


@app.command("music")
def music_cmd(
    track: Path = typer.Option(..., "--track", "-t", help="Musique (audio, ou vidéo dont on garde le son)"),
    input: Path = typer.Option(..., "--input", "-i", help="Dossier d'entrée du montage (la musique va dans audio/)"),
    speed: float = typer.Option(1.0, "--speed", help="Vitesse (ex. 1.1625 trouvée par match-audio)"),
) -> None:
    """Place la musique, à la bonne vitesse, dans <input>/audio (une seule piste par montage)."""
    from src.ffmpeg_utils import FFmpegError
    from src.montage_kit import prepare_music

    try:
        prepare_music(track, input, speed=speed, log=log)
    except (FFmpegError, ValueError) as e:
        fail(str(e))


@app.command("strips")
def strips_cmd(
    clips: Optional[list[str]] = typer.Argument(None, help="clip_id ou morceau du nom de fichier (défaut : tous les rushs)"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Dossier des bandes (défaut : <workspace>/strips)"),
) -> None:
    """Bandes horodatées des rushs du catalogue (proxies, LUT comprise) pour choisir les instants d'entrée."""
    from src.ffmpeg_utils import FFmpegError
    from src.montage_kit import rush_strips

    catalog, _ = _load_inputs()
    try:
        rush_strips(catalog, _tokens(clips), out or ws().root / "strips", log=log)
    except (FFmpegError, ValueError) as e:
        fail(str(e))


@app.command("plan")
def plan_cmd(
    plan: Path = typer.Option(..., "--plan", "-p", help="Plan JSON compact (voir .claude/skills/monte/SKILL.md)"),
) -> None:
    """Plan compact → timeline.json validée (snaps, bornes, effets) + alerte si un rush sert deux fois."""
    import json

    from pydantic import ValidationError

    from src.director import TimelineValidationError, validate_timeline
    from src.montage_kit import plan_to_timeline, reused_rushes
    from src.schemas import save_model

    if not plan.exists():
        fail(f"Plan introuvable : {plan}")
    catalog, audio = _load_inputs()
    try:
        tl = plan_to_timeline(json.loads(plan.read_text(encoding="utf-8")), catalog)
        tl, report = validate_timeline(tl, catalog, audio, log=log)
    except (KeyError, ValueError, ValidationError, TimelineValidationError) as e:
        fail(f"{type(e).__name__} : {e}")
    save_model(tl, ws().timeline)
    save_model(report, ws().validation_report)
    _print_report(tl, report)
    for f in report.fixes:
        log(f"{f.kind} : {f.message}")
    names = {v.clip_id: Path(v.rel_path).name for v in catalog.videos}
    for i, s in enumerate(tl.scenes):
        what = f"{names.get(s.clip.clip_id, s.clip.clip_id)} in {s.clip.in_sec:.2f} x{s.clip.speed:g}" if s.type == "single" else "9 cases"
        console.print(f"  {i:>2} {s.start:6.3f}-{s.end:6.3f}  {what}  [dim]{s.note or ''}[/dim]")
    for cid, where in reused_rushes(tl).items():
        console.print(f"  [yellow]⚠ rush réutilisé : {names.get(cid, cid)} ({', '.join(where)})[/yellow]")
    console.print(f"[green]✓[/green] timeline → {ws().timeline} ({tl.duration_sec:.2f}s, {len(tl.scenes)} plans)")


@app.command("review")
def review_cmd(
    video: Path = typer.Option(..., "--video", "-v", help="Rendu à relire"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Dossier des planches (défaut : <workspace>/review/<nom>)"),
    fps: float = typer.Option(4.0, "--fps", help="Images par seconde de la vue d'ensemble"),
) -> None:
    """Planches de relecture d'un rendu : vue d'ensemble, un plan par case, chaque effet image par image."""
    from src.ffmpeg_utils import FFmpegError
    from src.montage_kit import review_sheets
    from src.schemas import Timeline, load_model

    if not video.exists():
        fail(f"Vidéo introuvable : {video}")
    tl = load_model(ws().timeline, Timeline) if ws().timeline.exists() else None
    try:
        made = review_sheets(video, out or ws().root / "review" / video.stem, tl, fps=fps, log=log)
    except FFmpegError as e:
        fail(str(e))
    for p in made:
        console.print(f"  {p}")


if __name__ == "__main__":
    app()
