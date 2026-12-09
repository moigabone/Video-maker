import React, {useLayoutEffect, useRef} from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {VHS_FRAG} from './vhs';

const VERT = 'attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}';

type GLState = {
  gl: WebGLRenderingContext;
  scene: WebGLProgram;
  vhs: WebGLProgram;
  fbo: WebGLFramebuffer;
  tex: WebGLTexture;
  sw: number;
  sh: number;
};

const compile = (gl: WebGLRenderingContext, frag: string): WebGLProgram => {
  const sh = (type: number, src: string) => {
    const s = gl.createShader(type)!;
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(`Shader : ${gl.getShaderInfoLog(s)}`);
    return s;
  };
  const p = gl.createProgram()!;
  gl.attachShader(p, sh(gl.VERTEX_SHADER, VERT));
  gl.attachShader(p, sh(gl.FRAGMENT_SHADER, frag));
  gl.bindAttribLocation(p, 0, 'a');
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(`Link : ${gl.getProgramInfoLog(p)}`);
  return p;
};

/**
 * Scène plein cadre dessinée par un fragment shader (uniformes R, T), rendue en basse définition
 * (`scale`) puis agrandie par la passe VHS : le flou d'agrandissement fait partie du look cassette.
 * Le temps vient de la frame Remotion (t0 + frame / fps) : rendu déterministe, aucune saccade.
 */
export const ShaderScene: React.FC<{frag: string; t0?: number; scale?: number; vhs?: number}> = ({
  frag,
  t0 = 12,
  scale = 0.6,
  vhs = 1,
}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const canvas = useRef<HTMLCanvasElement>(null);
  const state = useRef<GLState | null>(null);

  useLayoutEffect(() => {
    if (!state.current) {
      const gl = canvas.current!.getContext('webgl', {preserveDrawingBuffer: true, antialias: false});
      if (!gl) throw new Error('WebGL indisponible : lancer le rendu avec --gl=angle');
      const sw = Math.round(width * scale);
      const sh = Math.round(height * scale);
      const tex = gl.createTexture()!;
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, sw, sh, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      const fbo = gl.createFramebuffer()!;
      gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
      state.current = {gl, scene: compile(gl, frag), vhs: compile(gl, VHS_FRAG), fbo, tex, sw, sh};
    }
    const {gl, scene, vhs: post, fbo, tex, sw, sh} = state.current;
    const t = t0 + frame / fps;

    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.viewport(0, 0, sw, sh);
    gl.useProgram(scene);
    gl.uniform2f(gl.getUniformLocation(scene, 'R'), sw, sh);
    gl.uniform1f(gl.getUniformLocation(scene, 'T'), t);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, width, height);
    gl.useProgram(post);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.uniform1i(gl.getUniformLocation(post, 'S'), 0);
    gl.uniform2f(gl.getUniformLocation(post, 'R'), width, height);
    gl.uniform1f(gl.getUniformLocation(post, 'T'), t);
    gl.uniform1f(gl.getUniformLocation(post, 'A'), vhs);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.finish();
  }, [frame, fps, width, height, frag, t0, scale, vhs]);

  return <canvas ref={canvas} width={width} height={height} style={{position: 'absolute', inset: 0, width: '100%', height: '100%'}} />;
};
