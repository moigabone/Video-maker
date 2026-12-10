// Props de la composition « Clip » (clipping vertical). Miroir de src/clipper/export.py côté Python.

export type ClipWord = {text: string; start: number; end: number};
export type ClipGroup = {start: number; end: number; words: ClipWord[]};

export type ClipProps = {
  video: string; // fichier dans le dossier public (vidéo verticale 1080x1920 avec le son)
  fps: number;
  durationSec: number;
  layout: 'blur' | 'track';
  hook: {text: string; start: number; end: number; fontSize: number; color: string; background: string} | null;
  groups: ClipGroup[];
  captions: {
    fontSize: number;
    color: string;
    highlightColor: string;
    strokeColor: string;
    uppercase: boolean;
  };
  replay: {start: number; end: number; label: string} | null;
  cta: {text: string; start: number; end: number} | null;
  // Format boucle : rembobinage [start, rewindEnd] puis le texte reste jusqu'à end.
  rewind?: {start: number; end: number; rewindEnd: number; label: string; look?: 'full' | 'subtle'} | null;
  sfx?: {src: string; start: number; volume: number}[];
};

export const FONT_STACK = "Montserrat, 'Segoe UI Emoji', 'Apple Color Emoji', 'Noto Color Emoji', sans-serif";
