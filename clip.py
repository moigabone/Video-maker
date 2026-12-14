#!/usr/bin/env python3
"""Chaîne de clipping : vidéo longue → clips verticaux 9:16 prêts à publier (publication manuelle)."""

from __future__ import annotations

import time
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel

from src.clipper.schemas import load_campaign

app = typer.Typer(add_completion=False, no_args_is_help=True, help="✂️ Clipping : vidéo longue → clips verticaux.")
console = Console()


@app.callback()
def _main() -> None:
    """Sous-commandes : prepare → (Claude Code écrit moments.json) → export."""


def log(msg: str) -> None:
    console.print(f"  [dim]›[/dim] {msg}")


def fail(msg: str) -> None:
    console.print(Panel(msg, title="Erreur", border_style="red"))
    raise typer.Exit(1)


@app.command()
def prepare(
    videos: list[Path] = typer.Argument(..., exists=True, dir_okay=False, help="Une ou plusieurs vidéos sources (MP4)"),
    campagne: Path = typer.Option(..., "--campagne", "-c", exists=True, dir_okay=False, help="Fichier YAML de la campagne"),
) -> None:
    """Transcrit chaque vidéo et calcule les signaux ; Claude Code choisit ensuite les moments."""
    from src.clipper.prepare import prepare as run_prepare

    campaign = load_campaign(campagne)
    if not campaign.source_allowed:
        fail(
            f"La campagne « {campaign.name} » n'autorise pas encore cette source (source_allowed: false).\n"
            "Vérifie que la vidéo est fournie ou autorisée par la campagne, puis passe source_allowed à true."
        )
    done = []
    for i, video in enumerate(videos, 1):
        console.rule(f"{i}/{len(videos)} — {video.name}")
        t0 = time.monotonic()
        try:
            job = run_prepare(video, campaign, campagne, log)
        except Exception as e:  # une vidéo illisible ne bloque pas le lot
            console.print(f"  [red]✗ {video.name} : {e}[/red]")
            continue
        done.append(f"{job.slug}  ({time.monotonic() - t0:.0f} s)")
    console.print(Panel(
        "\n".join(done) + "\n\nProchaine étape : demander à Claude Code de choisir les moments (moments.json).",
        title=f"✅ prepare — {len(done)}/{len(videos)} vidéo(s)", border_style="green",
    ))


def _load_job(slug: str, campagne: Path | None):
    import json

    from src.clipper.schemas import MomentList
    from src.clipper.workspace import ClipJob

    job = ClipJob.from_slug(slug)
    if not job.root.is_dir():
        fail(f"Aucun dossier de travail pour « {slug} » : lance d'abord clip.py prepare.")
    if campagne is None:
        src = json.loads(job.source.read_text(encoding="utf-8"))
        campagne = Path(src.get("campaign_file") or "")
        if not campagne.is_file():
            fail("Campagne inconnue : précise --campagne.")
    if not job.moments.is_file():
        fail(f"{job.moments} n'existe pas encore : demande à Claude Code de choisir les moments.")
    moments = MomentList.model_validate_json(job.moments.read_text(encoding="utf-8"))
    return job, load_campaign(campagne), moments


