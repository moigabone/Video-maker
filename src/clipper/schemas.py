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


class Platform(StrictModel):
    """Plateforme de publication et ce que la légende doit y contenir."""

    name: Literal["tiktok", "instagram", "youtube"]
    mention: str = Field(default="", description="Compte à taguer dans la légende sur cette plateforme")


class Payout(StrictModel):
    """Rémunération au CPM, par plateforme et par clip."""

    per_1k_views_usd: float = Field(default=1.0, ge=0)
    min_usd: float = Field(default=0.0, ge=0, description="En dessous, le clip ne rapporte rien")
    max_usd: float = Field(default=0.0, ge=0, description="Plafond par clip (0 = pas de plafond)")
    platform_fee_pct: float = Field(default=10.0, ge=0, le=100, description="Commission de la plateforme de clipping")


class CtaStyle(StrictModel):
    """Appel à l'action (obligatoire dans certaines campagnes) : dans la légende et/ou à l'écran en fin de clip."""

    lines: list[str] = Field(default_factory=list, description="Phrases possibles ; la première est utilisée par défaut")
    in_caption: bool = True
    on_screen_sec: float = Field(default=0.0, ge=0, le=6, description="Durée à l'écran en fin de clip (0 = pas à l'écran)")


class Reframe(StrictModel):
    """Passage du 16:9 au 9:16."""

    mode: Literal["track", "blur", "face"] = Field(
        default="blur",
        description="track = suit le mouvement (sport) ; blur = vidéo entière sur fond flouté ; face = suit les visages",
    )


class Replay(StrictModel):
    """Ralenti de l'action rejoué à la fin du clip."""

    enabled: bool = False
    speed: float = Field(default=0.5, ge=0.25, le=1.0)
    max_sec: float = Field(default=3.0, ge=0.5, le=8.0, description="Longueur max de l'action rejouée (temps source)")


class LoopStyle(StrictModel):
    """Format « boucle » : le clip s'ouvre sur l'action, rembobine, montre ce qui précède et se termine pile au
    début de l'action → quand la plateforme relance la vidéo, l'enchaînement est continu.

    Ordre à l'écran : [action_start → end] · rembobinage · [start → action_start] (puis retour au début).
    """

    enabled: bool = False
    label: str = Field(default="⏪ Comment ça s'est passé…", description="Texte affiché après le rembobinage")
    label_sec: float = Field(default=2.2, ge=0.5, le=5)
    rewind_sec: float = Field(default=0.7, ge=0, le=2, description="Durée du rembobinage accéléré (0 = coupe sèche)")
    rewind_src_max_sec: float = Field(default=4.0, ge=0.5, le=10, description="Temps source rembobiné au maximum")
    sfx: bool = Field(default=True, description="Bruit d'aspiration (généré, pas de musique) pendant le rembobinage")
    sfx_volume: float = Field(default=0.9, ge=0, le=2)
    sfx_sec: float = Field(default=0.9, ge=0.2, le=2, description="Durée du bruit d'aspiration")
    look: Literal["full", "subtle"] = Field(
        default="full", description="full = voile + grand ⏪ + texte encadré ; subtle = léger flou + petit texte"
    )


class Campaign(StrictModel):
    """Règles d'une campagne de clipping (Content Rewards ou autre)."""

    name: str
    source_allowed: bool = Field(
        default=False,
        description="À passer à true seulement si la campagne autorise à clipper cette source (ou si c'est ta vidéo)",
    )
    language: str = Field(default="auto", description="Langue de l'audio source : \"auto\" (détection) ou code ISO")
    text_language: str = Field(default="fr", description="Langue des textes à l'écran, accroches et légendes")
    content_type: Literal["speech", "sport"] = Field(
        default="speech", description="speech = podcast/stream (la parole guide) ; sport = l'audio du public et l'image guident"
    )
    platforms: list[Platform] = Field(default_factory=list)
    payout: Payout = Field(default_factory=Payout)
    min_duration_sec: float = Field(default=15, ge=3)
    max_duration_sec: float = Field(default=60, le=180)
    max_clips: int = Field(default=8, ge=1, le=15)
    context_before_sec: float = Field(default=1.0, ge=0, le=5, description="Secondes gardées avant l'action")
    tone: str = Field(default="", description="Ton recherché (drôle, motivant, choc…)")
    priorities: list[str] = Field(default_factory=list, description="Types de moments à privilégier, du plus au moins important")
    priority_matches: list[str] = Field(
        default_factory=list,
        description="Matchs à publier en premier (morceaux du nom de dossier, ex. « dallas-mavericks-vs-san-antonio-spurs »)",
    )
    rules: list[str] = Field(default_factory=list, description="Règles de la campagne, recopiées telles quelles")
    required_mentions: list[str] = Field(default_factory=list, description="Mentions obligatoires (@compte, #tag…)")
    forbidden_topics: list[str] = Field(default_factory=list)
    required_hashtags: list[str] = Field(default_factory=list, description="Hashtags exigés : toujours ajoutés")
    hashtags: list[str] = Field(default_factory=list, description="Hashtags proposés en plus (modifiables)")
    cta: CtaStyle = Field(default_factory=CtaStyle)
    reframe: Reframe = Field(default_factory=Reframe)
    replay: Replay = Field(default_factory=Replay)
    loop: LoopStyle = Field(default_factory=LoopStyle)
    captions: CaptionStyle = Field(default_factory=CaptionStyle)
    hook: HookStyle = Field(default_factory=HookStyle)

    @model_validator(mode="after")
    def _check_durations(self) -> "Campaign":
        if self.min_duration_sec >= self.max_duration_sec:
            raise ValueError("min_duration_sec doit être inférieur à max_duration_sec")
        names = [p.name for p in self.platforms]
        if len(names) != len(set(names)):
            raise ValueError("plateforme en double dans platforms")
        return self

    def estimated_gain_usd(self, views: int, *, after_fee: bool = False) -> float:
        """Gain estimé pour un post : 0 sous le minimum, plafonné au maximum."""
        gain = views / 1000 * self.payout.per_1k_views_usd
        if gain < self.payout.min_usd:
            return 0.0
        if self.payout.max_usd:
            gain = min(gain, self.payout.max_usd)
        if after_fee:
            gain *= 1 - self.payout.platform_fee_pct / 100
        return round(gain, 2)


