import React, {useState} from 'react';
import {AbsoluteFill, continueRender, delayRender, Easing, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {ShaderScene} from './ShaderScene';
import {CODEX_SKY_PORTRAIT} from './scenes/codexSky';

export type DarkFantasyProps = {
  /** Phrase de lore, révélée mot par mot. */
  text: string;
  /** Seconde de départ de la phrase. */
  textAt: number;
  /** Intensité du filtre VHS (0 = aucun, 1 = normal). */
  vhs: number;
  /** Affiche « PLAY ▶ » au début, comme un magnétoscope. */
  osd: boolean;
};

const FONT = 'Grenze Gotisch';

const useFont = () => {
  const [handle] = useState(() => {
    const h = delayRender('Police Grenze Gotisch');
    const face = new FontFace(FONT, `url(${staticFile('fonts/GrenzeGotisch.ttf')})`, {weight: '100 900'});
    face
      .load()
      .then((f) => {
        (document.fonts as unknown as {add: (face: FontFace) => void}).add(f);
        continueRender(h);
      })
      .catch((e) => {
        console.error(e);
        continueRender(h);
      });
    return h;
  });
  return handle;
};

const Lore: React.FC<{text: string; at: number}> = ({text, at}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const words = text.split(/\s+/);
  const out = interpolate(frame, [durationInFrames - 1.4 * fps, durationInFrames - 0.3 * fps], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  return (
    <AbsoluteFill style={{alignItems: 'center', paddingTop: 300}}>
      <div
        style={{
          width: 900,
          textAlign: 'center',
          fontFamily: FONT,
          fontWeight: 900,
          fontSize: 124,
          lineHeight: 1.02,
          color: '#ffeccc',
          opacity: out,
        }}
      >
        {words.map((w, i) => {
          const start = (at + i * 0.3) * fps;
          const k = interpolate(frame, [start, start + 0.7 * fps], [0, 1], {
            extrapolateLeft: 'clamp',
            extrapolateRight: 'clamp',
            easing: Easing.out(Easing.cubic),
          });
          // léger scintillement de cassette, différent pour chaque mot
          const flicker = 0.93 + 0.07 * Math.sin(frame * 1.7 + i * 2.1) * Math.sin(frame * 0.37 + i);
          return (
            <span
              key={i}
              style={{
                display: 'inline-block',
                margin: '0 0.14em',
                opacity: k * flicker,
                filter: `blur(${(1 - k) * 14}px)`,
                transform: `translateY(${(1 - k) * 18}px)`,
                textShadow:
                  '-4px 0 rgba(255,47,168,.55), 4px 0 rgba(110,150,255,.55), 0 0 34px rgba(140,110,255,.6), 5px 5px 0 #06051a',
              }}
            >
              {w}
            </span>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

const PlayOsd: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  if (frame > 2.6 * fps) return null;
  return (
    <AbsoluteFill style={{padding: '250px 0 0 90px'}}>
      <div
        style={{
          fontFamily: '"Courier New", monospace',
          fontWeight: 700,
          fontSize: 58,
          letterSpacing: 4,
          color: '#f4f1ff',
          textShadow: '-3px 0 rgba(255,47,168,.7), 3px 0 rgba(110,150,255,.7), 3px 3px 0 #000',
        }}
      >
        PLAY ►
      </div>
    </AbsoluteFill>
  );
};

export const DarkFantasyClip: React.FC<DarkFantasyProps> = ({text, textAt, vhs, osd}) => {
  useFont();
  const frame = useCurrentFrame();
  const fadeIn = interpolate(frame, [0, 12], [1, 0], {extrapolateRight: 'clamp'});
  return (
    <AbsoluteFill style={{backgroundColor: '#06051a'}}>
      <ShaderScene frag={CODEX_SKY_PORTRAIT} vhs={vhs} />
      <Lore text={text} at={textAt} />
      {osd && <PlayOsd />}
      {/* lignes de balayage sur tout le cadre, texte compris */}
      <AbsoluteFill
        style={{
          background: 'repeating-linear-gradient(0deg, rgba(0,0,0,.22) 0 2px, rgba(0,0,0,0) 2px 4px)',
          opacity: vhs * 0.6,
        }}
      />
      <AbsoluteFill style={{backgroundColor: '#000', opacity: fadeIn}} />
    </AbsoluteFill>
  );
};
