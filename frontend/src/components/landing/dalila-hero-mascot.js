import * as THREE from 'three';

const HERO_VERTEX_SHADER = /* glsl */ `
  varying vec2 vUv;
  varying vec3 vNormalView;

  uniform float uHeadYaw;
  uniform float uHeadPitch;
  uniform float uHeadRoll;
  uniform float uBodySway;
  uniform float uBreath;
  uniform float uHandWave;
  uniform float uWaveWeight;
  uniform float uRestArmLift;
  uniform float uTransitionBounce;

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

    // 1. Volumetric 3D relief
    vec2 faceUv = vec2(0.475, 0.875);
    vec2 df = (uv - faceUv) / vec2(0.11, 0.09);
    float faceDome = max(0.0, 1.0 - dot(df, df));
    vec2 torsoUv = vec2(0.48, 0.60);
    vec2 dt = (uv - torsoUv) / vec2(0.22, 0.22);
    float torsoDome = max(0.0, 1.0 - dot(dt, dt));
    pos.z += faceDome * 0.11 + torsoDome * 0.08;

    vec3 baseNormal = normalize(vec3(
      -df.x * 0.35 * faceDome - dt.x * 0.25 * torsoDome,
      -df.y * 0.30 * faceDome - dt.y * 0.15 * torsoDome,
      1.0
    ));

    // 2. Keep heels grounded at bottom
    float groundWeight = smoothstep(0.04, 0.22, uv.y);

    // Subtle chest breathing + tiny pose-change settle bounce
    float chestMask = smoothstep(0.48, 0.66, uv.y) * (1.0 - smoothstep(0.76, 0.86, uv.y));
    pos.y += (uBreath * (0.35 * groundWeight + 0.65 * chestMask)) + uTransitionBounce * groundWeight;
    pos.z += uBreath * 0.45 * chestMask;

    // 3. Gentle human stance shift from ankles
    vec3 footPivot = vec3(0.0, -0.94, 0.0);
    mat3 swayRot = rotZ(uBodySway * groundWeight) * rotY(uBodySway * 0.85 * groundWeight);
    pos = footPivot + swayRot * (pos - footPivot);

    // 4a. Active raised-hand wave in 'wave' pose (pivots around raised wrist/elbow at u=0.66, v=0.66)
    if (uWaveWeight > 0.001 && abs(uHandWave) > 0.0001) {
      float waveMask = smoothstep(0.60, 0.69, uv.x)
                     * smoothstep(0.62, 0.71, uv.y)
                     * (1.0 - smoothstep(0.84, 0.92, uv.y));
      if (waveMask > 0.001) {
        vec3 wristPivot = vec3(0.24, 0.32, 0.0);
        mat3 wRot = rotZ(uHandWave * waveMask * uWaveWeight);
        pos = wristPivot + wRot * (pos - wristPivot);
      }
    }

    // 4b. Gentle open-hand lift in 'rest' pose when presenting
    if (abs(uRestArmLift) > 0.0001) {
      float restArmMask = smoothstep(0.56, 0.68, uv.x)
                        * smoothstep(0.56, 0.66, uv.y)
                        * (1.0 - smoothstep(0.80, 0.90, uv.y));
      if (restArmMask > 0.001) {
        vec3 shoulderPivot = vec3(0.14, 0.36, 0.0);
        mat3 aRot = rotZ(uRestArmLift * restArmMask);
        pos = shoulderPivot + aRot * (pos - shoulderPivot);
      }
    }

    // 5. Head-only articulation above neck (uv.y > 0.77), clear of raised hand
    float notArm = 1.0 - smoothstep(0.55, 0.64, uv.x) * (1.0 - smoothstep(0.82, 0.89, uv.y));
    float headWeight = smoothstep(0.76, 0.84, uv.y) * notArm;

    vec3 neckPivot = vec3(-0.04, 0.56, 0.02);
    mat3 headRot = rotZ(uHeadRoll * headWeight) * rotY(uHeadYaw * headWeight) * rotX(uHeadPitch * headWeight);
    pos = neckPivot + headRot * (pos - neckPivot);

    vNormalView = normalize(normalMatrix * (headRot * swayRot * baseNormal));
    gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
  }
`;