@app.command()
def check(
    slug: str = typer.Argument(..., help="Nom du dossier dans workspace/clips/"),
    campagne: Path | None = typer.Option(None, "--campagne", "-c", help="YAML de campagne (par défaut : celui du prepare)"),
) -> None:
    """Vérifie moments.json contre les règles de la campagne."""
    from rich.table import Table

    from src.clipper.check import check_moments
    from src.clipper.workspace import fmt_time

    job, campaign, moments = _load_job(slug, campagne)
    speed = campaign.replay.speed
    table = Table(title=f"{len(moments.moments)} moments — {campaign.name}")
    for col in ("#", "score", "extrait", "durée finale", "type", "accroche"):
        table.add_column(col)
    for m in sorted(moments.moments, key=lambda m: -m.score):
        loop = m.wants_loop(campaign.loop.enabled)
        replay = not loop and m.wants_replay(campaign.replay.enabled)
        d = m.final_duration(speed if replay else None, campaign.replay.max_sec, campaign.loop.rewind_sec if loop else 0.0)
        table.add_row(str(m.id), str(m.score), f"{fmt_time(m.start)}→{fmt_time(m.end)}",
                      f"{d:.1f} s" + (" (+ralenti)" if replay else "") + (" (boucle)" if loop else ""), m.kind, m.hook)
    console.print(table)
    from src.clipper.align import transcript_words
    from src.clipper.workspace import read_json

    heard = transcript_words(read_json(job.transcript)) if job.transcript.is_file() else None
    errors, warnings = check_moments(moments, campaign, heard)
    for w in warnings:
        console.print(f"  [yellow]⚠[/yellow] {w}")
    for e in errors:
        console.print(f"  [red]✗[/red] {e}")
    if errors:
        raise typer.Exit(1)
    console.print("[green]✓ moments conformes à la campagne[/green]")


@app.command()
def export(
    slug: str = typer.Argument(..., help="Nom du dossier dans workspace/clips/"),
    only: str = typer.Option("", "--only", help="Numéros de moments à exporter, ex. 1,3"),
    mode: str = typer.Option("", "--mode", help="Recadrage : track | blur | both (défaut : celui de la campagne)"),
    quality: str = typer.Option("medium", "--quality", help="draft | medium | high"),
    campagne: Path | None = typer.Option(None, "--campagne", "-c"),
) -> None:
    """Fabrique les clips verticaux (MP4 1080x1920) + légendes par plateforme."""
    from src.clipper.check import check_moments
    from src.clipper.export import export_all

    job, campaign, moments = _load_job(slug, campagne)
    errors, _ = check_moments(moments, campaign)
    if errors:
        fail("moments.json ne respecte pas la campagne :\n" + "\n".join(errors) + "\n(détails : clip.py check)")
    mode = mode or campaign.reframe.mode
    if mode not in ("track", "blur", "both"):
        fail(f"--mode inconnu : {mode}")
    ids = {int(x) for x in only.split(",") if x.strip()} or None
    t0 = time.monotonic()
    outs = export_all(job, moments, campaign, only=ids, mode=mode, quality=quality, log=log)
    console.print(Panel("\n".join(str(o) for o in outs) + f"\n\n{len(outs)} clip(s) en {time.monotonic() - t0:.0f} s",
                        title="✅ export", border_style="green"))


@app.command()
def planning(
    debut: str = typer.Option("", "--debut", help="Date du jour 1 (AAAA-MM-JJ, défaut : aujourd'hui)"),
    par_jour: int = typer.Option(5, "--par-jour", min=1, max=10, help="Clips publiés par jour"),
    heures: str = typer.Option("", "--heures", help="Heures de publication, ex. 18:00,18:10,18:20 (défaut : séance de 18h)"),
) -> None:
    """Page HTML locale : mise en place des comptes + calendrier des posts (publication manuelle)."""
    from datetime import date

    from src.clipper.planning import build_planning

    try:
        start = date.fromisoformat(debut) if debut else date.today()
    except ValueError:
        fail(f"--debut invalide : {debut} (format AAAA-MM-JJ)")
    times = [h.strip() for h in heures.split(",") if h.strip()] or None
    if times and not all(len(h) == 5 and h[2] == ":" and h.replace(":", "").isdigit() for h in times):
        fail(f"--heures invalide : {heures} (format HH:MM séparées par des virgules)")
    out, n_posts, n_days = build_planning(start, per_day=par_jour, times=times)
    console.print(Panel(f"{out}\n\n{n_posts} clips répartis sur {n_days} jours ({par_jour} par jour).\n"
                        "Ouvre ce fichier dans ton navigateur (double-clic).",
                        title="✅ planning", border_style="green"))


if __name__ == "__main__":
    app()
