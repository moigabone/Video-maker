"""Planning de publication : page HTML locale (mise en place des comptes + calendrier des posts).

Aucune publication automatique : la page sert seulement à copier les légendes et à cocher ce qui est posté.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from html import escape
from pathlib import Path

from .export import caption_text
from .schemas import Campaign, Moment, MomentList, load_campaign
from .workspace import ClipJob

ROOT = Path(__file__).resolve().parents[2]
CLIPS_OUT = ROOT / "output" / "clips"
WORK = ROOT / "workspace" / "clips"

# Une séance par jour (choix de l'utilisateur, 2026-12-10) : les clips à 10 min d'écart, chaque lien soumis à
# Content Rewards juste après sa publication (fenêtre de 30 min). Autre heure : clip.py planning --heures …
DEFAULT_TIMES = ["18:00", "18:10", "18:20", "18:30", "18:40"]
DAYS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
             "septembre", "octobre", "novembre", "décembre"]


@dataclass
class Post:
    key: str          # identifiant stable (slug + n° de clip) pour les cases à cocher
    match: str
    moment: Moment
    video: Path
    sections: dict[str, str]  # TikTok / Instagram Reels / YouTube Shorts → texte à copier


def _match_name(slug: str) -> str:
    name = slug.removesuffix("-game-highlights").replace("-vs-", " vs ").replace("-", " ")
    return name.title().replace("Vs", "vs").replace("76Ers", "76ers")


def _sections(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        if line.startswith("===== ") and line.endswith(" ====="):
            current = line.strip("= ").strip()
            out[current] = ""
        elif current:
            out[current] += line + "\n"
    return {k: v.strip() for k, v in out.items()}


def collect_posts() -> list[Post]:
    """Tous les clips exportés, triés : d'abord les matchs prioritaires de la campagne (priority_matches),
    puis les autres ; dans chaque groupe, le meilleur clip de chaque match d'abord, en alternant les matchs."""
    ranked: list[tuple[int, int, int, Post]] = []
    for job_dir in sorted(p for p in WORK.iterdir() if (p / "moments.json").is_file()):
        job = ClipJob.from_slug(job_dir.name)
        src = json.loads(job.source.read_text(encoding="utf-8"))
        campaign: Campaign = load_campaign(Path(src["campaign_file"]))
        moments = MomentList.model_validate_json(job.moments.read_text(encoding="utf-8"))
        tier = 0 if any(p in job.slug for p in campaign.priority_matches) else 1
        best = sorted(moments.moments, key=lambda m: (-m.score, m.id))
        for rank, m in enumerate(best):
            vids = sorted((CLIPS_OUT / job.slug).glob(f"{m.id:02d}_*.mp4"))
            if not vids:
                continue  # clip pas (encore) exporté
            post = Post(f"{job.slug}#{m.id}", _match_name(job.slug), m, vids[0],
                        _sections(caption_text(m, campaign)))
            ranked.append((tier, rank, -m.score, post))
    ranked.sort(key=lambda t: (t[0], t[1], t[2], t[3].key))
    return [p for *_, p in ranked]


def _fmt_day(d: date) -> str:
    return f"{DAYS_FR[d.weekday()]} {d.day} {MONTHS_FR[d.month - 1]}"


SETUP = [
    ("Les 3 comptes", [
        "Même nom partout (ex. « NBA en clips FR ») et même photo de profil sur TikTok, Instagram et YouTube",
        "Comptes PUBLICS, langue de l'appli en français, pays/région : France (sinon l'audience risque de ne pas être française)",
        "Bio courte en français, ex. « Les meilleures actions NBA en français 🏀 Retrouvez la NBA sur Prime Video »",
    ]),
    ("TikTok", [
        "Compte créé ✅",
        "Suivre @cliphausinc, @petersint et @jamespfetter (obligatoire pour la campagne)",
        "Suivre @primevideosportfr",
        "Avant le 1er post : 10-15 min à regarder/aimer des vidéos NBA en français (le fil apprend ta niche)",
    ]),
    ("Instagram", [
        "Créer le compte (adresse e-mail dédiée conseillée)",
        "Paramètres → Type de compte → passer en compte professionnel « Créateur » (donne les statistiques : vues par pays)",
        "Suivre @cliphausinc, @peter.sint et @jamesfettr",
        "Suivre @primevideosportfr",
    ]),
    ("YouTube", [
        "Créer une chaîne avec ton compte Google (youtube.com → Créer une chaîne)",
        "YouTube Studio → Paramètres → Chaîne → Pays de résidence : France",
        "Vérifier la chaîne par SMS (débloque les vidéos > 15 min et les miniatures, utile plus tard)",
        "S'abonner à @PrimeVideoSportFR",
    ]),
    ("Content Rewards", [
        "Relier les 3 comptes (TikTok, Instagram, YouTube) à ton profil Content Rewards",
        "Rejoindre la campagne NBA France",
        "Après chaque post : soumettre le lien du post dans la campagne dans les 30 minutes (une soumission par plateforme)",
    ]),
]