def load_campaign(path: str | Path) -> Campaign:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return Campaign.model_validate(data)


class SubtitleLine(StrictModel):
    """Une ligne de sous-titre (temps de la vidéo source), texte relu et corrigé."""

    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str


class Moment(StrictModel):
    """Un moment fort candidat, choisi dans la transcription."""

    id: int = Field(ge=1)
    title: str = Field(description="Titre court (sert au nom du fichier)")
    start: float = Field(ge=0, description="Début dans la vidéo source (début d'une phrase)")
    end: float = Field(gt=0, description="Fin dans la vidéo source (fin d'une phrase)")
    score: int = Field(ge=1, le=10, description="Potentiel viral estimé")
    kind: str = Field(description="Type de moment : drôle, surprise, émotion, punchline, conseil, clash…")
    reason: str = Field(description="Pourquoi ce moment peut faire des vues")
    hook: str = Field(description="Texte d'accroche affiché les premières secondes (court, modifiable)")
    caption: str = Field(description="Légende proposée pour le post")
    hashtags: list[str] = Field(default_factory=list)
    replay: bool | None = Field(default=None, description="Ralenti à la fin : true/false, ou null = réglage de la campagne")
    loop: bool | None = Field(default=None, description="Format boucle : true/false, ou null = réglage de la campagne")
    action_start: float | None = Field(default=None, description="Début de l'action à rejouer au ralenti")
    action_end: float | None = Field(default=None, description="Fin de l'action à rejouer au ralenti")
    subtitles: list[SubtitleLine] = Field(default_factory=list, description="Vide = transcription brute")
    to_verify: list[str] = Field(default_factory=list, description="Points à vérifier par l'utilisateur avant publication")
    status: Literal["candidate", "kept", "rejected"] = "candidate"

    @model_validator(mode="after")
    def _check_order(self) -> "Moment":
        if self.end <= self.start:
            raise ValueError(f"moment {self.id} : end doit être après start")
        if (self.action_start is None) != (self.action_end is None):
            raise ValueError(f"moment {self.id} : action_start et action_end vont ensemble")
        if self.action_start is not None and not (self.start <= self.action_start < self.action_end <= self.end):
            raise ValueError(f"moment {self.id} : l'action doit être comprise dans le clip")
        for s in self.subtitles:
            if not (self.start - 0.5 <= s.start < s.end <= self.end + 0.5):
                raise ValueError(f"moment {self.id} : sous-titre hors du clip ({s.start}–{s.end})")
        return self

    def wants_replay(self, campaign_default: bool) -> bool:
        enabled = campaign_default if self.replay is None else self.replay
        return enabled and self.action_start is not None and self.action_end is not None

    def wants_loop(self, campaign_default: bool) -> bool:
        """Format boucle : il faut un point de bouclage (action_start) strictement à l'intérieur du clip."""
        enabled = campaign_default if self.loop is None else self.loop
        return enabled and self.action_start is not None and self.start < self.action_start < self.end

    def final_duration(self, replay_speed: float | None, replay_max: float, loop_extra: float = 0.0) -> float:
        """Durée du clip exporté : extrait + ralenti éventuel (replay_speed=None : ralenti désactivé par la campagne)
        + loop_extra (durée du rembobinage quand le clip est au format boucle)."""
        d = self.end - self.start + loop_extra
        if self.wants_replay(replay_speed is not None) and replay_speed:
            d += min(self.action_end - self.action_start, replay_max) / replay_speed
        return d

    @property
    def duration(self) -> float:
        return self.end - self.start


class MomentList(StrictModel):
    video: str = Field(description="Chemin de la vidéo source")
    campaign: str = Field(description="Nom de la campagne")
    moments: list[Moment]
