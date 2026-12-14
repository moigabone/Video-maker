---
name: monte
description: Monter une courte vidéo de voyage dans le style cinematic-travel de l'utilisateur à partir d'un dossier de rushs et d'une musique (ou d'un montage d'exemple sur cette musique), sans clé API. Claude Code trie les rushs, cale la musique, écrit le plan, rend, relit image par image et livre avec la légende. À utiliser dès que l'utilisateur demande un montage de ses rushs.
argument-hint: "<dossier de rushs> <musique ou montage d'exemple> [consignes]"
---

# /monte — montage cinematic-travel écrit par Claude Code

Demande : $ARGUMENTS

Tout se lance à la racine du dépôt video-maker avec `PYTHONIOENCODING=utf-8 uv run python main.py …`.
Un montage `<nom>` = un workspace `workspace/<nom>` (option globale `-w workspace/<nom>`, placée AVANT la commande)
+ un dossier d'entrée `workspace/<nom>_input` (`videos/` + `audio/`, liens physiques) + ses rendus dans
`output/montages/<nom>/`. Tout ça est gitignoré. Les rushs de l'utilisateur sont rangés par voyage puis par jour
(`<Voyage Année>/<AAAA-MM-JJ>_<Ville>_<Moment>/`, chemins dans la mémoire) : `sheets --src` sur le dossier du voyage
(récursif) ou sur quelques jours ; sa bibliothèque de musiques et ses LUT sont dans ses « Ressources montage ».

## 0. Lire avant de commencer

1. `styles/cinematic-travel.json` → `reading` (synthèse : structure, titres, transitions, étalonnage, règles) et les mesures
   (plan médian, part des coupes sur un coup fort, flashs). C'est « l'idée » commune à tous ses montages.
