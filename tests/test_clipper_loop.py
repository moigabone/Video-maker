"""Clipping : calage des sous-titres sur les mots de Whisper et format boucle (sans ffmpeg ni Remotion)."""

from src.clipper.align import TimedWord, align_line
from src.clipper.export import caption_groups, segments_for
from src.clipper.schemas import Campaign, Moment, SubtitleLine


def _heard(spec: str) -> list[TimedWord]:
    out = []
    for item in spec.split():
        text, t = item.rsplit("@", 1)
        out.append(TimedWord(text, float(t), float(t) + 0.2))
    return out


def test_align_takes_whisper_times_and_fixes_names():
    heard = _heard("Premier@10.0 ballon@10.3 pour@10.6 Victor@10.9 Wembañama@11.3 qui@12.5 shoote@12.8")
    words = align_line("Premier ballon pour Victor Wembanyama, qui shoote !", 9.8, 13.2, heard)
    assert [w.text for w in words] == ["Premier", "ballon", "pour", "Victor", "Wembanyama,", "qui", "shoote !"]
    assert [round(w.start, 2) for w in words] == [10.0, 10.3, 10.6, 10.9, 11.3, 12.5, 12.8]


def test_align_places_added_words_between_neighbours_and_spreads_bunched_words():
    heard = _heard("Il@20.0 est@20.0 face@20.0 Victor@21.0")
    words = align_line("Il est face à Victor", 19.9, 21.5, heard)
    starts = [w.start for w in words]
    assert starts == sorted(starts) and len(set(starts)) == len(starts)
    assert 20.0 <= words[3].start < 21.0  # « à » (jamais entendu) entre « face » et « Victor »


def _campaign(loop: bool) -> Campaign:
    return Campaign(name="t", source_allowed=True, platforms=[], min_duration_sec=5, max_duration_sec=40,
                    loop={"enabled": loop, "rewind_sec": 0.5, "sfx": False})


def _moment() -> Moment:
    return Moment(id=1, title="t", start=100.0, end=120.0, score=5, kind="k", reason="r", hook="h", caption="c",
                  action_start=108.0, action_end=110.0,
                  subtitles=[SubtitleLine(start=104.0, end=105.0, text="avant"),
                             SubtitleLine(start=109.0, end=110.0, text="après")])


def test_loop_segments_order_and_seamless_end():
    segs = segments_for(_moment(), _campaign(loop=True))
    assert (segs[0].src_start, segs[0].src_end) == (108.0, 120.0)  # l'action d'abord
    assert segs[1].reverse and abs(segs[1].out_duration - 0.5) < 1e-9  # rembobinage
    assert (segs[2].src_start, segs[2].src_end) == (100.0, 108.0)  # puis ce qui précède…
    assert segs[2].src_end == segs[0].src_start  # …jusqu'au point de départ : la boucle se referme


def test_loop_captions_follow_the_new_order():
    groups = caption_groups(_moment(), _campaign(loop=True), segments_for(_moment(), _campaign(loop=True)), [])
    by_text = {g["words"][0]["text"]: g["start"] for g in groups}
    assert abs(by_text["après"] - 1.0) < 1e-6  # 109 s → 1 s après le début du clip
    assert abs(by_text["avant"] - (12.0 + 0.5 + 4.0)) < 1e-6  # après l'action (12 s) et le rembobinage (0,5 s)


def test_linear_format_unchanged_when_loop_disabled():
    segs = segments_for(_moment(), _campaign(loop=False))
    assert len(segs) == 1 and (segs[0].src_start, segs[0].src_end) == (100.0, 120.0)


def test_loop_caption_never_overlaps_rewind():
    m = _moment()
    m.subtitles.append(SubtitleLine(start=119.7, end=120.0, text="fin"))
    groups = caption_groups(m, _campaign(loop=True), segments_for(m, _campaign(loop=True)), [])
    last_main = max(g["end"] for g in groups if g["start"] < 12.0)
    assert last_main <= 12.0 + 1e-6  # le rembobinage commence à 12 s : aucun sous-titre ne déborde dessus


def test_stretched_last_word_does_not_linger():
    m = _moment()
    m.subtitles = [SubtitleLine(start=109.0, end=114.0, text="coup d'œil au chrono")]
    heard = [TimedWord("coup", 109.0, 109.2), TimedWord("d'œil", 109.2, 109.5), TimedWord("au", 109.5, 109.6),
             TimedWord("chrono", 109.6, 113.8)]  # mot étiré par Whisper jusqu'à la reprise de parole
    groups = caption_groups(m, _campaign(loop=True), segments_for(m, _campaign(loop=True)), heard)
    assert max(g["end"] for g in groups) <= (109.6 - 108.0) + 1.0 + 0.35 + 1e-6


def test_align_ignores_words_whisper_shifted_out_of_the_line():
    # Whisper n'a horodaté que « Il » dans la ligne ; la suite est décalée 6 s plus tard (hors de la ligne)
    heard = _heard("Il@265.66 est@272.01 du@272.05 il@273.03 ne@273.15 s'est@273.29 pas@273.47")
    words = align_line("Il ne s'est pas précipité, et il déclenche !", 265.7, 271.9, heard)
    assert words[0].start == 265.66  # le premier « Il », pas celui de « et il déclenche »
    assert all(265.1 <= w.start < 271.9 for w in words)  # rien n'est attiré hors de la ligne
    assert words[-1].start - words[0].start > 3  # la phrase est étalée, pas tassée


def test_heard_ratio_flags_subtitle_said_outside_its_window():
    from src.clipper.align import heard_ratio

    # la phrase est prononcée 7 s après la fenêtre de la ligne : seul « Il » est entendu dedans
    heard = _heard("Il@265.7 ne@273.1 s'est@273.3 pas@273.5 précipité@273.6 coup@275.0 d'œil@275.2 chrono@275.5")
    text = "Il ne s'est pas précipité, un petit coup d'œil au chrono… et il déclenche !"
    assert heard_ratio(text, 265.7, 271.9, heard) < 0.3
    assert heard_ratio(text, 273.0, 279.3, heard) > 0.4