const HERO_FRAGMENT_SHADER = /* glsl */ `
  precision highp float;

  varying vec2 vUv;
  varying vec3 vNormalView;

  uniform sampler2D uTexIdle;
  uniform sampler2D uTexOpen;
  uniform sampler2D uTexWave;
  uniform sampler2D uTexPresent;

  uniform float uWRest;
  uniform float uWWave;
  uniform float uWPresent;

  uniform float uMouthOpen;
  uniform float uJawDrop;
  uniform float uBlink;
  uniform float uHeadYaw;
  uniform float uHeadPitch;

  const vec2 LEFT_EYE  = vec2(0.4276, 0.8820);
  const vec2 RIGHT_EYE = vec2(0.5265, 0.8935);
  const vec2 MOUTH_POS = vec2(0.4730, 0.8435);

  vec2 rot2(vec2 p, float a) {
    float c = cos(a), s = sin(a);
    return vec2(c * p.x - s * p.y, s * p.x + c * p.y);
  }

  float eyeBlinkMask(vec2 uv, vec2 center, float blink) {
    if (blink <= 0.005) return 0.0;
    vec2 delta = (uv - center) * vec2(0.75, 1.0);
    vec2 p = rot2(delta, 0.14) / vec2(0.027, 0.020);
    float dist = dot(p, p);
    if (dist > 1.15) return 0.0;
    float lidLine = mix(0.86, -0.82, blink);
    float mask = smoothstep(lidLine - 0.18, lidLine + 0.08, p.y);
    float radialClip = 1.0 - smoothstep(0.74, 1.04, dist);
    return mask * radialClip;
  }

  float lashLineMask(vec2 uv, vec2 center, float blink) {
    if (blink <= 0.05) return 0.0;
    vec2 delta = (uv - center) * vec2(0.75, 1.0);
    vec2 p = rot2(delta, 0.14) / vec2(0.027, 0.020);
    if (dot(p, p) > 1.02) return 0.0;
    float lidLine = mix(0.86, -0.82, blink);
    float d = abs(p.y - lidLine);
    return (1.0 - smoothstep(0.04, 0.18, d)) * smoothstep(0.0, 0.35, blink);
  }

  void main() {
    vec2 sampleUv = vUv;

    // Articulated lower-lip micro-motion during vowel beats
    if (uJawDrop > 0.001) {
      vec2 md = (sampleUv - MOUTH_POS) * vec2(0.75, 1.0) / vec2(0.024, 0.015);
      float mWeight = exp(-dot(md, md) * 1.5);
      float lowerLip = smoothstep(0.10, -0.60, md.y);
      sampleUv.y += uJawDrop * 0.0034 * mWeight * lowerLip;
    }

    vec4 tIdle    = texture2D(uTexIdle, sampleUv);
    vec4 tOpen    = texture2D(uTexOpen, sampleUv);
    vec4 tWave    = texture2D(uTexWave, sampleUv);
    vec4 tPresent = texture2D(uTexPresent, sampleUv);

    // Premultiplied alpha composite across the 3 full-body poses
    vec4 restPose = mix(tIdle, tOpen, clamp(uMouthOpen, 0.0, 1.0));

    // On wave & present poses, modulate mouth smoothly between idle closed lips and pose speaking smile
    vec2 mouthDelta = (sampleUv - MOUTH_POS) * vec2(0.75, 1.0) / vec2(0.023, 0.014);
    float mouthPatch = exp(-dot(mouthDelta, mouthDelta) * 1.6);
    vec3 waveRgb    = mix(tWave.rgb, mix(tIdle.rgb, tWave.rgb, clamp(uMouthOpen, 0.0, 1.0)), mouthPatch * 0.92);
    vec3 presentRgb = mix(tPresent.rgb, mix(tIdle.rgb, tPresent.rgb, clamp(uMouthOpen, 0.0, 1.0)), mouthPatch * 0.92);

    vec3 accumRgb = restPose.rgb * restPose.a * uWRest
                  + waveRgb      * tWave.a    * uWWave
                  + presentRgb   * tPresent.a * uWPresent;
    float accumA  = restPose.a * uWRest + tWave.a * uWWave + tPresent.a * uWPresent;

    if (accumA < 0.02) discard;
    vec3 color = accumRgb / accumA;

    // Natural eye blink
    float bL = eyeBlinkMask(vUv, LEFT_EYE, uBlink);
    float bR = eyeBlinkMask(vUv, RIGHT_EYE, uBlink);
    float blinkMask = max(bL, bR);
    if (blinkMask > 0.001) {
      vec3 eyelidColor = vec3(0.91, 0.69, 0.56);
      color = mix(color, eyelidColor, blinkMask * 0.96);
      float lash = max(
        lashLineMask(vUv, LEFT_EYE, uBlink),
        lashLineMask(vUv, RIGHT_EYE, uBlink)
      );
      color = mix(color, vec3(0.12, 0.07, 0.06), lash * 0.88);
    }

    // Subtle 3D wrap-diffuse lighting
    vec3 lightDir = normalize(vec3(0.32, 0.52, 0.88));
    float ndl = dot(normalize(vNormalView), lightDir);
    color *= clamp(0.93 + 0.10 * ndl, 0.86, 1.05);

    // Subtle specular reflection across glasses lenses
    vec2 gL = rot2((vUv - LEFT_EYE) * vec2(0.75, 1.0), 0.14) / vec2(0.038, 0.036);
    vec2 gR = rot2((vUv - RIGHT_EYE) * vec2(0.75, 1.0), 0.14) / vec2(0.038, 0.036);
    float inGlass = max(1.0 - smoothstep(0.76, 0.94, dot(gL, gL)), 1.0 - smoothstep(0.76, 0.94, dot(gR, gR)));
    if (inGlass > 0.01) {
      vec2 gc = (dot(gL, gL) < dot(gR, gR)) ? gL : gR;
      float sweep = gc.x * 0.7 + gc.y * 0.55 - uHeadYaw * 2.2 + uHeadPitch * 1.4;
      float glint = exp(-pow((sweep + 0.3) * 4.5, 2.0)) * 0.085;
      color += vec3(0.95, 0.98, 1.0) * glint * inGlass;
    }

    gl_FragColor = vec4(color, accumA);
    // [AFI integration] the textures are sRGB (decoded to linear when sampled):
    // convert back for the screen, otherwise Dalila renders much darker than the PNGs.
    #include <colorspace_fragment>
  }
`;

