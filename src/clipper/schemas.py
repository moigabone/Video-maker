"""Schémas du clipping : configuration de campagne (YAML) et moments forts (JSON).

Tous les temps sont en secondes (float) dans la vidéo source.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, model_validator

from ..schemas import StrictModel


class CaptionStyle(StrictModel):
    """Sous-titres incrustés style TikTok (mot prononcé mis en valeur)."""

    font: str = Field(default="Montserrat", description="Police (fichier dans renderer/public/fonts ou police système)")
    font_size: int = Field(default=78, ge=30, le=160, description="Taille en pixels sur une vidéo 1080x1920")
    color: str = Field(default="#FFFFFF", description="Couleur des mots")
    highlight_color: str = Field(default="#FFE14D", description="Couleur du mot en cours")
    stroke_color: str = Field(default="#000000", description="Contour des lettres")
    words_per_group: int = Field(default=3, ge=1, le=6, description="Mots affichés en même temps")
    uppercase: bool = True
    position: Literal["center", "lower_third", "bottom"] = "lower_third"


class HookStyle(StrictModel):
    """Texte d'accroche en haut de l'écran pendant les premières secondes."""

    duration_sec: float = Field(default=2.5, ge=0.5, le=6.0)
    font: str = "Montserrat"
    font_size: int = Field(default=64, ge=30, le=140)
    color: str = "#000000"
    background: str = Field(default="#FFFFFF", description="Fond du bandeau (\"none\" = sans fond)")


class Campaign(StrictModel):
    """Règles d'une campagne de clipping (Content Rewards ou autre)."""

    name: str
    source_allowed: bool = Field(
        default=False,
        description="À passer à true seulement si la campagne autorise à clipper cette source (ou si c'est ta vidéo)",
    )
    language: str = Field(default="auto", description="\"auto\" (détection) ou code ISO : fr, en…")
    min_duration_sec: float = Field(default=15, ge=3)
    max_duration_sec: float = Field(default=60, le=180)
    max_clips: int = Field(default=8, ge=1, le=15)
    tone: str = Field(default="", description="Ton recherché (drôle, motivant, choc…)")
    rules: list[str] = Field(default_factory=list, description="Règles de la campagne, recopiées telles quelles")
    required_mentions: list[str] = Field(default_factory=list, description="Mentions obligatoires (@compte, #tag…)")
    forbidden_topics: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list, description="Hashtags à toujours proposer")
    captions: CaptionStyle = Field(default_factory=CaptionStyle)
    hook: HookStyle = Field(default_factory=HookStyle)

    @model_validator(mode="after")
    def _check_durations(self) -> "Campaign":
        if self.min_duration_sec >= self.max_duration_sec:
            raise ValueError("min_duration_sec doit être inférieur à max_duration_sec")
        return self


def load_campaign(path: str | Path) -> Campaign:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return Campaign.model_validate(data)


class Moment(StrictModel):
    """Un moment fort candidat, choisi dans la transcription."""

    id: int = Field(ge=1)
    start: float = Field(ge=0, description="Début dans la vidéo source (début d'une phrase)")
    end: float = Field(gt=0, description="Fin dans la vidéo source (fin d'une phrase)")
    score: int = Field(ge=1, le=10, description="Potentiel viral estimé")
    kind: str = Field(description="Type de moment : drôle, surprise, émotion, punchline, conseil, clash…")
    reason: str = Field(description="Pourquoi ce moment peut faire des vues")
    hook: str = Field(description="Texte d'accroche affiché les premières secondes (court, modifiable)")
    caption: str = Field(description="Légende proposée pour le post")
    hashtags: list[str] = Field(default_factory=list)
    status: Literal["candidate", "kept", "rejected"] = "candidate"

    @model_validator(mode="after")
    def _check_order(self) -> "Moment":
        if self.end <= self.start:
            raise ValueError(f"moment {self.id} : end doit être après start")
        return self

    @property
    def duration(self) -> float:
        return self.end - self.start


class MomentList(StrictModel):
    video: str = Field(description="Chemin de la vidéo source")
    campaign: str = Field(description="Nom de la campagne")
    moments: list[Moment]
