import React from 'react';
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  interpolate,
  OffthreadVideo,
  Sequence,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import type {ClipRef, MatteRef, SingleSceneData} from '../types';
import {toFrame} from '../types';

/** Lecture d'un segment de rush en plein cadre (object-fit: cover), muet : la bande-son vient de la musique. */
export const ClipVideo: React.FC<{clip: ClipRef; style?: React.CSSProperties}> = ({clip, style}) => {
  const {fps} = useVideoConfig();
  if (!clip.src) {
    return <AbsoluteFill style={{backgroundColor: '#111'}} />;
  }
  return (
    <OffthreadVideo
      src={staticFile(clip.src)}
      trimBefore={toFrame(clip.in_sec, fps)}
      playbackRate={clip.speed || 1}
      muted
      pauseWhenBuffering
      style={{width: '100%', height: '100%', objectFit: 'cover', ...style}}
    />
  );
};

/** Une image d'un détourage PNG (index = startIndex + frame courante de la séquence parente), plein cadre. */
export const MatteFrame: React.FC<{matte: MatteRef; startIndex?: number; style?: React.CSSProperties}> = ({
  matte,
  startIndex = 0,
  style,
}) => {
  const frame = useCurrentFrame();
  const i = Math.max(0, Math.min(matte.count - 1, startIndex + frame));
  return (
    <Img
      src={staticFile(`${matte.dir}/${String(i).padStart(4, '0')}.png`)}
      style={{position: 'absolute', inset: 0, width: '100%', height: '100%', ...style}}
    />
  );
};

/** Personne remplie de blanc, léger halo. */
const SILHOUETTE_FILTER = 'brightness(0) invert(1) drop-shadow(0 0 18px rgba(255,255,255,0.65))';

/** Durée d'un filé (chaque côté de la coupe). */
const whipFrames = (fps: number): number => Math.max(3, Math.round(fps * 0.13));

/**
 * Mouvement de caméra d'une scène, partagé par tous ses calques (vidéo, clones, silhouette, sujet devant le titre)
 * pour qu'ils restent superposés au pixel : micro punch-in (zoom_punch) et filés d'entrée/sortie.
 */
export const useSceneMotion = (
  scene: SingleSceneData,
  durationInFrames: number,
  whipOut: boolean,
): {transform: string; blurPx: number} => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  let scale = scene.zoom_punch
    ? interpolate(frame, [0, 4], [1, 1.05], {
        extrapolateLeft: 'clamp',
        extrapolateRight: 'clamp',
        easing: Easing.out(Easing.cubic),
      })
    : 1;
  // Filé : l'image file vers la gauche en sortie, arrive de la droite en entrée, flou horizontal au maximum à la coupe.
  const w = whipFrames(fps);
  let p = 0;
  let dir = 0;
  if (scene.whip_in && frame < w) {
    p = interpolate(frame, [0, w], [1, 0], {extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic)});
    dir = 1;
  } else if (whipOut && frame >= durationInFrames - w) {
    p = interpolate(frame, [durationInFrames - w, durationInFrames], [0, 1], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
      easing: Easing.in(Easing.cubic),
    });
    dir = -1;
  }
  scale *= 1 + 0.3 * p;
  const shift = dir * p * 0.12 * width;
  return {transform: `translateX(${shift}px) scale(${scale})`, blurPx: p * 0.07 * width};
};

