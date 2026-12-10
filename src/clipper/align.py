"""Calage des sous-titres relus sur les mots horodatés de Whisper.

Les sous-titres de moments.json sont du texte corrigé (noms de joueurs, mots parasites retirés) avec seulement un
début et une fin de phrase. Répartir les mots régulièrement sur la phrase les décale dès que le commentateur
accélère ou fait une pause. Ici, chaque mot corrigé est apparié au mot prononcé le plus proche (alignement de
séquences tolérant aux fautes de transcription) et prend son horodatage ; les mots ajoutés ou réécrits sont
placés entre leurs voisins calés.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

PUNCT_ONLY = re.compile(r"^[\s:;!?»«…,.\-–—\"']+$")
MIN_WORD = 0.08  # durée minimale d'un mot (Whisper renvoie parfois des mots de durée nulle)


@dataclass
class TimedWord:
    text: str
    start: float
    end: float


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s)


def tokens(text: str) -> list[str]:
    """Mots affichés ; la ponctuation isolée (« : », « ! », « ? ») est collée au mot précédent."""
    out: list[str] = []
    for tok in text.split():
        if out and PUNCT_ONLY.match(tok):
            out[-1] += " " + tok
        else:
            out.append(tok)
    return out


def transcript_words(transcript: dict) -> list[TimedWord]:
    words: list[TimedWord] = []
    for seg in transcript.get("segments", []):
        for w in seg.get("words") or []:
            t = (w.get("word") or "").strip()
            if t:
                words.append(TimedWord(t, float(w["start"]), float(w["end"])))
    # Whisper découpe « c'est » en « c » + « 'est » : on recolle ce qui commence par une apostrophe.
    merged: list[TimedWord] = []
    for w in words:
        if merged and w.text[:1] in "'’" and w.start - merged[-1].end < 0.3:
            merged[-1] = TimedWord(merged[-1].text + w.text, merged[-1].start, w.end)
        else:
            merged.append(w)
    return merged


def _sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _pos_penalty(i: int, n: int, t: float, start: float | None, end: float | None) -> float:
    """Un mot répété (« il ») s'apparie de préférence au mot entendu à la même place relative dans la ligne."""
    if start is None or end is None or end <= start:
        return 0.0
    rel_t = min(1.0, max(0.0, (t - start) / (end - start)))
    return 0.8 * abs((i + 0.5) / n - rel_t)


