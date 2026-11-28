// Dalila 3D signing avatar — from the "dalila-lsf-chatbot-integration" kit
// (articulated 3D hands: manual alphabet A-Z and a few whole-word signs).
// Changes for the AFI site are marked [AFI integration]. The kit's own
// text-to-sign function (textToSignSequence) is NOT used by the site: it drops
// numbers and names and merges different words into one sign. The site builds
// its sequences in lsfSigns.js instead.
import * as THREE from 'three';

const BUST_VERTEX_SHADER = /* glsl */ `
  varying vec2 vUv;
  varying vec3 vNormalView;
  varying float vHeadWeight;

  uniform float uYaw;
  uniform float uPitch;
  uniform float uRoll;
  uniform float uBreath;

  mat3 rotY(float a) {
    float c = cos(a), s = sin(a);
    return mat3(c, 0.0, s, 0.0, 1.0, 0.0, -s, 0.0, c);
  }
  mat3 rotX(float a) {
    float c = cos(a), s = sin(a);
    return mat3(1.0, 0.0, 0.0, 0.0, c, -s, 0.0, s, c);
  }
  mat3 rotZ(float a) {
    float c = cos(a), s = sin(a);
    return mat3(c, -s, 0.0, s, c, 0.0, 0.0, 0.0, 1.0);
  }

  void main() {
    vUv = uv;
    vec3 pos = position;

    vec2 faceCenter = vec2(0.0, 0.34);
    vec2 d = (pos.xy - faceCenter) / vec2(0.46, 0.50);
    float r2 = dot(d, d);
    float dome = max(0.0, 1.0 - r2);
    float noseBridge = exp(-dot((pos.xy - vec2(0.0, 0.27)) / vec2(0.09, 0.14), (pos.xy - vec2(0.0, 0.27)) / vec2(0.09, 0.14))) * 0.065;
    float hairVolume = exp(-dot((pos.xy - vec2(0.0, 0.38)) / vec2(0.68, 0.62), (pos.xy - vec2(0.0, 0.38)) / vec2(0.68, 0.62))) * 0.075;
    float bustDome = exp(-dot((pos.xy - vec2(0.0, -0.42)) / vec2(0.75, 0.45), (pos.xy - vec2(0.0, -0.42)) / vec2(0.75, 0.45))) * 0.06;
    pos.z += dome * 0.20 + noseBridge + hairVolume + bustDome;

    vec3 baseNormal = normalize(vec3(-d.x * 0.40 * dome, -d.y * 0.34 * dome, 1.0));

    float headWeight = smoothstep(0.41, 0.59, uv.y);
    vHeadWeight = headWeight;

    vec3 pivot = vec3(0.0, -0.02, 0.02);
    mat3 headRot = rotZ(uRoll * headWeight) * rotY(uYaw * headWeight) * rotX(uPitch * headWeight);

    vec3 rel = pos - pivot;
    rel = headRot * rel;
    pos = pivot + rel;
    pos.y += uBreath * (0.28 + 0.72 * headWeight);

    vNormalView = normalize(normalMatrix * (headRot * baseNormal));
    gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
  }
`;

const BUST_FRAGMENT_SHADER = /* glsl */ `
  precision highp float;

  varying vec2 vUv;
  varying vec3 vNormalView;
  varying float vHeadWeight;

  uniform sampler2D uTexIdle;
  uniform sampler2D uTexListening;
  uniform sampler2D uTexThinking;
  uniform sampler2D uTexSpeaking;

  uniform float uWIdle;
  uniform float uWListening;
  uniform float uWThinking;
  uniform float uWSpeaking;

  uniform float uBlink;
  uniform float uGlow;
  uniform float uYaw;
  uniform float uPitch;
  uniform vec3 uGlowColor;

  const vec2 LEFT_EYE  = vec2(0.4355, 0.7061);
  const vec2 RIGHT_EYE = vec2(0.5664, 0.7061);

  float eyeBlinkMask(vec2 uv, vec2 center, float blink) {
    if (blink <= 0.005) return 0.0;
    vec2 p = (uv - center) / vec2(0.044, 0.026);
    float dist = dot(p, p);
    if (dist > 1.15) return 0.0;

    float lidLine = mix(0.86, -0.80, blink);
    float mask = smoothstep(lidLine - 0.18, lidLine + 0.08, p.y);
    float radialClip = 1.0 - smoothstep(0.74, 1.04, dist);
    return mask * radialClip;
  }

  float lashLineMask(vec2 uv, vec2 center, float blink) {
    if (blink <= 0.05) return 0.0;
    vec2 p = (uv - center) / vec2(0.044, 0.026);
    if (dot(p, p) > 1.02) return 0.0;
    float lidLine = mix(0.86, -0.80, blink);
    float d = abs(p.y - lidLine);
    return (1.0 - smoothstep(0.04, 0.17, d)) * smoothstep(0.0, 0.35, blink);
  }

  void main() {
    vec4 tIdle = texture2D(uTexIdle, vUv);
    if (tIdle.a < 0.015) discard;

    vec3 color = tIdle.rgb * uWIdle;
    if (uWListening > 0.001) color += texture2D(uTexListening, vUv).rgb * uWListening;
    if (uWThinking  > 0.001) color += texture2D(uTexThinking,  vUv).rgb * uWThinking;
    if (uWSpeaking  > 0.001) color += texture2D(uTexSpeaking,  vUv).rgb * uWSpeaking;

    float bL = eyeBlinkMask(vUv, LEFT_EYE, uBlink);
    float bR = eyeBlinkMask(vUv, RIGHT_EYE, uBlink);
    float blinkMask = max(bL, bR);
    if (blinkMask > 0.001) {
      float shade = 0.89 + 0.11 * sin(vUv.x * 24.0);
      vec3 eyelidColor = vec3(0.92, 0.72, 0.59) * shade;
      color = mix(color, eyelidColor, blinkMask * 0.96);

      float lash = max(
        lashLineMask(vUv, LEFT_EYE, uBlink),
        lashLineMask(vUv, RIGHT_EYE, uBlink)
      );
      color = mix(color, vec3(0.12, 0.07, 0.06), lash * 0.88);
    }

    vec3 lightDir = normalize(vec3(0.35, 0.55, 0.85));
    float ndl = dot(normalize(vNormalView), lightDir);
    float wrapLight = clamp(0.93 + 0.10 * ndl, 0.86, 1.05);
    color *= wrapLight;

    vec2 gL = (vUv - LEFT_EYE) / vec2(0.062, 0.055);
    vec2 gR = (vUv - RIGHT_EYE) / vec2(0.062, 0.055);
    float inGlass = max(1.0 - smoothstep(0.76, 0.94, dot(gL, gL)), 1.0 - smoothstep(0.76, 0.94, dot(gR, gR)));
    if (inGlass > 0.01) {
      vec2 glintCoord = (dot(gL, gL) < dot(gR, gR)) ? gL : gR;
      float sweep = glintCoord.x * 0.7 + glintCoord.y * 0.55 - uYaw * 2.4 + uPitch * 1.6;
      float glint = exp(-pow((sweep + 0.35) * 4.5, 2.0)) * 0.085;
      color += vec3(0.95, 0.98, 1.0) * glint * inGlass;
    }

    if (uGlow > 0.001) {
      float rim = pow(clamp(1.0 - vNormalView.z, 0.0, 1.0), 2.2);
      color += uGlowColor * rim * uGlow * 0.24 * vHeadWeight;
    }

    gl_FragColor = vec4(color, tIdle.a);
    // [AFI integration] sRGB textures: convert back for the screen (else too dark).
    #include <colorspace_fragment>
  }
`;

// ---------------------------------------------------------------------------
// SGB-FSS Manual Alphabet A-Z & LSF Word Poses
// ---------------------------------------------------------------------------
const DEFAULT_FINGERS = {
  t: [0.14, 0.12, 0.08, -0.35, 0.35],
  i: [0.14, 0.16, 0.10, 0.04],
  m: [0.18, 0.20, 0.12, 0.00],
  r: [0.22, 0.24, 0.14, -0.02],
  p: [0.26, 0.28, 0.16, -0.04],
};

function makePose(overrides = {}) {
  return {
    t: overrides.t || [0.68, 0.55, 0.40, -0.78, 0.45],
    i: overrides.i || [1.45, 1.55, 0.95, 0.0],
    m: overrides.m || [1.48, 1.58, 0.95, 0.0],
    r: overrides.r || [1.50, 1.58, 0.95, 0.0],
    p: overrides.p || [1.52, 1.58, 0.95, 0.0],
  };
}