/** Calque plein cadre qui applique le mouvement de la scène (+ flou horizontal SVG pendant un filé). */
export const SceneMotion: React.FC<{
  scene: SingleSceneData;
  durationInFrames: number;
  whipOut: boolean;
  id: string;
  children: React.ReactNode;
}> = ({scene, durationInFrames, whipOut, id, children}) => {
  const {transform, blurPx} = useSceneMotion(scene, durationInFrames, whipOut);
  const blur = blurPx > 0.5;
  return (
    <AbsoluteFill style={{overflow: 'hidden'}}>
      {blur ? (
        <svg width={0} height={0} style={{position: 'absolute'}}>
          <filter id={id} x="-20%" y="0%" width="140%" height="100%" colorInterpolationFilters="sRGB">
            <feGaussianBlur stdDeviation={`${blurPx.toFixed(1)} 0`} edgeMode="duplicate" />
          </filter>
        </svg>
      ) : null}
      <AbsoluteFill style={{transform, transformOrigin: '50% 50%', filter: blur ? `url(#${id})` : undefined}}>
        {children}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/**
 * Plan plein écran : vidéo (+ calque alt pour le clignotement), clones de la personne (plan fixe),
 * silhouette blanche sur 3 images, clics d'obturateur. Le mouvement (punch-in, filés) s'applique à tous les calques.
 */
export const SingleClip: React.FC<{scene: SingleSceneData; durationInFrames: number; whipOut?: boolean}> = ({
  scene,
  durationInFrames,
  whipOut = false,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  // Clignotement : nombre de bascules déjà passées → impair = calque alt visible.
  const passed = (scene.switches ?? []).filter((s) => toFrame(s, fps) <= frame).length;
  const showAlt = Boolean(scene.alt) && passed % 2 === 1;
  const matte = scene.subject_matte;
  return (
    <AbsoluteFill style={{overflow: 'hidden', backgroundColor: '#000'}}>
      <SceneMotion scene={scene} durationInFrames={durationInFrames} whipOut={whipOut}
        id={`whip-${Math.round(scene.start * 1000)}`}>
        <ClipVideo clip={scene.clip} />
        {scene.alt ? (
          <AbsoluteFill style={{opacity: showAlt ? 1 : 0}}>
            <ClipVideo clip={scene.alt} />
          </AbsoluteFill>
        ) : null}
        {(scene.clones ?? []).map((c, i) => {
          if (!c.matte) return null;
          const from = toFrame(c.at, fps);
          return (
            <Sequence key={`clone-${i}`} from={from} durationInFrames={Math.max(1, durationInFrames - from)}
              name={`clone #${i}`}>
              <CloneLayerView matte={c.matte} />
            </Sequence>
          );
        })}
        {matte
          ? (scene.silhouettes ?? []).map((t, i) => {
              const from = toFrame(t, fps);
              return (
                <Sequence key={`sil-${i}`} from={from} durationInFrames={3} name="silhouette">
                  <MatteFrame matte={matte} startIndex={from}
                    style={{filter: SILHOUETTE_FILTER}} />
                </Sequence>
              );
            })
          : null}
      </SceneMotion>
      {(scene.clicks ?? []).map((c, i) => (
        <Sequence key={i} from={toFrame(c, fps)} durationInFrames={Math.max(1, Math.round(fps * 0.3))} layout="none">
          <Audio src={staticFile('media/sfx_click.wav')} volume={0.9} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};

/** Clone : apparition franche sur le temps (fondu de 2 images pour éviter un saut d'exposition). */
const CloneLayerView: React.FC<{matte: MatteRef}> = ({matte}) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 2], [0, 1], {extrapolateRight: 'clamp'});
  return (
    <AbsoluteFill style={{opacity}}>
      <MatteFrame matte={matte} />
    </AbsoluteFill>
  );
};

/** Calque « sujet devant le titre » : la personne détourée, avec le même mouvement que la scène, au-dessus des titres. */
export const SubjectFront: React.FC<{scene: SingleSceneData; durationInFrames: number; whipOut?: boolean}> = ({
  scene,
  durationInFrames,
  whipOut = false,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  if (!scene.subject_matte) return null;
  // Ce calque recouvre la scène : pendant une silhouette, il doit lui aussi être blanc.
  const silhouette = (scene.silhouettes ?? []).some((t) => {
    const f0 = toFrame(t, fps);
    return frame >= f0 && frame < f0 + 3;
  });
  return (
    <SceneMotion scene={scene} durationInFrames={durationInFrames} whipOut={whipOut}
      id={`whip-front-${Math.round(scene.start * 1000)}`}>
      <MatteFrame matte={scene.subject_matte} style={silhouette ? {filter: SILHOUETTE_FILTER} : undefined} />
    </SceneMotion>
  );
};
