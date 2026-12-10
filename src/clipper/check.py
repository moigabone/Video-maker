"""Vérification de moments.json contre les règles de la campagne (avant export)."""

from __future__ import annotations

import re

from .align import TimedWord, heard_ratio, tokens
from .schemas import Campaign, MomentList

HOOK_MAX_CHARS = 45
# Mots qui trahissent un sujet interdit dans la plupart des campagnes sport (paris, jeux d'argent).
BANNED_WORDS = re.compile(r"\b(pari|paris sportifs?|cotes?|bookmaker|code promo|betting|odds|casino|winamax|betclic|unibet)\b", re.I)


def check_moments(moments: MomentList, campaign: Campaign,
                  heard: list[TimedWord] | None = None) -> tuple[list[str], list[str]]:
    """Renvoie (erreurs bloquantes, avertissements). `heard` = mots de la transcription (contrôle des sous-titres)."""
    errors: list[str] = []
    warnings: list[str] = []
    replay_speed = campaign.replay.speed
    active = [m for m in moments.moments if m.status != "rejected"]
    if len(active) > campaign.max_clips:
        warnings.append(f"{len(active)} moments pour {campaign.max_clips} clips max dans la campagne")
    ids = [m.id for m in moments.moments]
    if len(ids) != len(set(ids)):
        errors.append("identifiants de moments en double")
    for m in active:
        tag = f"#{m.id} {m.title}"
        loop = m.wants_loop(campaign.loop.enabled)
        d = m.final_duration(None if loop or not m.wants_replay(campaign.replay.enabled) else replay_speed,
                             campaign.replay.max_sec, campaign.loop.rewind_sec if loop else 0.0)
        if d < campaign.min_duration_sec - 0.05:  # tolérance d'arrondi (25,000000001 s n'est pas > 25 s)
            errors.append(f"{tag} : {d:.1f} s < {campaign.min_duration_sec:.0f} s minimum")
        if d > campaign.max_duration_sec + 0.05:
            errors.append(f"{tag} : {d:.1f} s > {campaign.max_duration_sec:.0f} s maximum")
        if len(m.hook) > HOOK_MAX_CHARS:
            warnings.append(f"{tag} : accroche longue ({len(m.hook)} caractères), elle risque de passer sur 3 lignes")
        for field in (m.hook, m.caption, *(s.text for s in m.subtitles)):
            if BANNED_WORDS.search(field):
                errors.append(f"{tag} : mot interdit (paris/jeux d'argent) dans « {field[:60]} »")
        subs = sorted(m.subtitles, key=lambda s: s.start)
        for s in subs if heard else []:
            if s.end > m.start and s.start < m.end and len(tokens(s.text)) >= 4 and heard_ratio(s.text, s.start, s.end, heard) < 0.3:
                warnings.append(f"{tag} : sous-titre sans paroles dessous (phrase dite ailleurs ?) « {s.text[:50]} »")
        for a, b in zip(subs, subs[1:]):
            if b.start < a.end - 0.05:
                warnings.append(f"{tag} : sous-titres qui se chevauchent ({a.text[:20]}… / {b.text[:20]}…)")
        if m.replay and m.action_start is None:
            warnings.append(f"{tag} : pas d'action définie, pas de ralenti")
        if loop and (m.end - m.action_start < 4.0 or m.action_start - m.start < 3.0):
            warnings.append(f"{tag} : boucle déséquilibrée (action→fin {m.end - m.action_start:.1f} s, "
                            f"avant l'action {m.action_start - m.start:.1f} s)")
        if not loop and m.action_start is not None and m.action_start - m.start > 3.0:
            warnings.append(f"{tag} : action forte à {m.action_start - m.start:.1f} s du début (viser ≤ 3 s)")
        for v in m.to_verify:
            warnings.append(f"{tag} : à vérifier — {v}")
    return errors, warnings