RULES = [
    "Publier dans l'ordre du planning : les meilleurs clips et les matchs les plus récents d'abord (la campagne veut des posts rapides après le match).",
    "Le même clip va sur les 3 plateformes : TikTok, puis Instagram Reels, puis YouTube Shorts.",
    "Copier la légende avec le bouton de la plateforme : mention, hashtags obligatoires et phrase Prime Video sont déjà dedans.",
    "Ne PAS ajouter de musique, de voix ou de filtre dans l'appli (interdit par la campagne).",
    "YouTube : publier depuis YouTube Studio (bouton Créer → Importer) : une vidéo verticale de moins de 3 min devient un Short.",
    "Sur PC : tiktok.com/upload, instagram.com (bouton + → Publication) et studio.youtube.com. Sur téléphone : transférer d'abord les MP4 (Google Drive, câble…).",
    "Content Rewards n'accepte un lien que dans les 30 MINUTES qui suivent la publication (compte relié obligatoire) : ne programmer un post qu'à une heure où tu peux le soumettre.",
    "48 h après : vérifier dans les statistiques que chaque post a ≥ 3 000 vues, ≥ 0,2 % d'engagement et ≥ 50 % de vues en France.",
]

CSS = """
*{box-sizing:border-box}body{font-family:system-ui,Segoe UI,sans-serif;margin:0;background:#f4f5f7;color:#1c1e21}
header{background:#00A8E1;color:#fff;padding:18px 24px;position:sticky;top:0;z-index:2}
header h1{margin:0;font-size:20px}header .bar{height:8px;background:#ffffff55;border-radius:4px;margin-top:8px}
header .fill{height:8px;background:#fff;border-radius:4px;width:0}
main{max-width:980px;margin:0 auto;padding:16px}
section{background:#fff;border-radius:10px;padding:14px 18px;margin:14px 0;box-shadow:0 1px 3px #0001}
h2{font-size:17px;margin:4px 0 10px}h3{font-size:15px;margin:12px 0 6px}
label.task{display:flex;gap:8px;align-items:flex-start;padding:3px 0;cursor:pointer}
label.task input{margin-top:3px}label.task input:checked+span{text-decoration:line-through;color:#888}
ul.rules{margin:0;padding-left:20px}ul.rules li{margin:4px 0}
.day.done h2::after{content:" ✅"}
.post{border:1px solid #e2e4e8;border-radius:8px;padding:10px 12px;margin:8px 0;display:grid;grid-template-columns:62px 1fr;gap:10px}
.post.done{opacity:.55}.time{font-weight:700;font-size:16px;color:#00A8E1}
.hook{font-weight:700}.meta{color:#666;font-size:13px;margin:2px 0 6px}
.row{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:6px}
button{border:0;border-radius:6px;padding:6px 10px;cursor:pointer;font-size:13px;background:#e8eaee}
button:hover{background:#d8dbe1}button.ok{background:#c9f0d1}
a.vid{font-size:13px}.plat{display:inline-flex;gap:4px;align-items:center;font-size:13px;margin-right:10px}
textarea.src{display:none}
"""