2. `styles/journal.md` → les montages précédents (structure, accroche, effets, couleur du titre, retours de l'utilisateur).
3. La mémoire du projet video-maker → vie privée (qui ne doit pas apparaître) et goûts de l'utilisateur.

Ne poser une question que si c'est vraiment bloquant ; sinon choisir et le dire à la livraison.

## 1. Musique

- **Un montage d'exemple sur cette musique (le meilleur cas)** :
  `match-audio --example <exemple.mp4> --track <musique>` → vitesse, départ et **grille de coupes de l'exemple**
  (si l'exemple est dans la banque de style, ses coupes mesurées). Puis
  `music --track <musique> --input workspace/<nom>_input --speed <vitesse>`, et dans le plan `"audio": {"offset": <départ>}`.
  Avec ce départ, un temps t de l'exemple = le temps t de la timeline : sa grille est un squelette déjà validé
  (s'en inspirer, ne pas forcément tout reprendre).
- **Musique seule** : `music --track <musique> --input workspace/<nom>_input`. La grille vient de
  `workspace/<nom>/audio_analysis.json` après l'étape 2 (`strong_beats`, `downbeats`, onsets forts, sections d'énergie,
  le drop = première grosse montée d'énergie).
- Une seule piste dans `audio/` (analyze prend la première).

## 2. Tri des rushs

1. `sheets --src "<dossier de rushs>" --out workspace/<nom>/sheets --lut luts/dlog_0907.cube`
   (LUT seulement pour les rushs D-Log de la DJI ; 24 rushs par page, 3 vignettes à 15/50/85 %, numérotés #N).
2. Regarder **toutes** les pages. Retenir 25 à 40 candidats : variété (foule, nature, nuit/néons, nourriture,
   architecture, personnes, mouvements, plans aériens), belle lumière, et ce qui rend un effet possible :
   personne nette et grande dans le cadre → silhouette / titre derrière la personne ; plan fixe sur trépied où une
   personne traverse → clones ; plan fixe → clignotement avec clics ; second plan intéressant → fenêtre (`inset`).
3. `pick --sheets workspace/<nom>/sheets --input workspace/<nom>_input "#12" "#45" 0080 …`
4. `-w workspace/<nom> analyze --input workspace/<nom>_input --lut luts/dlog_0907.cube --skip-vision`
5. `-w workspace/<nom> strips [rushs…]` → bandes horodatées (4 images/s jusqu'à 12 s, sinon 2) dans
   `workspace/<nom>/strips`. Choisir l'instant d'entrée exact de chaque plan : sujet bien placé, pas de flou de bougé ni
   de début raté, du mouvement, personne d'interdit dans le cadre.
   Doute sur une personne → zoomer sur l'original :
   `ffmpeg -ss <t> -i <rush> -frames:v 1 -vf "lut3d=file=luts/dlog_0907.cube,crop=W:H:X:Y" zoom.jpg`.

## 3. Plan

Écrire `workspace/<nom>/plan.json` puis `-w workspace/<nom> plan --plan workspace/<nom>/plan.json`
(construit la timeline, la passe au validateur — snaps sur les beats, bornes, effets — et signale un rush réutilisé).

```json
{
  "name": "japon-v1", "title": "JAPAN", "format": "16:9", "fps": 30,
  "audio": {"offset": 0.72, "fade_out": 0.4},
  "scenes": [
    {"end": 3.16, "clip": "0070", "in": 0.0, "subject_front": true, "note": "accroche, titre derrière la tête"},
    {"end": 3.99, "clip": "0082", "in": 9.3, "silhouettes": [0.0], "note": "drop"},
    {"end": 4.67, "clip": "0010", "in": 4.0, "whip_in": true},
    {"end": 5.90, "clip": "0211", "in": 1.0, "alt": {"in": 4.0}, "switches": [0.2, 0.4, 0.6], "clicks": [0.2, 0.4, 0.6]},
    {"end": 7.10, "clip": "0300", "in": 0.0, "clones": [{"in": 6.0, "at": 0.4}]},
    {"end": 7.70, "clip": "0123", "in": 2.0, "speed": 0.5, "zoom_punch": true}
  ],
  "overlays": [
    {"type": "kinetic_title", "start": 1.09, "end": 3.16, "text": "JAPAN", "style": "giant", "position": "center",
     "animation": "spring_up", "color": "#E50914"},
    {"type": "shutter_flash", "at": 5.27, "frames": 3, "color": "warm"},
    {"type": "sfx", "at": 3.16, "sound": "metallic_riser", "volume": 0.6},
    {"type": "inset", "start": 6.0, "end": 7.0, "clip": "0099", "in": 2.0, "x": 0.7, "y": 0.35, "width": 0.4}
  ]
}
```

- `start` facultatif (= fin du plan précédent) ; `clip` = clip_id ou morceau unique du nom de fichier ; `in` = entrée
  dans le rush ; `speed` (défaut 1) ; la sortie est calculée. `alt` / `clones` prennent le même rush par défaut.
- Champs de scène : `whip_in`, `subject_front`, `silhouettes`, `alt` + `switches` + `clicks`, `clones`, `zoom_punch`,
  `note`, ou `"type": "nine_grid"` + `cells: [{"clip", "in"}]`.
- Overlays : `kinetic_title` (style minimal|bold|outline|giant, position center|top|bottom|lower_third|split),
  `shutter_flash` (white|black|warm|red|negative, 2-4 images), `sfx` (noms : `main.py sfx`), `inset`, `camera_hud`.
- Le plan reste dans le workspace : c'est lui qu'on modifie pour les retouches.

### Règles de l'utilisateur (toujours)

- Couper sur les **coups forts et les syncopes**, pas sur chaque temps (≈ 75 % des coupes de ses exemples tombent sur un
  coup fort). Plan médian ≈ 0,6 s ; accroche plus longue sur l'intro calme ; dernier plan plus long.
- **Jamais deux fois le même rush** (fenêtres comprises) : `plan` avertit, corriger.
- **Court** : 11 à 15 s sauf demande contraire.
- Flashs sur les coupes fortes (brûlure chaude, blanc, négatif 2 images) ; clignotement + clics sur un plan fixe.
- **Vie privée** : règles de la mémoire (pas de visage reconnaissable de certains proches ; de dos, de loin ou visage
  hors cadre = accepté). Vérifier chaque plan ET chaque instant du plan, pas seulement la vignette.
- Pas de série de selfies face caméra (et jamais de grimace) : préférer des cadrages originaux (reflets, cadres dans le
  cadre, contre-plongées, POV, plans aériens). Des plans sans visage, c'est bien, sans en abuser : garder quelques personnes.
- Format : celui de l'exemple ; sinon 16:9 comme ses posts précédents.

## 4. Même idée, jamais le même montage

L'idée commune : le look (LUT, couleurs franches), le rythme calé sur les coups forts, une accroche titrée, un drop
marqué, une fin plus longue. Tout le reste **varie** d'un montage à l'autre. Avant d'écrire le plan, lire les
2-3 dernières entrées du journal et choisir consciemment :

- **L'exemple de référence** de la banque (12 exemples) : celui dont l'énergie colle à la musique, pas toujours le même.
- **L'accroche** : titre géant derrière la personne · titre `split` · titre `outline`/`bold` sur un plan large ·
  clignotement + clics · mosaïque 9 cases · fenêtre qui s'ouvre · HUD caméra.
- **Le drop** : silhouette blanche · négatif · voile rouge · punch-in · filé · clones.
- **Le titre** : couleur (pas toujours le rouge #E50914), position, animation.
- **2 à 4 effets signature** par montage, pas tous ; au moins un absent du montage précédent.
- **La structure** : intro lente + rafale · deux montées · retour au premier lieu à la fin · fin sur le titre.
- **La fin** : coucher de soleil · plan qui s'éloigne · dernier plan titré · coupe sèche.

Ne jamais repartir d'un ancien plan comme gabarit : repartir de la musique et des rushs.

## 5. Rendu et relecture (avant de livrer, toujours)

1. `-w workspace/<nom> render --quality high --output output/montages/<nom>/<nom>_v1.mp4` en arrière-plan
   (≈ 2 min 40 pour 15 s de rushs 4K au premier rendu, ≈ 45 s ensuite : conform et détourages en cache).
2. `-w workspace/<nom> review --video output/montages/<nom>/<nom>_v1.mp4` → dans `workspace/<nom>/review/<nom>_v1/` :
   `overview.jpg` (4 images/s), `scenes.jpg` (un plan par case), `moments.jpg` (chaque effet image par image).
   Les regarder toutes.
3. Vérifier :
   - personne d'interdit, à aucun instant ;
   - pas de début de plan raté ni d'image noire ;
   - les effets se voient (silhouette blanche, titre derrière la tête, filé) et tombent sur le bon temps ;
   - pas deux plans trop semblables qui se suivent ; enchaînements de couleur et de lumière lisibles.
4. Quelque chose coince → corriger le plan, `plan`, re-rendre, relire.

## 6. Livraison

- En français : chemin du MP4 ; tableau des plans (moment, plan, effet) ; ce qui a été choisi par défaut ; doutes
  (personnes de loin, plans écartés).
- Légende au format de ses posts : `<Titre> <drapeau> #colorgrading #cinematography #travel #osmopocket4 #<pays>`,
  lieu = la ville principale.
- Ajouter une entrée en haut de `styles/journal.md` (date, musique, format/durée, accroche, drop, effets, fin, retours).
- Quand il dit avoir publié une version : la copier (copie, pas lien) dans son dossier des montages finaux sous
  `AAAA-MM_<Pays>_<Titre>.mp4` (son format ; chemin dans la mémoire).
- Aucun commit sans accord explicite.

## Retouches

- Quand il aime une version, **ne changer que ce qu'il cite** : même grille, mêmes effets. Remplacer de préférence par
  le même rush à un autre instant, ou le même lieu. Nouvelle sortie `_v2`, `_v3`… (garder les anciennes).
- Après chaque retour, compléter l'entrée du journal (ce qu'il a aimé / refusé) : c'est ce qui affine les suivants.
