import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import type {InsetData} from '../types';
import {unit} from '../types';
import {ClipVideo} from './SingleClip';

/**
 * Fenêtre : un autre plan s'ouvre dans un rectangle par-dessus l'image (même format que le cadre),
 * ouverture élastique depuis son centre, fermeture sèche sur les 2 dernières images.
 */
export const InsetWindow: React.FC<{overlay: InsetData; durationInFrames: number}> = ({overlay, durationInFrames}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const u = unit(width, height);
  const w = overlay.width * width;
  const h = overlay.width * height;
  const left = Math.min(Math.max(overlay.x * width - w / 2, 0), width - w);
  const top = Math.min(Math.max(overlay.y * height - h / 2, 0), height - h);
  const open = spring({frame, fps, config: {damping: 13, stiffness: 260, mass: 0.6}});
  const close = interpolate(frame, [durationInFrames - 2, durationInFrames], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const scale = (0.55 + 0.45 * open) * (0.9 + 0.1 * close);
  const opacity = Math.min(1, frame / 2 + 0.34) * close;
  return (
    <AbsoluteFill style={{pointerEvents: 'none'}}>
      <div
        style={{
          position: 'absolute',
          left,
          top,
          width: w,
          height: h,
          overflow: 'hidden',
          transform: `scale(${scale})`,
          transformOrigin: '50% 50%',
          opacity,
          border: `${Math.max(2, Math.round(3 * u))}px solid rgba(255,255,255,0.95)`,
          boxShadow: `0 ${12 * u}px ${40 * u}px rgba(0,0,0,0.55)`,
          backgroundColor: '#000',
        }}
      >
        <ClipVideo clip={overlay.clip} />
      </div>
    </AbsoluteFill>
  );
};