JS = """
const KEY='nba-planning-v1';
const st=JSON.parse(localStorage.getItem(KEY)||'{}');
function save(){localStorage.setItem(KEY,JSON.stringify(st));refresh();}
document.querySelectorAll('input[data-k]').forEach(cb=>{
  cb.checked=!!st[cb.dataset.k];
  cb.addEventListener('change',()=>{st[cb.dataset.k]=cb.checked;save();});
});
async function copyText(id,btn){
  const t=document.getElementById(id).value;
  try{await navigator.clipboard.writeText(t);}catch(e){
    const ta=document.createElement('textarea');ta.value=t;document.body.appendChild(ta);ta.select();
    document.execCommand('copy');ta.remove();}
  const old=btn.textContent;btn.textContent='Copié ✓';btn.classList.add('ok');
  setTimeout(()=>{btn.textContent=old;btn.classList.remove('ok');},1500);
}
function refresh(){
  let total=0,done=0;
  document.querySelectorAll('.post').forEach(p=>{
    const cbs=[...p.querySelectorAll('input[data-k]')];total+=cbs.length;
    const n=cbs.filter(c=>c.checked).length;done+=n;p.classList.toggle('done',n===cbs.length);
  });
  document.querySelectorAll('.day').forEach(d=>{
    const ps=[...d.querySelectorAll('.post')];d.classList.toggle('done',ps.length&&ps.every(p=>p.classList.contains('done')));
  });
  document.getElementById('count').textContent=done+' / '+total+' publications';
  document.getElementById('fill').style.width=(total?100*done/total:0)+'%';
}
refresh();
"""

PLAT_SHORT = {"TikTok": "TikTok", "Instagram Reels": "Instagram", "YouTube Shorts": "YouTube"}


