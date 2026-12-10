import React, {useEffect, useState} from 'react';
import {
  AbsoluteFill,
  Audio,
  OffthreadVideo,
  Sequence,
  continueRender,
  delayRender,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {ClipGroup, ClipProps, FONT_STACK} from './types';

// Police Montserrat (renderer/public/fonts, gitignoré) chargée avant le premier rendu.
const useMontserrat = () => {
  const [handle] = useState(() => delayRender('Chargement de Montserrat'));
  useEffect(() => {
    const face = new FontFace('Montserrat', `url(${staticFile('fonts/Montserrat.ttf')})`, {weight: '100 900'});
    face
      .load()
      .then((f) => (document.fonts as unknown as {add: (x: FontFace) => void}).add(f))
      .catch((e) => console.warn('Montserrat indisponible, police de repli', e))
      .finally(() => continueRender(handle));
  }, [handle]);
};

const pop = (frame: number, fps: number, startSec: number) =>
  spring({frame: frame - Math.round(startSec * fps), fps, durationInFrames: 8, config: {damping: 14, stiffness: 300, mass: 0.4}});

const Hook: React.FC<{hook: NonNullable<ClipProps['hook']>; layout: ClipProps['layout']}> = ({hook, layout}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  if (t < hook.start || t >= hook.end) return null;
  const s = pop(frame, fps, hook.start);
  const out = interpolate(t, [hook.end - 0.2, hook.end], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const boxed = hook.background !== 'none';
  return (
    <AbsoluteFill style={{alignItems: 'center', justifyContent: layout === 'blur' ? 'flex-end' : 'flex-start'}}>
      <div
        style={{
          ...(layout === 'blur' ? {marginBottom: 1920 - 610} : {marginTop: 180}),
          maxWidth: 1000,
          padding: boxed ? '18px 30px' : 0,
          borderRadius: 18,
          background: boxed ? hook.background : 'transparent',
          color: hook.color,
          fontFamily: FONT_STACK,
          fontWeight: 900,
          fontSize: hook.fontSize,
          lineHeight: 1.12,
          textAlign: 'center',
          letterSpacing: '-0.01em',
          boxShadow: boxed ? '0 10px 30px rgba(0,0,0,0.35)' : undefined,
          WebkitTextStroke: boxed ? undefined : '3px #000',
          paintOrder: 'stroke fill',
          transform: `scale(${0.85 + 0.15 * s})`,
          opacity: Math.min(s * 1.4, 1) * out,
        }}
      >
        {hook.text}
      </div>
    </AbsoluteFill>
  );
};

const Captions: React.FC<{groups: ClipGroup[]; style: ClipProps['captions']; layout: ClipProps['layout']}> = ({groups, style, layout}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  const g = groups.find((x) => t >= x.start && t < x.end);
  if (!g) return null;
  const s = pop(frame, fps, g.start);
  return (
    <AbsoluteFill style={{alignItems: 'center'}}>
      <div
        style={{
          marginTop: layout === 'blur' ? 1300 : 1230,
          maxWidth: 960,
          textAlign: 'center',
          fontFamily: FONT_STACK,
          fontWeight: 900,
          fontSize: style.fontSize,
          lineHeight: 1.15,
          textTransform: style.uppercase ? 'uppercase' : 'none',
          transform: `scale(${0.9 + 0.1 * s})`,
        }}
      >
        {g.words.map((w, i) => {
          const active = t >= w.start && t < w.end;
          return (
            <span
              key={i}
              style={{
                display: 'inline-block',
                margin: '0 14px',
                color: active ? style.highlightColor : style.color,
                WebkitTextStroke: `${Math.round(style.fontSize / 9)}px ${style.strokeColor}`,
                paintOrder: 'stroke fill',
                textShadow: '0 6px 18px rgba(0,0,0,0.45)',
                transform: active ? 'scale(1.08)' : undefined,
              }}
            >
              {w.text}
            </span>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

const ReplayBadge: React.FC<{replay: NonNullable<ClipProps['replay']>; layout: ClipProps['layout']}> = ({replay, layout}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  if (t < replay.start || t >= replay.end) return null;
  const blink = Math.floor(t * 2) % 2 === 0 ? 1 : 0.55;
  return (
    <div
      style={{
        position: 'absolute',
        left: 40,
        top: layout === 'blur' ? 680 : 260,
        padding: '10px 22px',
        borderRadius: 999,
        background: 'rgba(0,0,0,0.6)',
        color: '#fff',
        fontFamily: FONT_STACK,
        fontWeight: 800,
        fontSize: 40,
        letterSpacing: '0.08em',
        opacity: blink,
      }}
    >
      {replay.label}
    </div>
  );
};

// Format boucle : pendant le rembobinage, voile + grand ⏪ ; puis « ⏪ Comment ça s'est passé… » en haut.
const Rewind: React.FC<{rewind: NonNullable<ClipProps['rewind']>}> = ({rewind}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  if (t < rewind.start || t >= rewind.end) return null;
  const inRewind = t < rewind.rewindEnd;
  const s = pop(frame, fps, rewind.start);
  const out = interpolate(t, [rewind.end - 0.25, rewind.end], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  if (rewind.look === 'subtle') {
    // Presque invisible : léger flou qui se dissipe pendant le retour en arrière, petit texte sans cadre.
    const blur = inRewind
      ? interpolate(t, [rewind.start, rewind.rewindEnd], [5, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})
      : 0;
    const fadeIn = interpolate(t, [rewind.start, rewind.start + 0.15], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
    return (
      <AbsoluteFill>
        {blur > 0.05 ? <AbsoluteFill style={{backdropFilter: `blur(${blur}px)`}} /> : null}
        <AbsoluteFill style={{alignItems: 'center'}}>
          <div
            style={{
              marginTop: 190,
              color: '#fff',
              fontFamily: FONT_STACK,
              fontWeight: 800,
              fontSize: 44,
              whiteSpace: 'nowrap',
              textShadow: '0 2px 10px rgba(0,0,0,0.85), 0 0 3px rgba(0,0,0,0.9)',
              opacity: 0.92 * fadeIn * out,
            }}
          >
            {rewind.label}
          </div>
        </AbsoluteFill>
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill>
      {inRewind ? (
        <AbsoluteFill style={{background: 'rgba(0,0,0,0.35)', alignItems: 'center', justifyContent: 'center'}}>
          <div style={{fontSize: 260, lineHeight: 1, filter: 'drop-shadow(0 10px 30px rgba(0,0,0,0.6))'}}>⏪</div>
        </AbsoluteFill>
      ) : null}
      <AbsoluteFill style={{alignItems: 'center'}}>
        <div
          style={{
            marginTop: 250,
            maxWidth: 1000,
            padding: '18px 30px',
            borderRadius: 18,
            background: 'rgba(0,0,0,0.72)',
            color: '#fff',
            fontFamily: FONT_STACK,
            fontWeight: 900,
            fontSize: 56,
            whiteSpace: 'nowrap',
            lineHeight: 1.12,
            textAlign: 'center',
            boxShadow: '0 10px 30px rgba(0,0,0,0.35)',
            transform: `scale(${0.85 + 0.15 * s})`,
            opacity: Math.min(s * 1.4, 1) * out,
          }}
        >
          {rewind.label}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

const Cta: React.FC<{cta: NonNullable<ClipProps['cta']>}> = ({cta}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  if (t < cta.start || t >= cta.end) return null;
  const s = pop(frame, fps, cta.start);
  return (
    <AbsoluteFill style={{alignItems: 'center'}}>
      <div
        style={{
          marginTop: 180,
          maxWidth: 1010,
          whiteSpace: 'nowrap',
          padding: '18px 30px',
          borderRadius: 20,
          background: '#00A8E1',
          color: '#fff',
          fontFamily: FONT_STACK,
          fontWeight: 800,
          fontSize: 42,
          lineHeight: 1.15,
          textAlign: 'center',
          boxShadow: '0 10px 30px rgba(0,0,0,0.4)',
          transform: `translateY(${(1 - s) * 40}px)`,
          opacity: s,
        }}
      >
        {cta.text}
      </div>
    </AbsoluteFill>
  );
};

export const ClipComposition: React.FC<ClipProps> = (props) => {
  useMontserrat();
  return (
    <AbsoluteFill style={{backgroundColor: 'black'}}>
      {props.video ? <OffthreadVideo src={staticFile(props.video)} /> : null}
      {props.replay ? <ReplayBadge replay={props.replay} layout={props.layout} /> : null}
      <Captions groups={props.groups} style={props.captions} layout={props.layout} />
      {props.hook ? <Hook hook={props.hook} layout={props.layout} /> : null}
      {props.cta ? <Cta cta={props.cta} /> : null}
      {props.rewind ? <Rewind rewind={props.rewind} /> : null}
      {(props.sfx ?? []).map((x, i) => (
        <Sequence key={i} from={Math.round(x.start * props.fps)} layout="none">
          <Audio src={staticFile(x.src)} volume={x.volume} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