export const SGB_ALPHABET = {
  A: {
    rot: [0.05, -0.10, 0.0],
    pose: makePose({ t: [0.10, 0.08, 0.04, -0.18, 0.20] }),
  },
  B: {
    rot: [0.0, -0.08, 0.0],
    pose: makePose({
      t: [0.58, 0.55, 0.45, -1.05, 0.55],
      i: [0.02, 0.02, 0.02, 0.0],
      m: [0.02, 0.02, 0.02, 0.0],
      r: [0.02, 0.02, 0.02, 0.0],
      p: [0.02, 0.02, 0.02, 0.0],
    }),
  },
  C: {
    rot: [0.05, -1.25, 0.0],
    pose: makePose({
      t: [0.35, 0.42, 0.30, -0.24, 0.72],
      i: [0.55, 0.75, 0.52, 0.0],
      m: [0.55, 0.75, 0.52, 0.0],
      r: [0.58, 0.75, 0.52, 0.0],
      p: [0.60, 0.75, 0.52, 0.0],
    }),
  },
  D: {
    rot: [0.02, -0.18, 0.0],
    pose: makePose({
      t: [0.52, 0.48, 0.35, -0.78, 0.55],
      i: [0.02, 0.02, 0.02, 0.0],
      m: [0.85, 0.98, 0.65, 0.0],
      r: [0.90, 1.02, 0.68, 0.0],
      p: [0.95, 1.05, 0.70, 0.0],
    }),
  },
  E: {
    rot: [0.10, -0.08, 0.0],
    pose: makePose({
      t: [0.65, 0.62, 0.50, -0.95, 0.55],
      i: [0.82, 1.48, 0.95, 0.0],
      m: [0.85, 1.50, 0.95, 0.0],
      r: [0.88, 1.50, 0.95, 0.0],
      p: [0.92, 1.50, 0.95, 0.0],
    }),
  },
  F: {
    rot: [0.02, -0.10, 0.0],
    pose: makePose({
      t: [0.48, 0.48, 0.35, -0.72, 0.55],
      i: [0.92, 0.96, 0.62, 0.04],
      m: [0.02, 0.02, 0.02, 0.14],
      r: [0.02, 0.02, 0.02, -0.02],
      p: [0.02, 0.02, 0.02, -0.16],
    }),
  },
  G: {
    rot: [0.14, 3.05, 1.48],
    pose: makePose({
      t: [0.22, 0.18, 0.12, -0.45, 0.45],
      i: [0.04, 0.03, 0.02, 0.0],
    }),
  },
  H: {
    rot: [0.14, 3.05, 1.48],
    pose: makePose({
      t: [0.62, 0.55, 0.45, -0.82, 0.5],
      i: [0.03, 0.02, 0.02, 0.0],
      m: [0.04, 0.03, 0.02, 0.0],
    }),
  },
  I: {
    rot: [0.02, -0.08, 0.0],
    pose: makePose({
      t: [0.62, 0.55, 0.45, -0.85, 0.5],
      p: [0.02, 0.02, 0.02, -0.05],
    }),
  },
  J: {
    rot: [0.05, -0.08, 0.0],
    pose: makePose({
      t: [0.62, 0.55, 0.45, -0.85, 0.5],
      p: [0.02, 0.02, 0.02, -0.05],
    }),
    motion: [
      { dPos: [0.0, 0.0, 0.0], dRot: [0.0, 0.0, 0.0] },
      { dPos: [0.02, -0.11, 0.04], dRot: [0.35, 0.25, -0.35] },
      { dPos: [0.10, -0.06, 0.02], dRot: [0.20, 0.40, -0.55] },
    ],
  },
  K: {
    rot: [0.05, -0.22, 0.0],
    pose: makePose({
      t: [0.22, 0.15, 0.10, -0.52, 0.42],
      i: [0.02, 0.02, 0.02, 0.08],
      m: [0.58, 0.06, 0.04, -0.14],
    }),
  },
  L: {
    rot: [0.0, -0.08, 0.0],
    pose: makePose({
      t: [0.02, 0.02, 0.02, 0.68, 0.15],
      i: [0.02, 0.02, 0.02, 0.0],
    }),
  },
  M: {
    rot: [2.32, -0.08, 0.0],
    pose: makePose({
      t: [0.75, 0.62, 0.50, -0.95, 0.5],
      i: [0.42, 0.10, 0.08, 0.0],
      m: [0.42, 0.10, 0.08, 0.0],
      r: [0.42, 0.10, 0.08, 0.0],
      p: [1.52, 1.55, 0.90, 0.0],
    }),
  },
  N: {
    rot: [2.32, -0.08, 0.0],
    pose: makePose({
      t: [0.75, 0.62, 0.50, -0.95, 0.5],
      i: [0.42, 0.10, 0.08, 0.0],
      m: [0.42, 0.10, 0.08, 0.0],
      r: [1.50, 1.55, 0.90, 0.0],
      p: [1.52, 1.55, 0.90, 0.0],
    }),
  },
  O: {
    rot: [0.05, -0.95, 0.0],
    pose: makePose({
      t: [0.42, 0.48, 0.38, -0.42, 0.65],
      i: [0.65, 0.78, 0.58, 0.0],
      m: [0.68, 0.80, 0.60, 0.0],
      r: [0.70, 0.82, 0.60, 0.0],
      p: [0.72, 0.82, 0.60, 0.0],
    }),
  },
  P: {
    rot: [1.28, -0.65, -0.28],
    pose: makePose({
      t: [0.22, 0.15, 0.10, -0.52, 0.42],
      i: [0.04, 0.03, 0.02, 0.06],
      m: [0.62, 0.08, 0.05, -0.14],
    }),
  },
  Q: {
    rot: [0.45, 2.95, 2.15],
    pose: makePose({
      t: [0.25, 0.20, 0.15, -0.45, 0.45],
      i: [0.06, 0.04, 0.02, 0.0],
    }),
  },
  R: {
    rot: [0.02, -0.10, 0.0],
    pose: makePose({
      t: [0.64, 0.55, 0.45, -0.82, 0.5],
      i: [0.10, 0.05, 0.04, -0.22],
      m: [0.02, 0.04, 0.04, 0.22],
    }),
  },
  S: {
    rot: [0.05, -0.08, 0.0],
    pose: makePose({ t: [0.72, 0.58, 0.42, -1.02, 0.55] }),
  },
  T: {
    rot: [0.10, -0.42, 0.0],
    pose: makePose({
      t: [0.42, 0.35, 0.25, -0.62, 0.45],
      i: [0.28, 0.12, 0.06, -1.18],
    }),
  },
  U: {
    rot: [0.0, -0.08, 0.0],
    pose: makePose({
      t: [0.62, 0.55, 0.45, -0.82, 0.5],
      i: [0.02, 0.02, 0.02, -0.02],
      m: [0.02, 0.02, 0.02, 0.02],
    }),
  },
  V: {
    rot: [0.0, -0.08, 0.0],
    pose: makePose({
      t: [0.62, 0.55, 0.45, -0.82, 0.5],
      i: [0.02, 0.02, 0.02, 0.22],
      m: [0.02, 0.02, 0.02, -0.22],
    }),
  },
  W: {
    rot: [0.0, -0.08, 0.0],
    pose: makePose({
      t: [0.65, 0.55, 0.45, -0.92, 0.5],
      i: [0.02, 0.02, 0.02, 0.24],
      m: [0.02, 0.02, 0.02, 0.0],
      r: [0.02, 0.02, 0.02, -0.24],
    }),
  },
  X: {
    rot: [0.04, -0.32, 0.0],
    pose: makePose({
      t: [0.62, 0.55, 0.45, -0.82, 0.5],
      i: [0.18, 1.32, 1.22, 0.0],
    }),
  },
  Y: {
    rot: [0.02, -0.08, 0.0],
    pose: makePose({
      t: [0.04, 0.02, 0.02, 0.58, 0.18],
      p: [0.04, 0.02, 0.02, -0.44],
    }),
  },
  Z: {
    rot: [0.02, -0.08, 0.0],
    pose: makePose({
      t: [0.62, 0.55, 0.45, -0.82, 0.5],
      i: [0.05, 0.02, 0.02, 0.0],
    }),
    motion: [
      { dPos: [-0.07, 0.06, 0.0], dRot: [0.0, 0.0, 0.10] },
      { dPos: [0.08, 0.06, 0.02], dRot: [0.0, 0.0, -0.10] },
      { dPos: [-0.07, -0.06, 0.04], dRot: [0.15, 0.0, 0.12] },
      { dPos: [0.09, -0.06, 0.02], dRot: [0.10, 0.0, -0.12] },
    ],
  },
};

// [AFI integration] exported so the site can build number signs with the same hands.
export { makePose, DEFAULT_FINGERS };
export const OPEN_PALM = makePose({
  t: [0.05, 0.03, 0.02, 0.42, 0.25],
  i: [0.02, 0.02, 0.02, 0.18],
  m: [0.02, 0.02, 0.02, 0.04],
  r: [0.02, 0.02, 0.02, -0.08],
  p: [0.02, 0.02, 0.02, -0.22],
});

const FLAT_B = SGB_ALPHABET.B.pose;
const POINT_D = SGB_ALPHABET.D.pose;
const FIST_S = SGB_ALPHABET.S.pose;
const FIST_A = SGB_ALPHABET.A.pose;
const CLAW_E = SGB_ALPHABET.E.pose;
const O_SHAPE = SGB_ALPHABET.O.pose;
const PINCH_F = SGB_ALPHABET.F.pose;

export const REST_R = { pos: [-0.46, -0.86, 0.04], rot: [0.20, 0.25, 0.08], pose: DEFAULT_FINGERS };
export const REST_L = { pos: [0.46, -0.86, 0.04], rot: [0.20, -0.25, -0.08], pose: DEFAULT_FINGERS };