export const DEFAULT_HERO_SCRIPT = [
  {
    prompt: 'Marhba bik ! 👋 Je suis Dalila',
    highlight: 'Bienvenue sur le portail officiel de l’AFI',
    pose: 'wave',
    idlePoseAfter: 'rest', // Retourne en pause repos dès la fin du message d'accueil !
    holdMs: 2400,
  },
  {
    prompt: '« n7eb terrain f Sfax » →',
    highlight: 'Comprend le tunisien',
    pose: 'present', // Change de pause : met la tablette AFI en avant, main sur la hanche
    idlePoseAfter: 'present',
    holdMs: 3400,
  },
  {
    prompt: '« Quel est le prix du m² à Bizerte ? » →',
    highlight: 'Données officielles • 8 langues',
    pose: 'rest', // Change encore de pause : main ouverte accueillante
    idlePoseAfter: 'rest',
    holdMs: 3000,
  },
];

export function createDalilaHeroMascot(container, options = {}) {
  if (!container) throw new Error('DalilaHeroMascot: container is required');

  const opts = {
    idleSrc: options.idleSrc || '/assets/dalila-full-idle.png',
    openSrc: options.openSrc || '/assets/dalila-full-open.png',
    waveSrc: options.waveSrc || '/assets/dalila-full-wave.png',
    presentSrc: options.presentSrc || '/assets/dalila-full-present.png',
    height: options.height || 460,
    trackCursor: options.trackCursor !== false,
    autoPlay: options.autoPlay !== false,
    typingSpeedMs: options.typingSpeedMs || 38,
    script: Array.isArray(options.script) && options.script.length ? options.script : DEFAULT_HERO_SCRIPT,
    theme: options.theme || 'dark',
    onPoseChange: typeof options.onPoseChange === 'function' ? options.onPoseChange : null,
    // [AFI integration] status texts, so the site can translate them.
    labels: { online: 'Dalila • En ligne', greeting: 'Dalila vous salue...', speaking: 'Dalila parle...', ...(options.labels || {}) },
  };

  const width = Math.round(opts.height * (718 / 958));

  container.innerHTML = '';
  const root = document.createElement('div');
  root.className = 'dalila-hero-root';
  root.style.cssText = `
    position: relative;
    display: inline-flex;
    align-items: flex-end;
    justify-content: center;
    width: ${Math.max(width + 135, 430)}px;
    max-width: 100%;
    height: ${opts.height}px;
    user-select: none;
  `;

  const shadow = document.createElement('div');
  shadow.style.cssText = `
    position: absolute;
    bottom: 6px;
    left: 58%;
    transform: translateX(-50%);
    width: ${Math.round(width * 0.44)}px;
    height: 16px;
    border-radius: 999px;
    background: radial-gradient(ellipse at center, rgba(2, 6, 23, 0.38) 0%, rgba(2, 6, 23, 0) 72%);
    pointer-events: none;
  `;

  const canvasWrap = document.createElement('div');
  canvasWrap.style.cssText = `
    position: relative;
    margin-left: auto;
    width: ${width}px;
    height: ${opts.height}px;
    flex-shrink: 0;
  `;

  const isDark = opts.theme !== 'light';
  const bubble = document.createElement('div');
  bubble.style.cssText = `
    position: absolute;
    left: 0;
    top: ${Math.round(opts.height * 0.13)}px;
    width: 248px;
    max-width: 58%;
    padding: 13px 15px;
    border-radius: 16px;
    background: ${isDark ? 'rgba(15, 28, 56, 0.76)' : 'rgba(255, 255, 255, 0.94)'};
    border: 1px solid ${isDark ? 'rgba(255, 255, 255, 0.24)' : 'rgba(37, 99, 235, 0.20)'};
    box-shadow: 0 14px 34px rgba(2, 8, 28, 0.25);
    backdrop-filter: blur(14px);
    -webkit-backdrop-filter: blur(14px);
    color: ${isDark ? '#f8fafc' : '#0f172a'};
    font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    z-index: 4;
    transition: transform 0.25s ease, opacity 0.25s ease;
  `;

  const tail = document.createElement('div');
  tail.style.cssText = `
    position: absolute;
    right: -7px;
    top: 22px;
    width: 13px;
    height: 13px;
    transform: rotate(45deg);
    background: ${isDark ? 'rgba(15, 28, 56, 0.76)' : 'rgba(255, 255, 255, 0.94)'};
    border-top: 1px solid ${isDark ? 'rgba(255, 255, 255, 0.24)' : 'rgba(37, 99, 235, 0.20)'};
    border-right: 1px solid ${isDark ? 'rgba(255, 255, 255, 0.24)' : 'rgba(37, 99, 235, 0.20)'};
  `;
  bubble.appendChild(tail);

  const statusRow = document.createElement('div');
  statusRow.style.cssText = `
    display: flex;
    align-items: center;
    gap: 6px;
    margin-bottom: 6px;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.02em;
    color: ${isDark ? '#93c5fd' : '#1d4ed8'};
  `;
  const dot = document.createElement('span');
  dot.style.cssText = `
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: #22c55e;
    box-shadow: 0 0 0 3px rgba(34, 197, 94, 0.22);
    transition: background 0.2s ease, transform 0.2s ease;
  `;
  const statusLabel = document.createElement('span');
  statusLabel.textContent = opts.labels.online;
  statusRow.appendChild(dot);
  statusRow.appendChild(statusLabel);

  const line1 = document.createElement('div');
  line1.style.cssText = `
    font-size: 13.5px;
    font-weight: 500;
    line-height: 1.4;
    min-height: 19px;
    color: ${isDark ? '#e2e8f0' : '#334155'};
  `;

  const line2 = document.createElement('div');
  line2.style.cssText = `
    font-size: 14px;
    font-weight: 700;
    line-height: 1.38;
    margin-top: 4px;
    min-height: 20px;
    color: ${isDark ? '#ffffff' : '#0f172a'};
  `;

  const caret = document.createElement('span');
  caret.textContent = '|';
  caret.style.cssText = `
    display: inline-block;
    margin-left: 1px;
    font-weight: 400;
    color: ${isDark ? '#60a5fa' : '#2563eb'};
    animation: dalilaBlinkCaret 0.75s steps(1) infinite;
  `;

  if (!document.getElementById('dalila-hero-keyframes')) {
    const styleEl = document.createElement('style');
    styleEl.id = 'dalila-hero-keyframes';
    styleEl.textContent = `
      @keyframes dalilaBlinkCaret {
        0%, 49% { opacity: 1; }
        50%, 100% { opacity: 0; }
      }
    `;
    document.head.appendChild(styleEl);
  }

  bubble.appendChild(statusRow);
  bubble.appendChild(line1);
  bubble.appendChild(line2);
  root.appendChild(shadow);
  root.appendChild(bubble);
  root.appendChild(canvasWrap);
  container.appendChild(root);

  const renderer = new THREE.WebGLRenderer({
    alpha: true,
    antialias: true,
    powerPreference: 'high-performance',
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(width, opts.height, false);
  renderer.domElement.style.width = '100%';
  renderer.domElement.style.height = '100%';
  renderer.domElement.style.display = 'block';
  canvasWrap.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(28, width / opts.height, 0.1, 10);
  camera.position.set(0, 0, 4.18);

  const uniforms = {
    uTexIdle: { value: null },
    uTexOpen: { value: null },
    uTexWave: { value: null },
    uTexPresent: { value: null },
    uWRest: { value: 1 },
    uWWave: { value: 0 },
    uWPresent: { value: 0 },
    uMouthOpen: { value: 0 },
    uJawDrop: { value: 0 },
    uBlink: { value: 0 },
    uHeadYaw: { value: 0 },
    uHeadPitch: { value: 0 },
    uHeadRoll: { value: 0 },
    uBodySway: { value: 0 },
    uBreath: { value: 0 },
    uHandWave: { value: 0 },
    uWaveWeight: { value: 0 },
    uRestArmLift: { value: 0 },
    uTransitionBounce: { value: 0 },
  };

  const geometry = new THREE.PlaneGeometry(1.50, 2.00, 48, 64);
  const material = new THREE.ShaderMaterial({
    vertexShader: HERO_VERTEX_SHADER,
    fragmentShader: HERO_FRAGMENT_SHADER,
    uniforms,
    transparent: true,
    depthWrite: false,
  });

  const mesh = new THREE.Mesh(geometry, material);
  scene.add(mesh);

  const loader = new THREE.TextureLoader();
  const textures = [];
  const loadTexture = (url, key) => {
    loader.load(url, (tex) => {
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.minFilter = THREE.LinearMipmapLinearFilter;
      tex.magFilter = THREE.LinearFilter;
      tex.anisotropy = Math.min(4, renderer.capabilities.getMaxAnisotropy());
      textures.push(tex);
      uniforms[key].value = tex;
      if (key === 'uTexIdle') {
        if (!uniforms.uTexOpen.value) uniforms.uTexOpen.value = tex;
        if (!uniforms.uTexWave.value) uniforms.uTexWave.value = tex;
        if (!uniforms.uTexPresent.value) uniforms.uTexPresent.value = tex;
      }
      renderer.render(scene, camera);
    });
  };
  loadTexture(opts.idleSrc, 'uTexIdle');
  loadTexture(opts.openSrc, 'uTexOpen');
  loadTexture(opts.waveSrc, 'uTexWave');
  loadTexture(opts.presentSrc, 'uTexPresent');

  const pointer = { x: 0, y: 0, active: false };
  const onPointerMove = (e) => {
    if (!opts.trackCursor) return;
    const rect = canvasWrap.getBoundingClientRect();
    const cx = rect.left + rect.width * 0.48;
    const cy = rect.top + rect.height * 0.15;
    pointer.x = Math.max(-1, Math.min(1, (e.clientX - cx) / Math.max(window.innerWidth * 0.45, 220)));
    pointer.y = Math.max(-1, Math.min(1, (e.clientY - cy) / Math.max(window.innerHeight * 0.45, 220)));
    pointer.active = true;
  };
  const onPointerLeave = () => {
    pointer.x = 0;
    pointer.y = 0;
    pointer.active = false;
  };
  window.addEventListener('pointermove', onPointerMove, { passive: true });
  document.addEventListener('mouseleave', onPointerLeave, { passive: true });

  // [AFI integration] don't render while the mascot is scrolled out of view.
  let onScreen = true;
  const visibilityObserver = typeof IntersectionObserver !== 'undefined'
    ? new IntersectionObserver(([entry]) => { onScreen = entry.isIntersecting; })
    : null;
  visibilityObserver?.observe(canvasWrap);

  // Active pose & speech state
  let targetPose = 'wave'; // 'wave' | 'rest' | 'present'
  let isActivelySpeaking = false;
  let seqIndex = 0;
  let typingTimer = 0;
  let poseBounceEnergy = 0;
  let destroyed = false;

  const setPose = (pose) => {
    if (targetPose !== pose) {
      targetPose = pose;
      poseBounceEnergy = 1.0;
      if (opts.onPoseChange) opts.onPoseChange(pose);
    }
  };

  const setSpeakingUI = (speaking) => {
    isActivelySpeaking = speaking;
    dot.style.background = speaking ? '#38bdf8' : '#22c55e';
    dot.style.transform = speaking ? 'scale(1.25)' : 'scale(1)';
    statusLabel.textContent = speaking
      ? (targetPose === 'wave' ? opts.labels.greeting : opts.labels.speaking)
      : opts.labels.online;
  };

  const typeString = (targetEl, text, onDone) => {
    let i = 0;
    targetEl.textContent = '';
    targetEl.appendChild(caret);

    const step = () => {
      if (destroyed) return;
      if (i < text.length) {
        const ch = text[i++];
        const textNode = targetEl.firstChild && targetEl.firstChild.nodeType === 3
          ? targetEl.firstChild
          : targetEl.insertBefore(document.createTextNode(''), caret);
        textNode.nodeValue += ch;

        const isPauseChar = ch === ' ' || ch === ',' || ch === '.' || ch === '→' || ch === '!';
        const delay = opts.typingSpeedMs + (isPauseChar ? 40 : Math.random() * 24);
        typingTimer = setTimeout(step, delay);
      } else {
        onDone();
      }
    };
    step();
  };

  const finishPhrase = (item, idx) => {
    setSpeakingUI(false);
    // Return smoothly to idle/resting pose right after welcome wave!
    if (item.idlePoseAfter && item.idlePoseAfter !== targetPose) {
      setTimeout(() => {
        if (!destroyed) setPose(item.idlePoseAfter);
      }, 320);
    }
    if (opts.autoPlay) {
      typingTimer = setTimeout(() => {
        seqIndex = (idx + 1) % opts.script.length;
        runPhrase(seqIndex);
      }, item.holdMs || 3000);
    }
  };

  const runPhrase = (idx) => {
    if (destroyed) return;
    const item = opts.script[idx % opts.script.length];
    setPose(item.pose || 'rest');
    line1.textContent = '';
    line2.textContent = '';
    setSpeakingUI(true);

    // Subtle pop on speech bubble at message switch
    bubble.style.transform = 'translateY(-3px) scale(1.015)';
    setTimeout(() => {
      if (!destroyed) bubble.style.transform = 'translateY(0) scale(1)';
    }, 220);

    typeString(line1, item.prompt, () => {
      if (destroyed) return;
      if (item.highlight) {
        typingTimer = setTimeout(() => {
          typeString(line2, item.highlight, () => finishPhrase(item, idx));
        }, 180);
      } else {
        finishPhrase(item, idx);
      }
    });
  };

  setTimeout(() => {
    if (!destroyed) runPhrase(0);
  }, 300);

  let nextBlinkAt = performance.now() + 1800 + Math.random() * 2400;
  let blinkStart = -1;
  const BLINK_DURATION = 160;

  let curYaw = 0, curPitch = 0, curRoll = 0, curSway = 0, curWave = 0, curRestLift = 0;
  let curMouth = 0, curJaw = 0;
  let wRest = 0, wWave = 1, wPresent = 0;
  let rafId = 0;
  let lastTime = performance.now();
  let phase = 0;

  const animate = (now) => {
    if (destroyed) return;
    rafId = requestAnimationFrame(animate);

    const dt = Math.min(0.05, (now - lastTime) / 1000);
    lastTime = now;
    phase += dt;

    // Pose weights (snappy smooth crossfade ~220ms)
    const pRate = 1 - Math.exp(-11.0 * dt);
    wRest    += ((targetPose === 'rest'    ? 1 : 0) - wRest)    * pRate;
    wWave    += ((targetPose === 'wave'    ? 1 : 0) - wWave)    * pRate;
    wPresent += ((targetPose === 'present' ? 1 : 0) - wPresent) * pRate;
    const wSum = Math.max(0.0001, wRest + wWave + wPresent);

    // Gentle settle bounce when switching poses
    poseBounceEnergy *= Math.exp(-7.5 * dt);
    const bounce = Math.sin(poseBounceEnergy * Math.PI * 1.3) * poseBounceEnergy * 0.016;

    // Base human posture + per-pose personality
    let tYaw = Math.sin(phase * 0.45) * 0.030;
    let tPitch = Math.sin(phase * 0.62) * 0.018;
    let tRoll = Math.sin(phase * 0.36) * 0.014;
    let tSway = Math.sin(phase * 0.42) * 0.014;
    let tWave = 0;
    let tRestLift = 0;

    if (targetPose === 'wave') {
      // Cheerful back-and-forth hand wave!
      tWave = Math.sin(phase * 7.8) * 0.19;
      tRoll += 0.025 + Math.sin(phase * 3.9) * 0.018;
      tSway += 0.018;
    } else if (targetPose === 'present') {
      // Confident presenting stance angled slightly towards viewer/bubble
      tYaw -= 0.045;
      tRoll -= 0.022;
      tSway -= 0.020;
    } else {
      tRestLift = Math.sin(phase * 1.1) * 0.016;
    }

    let tMouth = 0;
    let tJaw = 0;

    if (isActivelySpeaking) {
      const syllable = 0.5 + 0.5 * Math.sin(phase * 15.5 + Math.sin(phase * 5.2) * 1.5);
      const emphasis = 0.5 + 0.5 * Math.sin(phase * 4.1);
      tMouth = 0.25 + 0.75 * syllable;
      tJaw = Math.max(0, syllable - 0.35) * emphasis;

      tPitch += Math.sin(phase * 3.9) * 0.024;
      tYaw += Math.sin(phase * 1.6) * 0.025;
      if (targetPose === 'rest') {
        tRestLift = 0.032 + Math.sin(phase * 2.5) * 0.028;
      }
    }

    if (opts.trackCursor && pointer.active) {
      tYaw += pointer.x * 0.052;
      tPitch += pointer.y * 0.036;
    }

    const s = 1 - Math.exp(-5.8 * dt);
    curYaw += (tYaw - curYaw) * s;
    curPitch += (tPitch - curPitch) * s;
    curRoll += (tRoll - curRoll) * s;
    curSway += (tSway - curSway) * s;
    curWave += (tWave - curWave) * (1 - Math.exp(-14 * dt));
    curRestLift += (tRestLift - curRestLift) * (1 - Math.exp(-5.0 * dt));

    const ms = 1 - Math.exp(-20 * dt);
    curMouth += (tMouth - curMouth) * ms;
    curJaw += (tJaw - curJaw) * ms;

    const breath = Math.sin(phase * 1.35) * 0.008;

    let blinkVal = 0;
    if (blinkStart < 0 && now >= nextBlinkAt) blinkStart = now;
    if (blinkStart >= 0) {
      const elapsed = now - blinkStart;
      if (elapsed >= BLINK_DURATION) {
        blinkStart = -1;
        nextBlinkAt = now + (Math.random() < 0.16 ? 210 : 3000 + Math.random() * 2800);
      } else {
        const p = elapsed / BLINK_DURATION;
        blinkVal = p < 0.45 ? p / 0.45 : 1 - (p - 0.45) / 0.55;
        blinkVal = blinkVal * blinkVal * (3 - 2 * blinkVal);
      }
    }

    uniforms.uWRest.value = wRest / wSum;
    uniforms.uWWave.value = wWave / wSum;
    uniforms.uWPresent.value = wPresent / wSum;
    uniforms.uWaveWeight.value = wWave / wSum;

    uniforms.uHeadYaw.value = curYaw;
    uniforms.uHeadPitch.value = curPitch;
    uniforms.uHeadRoll.value = curRoll;
    uniforms.uBodySway.value = curSway;
    uniforms.uBreath.value = breath;
    uniforms.uHandWave.value = curWave;
    uniforms.uRestArmLift.value = curRestLift;
    uniforms.uTransitionBounce.value = bounce;

    uniforms.uMouthOpen.value = curMouth;
    uniforms.uJawDrop.value = curJaw;
    uniforms.uBlink.value = blinkVal;

    if (onScreen) renderer.render(scene, camera);
  };

  rafId = requestAnimationFrame(animate);

  return {
    playPhrase(index = 0) {
      clearTimeout(typingTimer);
      seqIndex = index;
      runPhrase(index);
    },
    setPose(pose) {
      setPose(pose);
    },
    say(prompt, highlight = '', pose = 'present', idlePoseAfter = 'rest') {
      clearTimeout(typingTimer);
      setPose(pose);
      line1.textContent = '';
      line2.textContent = '';
      setSpeakingUI(true);
      typeString(line1, prompt, () => {
        if (highlight) {
          typingTimer = setTimeout(() => {
            typeString(line2, highlight, () => {
              setSpeakingUI(false);
              if (idlePoseAfter && idlePoseAfter !== pose) {
                setTimeout(() => { if (!destroyed) setPose(idlePoseAfter); }, 350);
              }
            });
          }, 160);
        } else {
          setSpeakingUI(false);
        }
      });
    },
    setTypingSpeed(ms) {
      opts.typingSpeedMs = ms;
    },
    setTrackCursor(enabled) {
      opts.trackCursor = Boolean(enabled);
      if (!opts.trackCursor) onPointerLeave();
    },
    destroy() {
      destroyed = true;
      clearTimeout(typingTimer);
      cancelAnimationFrame(rafId);
      window.removeEventListener('pointermove', onPointerMove);
      document.removeEventListener('mouseleave', onPointerLeave);
      visibilityObserver?.disconnect();
      geometry.dispose();
      material.dispose();
      textures.forEach((t) => t.dispose());
      renderer.dispose();
    },
  };
}

export class DalilaHeroMascotElement extends HTMLElement {
  connectedCallback() {
    if (this._instance) return;
    let customScript = null;
    const scriptAttr = this.getAttribute('script');
    if (scriptAttr) {
      try { customScript = JSON.parse(scriptAttr); } catch {}
    }
    this._instance = createDalilaHeroMascot(this, {
      idleSrc: this.getAttribute('idle-src') || '/assets/dalila-full-idle.png',
      openSrc: this.getAttribute('open-src') || '/assets/dalila-full-open.png',
      waveSrc: this.getAttribute('wave-src') || '/assets/dalila-full-wave.png',
      presentSrc: this.getAttribute('present-src') || '/assets/dalila-full-present.png',
      height: Number(this.getAttribute('height')) || 460,
      trackCursor: this.getAttribute('track-cursor') !== 'false',
      autoPlay: this.getAttribute('auto-play') !== 'false',
      typingSpeedMs: Number(this.getAttribute('typing-speed')) || 38,
      theme: this.getAttribute('theme') || 'dark',
      script: customScript,
    });
  }

  disconnectedCallback() {
    if (this._instance) {
      this._instance.destroy();
      this._instance = null;
    }
  }
}

if (typeof customElements !== 'undefined' && !customElements.get('dalila-hero-mascot')) {
  customElements.define('dalila-hero-mascot', DalilaHeroMascotElement);
}