def _align(disp: list[str], heard: list[TimedWord], start: float | None = None, end: float | None = None) -> list[int | None]:
    """Pour chaque mot affiché, l'indice du mot entendu apparié (ou None). Alignement global type
    Needleman-Wunsch : on gagne en appariant des mots proches, on paie un peu chaque mot sauté."""
    a = [_norm(x) for x in disp]
    b = [_norm(w.text) for w in heard]
    n, m = len(a), len(b)
    gap = -0.35
    score = [[0.0] * (m + 1) for _ in range(n + 1)]
    move = [[0] * (m + 1) for _ in range(n + 1)]  # 1 diagonale, 2 haut (mot affiché seul), 3 gauche (mot entendu seul)
    for i in range(1, n + 1):
        score[i][0], move[i][0] = i * gap, 2
    for j in range(1, m + 1):
        score[0][j], move[0][j] = j * gap * 0.5, 3  # mots entendus non affichés (parasites retirés) : peu pénalisés
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            s = _sim(a[i - 1], b[j - 1])
            diag = score[i - 1][j - 1] + (2 * s - 0.6 - _pos_penalty(i - 1, n, heard[j - 1].start, start, end) if s >= 0.5 else -1.0)
            up = score[i - 1][j] + gap
            left = score[i][j - 1] + gap * 0.5
            best = max(diag, up, left)
            score[i][j] = best
            move[i][j] = 1 if best == diag else (2 if best == up else 3)
    pairs: list[int | None] = [None] * n
    i, j = n, m
    while i > 0 and j > 0:
        mv = move[i][j]
        if mv == 1:
            if _sim(a[i - 1], b[j - 1]) >= 0.5:
                pairs[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif mv == 2:
            i -= 1
        else:
            j -= 1
    return pairs


def heard_ratio(text: str, start: float, end: float, heard_all: list[TimedWord], margin: float = 0.5) -> float:
    """Part des mots affichés réellement entendus dans la fenêtre de la ligne. Proche de 0 : la phrase est dite
    ailleurs (souvent après la fin du clip) et le sous-titre défilerait sur un silence."""
    disp = tokens(text)
    if not disp:
        return 1.0
    heard = [w for w in heard_all if start - margin <= w.start < end]
    if not heard:
        return 0.0
    return sum(p is not None for p in _align(disp, heard, start, end)) / len(disp)


def align_line(text: str, start: float, end: float, heard_all: list[TimedWord], margin: float = 0.6) -> list[TimedWord]:
    """Mots de `text` avec leurs temps (temps de la vidéo source)."""
    disp = tokens(text)
    if not disp or end <= start:
        return []
    # un mot entendu appartient à la ligne s'il COMMENCE dans sa fenêtre (marge avant, aucune après la fin de ligne)
    heard = [w for w in heard_all if start - margin <= w.start < end]
    pairs = _align(disp, heard, start, end) if heard else [None] * len(disp)
    # Whisper décale parfois les mots d'une phrase de plusieurs secondes : un mot entendu hors de la fenêtre de la
    # ligne (à 0,5 s près) ne sert pas d'ancre, le mot affiché est alors réparti dans la ligne.
    pairs = [p if p is not None and start - 0.5 <= heard[p].start < end else None for p in pairs]
    starts: list[float | None] = [heard[p].start if p is not None else None for p in pairs]
    ends: list[float | None] = [heard[p].end if p is not None else None for p in pairs]
    if all(s is None for s in starts):  # rien de reconnu : répartition au prorata des lettres, comme avant
        total = sum(len(w) + 1 for w in disp)
        t, out = start, []
        for w in disp:
            d = (end - start) * (len(w) + 1) / total
            out.append(TimedWord(w, t, t + d))
            t += d
        return out
    # Bornes : un mot non calé en tête démarre au plus tôt au début de la ligne, en queue finit à la fin de ligne.
    first = next(i for i, s in enumerate(starts) if s is not None)
    last = max(i for i, s in enumerate(starts) if s is not None)
    anchors = [(i, starts[i], ends[i]) for i in range(len(disp)) if starts[i] is not None]
    out: list[TimedWord] = []
    for i, w in enumerate(disp):
        if starts[i] is not None:
            out.append(TimedWord(w, starts[i], max(ends[i], starts[i] + MIN_WORD)))
            continue
        # entre l'ancre précédente et la suivante, au prorata des lettres
        prev = max((x for x in anchors if x[0] < i), default=None, key=lambda x: x[0])
        nxt = min((x for x in anchors if x[0] > i), default=None, key=lambda x: x[0])
        lo = prev[2] if prev else max(start - 0.3, min(start, anchors[0][1] - 0.25 * (first - i + 1)))
        hi = nxt[1] if nxt else min(end + 0.3, max(end, anchors[-1][2] + 0.25 * (i - last + 1)))
        lo_i = prev[0] if prev else -1
        hi_i = nxt[0] if nxt else len(disp)
        span = disp[lo_i + 1: hi_i]
        tot = sum(len(x) + 1 for x in span) or 1
        before = sum(len(x) + 1 for x in disp[lo_i + 1: i])
        t0 = lo + (hi - lo) * before / tot
        t1 = lo + (hi - lo) * (before + len(w) + 1) / tot
        out.append(TimedWord(w, t0, max(t1, t0 + MIN_WORD)))
    # temps croissants, sans chevauchement
    for k in range(1, len(out)):
        if out[k].start < out[k - 1].start:
            out[k].start = out[k - 1].start + 0.01
        if out[k - 1].end > out[k].start:
            out[k - 1].end = max(out[k - 1].start + 0.01, out[k].start)
        if out[k].end <= out[k].start:
            out[k].end = out[k].start + MIN_WORD
    _spread_bunched(out)
    return out


def _spread_bunched(out: list[TimedWord], min_gap: float = 0.07) -> None:
    """Whisper horodate parfois plusieurs mots au même instant (« Il est face » à 3,99 s) : on les étale entre
    ce début et le mot suivant, au prorata des lettres, pour que le surlignage avance mot par mot."""
    i = 0
    while i < len(out):
        j = i
        while j + 1 < len(out) and out[j + 1].start - out[j].start < min_gap:
            j += 1
        if j > i:
            run = out[i: j + 1]
            t0 = run[0].start
            t1 = out[j + 1].start if j + 1 < len(out) else max(run[-1].end, t0 + 0.22 * len(run))
            t1 = max(t1, t0 + 0.04 * len(run))
            tot = sum(len(w.text) + 1 for w in run)
            t = t0
            for w in run:
                w.start = t
                t += (t1 - t0) * (len(w.text) + 1) / tot
                w.end = t
        i = j + 1
    for k in range(1, len(out)):  # garde-fou : toujours croissant
        if out[k].start < out[k - 1].start + 0.03:
            out[k].start = out[k - 1].start + 0.03
            out[k].end = max(out[k].end, out[k].start + 0.03)
        out[k - 1].end = min(out[k - 1].end, out[k].start) if out[k - 1].end > out[k].start else out[k - 1].end