export const SIGN_GLOSSES = {
  BONJOUR: {
    label: 'BONJOUR (LSF)',
    frames: [
      { dur: 400, r: { pos: [-0.06, 0.08, 0.42], rot: [0.15, 3.05, 0.10], pose: FLAT_B }, l: REST_L, head: [0.0, 0.03, 0.0] },
      { dur: 520, r: { pos: [-0.15, -0.06, 0.58], rot: [-0.95, 3.05, 0.05], pose: FLAT_B }, l: REST_L, head: [0.0, -0.06, 0.02] },
    ],
  },
  BIENVENUE: {
    label: 'BIENVENUE (LSF)',
    frames: [
      { dur: 440, r: { pos: [-0.30, -0.18, 0.56], rot: [-1.42, 2.85, 0.18], pose: OPEN_PALM }, l: { pos: [0.30, -0.18, 0.56], rot: [-1.42, -2.85, -0.18], pose: OPEN_PALM }, head: [0.0, 0.04, 0.0] },
      { dur: 520, r: { pos: [-0.15, -0.22, 0.34], rot: [-1.35, 2.35, 0.32], pose: FLAT_B }, l: { pos: [0.15, -0.22, 0.34], rot: [-1.35, -2.35, -0.32], pose: FLAT_B }, head: [0.0, -0.05, 0.02] },
    ],
  },
  JE: {
    label: 'JE / MOI (LSF)',
    frames: [
      { dur: 460, r: { pos: [-0.04, -0.22, 0.32], rot: [0.25, 2.65, 1.15], pose: POINT_D }, l: REST_L, head: [0.0, 0.02, 0.0] },
      { dur: 280, r: { pos: [-0.05, -0.22, 0.29], rot: [0.25, 2.65, 1.15], pose: POINT_D }, l: REST_L, head: [0.0, -0.02, 0.0] },
    ],
  },
  VOUS: {
    label: 'VOUS (LSF)',
    frames: [
      { dur: 480, r: { pos: [-0.14, -0.10, 0.58], rot: [1.28, 0.0, 0.0], pose: POINT_D }, l: REST_L, head: [0.0, 0.02, 0.0] },
    ],
  },
  OUI: {
    label: 'OUI (LSF)',
    frames: [
      { dur: 260, r: { pos: [-0.22, 0.04, 0.50], rot: [-0.1, -0.1, 0.0], pose: FIST_S }, l: REST_L, head: [0.0, 0.04, 0.0] },
      { dur: 260, r: { pos: [-0.22, 0.00, 0.52], rot: [0.68, -0.1, 0.0], pose: FIST_S }, l: REST_L, head: [0.0, -0.07, 0.0] },
      { dur: 260, r: { pos: [-0.22, 0.04, 0.50], rot: [-0.1, -0.1, 0.0], pose: FIST_S }, l: REST_L, head: [0.0, 0.03, 0.0] },
      { dur: 280, r: { pos: [-0.22, 0.00, 0.52], rot: [0.68, -0.1, 0.0], pose: FIST_S }, l: REST_L, head: [0.0, -0.07, 0.0] },
    ],
  },
  NON: {
    label: 'NON (LSF)',
    frames: [
      { dur: 260, r: { pos: [-0.22, 0.04, 0.52], rot: [0.0, -0.15, -0.28], pose: POINT_D }, l: REST_L, head: [-0.12, 0.0, 0.0] },
      { dur: 260, r: { pos: [-0.18, 0.04, 0.52], rot: [0.0, -0.15, 0.28], pose: POINT_D }, l: REST_L, head: [0.12, 0.0, 0.0] },
      { dur: 260, r: { pos: [-0.22, 0.04, 0.52], rot: [0.0, -0.15, -0.28], pose: POINT_D }, l: REST_L, head: [-0.10, 0.0, 0.0] },
    ],
  },
  MERCI: {
    label: 'MERCI (LSF)',
    frames: [
      { dur: 400, r: { pos: [-0.04, 0.08, 0.42], rot: [0.15, 3.05, 0.08], pose: FLAT_B }, l: REST_L, head: [0.0, 0.03, 0.0] },
      { dur: 520, r: { pos: [-0.08, -0.06, 0.62], rot: [-1.1, 3.05, 0.04], pose: FLAT_B }, l: REST_L, head: [0.0, -0.08, 0.0] },
    ],
  },
  AIDE: {
    label: 'AIDE / SUBVENTION (LSF)',
    frames: [
      { dur: 420, r: { pos: [-0.04, -0.20, 0.48], rot: [0.1, 1.25, 0.0], pose: FIST_A }, l: { pos: [0.04, -0.30, 0.48], rot: [-1.45, 3.05, 0.0], pose: FLAT_B }, head: [0.02, -0.02, 0.0] },
      { dur: 520, r: { pos: [-0.04, -0.04, 0.52], rot: [0.1, 1.25, 0.0], pose: FIST_A }, l: { pos: [0.04, -0.14, 0.52], rot: [-1.45, 3.05, 0.0], pose: FLAT_B }, head: [0.0, 0.05, 0.02] },
    ],
  },
  TERRAIN: {
    label: 'TERRAIN / ZONE (LSF)',
    frames: [
      { dur: 400, r: { pos: [-0.10, -0.24, 0.50], rot: [1.45, 0.05, 0.0], pose: FLAT_B }, l: { pos: [0.10, -0.24, 0.50], rot: [1.45, -0.05, 0.0], pose: FLAT_B }, head: [0.0, -0.04, 0.0] },
      { dur: 540, r: { pos: [-0.34, -0.25, 0.46], rot: [1.45, 0.15, 0.05], pose: OPEN_PALM }, l: { pos: [0.34, -0.25, 0.46], rot: [1.45, -0.15, -0.05], pose: OPEN_PALM }, head: [0.04, -0.03, 0.02] },
    ],
  },
  TRAVAIL: {
    label: 'TRAVAIL / INDUSTRIE (LSF)',
    frames: [
      { dur: 280, r: { pos: [-0.02, -0.14, 0.48], rot: [1.35, 0.35, 0.0], pose: FIST_S }, l: { pos: [0.06, -0.24, 0.48], rot: [1.35, -0.35, 0.0], pose: FIST_S }, head: [0.02, -0.02, 0.0] },
      { dur: 260, r: { pos: [-0.01, -0.20, 0.48], rot: [1.35, 0.35, 0.0], pose: FIST_S }, l: { pos: [0.06, -0.24, 0.48], rot: [1.35, -0.35, 0.0], pose: FIST_S }, head: [0.0, -0.04, 0.0] },
      { dur: 260, r: { pos: [-0.02, -0.13, 0.48], rot: [1.35, 0.35, 0.0], pose: FIST_S }, l: { pos: [0.06, -0.24, 0.48], rot: [1.35, -0.35, 0.0], pose: FIST_S }, head: [0.02, -0.02, 0.0] },
      { dur: 260, r: { pos: [-0.01, -0.20, 0.48], rot: [1.35, 0.35, 0.0], pose: FIST_S }, l: { pos: [0.06, -0.24, 0.48], rot: [1.35, -0.35, 0.0], pose: FIST_S }, head: [0.0, -0.04, 0.0] },
    ],
  },
  PRIX: {
    label: 'PRIX / TARIF (LSF)',
    frames: [
      { dur: 320, r: { pos: [-0.04, -0.12, 0.48], rot: [0.85, 0.4, 0.1], pose: PINCH_F }, l: { pos: [0.08, -0.26, 0.48], rot: [-1.42, 2.85, 0.0], pose: FLAT_B }, head: [0.03, -0.02, 0.0] },
      { dur: 320, r: { pos: [-0.02, -0.20, 0.48], rot: [1.05, 0.4, 0.1], pose: O_SHAPE }, l: { pos: [0.08, -0.26, 0.48], rot: [-1.42, 2.85, 0.0], pose: FLAT_B }, head: [0.0, -0.04, 0.0] },
    ],
  },
  DOSSIER: {
    label: 'DOSSIER / ÉCRIRE (LSF)',
    frames: [
      { dur: 340, r: { pos: [0.00, -0.18, 0.50], rot: [1.15, 0.45, 0.25], pose: PINCH_F }, l: { pos: [0.08, -0.25, 0.46], rot: [-1.2, 2.75, -0.25], pose: FLAT_B }, head: [0.02, -0.05, 0.02] },
      { dur: 360, r: { pos: [0.09, -0.22, 0.49], rot: [1.15, 0.45, 0.25], pose: PINCH_F }, l: { pos: [0.08, -0.25, 0.46], rot: [-1.2, 2.75, -0.25], pose: FLAT_B }, head: [-0.02, -0.05, 0.0] },
    ],
  },
  COMPRENDRE: {
    label: 'COMPRENDRE (LSF)',
    frames: [
      { dur: 400, r: { pos: [-0.24, 0.24, 0.44], rot: [0.15, 1.45, 0.15], pose: CLAW_E }, l: REST_L, head: [0.04, 0.03, 0.02] },
      { dur: 460, r: { pos: [-0.20, 0.26, 0.38], rot: [0.15, 1.65, 0.1], pose: FIST_S }, l: REST_L, head: [0.0, -0.04, 0.02] },
    ],
  },
  QUESTION: {
    label: 'QUESTION / ? (LSF)',
    frames: [
      { dur: 320, r: { pos: [-0.22, 0.10, 0.52], rot: [0.1, -0.1, -0.25], pose: POINT_D }, l: REST_L, head: [0.06, 0.05, 0.05] },
      { dur: 320, r: { pos: [-0.16, 0.00, 0.52], rot: [0.1, -0.1, 0.18], pose: POINT_D }, l: REST_L, head: [0.07, 0.05, 0.05] },
      { dur: 300, r: { pos: [-0.20, -0.10, 0.54], rot: [0.15, -0.1, 0.0], pose: POINT_D }, l: REST_L, head: [0.08, 0.06, 0.06] },
    ],
  },
  DISPONIBLE: {
    label: 'DISPONIBLE / OFFRIR (LSF)',
    frames: [
      { dur: 420, r: { pos: [-0.20, -0.20, 0.44], rot: [-1.38, 2.95, 0.1], pose: OPEN_PALM }, l: { pos: [0.20, -0.20, 0.44], rot: [-1.38, -2.95, -0.1], pose: OPEN_PALM }, head: [0.0, 0.02, 0.0] },
      { dur: 480, r: { pos: [-0.24, -0.22, 0.58], rot: [-1.42, 3.05, 0.05], pose: FLAT_B }, l: { pos: [0.24, -0.22, 0.58], rot: [-1.42, -3.05, -0.05], pose: FLAT_B }, head: [0.0, -0.04, 0.02] },
    ],
  },
};

const WORD_TO_GLOSS = [
  { re: /^(bonjour|salut|mar7be|marhba|slm|salam|ahla)$/i, gloss: 'BONJOUR' },
  { re: /^(bienvenue)$/i, gloss: 'BIENVENUE' },
  { re: /^(je|moi|dalila|suis)$/i, gloss: 'JE' },
  { re: /^(vous|votre|vos|tu|ton)$/i, gloss: 'VOUS' },
  { re: /^(oui|bien|exact|daccord)$/i, gloss: 'OUI' },
  { re: /^(non|pas|jamais)$/i, gloss: 'NON' },
  { re: /^(merci)$/i, gloss: 'MERCI' },
  { re: /^(subvention|subventions|aide|aides|avantage|avantages|prime|primes|etat|état|apii|tia|fipa)$/i, gloss: 'AIDE' },
  { re: /^(terrain|terrains|zone|zones|lot|lots|parcelle|parcelles|superficie|surface|gouvernorat|gouvernorats|tunisie)$/i, gloss: 'TERRAIN' },
  { re: /^(industriel|industrielle|industriels|industrielles|projet|projets|activit[eé]|usine|travail)$/i, gloss: 'TRAVAIL' },
  { re: /^(prix|tarif|tarifs|co[uû]t|m2|m²|chiffre)$/i, gloss: 'PRIX' },
  { re: /^(dossier|document|documents|fiche|demande|d[eé]claration|d[eé]marches|proc[eé]dure|statut|carte)$/i, gloss: 'DOSSIER' },
  { re: /^(comprend|comprendre|analyse|analys[eé]|recu|re[cç]u)$/i, gloss: 'COMPRENDRE' },
  { re: /^(quel|quels|quelle|quelles|comment|pouvez|voulez|question|questions|\?)$/i, gloss: 'QUESTION' },
  { re: /^(disponible|disponibles|disponibilit[eé]|viabilis[eé]s|pr[eê]t|pr[eê]te|propose|couvre|offres?)$/i, gloss: 'DISPONIBLE' },
];