def build_planning(start: date, per_day: int = 5, times: list[str] | None = None,
                   out: Path | None = None) -> tuple[Path, int, int]:
    times = (times or DEFAULT_TIMES)[:per_day]
    while len(times) < per_day:
        times.append("—")
    posts = collect_posts()
    out = out or (ROOT / "output" / "planning.html")
    h: list[str] = []
    h.append("<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'>"
             "<meta name='viewport' content='width=device-width,initial-scale=1'>"
             f"<title>Planning NBA France</title><style>{CSS}</style></head><body>")
    h.append("<header><h1>🏀 Planning de publication — NBA France</h1>"
             "<div id='count'></div><div class='bar'><div class='fill' id='fill'></div></div></header><main>")

    h.append("<section><h2>1. Mise en place des comptes (à faire une seule fois)</h2>")
    for title, tasks in SETUP:
        h.append(f"<h3>{escape(title)}</h3>")
        for i, t in enumerate(tasks):
            k = f"setup:{title}:{i}"
            h.append(f"<label class='task'><input type='checkbox' data-setup data-k2='{escape(k)}'>"
                     f"<span>{escape(t)}</span></label>")
    h.append("</section>")

    h.append("<section><h2>2. Règles de publication</h2><ul class='rules'>")
    h += [f"<li>{escape(r)}</li>" for r in RULES]
    h.append("</ul></section>")

    h.append(f"<section><h2>3. Calendrier — {len(posts)} clips, {per_day} par jour</h2>"
             "<p class='meta'>Chaque clip : le publier sur les 3 plateformes, cocher au fur et à mesure. "
             "Les cases restent cochées (elles sont enregistrées dans ce navigateur). "
             "Si tu prends du retard, continue simplement dans l'ordre.</p></section>")

    n_days = (len(posts) + per_day - 1) // per_day
    for d in range(n_days):
        day = start + timedelta(days=d)
        h.append(f"<section class='day'><h2>Jour {d + 1} — {_fmt_day(day)}</h2>")
        for s, post in enumerate(posts[d * per_day:(d + 1) * per_day]):
            m = post.moment
            uid = f"p{d}_{s}"
            h.append(f"<div class='post'><div class='time'>{escape(times[s])}</div><div>")
            h.append(f"<div class='hook'>{escape(m.hook)}</div>"
                     f"<div class='meta'>{escape(post.match)} · clip {m.id:02d} · note {m.score}/10 · "
                     f"<a class='vid' href='{post.video.as_uri()}' target='_blank'>▶ voir la vidéo</a> · "
                     f"<a class='vid' href='{post.video.parent.as_uri()}' target='_blank'>📁 dossier</a></div>")
            h.append(f"<div class='meta'>Fichier : {escape(post.video.name)}</div><div class='row'>")
            for j, (plat, text) in enumerate(post.sections.items()):
                tid = f"{uid}_{j}"
                h.append(f"<textarea class='src' id='{tid}'>{escape(text)}</textarea>"
                         f"<button onclick=\"copyText('{tid}',this)\">📋 Légende {escape(PLAT_SHORT.get(plat, plat))}</button>")
            h.append("</div><div class='row'>")
            for plat in post.sections:
                k = f"{post.key}:boucle:{PLAT_SHORT.get(plat, plat)}"  # format boucle : cases repartent de zéro
                h.append(f"<label class='plat'><input type='checkbox' data-k='{escape(k)}'>"
                         f"posté {escape(PLAT_SHORT.get(plat, plat))}</label>")
            h.append("</div></div></div>")
        h.append("</section>")

    # cases de la mise en place : enregistrées aussi, mais hors du compteur de publications
    js_setup = ("document.querySelectorAll('input[data-k2]').forEach(cb=>{cb.checked=!!st[cb.dataset.k2];"
                "cb.addEventListener('change',()=>{st[cb.dataset.k2]=cb.checked;save();});});")
    h.append(f"</main><script>{JS}{js_setup}</script></body></html>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(h), encoding="utf-8")
    build_mobile(posts, start, per_day, times)
    return out, len(posts), n_days


OLD_PHONE_DIR = ROOT / "output" / "a_poster"  # ancien dossier à plat, remplacé par un dossier par jour
MOBILE_TEMPLATE = Path(__file__).parent / "templates" / "planning_mobile.html"
DAY_DIR_RE = r"^\d\d - [a-z]+ \d{1,2} [a-zéû]+$"  # « 01 - mercredi 10 décembre »


def day_dir_name(n: int, day: date) -> str:
    return f"{n:02d} - {_fmt_day(day)}"


def _clean_day_dirs() -> None:
    """Supprime les dossiers par jour d'un planning précédent (liens physiques et légendes uniquement :
    les clips d'origine, dans les dossiers des matchs, ne sont jamais touchés)."""
    import re
    import shutil

    if OLD_PHONE_DIR.exists():
        shutil.rmtree(OLD_PHONE_DIR)
    if CLIPS_OUT.is_dir():
        for d in CLIPS_OUT.iterdir():
            if d.is_dir() and re.match(DAY_DIR_RE, d.name):
                for f in d.iterdir():
                    try:
                        f.unlink()
                    except PermissionError as e:
                        raise PermissionError(f"Ferme la vidéo ouverte « {f.name} » puis relance le planning.") from e
                try:
                    d.rmdir()
                except OSError:
                    pass  # dossier ouvert dans l'explorateur Windows : on le garde vide, il sera rempli à nouveau


def build_mobile(posts: list[Post], start: date, per_day: int, times: list[str]) -> Path:
    """Version téléphone : output/planning_mobile.html (à publier en page Claude) + un dossier par jour dans
    output/clips/ (« 01 - mercredi 10 décembre/1 - 12h30 - titre.mp4 » : liens physiques des clips, dans l'ordre
    de publication, et légendes.txt avec les textes à copier)."""
    import os
    import shutil

    _clean_day_dirs()
    data = []
    legends: dict[Path, list[str]] = {}
    for n, p in enumerate(posts):
        d, s = divmod(n, per_day)
        day = start + timedelta(days=d)
        folder = CLIPS_OUT / day_dir_name(d + 1, day)
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{s + 1} - {times[s].replace(':', 'h')} - {p.video.name.split('_', 1)[1]}"
        try:
            os.link(p.video, folder / name)
        except OSError:
            shutil.copy2(p.video, folder / name)
        block = [f"{'=' * 60}", f"{s + 1}) {times[s]} — {name}", f"{p.match} · clip {p.moment.id:02d} · {p.moment.hook}", ""]
        for plat, text in p.sections.items():
            block += [f"----- {plat} -----", text, ""]
        legends.setdefault(folder, [f"Jour {d + 1} — {_fmt_day(day)} : {per_day} clips à poster dans l'ordre", ""]).extend(block)
        tt, ig, yt = (p.sections.get(k, "") for k in ("TikTok", "Instagram Reels", "YouTube Shorts"))
        yt_title, _, rest = yt.partition("\n")
        item = {"k": p.key.replace("-game-highlights", "").replace("#", "-") + "-boucle", "d": d, "s": s,
                "h": p.moment.hook, "m": p.match, "c": p.moment.id, "f": f"{folder.name}/{name}", "t": tt,
                "yt": yt_title.removeprefix("Titre : ").strip(),
                "y": rest.removeprefix("Description :").strip()}
        if ig != tt:
            item["i"] = ig
        data.append(item)
    for folder, lines in legends.items():
        (folder / "légendes.txt").write_text("\n".join(lines), encoding="utf-8")
    page = (MOBILE_TEMPLATE.read_text(encoding="utf-8")
            .replace("__DATA__", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))
            .replace("__START__", f"{start.year}, {start.month - 1}, {start.day}")
            .replace("__TIMES__", json.dumps(times)))
    out = ROOT / "output" / "planning_mobile.html"
    out.write_text(page, encoding="utf-8")
    return out
