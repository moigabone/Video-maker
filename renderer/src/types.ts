// Miroir TypeScript de src/schemas.py (Timeline) + champs ajoutés par src/render.py (`src`).

export type ClipRef = {
  clip_id: string;
  in_sec: number;
  out_sec: number;
  speed: number;
  path?: string | null;
  /** Chemin relatif au dossier public Remotion (ajouté par prepare_render). */
  src?: string;
};

export type SectionLabel = 'intro' | 'buildup' | 'climax' | 'outro';

type SceneBase = {
  start: number;
  end: number;
  section?: SectionLabel | null;
  note?: string | null;
};

export type SingleSceneData = SceneBase & {
  type: 'single';
  clip: ClipRef;
  zoom_punch: boolean;
  /** Second calque du même cadre fixe (décor vide…) ; `switches` bascule clip ↔ alt (clignotement). */
  alt?: ClipRef | null;
  /** Instants de bascule (s, relatifs à la scène), en commençant sur `clip`. */
  switches?: number[];
  /** Clics d'obturateur (s, relatifs à la scène). */
  clicks?: number[];
  /** Filé (flou de mouvement horizontal) depuis le plan précédent. */
  whip_in?: boolean;
  /** La personne détourée passe devant les titres. */
  subject_front?: boolean;
  /** Instants (s, relatifs) où la personne est remplie de blanc pendant 3 images. */
  silhouettes?: number[];
  /** Clones : la personne d'un autre moment du même plan fixe, visible de `at` à la fin. */
  clones?: CloneLayer[];
  /** Détourage de la personne (rempli par render.py si subject_front ou silhouettes). */
  subject_matte?: MatteRef | null;
};

/** Séquence PNG RGBA (une image par frame de scène) dans render_public : `${dir}/0000.png`… */
export type MatteRef = {
  dir: string;
  count: number;
};

export type CloneLayer = {
  clip: ClipRef;
  at: number;
  /** Détourage par différence au fond médian (rempli par render.py). */
  matte?: MatteRef | null;
};

export type NineGridSceneData = SceneBase & {
  type: 'nine_grid';
  cells: ClipRef[];
  reveal: 'all' | 'beats';
  reveal_times: number[];
  border_px: number;
};

export type Scene = SingleSceneData | NineGridSceneData;

export type CameraHudData = {
  type: 'camera_hud';
  start: number;
  end: number;
  aperture: string;
  iso: string;
  shutter: string;
  white_balance: string;
  resolution_label: string;
  show_rec: boolean;
  show_timecode: boolean;
  timecode_offset_sec: number;
};

export type ShutterFlashData = {
  type: 'shutter_flash';
  at: number;
  frames: number;
  /** warm = light leak orangé, red = voile rouge (temps fort), negative = image inversée */
  color: FlashColor;
};

export type FlashColor = 'white' | 'black' | 'warm' | 'red' | 'negative';

export type KineticTitleData = {
  type: 'kinetic_title';
  start: number;
  end: number;
  text: string;
  subtitle?: string | null;
  /** split = mots écartés à gauche et à droite du cadre */
  position: 'center' | 'top' | 'bottom' | 'lower_third' | 'split';
  animation: 'spring_up' | 'scale_in' | 'letter_stagger' | 'fade';
  /** giant = mot géant ajusté à la largeur du cadre */
  style: 'minimal' | 'bold' | 'outline' | 'giant';
  color: string;
};

/** Bruitage de la banque : son impact (`hit_sec` dans le fichier) tombe sur `at`. */
export type SfxData = {
  type: 'sfx';
  at: number;
  sound: string;
  volume: number;
  hit_sec: number;
  duration?: number | null;
  /** Chemin dans render_public (rempli par render.py) */
  src?: string;
};

/** Fenêtre : un autre plan s'ouvre dans un rectangle par-dessus l'image. */
export type InsetData = {
  type: 'inset';
  start: number;
  end: number;
  clip: ClipRef;
  /** Centre (fractions du cadre) */
  x: number;
  y: number;
  /** Largeur (fraction de la largeur du cadre) ; même rapport largeur/hauteur que le cadre */
  width: number;
};

export type Overlay = CameraHudData | ShutterFlashData | KineticTitleData | SfxData | InsetData;

export type AudioTrack = {
  audio_id?: string | null;
  path?: string | null;
  audio_start_offset: number;
  volume: number;
  fade_in_sec: number;
  fade_out_sec: number;
  src?: string;
};

export type Timeline = {
  version: number;
  title: string;
  format: '9:16' | '16:9';
  fps: 30 | 60;
  width: number;
  height: number;
  duration_sec: number;
  audio: AudioTrack | null;
  scenes: Scene[];
  overlays: Overlay[];
  created_at?: string;
  generator?: string | null;
};

export type RenderProps = {
  timeline: Timeline;
  previewMode?: boolean;
};

export const toFrame = (seconds: number, fps: number): number => Math.round(seconds * fps);

/** Unité de mise à l'échelle : 1 = 1px pour un petit côté de 1080px. */
export const unit = (width: number, height: number): number => Math.min(width, height) / 1080;

export const FONT_SANS = "Inter, 'Inter Display', 'Helvetica Neue', Helvetica, Arial, sans-serif";
export const FONT_MONO = "'JetBrains Mono', 'DejaVu Sans Mono', 'Liberation Mono', Menlo, monospace";