export function buildFingerspellGloss(word) {
  const letters = (word || '').toUpperCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^A-Z]/g, '');
  if (!letters) return null;
  const frames = [];
  for (let i = 0; i < letters.length; i++) {
    const ch = letters[i];
    const spec = SGB_ALPHABET[ch] || SGB_ALPHABET.A;
    const basePos = [-0.24 - (i % 2) * 0.012, 0.02, 0.56];

    if (spec.motion) {
      for (const step of spec.motion) {
        frames.push({
          dur: 280,
          letter: ch,
          r: {
            pos: [basePos[0] + step.dPos[0], basePos[1] + step.dPos[1], basePos[2] + step.dPos[2]],
            rot: [spec.rot[0] + step.dRot[0], spec.rot[1] + step.dRot[1], spec.rot[2] + step.dRot[2]],
            pose: spec.pose,
          },
          l: REST_L,
          head: [0.02, 0.01, 0.02],
        });
      }
    } else {
      frames.push({
        dur: 480,
        letter: ch,
        r: { pos: basePos, rot: spec.rot, pose: spec.pose },
        l: REST_L,
        head: [0.015 * (i % 2 ? 1 : -1), 0.01, 0.015],
      });
    }
  }
  return {
    label: `Épeler : ${letters.split('').join('-')}`,
    frames,
  };
}

export function textToSignSequence(text) {
  const tokens = (text || '')
    .replace(/([?.!])/g, ' $1 ')
    .split(/[\s,;:'"«»()]+/)
    .filter(Boolean);

  const sequence = [];
  let lastGloss = '';

  for (const raw of tokens) {
    const upper = raw.toUpperCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^A-Z]/g, '');

    let matched = null;
    for (const rule of WORD_TO_GLOSS) {
      if (rule.re.test(raw)) {
        matched = rule.gloss;
        break;
      }
    }

    if (matched && matched !== lastGloss && SIGN_GLOSSES[matched]) {
      sequence.push(SIGN_GLOSSES[matched]);
      lastGloss = matched;
    } else if (upper.length >= 2 && upper.length <= 7 && (upper === 'AFI' || upper === 'SFAX' || upper === 'BIZERTE' || upper === 'APII' || upper === 'TIA' || upper === 'FIPA' || sequence.length < 2)) {
      const spelled = buildFingerspellGloss(upper);
      if (spelled) {
        sequence.push(spelled);
        lastGloss = spelled.label;
      }
    }
  }

  if (sequence.length === 0) {
    const clean = (text || '').trim();
    const spelled = buildFingerspellGloss(clean.slice(0, 8));
    return spelled ? [spelled] : [SIGN_GLOSSES.BONJOUR];
  }

  return sequence;
}

// ---------------------------------------------------------------------------
// Pixar Soft-Matte Subsurface Skin & Velvet Blazer Shaders
// Sampled directly from Dalila's image:
//   Skin lit #fbc49e, mid #f4a37e, warm shadow #ca7956
//   Blazer cobalt #24479b, mid #1e3983, fold shadow #122456
// ---------------------------------------------------------------------------
// [AFI integration] skin with depth: shadows keep their shape (warm, like skin
// lit through), a soft dark contour separates the fingers from each other and
// from the face, nails are satin and catch the light.
function createPixarSkinMaterial() {
  const mat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    vertexColors: true,
    roughness: 0.62,
    metalness: 0.0,
  });

  mat.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nattribute float aNail;\nvarying float vNail;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvNail = aNail;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying float vNail;')
      .replace(
        '#include <roughnessmap_fragment>',
        '#include <roughnessmap_fragment>\nroughnessFactor = mix(roughnessFactor, 0.26, clamp(vNail, 0.0, 1.0));'
      )
      .replace(
        '#include <dithering_fragment>',
        `
      // Warm subsurface glow in the shadows (instead of flattening them).
      float lum = dot(gl_FragColor.rgb, vec3(0.299, 0.587, 0.114));
      float shadowMask = 1.0 - smoothstep(0.12, 0.55, lum);
      gl_FragColor.rgb += vec3(0.80, 0.36, 0.24) * shadowMask * 0.12;

      // Soft contour: edges turning away from the camera are a little darker,
      // so each finger stands out (against the face, the hair, the other fingers).
      float facing = clamp(abs(dot(normalize(normal), normalize(vViewPosition))), 0.0, 1.0);
      float contour = pow(1.0 - facing, 2.2);
      gl_FragColor.rgb *= 1.0 - contour * 0.30 * (1.0 - clamp(vNail, 0.0, 1.0));

      // Light warm rim from the back light.
      gl_FragColor.rgb += vec3(1.0, 0.82, 0.70) * pow(1.0 - facing, 4.0) * 0.06;
      #include <dithering_fragment>
      `
      );
  };
  return mat;
}

function createPixarBlazerMaterial() {
  const mat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    vertexColors: true,
    roughness: 0.86, // Matte velvet blazer like Dalila's photo (no plastic sheen!)
    metalness: 0.0,
  });

  mat.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace(
      '#include <dithering_fragment>',
      `
      vec3 deepCobalt = vec3(0.07, 0.14, 0.34);
      float lum = dot(gl_FragColor.rgb, vec3(0.299, 0.587, 0.114));
      float darkMask = 1.0 - smoothstep(0.05, 0.25, lum);
      gl_FragColor.rgb = mix(gl_FragColor.rgb, deepCobalt, darkMask * 0.55);
      #include <dithering_fragment>
      `
    );
  };
  return mat;
}

// ---------------------------------------------------------------------------
// Seamless SkinnedMesh Finger with Vertex-Painted Palmar Blush & Soft Fingernail
// ---------------------------------------------------------------------------
function buildSkinnedFinger(lengths, rBase, rTip, skinMat) {
  const [L1, L2, L3] = lengths;
  const totalLen = L1 + L2 + L3;
  const ringCount = 44; // [AFI integration] finer: knuckles and fingertip pads need it (was 26)
  const radialSegs = 28; // [AFI integration] rounder fingers (was 20)

  const positions = [];
  const colors = [];
  const nails = []; // [AFI integration] nail mask: glossier, lighter surface (see skin material)
  const indices = [];
  const skinIndices = [];
  const skinWeights = [];

  const yJ1 = L1;
  const yJ2 = L1 + L2;
  const blend = 0.0085;
  const gauss = (x, c, w) => Math.exp(-Math.pow((x - c) / w, 2));

  const smoothstep = (e0, e1, x) => {
    const t = Math.max(0, Math.min(1, (x - e0) / (e1 - e0)));
    return t * t * (3 - 2 * t);
  };

  // Dalila's exact sampled RGBs (linear-friendly normalized)
  const colSkin = new THREE.Color(0xfac09b);
  const colPalmPad = new THREE.Color(0xf4a482);
  const colCrease = new THREE.Color(0xdc8866);
  const colNail = new THREE.Color(0xfdece4);
  const tmpCol = new THREE.Color();

  for (let i = 0; i <= ringCount; i++) {
    const t = i / ringCount;
    let y = t * totalLen;

    let r;
    if (t > 0.89) {
      const capT = (t - 0.89) / 0.11;
      const rEdge = rTip * 0.94;
      r = rEdge * Math.sqrt(Math.max(0, 1 - capT * capT * 0.96));
      y = totalLen - (1 - Math.sin(capT * Math.PI * 0.5)) * 0.002 + capT * 0.002;
    } else {
      const baseR = rBase + (rTip - rBase) * (t / 0.89);
      const padSwell = Math.exp(-Math.pow((y - L1 * 0.5) / 0.014, 2)) * 0.0008
                     + Math.exp(-Math.pow((y - (L1 + L2 * 0.5)) / 0.012, 2)) * 0.0006;
      r = baseR + padSwell;
    }

    const w12 = smoothstep(yJ1 - blend, yJ1 + blend, y);
    const w23 = smoothstep(yJ2 - blend, yJ2 + blend, y);
    const w0 = 1 - w12;
    const w1 = w12 * (1 - w23);
    const w2 = w23;

    // Subtle joint crease darkening on palmar/dorsal lines
    const creaseAmt =
      (Math.exp(-Math.pow((y - yJ1) / 0.0045, 2)) + Math.exp(-Math.pow((y - yJ2) / 0.0045, 2))) * 0.25;

    for (let j = 0; j <= radialSegs; j++) {
      const theta = (j / radialSegs) * Math.PI * 2;
      const cosT = Math.cos(theta);
      const sinT = Math.sin(theta);

      // Integrated dorsal fingernail plate (no floating separate geometry!)
      const yDistStart = yJ2 + L3 * 0.24;
      const yDistEnd = totalLen - 0.002;
      let nailMask = 0;
      if (y > yDistStart && y < yDistEnd && sinT < -0.38 && Math.abs(cosT) < 0.72) {
        const nailU = 1 - Math.abs(cosT) / 0.72;
        const nailV = Math.sin(((y - yDistStart) / (yDistEnd - yDistStart)) * Math.PI);
        nailMask = Math.min(1, nailU * nailV * 1.6);
      }

      // [AFI integration] anatomy: knuckles on the back of each joint, a soft
      // pad under the fingertip, and the nail plate slightly raised.
      const dorsal = Math.max(0, -sinT);
      const palmar = Math.max(0, sinT);
      const knuckle = (gauss(y, 0.002, 0.007) * 0.0010 + gauss(y, yJ1, 0.0055) * 0.0011 + gauss(y, yJ2, 0.0048) * 0.0007) * dorsal;
      const tipPad = gauss(y, yJ2 + L3 * 0.55, 0.0085) * 0.0010 * palmar;
      const rr = r + knuckle + tipPad + nailMask * 0.0006 * (t <= 0.89 ? 1 : 0);

      // Gentle anatomical almond-oval cross-section
      const rx = rr * 1.02;
      const rz = rr * (sinT > 0 ? 0.92 : 0.86);
      positions.push(cosT * rx, y, sinT * rz);

      // Vertex-painted natural skin shading: soft pink palm pad (+Z), warm crease, integrated almond nail (-Z tip)
      tmpCol.copy(colSkin);
      if (sinT > 0.15) {
        tmpCol.lerp(colPalmPad, sinT * 0.42);
      }
      if (creaseAmt > 0.01) {
        tmpCol.lerp(colCrease, Math.min(1, creaseAmt * 1.5));
      }
      if (nailMask > 0) {
        tmpCol.lerp(colNail, nailMask * 0.88);
        // thin darker rim around the nail plate makes it readable
        const rim = nailMask > 0.05 && nailMask < 0.35 ? 1 - Math.abs(nailMask - 0.2) / 0.15 : 0;
        tmpCol.lerp(colCrease, rim * 0.2);
      }

      colors.push(tmpCol.r, tmpCol.g, tmpCol.b);
      nails.push(nailMask);
      skinIndices.push(0, 1, 2, 0);
      skinWeights.push(w0, w1, w2, 0);
    }
  }

  for (let i = 0; i < ringCount; i++) {
    for (let j = 0; j < radialSegs; j++) {
      const a = i * (radialSegs + 1) + j;
      const b = a + radialSegs + 1;
      indices.push(a, b, a + 1);
      indices.push(b, b + 1, a + 1);
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geo.setAttribute('aNail', new THREE.Float32BufferAttribute(nails, 1));
  geo.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(skinIndices, 4));
  geo.setAttribute('skinWeight', new THREE.Float32BufferAttribute(skinWeights, 4));
  geo.setIndex(indices);
  geo.computeVertexNormals();

  const b0 = new THREE.Bone();
  const b1 = new THREE.Bone();
  b1.position.y = L1;
  const b2 = new THREE.Bone();
  b2.position.y = L2;
  b0.add(b1);
  b1.add(b2);

  const skeleton = new THREE.Skeleton([b0, b1, b2]);
  const mesh = new THREE.SkinnedMesh(geo, skinMat);
  mesh.add(b0);
  mesh.bind(skeleton);

  return { mesh, bones: [b0, b1, b2] };
}

// ---------------------------------------------------------------------------
// Single Watertight Sculpted Organic Palm (NO glued spheres!)
// ---------------------------------------------------------------------------
function buildOrganicPalmMesh(side, skinMat) {
  const thumbDir = -side;
  const slices = 22;
  const segs = 32;
  const height = 0.128;

  const positions = [];
  const colors = [];
  const indices = [];

  const colSkin = new THREE.Color(0xfac09b);
  const colPalm = new THREE.Color(0xf29f7d);
  const colCrease = new THREE.Color(0xd78260);
  const tmpCol = new THREE.Color();

  for (let i = 0; i <= slices; i++) {
    const t = i / slices;
    const y = t * height;

    const widthL = 0.030 + 0.023 * Math.sin(Math.pow(t, 0.7) * Math.PI * 0.72);
    const widthR = 0.033 + 0.029 * Math.sin(Math.pow(t, 0.62) * Math.PI * 0.80);
    const thickZ = 0.019 + 0.004 * Math.sin(t * Math.PI);
    const centerShift = thumbDir * (widthR - widthL) * 0.44;
    const halfW = (widthL + widthR) * 0.5;
    const capScale = t > 0.90 ? Math.max(0.58, Math.sqrt(Math.max(0, 1 - Math.pow((t - 0.90) / 0.10, 2) * 0.45))) : 1.0;

    for (let j = 0; j <= segs; j++) {
      const ang = (j / segs) * Math.PI * 2;
      const cx = Math.cos(ang);
      const sz = Math.sin(ang);

      let x = centerShift + cx * halfW * capScale;
      let z = sz * thickZ * (sz > 0 ? 0.92 : 0.88) * capScale;

      // Integrate smooth anatomical thenar thumb swell directly into palm vertices!
      if (sz > 0.1 && cx * thumbDir > -0.1) {
        const dtY = (t - 0.36) / 0.30;
        const dtX = (cx * thumbDir - 0.45) / 0.58;
        const thenarBump = Math.exp(-(dtY * dtY + dtX * dtX)) * 0.011 * sz;
        z += thenarBump;
      }

      // Gentle arch at knuckles
      const archY = y + Math.max(0, t - 0.76) * 0.016 * (0.5 + 0.5 * cx * thumbDir);
      positions.push(x, archY, z);

      // Soft palmar blush & natural central palm line shading
      tmpCol.copy(colSkin);
      if (sz > 0.1) {
        tmpCol.lerp(colPalm, sz * 0.45);
        // Subtle life-line shadow in center-palm
        const hollow = Math.exp(-Math.pow((t - 0.52) / 0.16, 2) - Math.pow(cx / 0.45, 2));
        tmpCol.lerp(colCrease, hollow * 0.28 * sz);
      }
      colors.push(tmpCol.r, tmpCol.g, tmpCol.b);
    }
  }

  for (let i = 0; i < slices; i++) {
    for (let j = 0; j < segs; j++) {
      const a = i * (segs + 1) + j;
      const b = a + segs + 1;
      indices.push(a, b, a + 1);
      indices.push(b, b + 1, a + 1);
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geo.setIndex(indices);
  geo.computeVertexNormals();

  return new THREE.Mesh(geo, skinMat);
}

// ---------------------------------------------------------------------------
// Seamless Curved 2-Bone SkinnedMesh Blazer Sleeve (3/4 pushed-up cuff like Dalila photo!)
// + Slender Bare Lower Forearm & Wrist
// ---------------------------------------------------------------------------
function buildSkinnedBlazerAndForearm(L1, L2, sleeveMat, skinMat) {
  // Sleeve runs from y=0 (shoulder) across elbow (y=L1) to 3/4 rolled cuff (y=L1 + L2*0.68)
  const sleeveLen = L1 + L2 * 0.68;
  const sleeveRings = 24;
  const segs = 20;
  const blend = 0.09;

  const smoothstep = (e0, e1, x) => {
    const t = Math.max(0, Math.min(1, (x - e0) / (e1 - e0)));
    return t * t * (3 - 2 * t);
  };

  const sPos = [];
  const sCol = [];
  const sIdx = [];
  const sSI = [];
  const sSW = [];

  const colBlazerTop = new THREE.Color(0x23479c);
  const colBlazerMid = new THREE.Color(0x1b377f);
  const colBlazerCuff = new THREE.Color(0x162d69);
  const tmp = new THREE.Color();

  for (let i = 0; i <= sleeveRings; i++) {
    const t = i / sleeveRings;
    const y = t * sleeveLen;

    // Graceful slender sleeve taper + soft rolled blazer cuff fold at the end (no white shirt cuff!)
    let r = 0.068 - 0.020 * t;
    if (t > 0.86) {
      const ct = (t - 0.86) / 0.14;
      r += Math.sin(ct * Math.PI) * 0.008;
    }

    const w1 = smoothstep(L1 - blend, L1 + blend, y);
    const w0 = 1 - w1;

    // Subtle fabric crease ring near elbow & cuff
    const foldShade = Math.exp(-Math.pow((y - L1) / 0.05, 2)) * 0.35 + (t > 0.88 ? 0.35 : 0);

    for (let j = 0; j <= segs; j++) {
      const ang = (j / segs) * Math.PI * 2;
      sPos.push(Math.cos(ang) * r, y, Math.sin(ang) * r * 0.94);

      tmp.copy(colBlazerTop).lerp(colBlazerMid, t * 0.65);
      if (foldShade > 0.01) tmp.lerp(colBlazerCuff, foldShade);
      sCol.push(tmp.r, tmp.g, tmp.b);

      sSI.push(0, 1, 0, 0);
      sSW.push(w0, w1, 0, 0);
    }
  }

  for (let i = 0; i < sleeveRings; i++) {
    for (let j = 0; j < segs; j++) {
      const a = i * (segs + 1) + j;
      const b = a + segs + 1;
      sIdx.push(a, b, a + 1);
      sIdx.push(b, b + 1, a + 1);
    }
  }

  const sGeo = new THREE.BufferGeometry();
  sGeo.setAttribute('position', new THREE.Float32BufferAttribute(sPos, 3));
  sGeo.setAttribute('color', new THREE.Float32BufferAttribute(sCol, 3));
  sGeo.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(sSI, 4));
  sGeo.setAttribute('skinWeight', new THREE.Float32BufferAttribute(sSW, 4));
  sGeo.setIndex(sIdx);
  sGeo.computeVertexNormals();

  // Bare slender forearm emerging gracefully from inside the 3/4 rolled blazer cuff to the wrist
  const wristStart = sleeveLen - 0.03;
  const wristEnd = L1 + L2;
  const fRings = 12;
  const fPos = [];
  const fCol = [];
  const fIdx = [];
  const fSI = [];
  const fSW = [];

  const colWrist = new THREE.Color(0xfac09b);
  const colShadow = new THREE.Color(0xde9272);

  for (let i = 0; i <= fRings; i++) {
    const t = i / fRings;
    const y = wristStart + (wristEnd - wristStart) * t;
    const r = 0.035 - 0.008 * t; // slender wrist taper matching feminine Pixar arm
    const cuffShadow = Math.exp(-Math.pow(t / 0.22, 2)) * 0.45;

    for (let j = 0; j <= segs; j++) {
      const ang = (j / segs) * Math.PI * 2;
      fPos.push(Math.cos(ang) * r, y, Math.sin(ang) * r * 0.84);
      tmp.copy(colWrist).lerp(colShadow, cuffShadow);
      fCol.push(tmp.r, tmp.g, tmp.b);
      fSI.push(0, 1, 0, 0);
      fSW.push(0, 1, 0, 0);
    }
  }

  for (let i = 0; i < fRings; i++) {
    for (let j = 0; j < segs; j++) {
      const a = i * (segs + 1) + j;
      const b = a + segs + 1;
      fIdx.push(a, b, a + 1);
      fIdx.push(b, b + 1, a + 1);
    }
  }

  const fGeo = new THREE.BufferGeometry();
  fGeo.setAttribute('position', new THREE.Float32BufferAttribute(fPos, 3));
  fGeo.setAttribute('color', new THREE.Float32BufferAttribute(fCol, 3));
  fGeo.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(fSI, 4));
  fGeo.setAttribute('skinWeight', new THREE.Float32BufferAttribute(fSW, 4));
  fGeo.setIndex(fIdx);
  fGeo.computeVertexNormals();

  // Shared 2-bone arm skeleton (shoulder b0 -> elbow b1)
  const b0 = new THREE.Bone();
  const b1 = new THREE.Bone();
  b1.position.y = L1;
  b0.add(b1);

  const skeleton = new THREE.Skeleton([b0, b1]);
  const sleeveMesh = new THREE.SkinnedMesh(sGeo, sleeveMat);
  sleeveMesh.add(b0);
  sleeveMesh.bind(skeleton);

  const forearmMesh = new THREE.SkinnedMesh(fGeo, skinMat);
  forearmMesh.bind(skeleton);

  return { sleeveMesh, forearmMesh, shoulderBone: b0, elbowBone: b1 };
}

function createArticulatedArm(side, skinMat, sleeveMat) {
  const thumbDir = -side;
  const root = new THREE.Group();

  const L1 = 0.48;
  const L2 = 0.44;
  // Anchor behind the blazer shoulder edge so arms emerge naturally like Dalila's photo
  const shoulderPos = new THREE.Vector3(side * 0.36, -0.30, -0.18);

  const armRig = buildSkinnedBlazerAndForearm(L1, L2, sleeveMat, skinMat);
  armRig.sleeveMesh.position.copy(shoulderPos);
  armRig.forearmMesh.position.copy(shoulderPos);
  root.add(armRig.sleeveMesh, armRig.forearmMesh);

  // Graceful, feminine Pixar hand proportions (0.98 scale matching her face-to-hand ratio!)
  const handGroup = new THREE.Group();
  handGroup.scale.setScalar(0.98);
  root.add(handGroup);

  handGroup.add(buildOrganicPalmMesh(side, skinMat));

  // [AFI integration] wrist joint: a soft skin-toned volume where palm and
  // forearm meet, so no gap opens when the hand turns relative to the arm.
  {
    const wristGeo = new THREE.SphereGeometry(1, 24, 16);
    const skin = new THREE.Color(0xf6b892);
    const cols = new Float32Array(wristGeo.attributes.position.count * 3);
    for (let k = 0; k < cols.length; k += 3) {
      cols[k] = skin.r;
      cols[k + 1] = skin.g;
      cols[k + 2] = skin.b;
    }
    wristGeo.setAttribute('color', new THREE.BufferAttribute(cols, 3));
    const wrist = new THREE.Mesh(wristGeo, skinMat);
    wrist.scale.set(0.029, 0.026, 0.021);
    wrist.position.set(thumbDir * 0.002, 0.006, 0.0);
    handGroup.add(wrist);
  }

  const thumb = buildSkinnedFinger([0.042, 0.034, 0.025], 0.0135, 0.0098, skinMat);
  thumb.mesh.position.set(thumbDir * 0.046, 0.036, 0.012);
  handGroup.add(thumb.mesh);

  const index = buildSkinnedFinger([0.048, 0.034, 0.024], 0.0112, 0.0078, skinMat);
  index.mesh.position.set(thumbDir * 0.037, 0.122, 0.002);
  handGroup.add(index.mesh);

  const middle = buildSkinnedFinger([0.053, 0.038, 0.026], 0.0114, 0.0080, skinMat);
  middle.mesh.position.set(thumbDir * 0.012, 0.127, 0.002);
  handGroup.add(middle.mesh);

  const ring = buildSkinnedFinger([0.048, 0.034, 0.023], 0.0108, 0.0076, skinMat);
  ring.mesh.position.set(-thumbDir * 0.013, 0.124, 0.002);
  handGroup.add(ring.mesh);

  const pinky = buildSkinnedFinger([0.038, 0.027, 0.020], 0.0096, 0.0068, skinMat);
  pinky.mesh.position.set(-thumbDir * 0.036, 0.114, 0.002);
  handGroup.add(pinky.mesh);

  const curF = {
    t: [...DEFAULT_FINGERS.t],
    i: [...DEFAULT_FINGERS.i],
    m: [...DEFAULT_FINGERS.m],
    r: [...DEFAULT_FINGERS.r],
    p: [...DEFAULT_FINGERS.p],
  };

  const curPos = new THREE.Vector3(side * 0.46, -0.86, 0.04);
  const curRot = new THREE.Euler(0.20, -side * 0.25, -side * 0.08, 'YXZ');

  const upVec = new THREE.Vector3(0, 1, 0);
  const dir1 = new THREE.Vector3();
  const dir2 = new THREE.Vector3();
  const elbowPos = new THREE.Vector3();
  const poleTarget = new THREE.Vector3();
  const qShoulder = new THREE.Quaternion();
  const qWorldForearm = new THREE.Quaternion();
  const qLocalElbow = new THREE.Quaternion();

  const applyFingerBones = () => {
    const t = curF.t;
    thumb.bones[0].rotation.set(t[0], thumbDir * t[4], -thumbDir * t[3]); // [AFI integration] abduction direction fixed (thumb crossed the wrong way)
    thumb.bones[1].rotation.set(t[1], 0, thumbDir * 0.08);
    thumb.bones[2].rotation.set(t[2], 0, 0);

    const setF = (f, vals) => {
      f.bones[0].rotation.set(vals[0], 0, -thumbDir * vals[3]); // [AFI integration] spread direction fixed (V fingers crossed)
      f.bones[1].rotation.set(vals[1], 0, 0);
      f.bones[2].rotation.set(vals[2], 0, 0);
    };
    setF(index, curF.i);
    setF(middle, curF.m);
    setF(ring, curF.r);
    setF(pinky, curF.p);
  };

  // [AFI integration] natural motion (same targets and timing as before):
  // - wrist position: critically damped spring (smooth acceleration and
  //   deceleration) with a slight forward arc on long moves, so the hand never
  //   passes through the body or the face;
  // - wrist rotation: shortest path between orientations (quaternion slerp)
  //   instead of per-axis Euler blending, which swung the long way round;
  // - fingers: smooth springs with a small natural cascade (index leads,
  //   little finger follows); the final handshape is exact;
  // - holding a sign: a barely visible micro-motion keeps the hand alive.
  const posVel = new THREE.Vector3();
  const aimPos = new THREE.Vector3();
  const qCur = new THREE.Quaternion().setFromEuler(curRot);
  const qTarget = new THREE.Quaternion();
  const eTarget = new THREE.Euler(0, 0, 0, 'YXZ');
  const fVel = { t: [0, 0, 0, 0, 0], i: [0, 0, 0, 0], m: [0, 0, 0, 0], r: [0, 0, 0, 0], p: [0, 0, 0, 0] };
  const FINGER_RATE = { t: 1.0, i: 1.12, m: 1.02, r: 0.93, p: 0.85 };
  const WRIST_W = 2 * Math.PI * 2.7;
  const FINGER_W = 2 * Math.PI * 3.4;
  const EASE_IN = 0.07; // s: targets are eased in first, so every move starts gently (S-curve)
  const easedPos = curPos.clone();
  const easedF = { t: [...curF.t], i: [...curF.i], m: [...curF.m], r: [...curF.r], p: [...curF.p] };
  let clock = Math.random() * 10;

  const updateKinematics = (targetPos, targetRot, targetPose, smoothAlpha) => {
    // The caller passes 1 - exp(-11.5 dt): recover the frame time.
    const dtFrame = Math.min(0.05, -Math.log(Math.max(1e-6, 1 - smoothAlpha)) / 11.5);
    clock += dtFrame;
    const steps = Math.max(1, Math.ceil(dtFrame / 0.012));
    const dt = dtFrame / steps;

    const travel = curPos.distanceTo(targetPos);
    aimPos.copy(targetPos);
    aimPos.z += Math.min(0.07, travel * 0.35); // arc forward while travelling
    aimPos.x += Math.sin(clock * 1.3) * 0.0022; // life while holding
    aimPos.y += Math.sin(clock * 1.7 + 1.0) * 0.0018;

    const p = targetPose || DEFAULT_FINGERS;
    const ease = 1 - Math.exp(-dt / EASE_IN);
    for (let s = 0; s < steps; s += 1) {
      // Wrist: eased target, then a critically damped spring.
      easedPos.lerp(aimPos, ease);
      posVel.x += ((easedPos.x - curPos.x) * WRIST_W * WRIST_W - 2 * WRIST_W * posVel.x) * dt;
      posVel.y += ((easedPos.y - curPos.y) * WRIST_W * WRIST_W - 2 * WRIST_W * posVel.y) * dt;
      posVel.z += ((easedPos.z - curPos.z) * WRIST_W * WRIST_W - 2 * WRIST_W * posVel.z) * dt;
      curPos.addScaledVector(posVel, dt);

      // Fingers: one spring per joint, slightly staggered between fingers.
      for (const key of ['t', 'i', 'm', 'r', 'p']) {
        const targetArr = p[key] || DEFAULT_FINGERS[key];
        const w = FINGER_W * FINGER_RATE[key];
        for (let k = 0; k < targetArr.length; k++) {
          easedF[key][k] += (targetArr[k] - easedF[key][k]) * ease;
          fVel[key][k] += ((easedF[key][k] - curF[key][k]) * w * w - 2 * w * fVel[key][k]) * dt;
          curF[key][k] += fVel[key][k] * dt;
        }
      }
    }

    // Wrist rotation: shortest path.
    eTarget.set(targetRot[0], targetRot[1], targetRot[2], 'YXZ');
    qTarget.setFromEuler(eTarget);
    qCur.slerp(qTarget, 1 - Math.exp(-10 * dtFrame));
    curRot.setFromQuaternion(qCur, 'YXZ');

    dir1.subVectors(curPos, shoulderPos);
    const dist = Math.min(L1 + L2 - 0.02, Math.max(0.18, dir1.length()));
    dir1.normalize();

    const cosA = THREE.MathUtils.clamp((L1 * L1 + dist * dist - L2 * L2) / (2 * L1 * dist), -1, 1);
    const adj = cosA * L1;
    const perpLen = Math.sqrt(Math.max(0, L1 * L1 - adj * adj));

    poleTarget.set(side * 0.72, -0.68, -0.18).normalize();
    const proj = poleTarget.dot(dir1);
    poleTarget.addScaledVector(dir1, -proj).normalize();

    elbowPos.copy(shoulderPos).addScaledVector(dir1, adj).addScaledVector(poleTarget, perpLen);

    // Orient shoulder bone along shoulder -> elbow, and elbow bone along elbow -> wrist
    dir2.subVectors(elbowPos, shoulderPos).normalize();
    qShoulder.setFromUnitVectors(upVec, dir2);
    armRig.shoulderBone.quaternion.copy(qShoulder);

    dir2.subVectors(curPos, elbowPos).normalize();
    qWorldForearm.setFromUnitVectors(upVec, dir2);
    qLocalElbow.copy(qShoulder).invert().multiply(qWorldForearm);
    armRig.elbowBone.quaternion.copy(qLocalElbow);

    // Position hand smoothly at actual forearm tip
    const wristWorld = elbowPos.clone().addScaledVector(dir2, L2);
    handGroup.position.copy(wristWorld);
    handGroup.rotation.copy(curRot);
    applyFingerBones();
  };

  return { root, updateKinematics };
}

export function createDalilaSignAvatar(container, options = {}) {
  if (!container) throw new Error('DalilaSignAvatar: container is required');

  const basePath = (options.basePath || '/assets').replace(/\/+$/, '');
  const opts = {
    width: options.width ?? 332,
    height: options.height ?? 284,
    state: options.state || 'idle',
    trackCursor: options.trackCursor !== false,
    glowColor: options.glowColor || '#38bdf8',
    onGlossChange: options.onGlossChange || (() => {}),
    // [AFI integration] index of the sign being played (captions follow it).
    onGlossIndex: options.onGlossIndex || (() => {}),
  };
  let paused = false; // [AFI integration] pause / speed of the signing
  let speed = 1;

  const renderer = new THREE.WebGLRenderer({
    alpha: true,
    antialias: true,
    powerPreference: 'high-performance',
  });
  // [AFI integration] supersampled: thin fingers stay crisp.
  renderer.setPixelRatio(Math.min(2.5, (window.devicePixelRatio || 1) * 1.5));
  renderer.setSize(opts.width, opts.height, false);
  renderer.domElement.style.width = '100%';
  renderer.domElement.style.height = '100%';
  renderer.domElement.style.display = 'block';
  renderer.domElement.style.pointerEvents = 'none';

  container.innerHTML = '';
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  // [AFI integration] options.camera = { fov, x, y } to frame the signing space closer.
  const cam = options.camera || {};
  const camera = new THREE.PerspectiveCamera(cam.fov ?? 27, opts.width / opts.height, 0.1, 15);
  camera.position.set(cam.x ?? 0, cam.y ?? -0.04, 4.55);
  if (cam.y != null) camera.lookAt(cam.x ?? 0, cam.y, 0);

  // Soft diffused studio light matching Dalila's Pixar portrait
  // [AFI integration] less flat light on the hands (the bust is unlit): a lower
  // ambient and a stronger key light give the fingers relief; a back light
  // outlines them.
  const ambient = new THREE.AmbientLight(0xfffaf6, 1.05);
  const keyLight = new THREE.DirectionalLight(0xfff7ef, 1.75);
  keyLight.position.set(1.8, 2.5, 4.2);
  const fillLight = new THREE.DirectionalLight(0xe0efff, 0.55);
  fillLight.position.set(-2.2, 0.6, 3.4);
  const rimLight = new THREE.DirectionalLight(0xfff1e6, 0.6);
  rimLight.position.set(-1.5, 2.2, -2.5);
  scene.add(ambient, keyLight, fillLight, rimLight);

  const uniforms = {
    uTexIdle: { value: null },
    uTexListening: { value: null },
    uTexThinking: { value: null },
    uTexSpeaking: { value: null },
    uWIdle: { value: 1 },
    uWListening: { value: 0 },
    uWThinking: { value: 0 },
    uWSpeaking: { value: 0 },
    uYaw: { value: 0 },
    uPitch: { value: 0 },
    uRoll: { value: 0 },
    uBreath: { value: 0 },
    uBlink: { value: 0 },
    uGlow: { value: 0 },
    uGlowColor: { value: new THREE.Color(opts.glowColor) },
  };

  const bustGeo = new THREE.PlaneGeometry(1.92, 1.92, 64, 64);
  const bustMat = new THREE.ShaderMaterial({
    vertexShader: BUST_VERTEX_SHADER,
    fragmentShader: BUST_FRAGMENT_SHADER,
    uniforms,
    transparent: true,
    depthWrite: true,
  });
  const bustMesh = new THREE.Mesh(bustGeo, bustMat);
  bustMesh.position.set(0, 0.05, -0.22);
  scene.add(bustMesh);

  const skinMat = createPixarSkinMaterial();
  const sleeveMat = createPixarBlazerMaterial();

  const rightArm = createArticulatedArm(-1, skinMat, sleeveMat);
  const leftArm = createArticulatedArm(1, skinMat, sleeveMat);
  scene.add(rightArm.root, leftArm.root);

  const loader = new THREE.TextureLoader();
  const loadedTextures = new Map();
  const maxAniso = Math.min(4, renderer.capabilities.getMaxAnisotropy());
  const loadTex = (file, uniformKey) => {
    const url = `${basePath}/${file}`;
    loader.load(url, (tex) => {
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.minFilter = THREE.LinearMipmapLinearFilter;
      tex.magFilter = THREE.LinearFilter;
      tex.anisotropy = maxAniso;
      loadedTextures.set(url, tex);
      uniforms[uniformKey].value = tex;
      if (uniformKey === 'uTexIdle') {
        if (!uniforms.uTexListening.value) uniforms.uTexListening.value = tex;
        if (!uniforms.uTexThinking.value) uniforms.uTexThinking.value = tex;
        if (!uniforms.uTexSpeaking.value) uniforms.uTexSpeaking.value = tex;
      }
    });
  };
  loadTex('afi-idle.png', 'uTexIdle');
  loadTex('afi-listening.png', 'uTexListening');
  loadTex('afi-thinking.png', 'uTexThinking');
  loadTex('afi-speaking.png', 'uTexSpeaking');

  const pointer = { x: 0, y: 0, active: false };
  const onPointerMove = (e) => {
    if (!opts.trackCursor) return;
    const rect = container.getBoundingClientRect();
    const dx = (e.clientX - (rect.left + rect.width * 0.5)) / Math.max(window.innerWidth * 0.45, 220);
    const dy = (e.clientY - (rect.top + rect.height * 0.5)) / Math.max(window.innerHeight * 0.45, 220);
    pointer.x = Math.max(-1, Math.min(1, dx));
    pointer.y = Math.max(-1, Math.min(1, dy));
    pointer.active = true;
  };
  const onPointerLeave = () => {
    pointer.x = 0;
    pointer.y = 0;
    pointer.active = false;
  };
  window.addEventListener('pointermove', onPointerMove, { passive: true });
  document.addEventListener('mouseleave', onPointerLeave, { passive: true });

  let signQueue = [];
  let signLoop = false;
  let activeGlossIdx = 0;
  let activeFrameIdx = 0;
  let frameElapsedMs = 0;
  let currentGlossLabel = '';
  let onSignSequenceDone = null;

  let manualMouthLevel = null;
  let emphasisPulse = 0;
  let audioCtx = null;
  let analyser = null;
  let freqData = null;
  let attachedAudio = null;
  const connectedElements = new WeakSet();

  const sampleAudioEnergy = () => {
    if (!analyser || !freqData || !attachedAudio || attachedAudio.paused || attachedAudio.ended) return null;
    analyser.getByteFrequencyData(freqData);
    let sum = 0;
    const endBin = Math.min(freqData.length, 48);
    for (let i = 2; i < endBin; i++) sum += freqData[i];
    return Math.min(1, Math.max(0, (sum / Math.max(1, endBin - 2) / 255 - 0.04) * 3.1));
  };

  let nextBlinkAt = performance.now() + 1800 + Math.random() * 2400;
  let blinkStart = -1;
  let currentYaw = 0;
  let currentPitch = 0;
  let currentRoll = 0;
  let currentGlow = 0;
  let wIdle = 1;
  let wListening = 0;
  let wThinking = 0;
  let wSpeaking = 0;
  let phase = Math.random() * Math.PI * 2;
  let lastTime = performance.now();
  let rafId = 0;
  let destroyed = false;

  const rTargetPos = new THREE.Vector3(...REST_R.pos);
  const lTargetPos = new THREE.Vector3(...REST_L.pos);

  const animate = (now) => {
    if (destroyed) return;
    rafId = requestAnimationFrame(animate);

    const dt = Math.min(0.05, (now - lastTime) / 1000);
    lastTime = now;
    phase += dt;
    emphasisPulse = Math.max(0, emphasisPulse - dt * 3.2);

    let targetYaw = Math.sin(phase * 0.5) * 0.030;
    let targetPitch = Math.sin(phase * 0.68) * 0.015;
    let targetRoll = Math.sin(phase * 0.38) * 0.012;
    let targetGlow = 0;

    let tIdle = 0;
    let tListening = 0;
    let tThinking = 0;
    let tSpeaking = 0;

    let rPosArr = REST_R.pos;
    let rRotArr = REST_R.rot;
    let rPose = REST_R.pose;
    let lPosArr = REST_L.pos;
    let lRotArr = REST_L.rot;
    let lPose = REST_L.pose;

    if (opts.state === 'listening') {
      tListening = 1;
      targetRoll += 0.045;
      targetPitch -= 0.02;
      targetGlow = 0.7;
    } else if (opts.state === 'thinking') {
      tThinking = 1;
      targetYaw += 0.05;
      targetPitch -= 0.03;
      targetRoll -= 0.025;
      targetGlow = 0.45;
      rPosArr = [-0.14, 0.04, 0.42];
      rRotArr = [0.05, 1.5, 0.2];
      rPose = PINCH_F;
    } else if (opts.state === 'speaking') {
      const audioEnergy = sampleAudioEnergy();
      let mouthOpen;
      if (audioEnergy !== null) {
        mouthOpen = Math.min(1, audioEnergy * 0.9 + emphasisPulse * 0.25);
      } else if (manualMouthLevel !== null) {
        mouthOpen = Math.min(1, Math.max(0, manualMouthLevel + emphasisPulse * 0.25));
      } else {
        const wordEnv = 0.5 + 0.5 * Math.tanh(Math.sin(phase * 1.9) * 2.2 + 0.45);
        const syl = 0.5 + 0.5 * Math.sin(phase * 10.5 + Math.sin(phase * 3.5));
        mouthOpen = Math.min(1, wordEnv * (0.28 + 0.72 * syl));
      }
      tSpeaking = mouthOpen;
      tIdle = 1 - mouthOpen;
      targetGlow = 0.85;

      if (signQueue.length > 0) {
        const curGloss = signQueue[activeGlossIdx];
        const curFrame = curGloss.frames[activeFrameIdx];

        const activeLabel = curFrame.letter
          ? `${curGloss.label} [${curFrame.letter}]`
          : curGloss.label;

        if (activeLabel !== currentGlossLabel) {
          currentGlossLabel = activeLabel;
          opts.onGlossChange(currentGlossLabel);
          opts.onGlossIndex(activeGlossIdx, activeFrameIdx);
        }

        rPosArr = curFrame.r.pos;
        rRotArr = curFrame.r.rot;
        rPose = curFrame.r.pose;
        lPosArr = curFrame.l.pos;
        lRotArr = curFrame.l.rot;
        lPose = curFrame.l.pose;

        if (curFrame.head) {
          targetYaw += curFrame.head[0];
          targetPitch += curFrame.head[1];
          targetRoll += curFrame.head[2];
        }

        if (!paused) frameElapsedMs += dt * 1000 * speed;
        if (frameElapsedMs >= curFrame.dur) {
          frameElapsedMs = 0;
          activeFrameIdx++;
          if (activeFrameIdx >= curGloss.frames.length) {
            activeFrameIdx = 0;
            activeGlossIdx++;
            if (activeGlossIdx >= signQueue.length) {
              if (signLoop) {
                activeGlossIdx = 0;
              } else {
                signQueue = [];
                currentGlossLabel = '';
                opts.onGlossChange('');
                if (onSignSequenceDone) {
                  const cb = onSignSequenceDone;
                  onSignSequenceDone = null;
                  cb();
                }
              }
            }
          }
        }
      }
    } else {
      tIdle = 1;
      if (currentGlossLabel) {
        currentGlossLabel = '';
        opts.onGlossChange('');
      }
    }

    if (opts.trackCursor && pointer.active && opts.state !== 'thinking') {
      targetYaw += pointer.x * 0.08;
      targetPitch += pointer.y * 0.05;
    }

    const motionSmooth = 1 - Math.exp(-6.0 * dt);
    currentYaw += (targetYaw - currentYaw) * motionSmooth;
    currentPitch += (targetPitch - currentPitch) * motionSmooth;
    currentRoll += (targetRoll - currentRoll) * motionSmooth;
    currentGlow += (targetGlow - currentGlow) * motionSmooth;

    const exprSmooth = 1 - Math.exp(-(opts.state === 'speaking' ? 16 : 8) * dt);
    wIdle += (tIdle - wIdle) * exprSmooth;
    wListening += (tListening - wListening) * exprSmooth;
    wThinking += (tThinking - wThinking) * exprSmooth;
    wSpeaking += (tSpeaking - wSpeaking) * exprSmooth;
    const wSum = Math.max(0.0001, wIdle + wListening + wThinking + wSpeaking);

    let blinkVal = 0;
    if (blinkStart < 0 && now >= nextBlinkAt) blinkStart = now;
    if (blinkStart >= 0) {
      const elapsed = now - blinkStart;
      if (elapsed >= 160) {
        blinkStart = -1;
        nextBlinkAt = now + (Math.random() < 0.16 ? 210 : 3100 + Math.random() * 2600);
      } else {
        const p = elapsed / 160;
        blinkVal = p < 0.45 ? p / 0.45 : 1 - (p - 0.45) / 0.55;
        blinkVal = blinkVal * blinkVal * (3 - 2 * blinkVal);
      }
    }

    uniforms.uYaw.value = currentYaw;
    uniforms.uPitch.value = currentPitch;
    uniforms.uRoll.value = currentRoll;
    uniforms.uBreath.value = Math.sin(phase * 1.4) * 0.009;
    uniforms.uBlink.value = blinkVal;
    uniforms.uGlow.value = currentGlow;
    uniforms.uWIdle.value = wIdle / wSum;
    uniforms.uWListening.value = wListening / wSum;
    uniforms.uWThinking.value = wThinking / wSum;
    uniforms.uWSpeaking.value = wSpeaking / wSum;

    const armAlpha = 1 - Math.exp(-11.5 * dt);
    rTargetPos.set(rPosArr[0], rPosArr[1], rPosArr[2]);
    lTargetPos.set(lPosArr[0], lPosArr[1], lPosArr[2]);
    rightArm.updateKinematics(rTargetPos, rRotArr, rPose, armAlpha);
    leftArm.updateKinematics(lTargetPos, lRotArr, lPose, armAlpha);

    renderer.render(scene, camera);
  };

  rafId = requestAnimationFrame(animate);

  return {
    setState(state) {
      opts.state = state;
      if (state !== 'speaking') {
        signQueue = [];
        currentGlossLabel = '';
        opts.onGlossChange('');
      }
    },
    playLetter(letter, { holdMs = 1500, onDone = null } = {}) {
      const ch = (letter || 'A').toUpperCase();
      const spec = SGB_ALPHABET[ch] || SGB_ALPHABET.A;
      const basePos = [-0.20, 0.00, 0.56];
      if (spec.motion) {
        signQueue = [{
          label: `Lettre SGB-FSS : ${ch}`,
          frames: spec.motion.map((step) => ({
            dur: 340,
            letter: ch,
            r: {
              pos: [basePos[0] + step.dPos[0], basePos[1] + step.dPos[1], basePos[2] + step.dPos[2]],
              rot: [spec.rot[0] + step.dRot[0], spec.rot[1] + step.dRot[1], spec.rot[2] + step.dRot[2]],
              pose: spec.pose,
            },
            l: REST_L,
            head: [0.02, 0.01, 0.02],
          })),
        }];
      } else {
        signQueue = [{
          label: `Lettre SGB-FSS : ${ch}`,
          frames: [{ dur: holdMs, letter: ch, r: { pos: basePos, rot: spec.rot, pose: spec.pose }, l: REST_L, head: [0.02, 0.01, 0.01] }],
        }];
      }
      signLoop = false;
      activeGlossIdx = 0;
      activeFrameIdx = 0;
      frameElapsedMs = 0;
      currentGlossLabel = '';
      onSignSequenceDone = onDone;
      opts.state = 'speaking';
    },
    playSingleSign(glossKeyOrWord, { onDone = null } = {}) {
      const key = (glossKeyOrWord || '').toUpperCase();
      if (key.length === 1 && SGB_ALPHABET[key]) {
        return this.playLetter(key, { onDone });
      }
      if (SIGN_GLOSSES[key]) {
        signQueue = [SIGN_GLOSSES[key]];
      } else {
        const spelled = buildFingerspellGloss(key);
        signQueue = spelled ? [spelled] : [SIGN_GLOSSES.BONJOUR];
      }
      signLoop = false;
      activeGlossIdx = 0;
      activeFrameIdx = 0;
      frameElapsedMs = 0;
      currentGlossLabel = '';
      onSignSequenceDone = onDone;
      opts.state = 'speaking';
    },
    playSignText(text, { loop = false, onDone = null } = {}) {
      signQueue = textToSignSequence(text);
      signLoop = loop;
      activeGlossIdx = 0;
      activeFrameIdx = 0;
      frameElapsedMs = 0;
      currentGlossLabel = '';
      onSignSequenceDone = onDone;
      opts.state = 'speaking';
    },
    // [AFI integration] play a sequence built by the site (see lsfSigns.js).
    playSequence(sequence, { onDone = null } = {}) {
      signQueue = Array.isArray(sequence) ? sequence.filter((g) => g && g.frames?.length) : [];
      signLoop = false;
      activeGlossIdx = 0;
      activeFrameIdx = 0;
      frameElapsedMs = 0;
      currentGlossLabel = '';
      paused = false;
      onSignSequenceDone = onDone;
      opts.state = signQueue.length ? 'speaking' : 'idle';
      if (!signQueue.length) onDone?.();
    },
    setPaused(on) {
      paused = !!on;
    },
    setSpeed(f) {
      speed = Math.max(0.4, Math.min(1.6, Number(f) || 1));
    },
    stopSigns() {
      signQueue = [];
      signLoop = false;
      onSignSequenceDone = null;
      currentGlossLabel = '';
      opts.onGlossChange('');
      opts.state = 'idle';
    },
    triggerBlink() {
      blinkStart = performance.now();
    },
    triggerEmphasis(strength = 0.8) {
      emphasisPulse = Math.max(emphasisPulse, Math.min(1.2, Number(strength) || 0.8));
    },
    setMouthLevel(level) {
      manualMouthLevel = level === null || level === undefined ? null : Math.max(0, Math.min(1, Number(level)));
    },
    attachAudio(audioEl) {
      if (!audioEl) {
        attachedAudio = null;
        return false;
      }
      try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return false;
        if (!audioCtx) {
          audioCtx = new AudioCtx();
          analyser = audioCtx.createAnalyser();
          analyser.fftSize = 256;
          analyser.smoothingTimeConstant = 0.55;
          freqData = new Uint8Array(analyser.frequencyBinCount);
          analyser.connect(audioCtx.destination);
        }
        if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
        if (!connectedElements.has(audioEl)) {
          const source = audioCtx.createMediaElementSource(audioEl);
          source.connect(analyser);
          connectedElements.add(audioEl);
        }
        attachedAudio = audioEl;
        return true;
      } catch {
        attachedAudio = null;
        return false;
      }
    },
    destroy() {
      destroyed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener('pointermove', onPointerMove);
      document.removeEventListener('mouseleave', onPointerLeave);
      if (audioCtx && audioCtx.state !== 'closed') audioCtx.close().catch(() => {});
      bustGeo.dispose();
      bustMat.dispose();
      skinMat.dispose();
      sleeveMat.dispose();
      loadedTextures.forEach((t) => t.dispose());
      renderer.dispose();
      if (renderer.domElement.parentNode === container) container.removeChild(renderer.domElement);
    },
  };
}
