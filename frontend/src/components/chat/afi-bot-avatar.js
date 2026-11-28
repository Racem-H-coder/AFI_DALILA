import * as THREE from 'three';

const VERTEX_SHADER = /* glsl */ `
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

    // Sculpted 3D relief dome calibrated to bust portrait (face around y = +0.34)
    vec2 faceCenter = vec2(0.0, 0.34);
    vec2 d = (pos.xy - faceCenter) / vec2(0.46, 0.50);
    float r2 = dot(d, d);
    float dome = max(0.0, 1.0 - r2);
    float noseBridge = exp(-dot((pos.xy - vec2(0.0, 0.27)) / vec2(0.09, 0.14), (pos.xy - vec2(0.0, 0.27)) / vec2(0.09, 0.14))) * 0.065;
    float hairVolume = exp(-dot((pos.xy - vec2(0.0, 0.38)) / vec2(0.68, 0.62), (pos.xy - vec2(0.0, 0.38)) / vec2(0.68, 0.62))) * 0.075;
    float bustDome = exp(-dot((pos.xy - vec2(0.0, -0.42)) / vec2(0.75, 0.45), (pos.xy - vec2(0.0, -0.42)) / vec2(0.75, 0.45))) * 0.06;
    pos.z += dome * 0.20 + noseBridge + hairVolume + bustDome;

    vec3 baseNormal = normalize(vec3(-d.x * 0.40 * dome, -d.y * 0.34 * dome, 1.0));

    // Anchor shoulders, blazer, AFI badge, and resting hair tips cleanly;
    // ONLY head & neck pivot naturally above uv.y = 0.42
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

const FRAGMENT_SHADER = /* glsl */ `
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

  // Calibrated landmarks for 512x512 afi-{state}.png bust portraits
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

    // Natural upper-eyelid blink inside the round glasses lenses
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

    // Subtle 3D wrap-diffuse shading reactive to head orientation
    vec3 lightDir = normalize(vec3(0.35, 0.55, 0.85));
    float ndl = dot(normalize(vNormalView), lightDir);
    float wrapLight = clamp(0.93 + 0.10 * ndl, 0.86, 1.05);
    color *= wrapLight;

    // Subtle specular sheen across the two round eyeglass lenses
    vec2 gL = (vUv - LEFT_EYE) / vec2(0.062, 0.055);
    vec2 gR = (vUv - RIGHT_EYE) / vec2(0.062, 0.055);
    float inGlass = max(1.0 - smoothstep(0.76, 0.94, dot(gL, gL)), 1.0 - smoothstep(0.76, 0.94, dot(gR, gR)));
    if (inGlass > 0.01) {
      vec2 glintCoord = (dot(gL, gL) < dot(gR, gR)) ? gL : gR;
      float sweep = glintCoord.x * 0.7 + glintCoord.y * 0.55 - uYaw * 2.4 + uPitch * 1.6;
      float glint = exp(-pow((sweep + 0.35) * 4.5, 2.0)) * 0.085;
      color += vec3(0.95, 0.98, 1.0) * glint * inGlass;
    }

    // Subtle clean rim accent when listening or speaking
    if (uGlow > 0.001) {
      float rim = pow(clamp(1.0 - vNormalView.z, 0.0, 1.0), 2.2);
      color += uGlowColor * rim * uGlow * 0.24 * vHeadWeight;
    }

    gl_FragColor = vec4(color, tIdle.a);
    // [AFI integration] the textures are sRGB (decoded to linear when sampled):
    // convert back for the screen, otherwise the avatar renders much darker than the PNGs.
    #include <colorspace_fragment>
  }
`;

export const INTENSITY_PRESETS = {
  minimal: { yaw: 0.036, pitch: 0.024, roll: 0.014, breath: 0.005, cursor: 0.035 },
  subtle:  { yaw: 0.062, pitch: 0.040, roll: 0.022, breath: 0.008, cursor: 0.065 },
  normal:  { yaw: 0.100, pitch: 0.065, roll: 0.035, breath: 0.012, cursor: 0.110 },
};

function resolveSources(options) {
  if (options.sources) {
    const base = options.sources.idle || options.src || '/assets/afi-idle.png';
    return {
      idle: base,
      listening: options.sources.listening || base,
      thinking: options.sources.thinking || base,
      speaking: options.sources.speaking || base,
    };
  }
  if (options.src && !options.basePath) {
    return {
      idle: options.src,
      listening: options.src,
      thinking: options.src,
      speaking: options.src,
    };
  }
  const dir = (options.basePath || '/assets').replace(/\/+$/, '');
  return {
    idle: `${dir}/afi-idle.png`,
    listening: `${dir}/afi-listening.png`,
    thinking: `${dir}/afi-thinking.png`,
    speaking: `${dir}/afi-speaking.png`,
  };
}

export function createAfiBotAvatar(container, options = {}) {
  if (!container) throw new Error('AfiBotAvatar: container element is required');

  const sources = resolveSources(options);
  const opts = {
    size: options.size ?? 140,
    state: options.state || 'idle',           // 'idle' | 'listening' | 'thinking' | 'speaking'
    intensity: options.intensity || 'subtle', // 'minimal' | 'subtle' | 'normal'
    trackCursor: options.trackCursor !== false,
    paused: Boolean(options.paused),
    glowColor: options.glowColor || '#2563eb',
  };

  const renderer = new THREE.WebGLRenderer({
    alpha: true,
    antialias: true,
    powerPreference: 'high-performance',
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(opts.size, opts.size, false);
  renderer.domElement.style.width = '100%';
  renderer.domElement.style.height = '100%';
  renderer.domElement.style.display = 'block';
  renderer.domElement.style.pointerEvents = 'none';

  container.innerHTML = '';
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(27, 1, 0.1, 10);
  camera.position.set(0, 0.0, 4.25);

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

  const geometry = new THREE.PlaneGeometry(1.92, 1.92, 64, 64);
  const material = new THREE.ShaderMaterial({
    vertexShader: VERTEX_SHADER,
    fragmentShader: FRAGMENT_SHADER,
    uniforms,
    transparent: true,
    depthWrite: false,
  });

  const mesh = new THREE.Mesh(geometry, material);
  scene.add(mesh);

  const loader = new THREE.TextureLoader();
  const loadedTextures = new Map();
  const maxAniso = Math.min(4, renderer.capabilities.getMaxAnisotropy());

  const loadTex = (url, uniformKey) => {
    if (loadedTextures.has(url)) {
      uniforms[uniformKey].value = loadedTextures.get(url);
      return;
    }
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
      renderer.render(scene, camera);
    });
  };

  loadTex(sources.idle, 'uTexIdle');
  loadTex(sources.listening, 'uTexListening');
  loadTex(sources.thinking, 'uTexThinking');
  loadTex(sources.speaking, 'uTexSpeaking');

  const pointer = { x: 0, y: 0, active: false };
  const onPointerMove = (e) => {
    if (!opts.trackCursor || opts.paused) return;
    const rect = container.getBoundingClientRect();
    const cx = rect.left + rect.width * 0.5;
    const cy = rect.top + rect.height * 0.5;
    const dx = (e.clientX - cx) / Math.max(window.innerWidth * 0.45, 220);
    const dy = (e.clientY - cy) / Math.max(window.innerHeight * 0.45, 220);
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

  let nextBlinkAt = performance.now() + 1800 + Math.random() * 2600;
  let blinkStart = -1;
  const BLINK_DURATION = 160;

  let currentYaw = 0;
  let currentPitch = 0;
  let currentRoll = 0;
  let currentGlow = 0;

  let wIdle = opts.state === 'idle' ? 1 : 0;
  let wListening = opts.state === 'listening' ? 1 : 0;
  let wThinking = opts.state === 'thinking' ? 1 : 0;
  let wSpeaking = opts.state === 'speaking' ? 1 : 0;

  let rafId = 0;
  let lastTime = performance.now();
  let phase = Math.random() * Math.PI * 2;
  let destroyed = false;

  const animate = (now) => {
    if (destroyed) return;
    rafId = requestAnimationFrame(animate);

    const dt = Math.min(0.05, (now - lastTime) / 1000);
    lastTime = now;

    if (!opts.paused) {
      phase += dt;
    }

    const preset = INTENSITY_PRESETS[opts.intensity] || INTENSITY_PRESETS.subtle;

    let targetYaw = Math.sin(phase * 0.50) * preset.yaw * 0.52 + Math.sin(phase * 0.21) * preset.yaw * 0.25;
    let targetPitch = Math.sin(phase * 0.68) * preset.pitch * 0.42;
    let targetRoll = Math.sin(phase * 0.38) * preset.roll * 0.50;
    let targetGlow = 0;

    let tIdle = 0;
    let tListening = 0;
    let tThinking = 0;
    let tSpeaking = 0;

    if (opts.state === 'idle') {
      tIdle = 1;
    } else if (opts.state === 'listening') {
      tListening = 1;
      const microNod = Math.pow(Math.max(0, Math.sin(phase * 0.95)), 12) * 0.032;
      targetRoll += 0.042;
      targetPitch += -0.018 + microNod;
      targetGlow = 0.72;
    } else if (opts.state === 'thinking') {
      tThinking = 1;
      targetYaw += 0.045 + Math.sin(phase * 0.4) * 0.015;
      targetPitch -= 0.032;
      targetRoll -= 0.024;
      targetGlow = 0.45;
    } else if (opts.state === 'speaking') {
      const wordEnvelope = 0.5 + 0.5 * Math.tanh(Math.sin(phase * 1.9) * 2.2 + 0.45);
      const syllableWave = 0.5 + 0.5 * Math.sin(phase * 11.2 + Math.sin(phase * 3.7) * 1.4);
      const mouthOpen = opts.paused ? 0.65 : Math.min(1, wordEnvelope * (0.28 + 0.72 * syllableWave));

      tSpeaking = mouthOpen;
      tIdle = 1 - mouthOpen;

      targetPitch += Math.sin(phase * 3.8) * 0.024 * wordEnvelope + Math.sin(phase * 1.9) * 0.012;
      targetYaw += Math.sin(phase * 1.55) * 0.028;
      targetRoll += Math.sin(phase * 1.15) * 0.016;
      targetGlow = 0.85;
    } else {
      tIdle = 1;
    }

    if (opts.trackCursor && pointer.active && opts.state !== 'thinking') {
      targetYaw += pointer.x * preset.cursor;
      targetPitch += pointer.y * preset.cursor * 0.65;
    }

    if (opts.paused) {
      targetYaw = 0;
      targetPitch = 0;
      targetRoll = 0;
      targetGlow = 0;
    }

    const motionSmooth = 1 - Math.exp(-5.2 * dt);
    currentYaw += (targetYaw - currentYaw) * motionSmooth;
    currentPitch += (targetPitch - currentPitch) * motionSmooth;
    currentRoll += (targetRoll - currentRoll) * motionSmooth;
    currentGlow += (targetGlow - currentGlow) * motionSmooth;

    const exprRate = opts.state === 'speaking' ? 18.0 : 8.5;
    const exprSmooth = 1 - Math.exp(-exprRate * dt);
    wIdle += (tIdle - wIdle) * exprSmooth;
    wListening += (tListening - wListening) * exprSmooth;
    wThinking += (tThinking - wThinking) * exprSmooth;
    wSpeaking += (tSpeaking - wSpeaking) * exprSmooth;

    const wSum = Math.max(0.0001, wIdle + wListening + wThinking + wSpeaking);

    const breath = opts.paused ? 0 : Math.sin(phase * 1.38) * preset.breath;

    let blinkVal = 0;
    if (!opts.paused) {
      if (blinkStart < 0 && now >= nextBlinkAt) {
        blinkStart = now;
      }
      if (blinkStart >= 0) {
        const elapsed = now - blinkStart;
        if (elapsed >= BLINK_DURATION) {
          blinkStart = -1;
          const doubleBlink = Math.random() < 0.15;
          nextBlinkAt = now + (doubleBlink ? 210 : 3200 + Math.random() * 2800);
        } else {
          const p = elapsed / BLINK_DURATION;
          blinkVal = p < 0.45 ? (p / 0.45) : (1 - (p - 0.45) / 0.55);
          blinkVal = blinkVal * blinkVal * (3 - 2 * blinkVal);
        }
      }
    }

    uniforms.uYaw.value = currentYaw;
    uniforms.uPitch.value = currentPitch;
    uniforms.uRoll.value = currentRoll;
    uniforms.uBreath.value = breath;
    uniforms.uBlink.value = blinkVal;
    uniforms.uGlow.value = currentGlow;

    uniforms.uWIdle.value = wIdle / wSum;
    uniforms.uWListening.value = wListening / wSum;
    uniforms.uWThinking.value = wThinking / wSum;
    uniforms.uWSpeaking.value = wSpeaking / wSum;

    renderer.render(scene, camera);
  };

  rafId = requestAnimationFrame(animate);

  return {
    setState(state) {
      opts.state = state;
    },
    setIntensity(intensity) {
      opts.intensity = intensity;
    },
    setTrackCursor(enabled) {
      opts.trackCursor = Boolean(enabled);
      if (!opts.trackCursor) onPointerLeave();
    },
    setPaused(paused) {
      opts.paused = Boolean(paused);
    },
    setSize(size) {
      opts.size = size;
      renderer.setSize(size, size, false);
    },
    triggerBlink() {
      blinkStart = performance.now();
    },
    destroy() {
      destroyed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener('pointermove', onPointerMove);
      document.removeEventListener('mouseleave', onPointerLeave);
      geometry.dispose();
      material.dispose();
      loadedTextures.forEach((t) => t.dispose());
      loadedTextures.clear();
      renderer.dispose();
      if (renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
    },
  };
}

export class AfiBotAvatarElement extends HTMLElement {
  static get observedAttributes() {
    return ['src', 'base-path', 'size', 'state', 'intensity', 'track-cursor', 'paused', 'glow-color'];
  }

  connectedCallback() {
    if (this._instance) return;
    this.style.display = 'inline-block';
    this._syncBoxSize();
    this._instance = createAfiBotAvatar(this, {
      src: this.getAttribute('src') || undefined,
      basePath: this.getAttribute('base-path') || '/assets',
      size: Number(this.getAttribute('size')) || 120,
      state: this.getAttribute('state') || 'idle',
      intensity: this.getAttribute('intensity') || 'subtle',
      trackCursor: this.getAttribute('track-cursor') !== 'false',
      paused: this.hasAttribute('paused') && this.getAttribute('paused') !== 'false',
      glowColor: this.getAttribute('glow-color') || '#2563eb',
    });
  }

  _syncBoxSize() {
    const size = Number(this.getAttribute('size')) || 120;
    this.style.width = `${size}px`;
    this.style.height = `${size}px`;
  }

  attributeChangedCallback(name, oldVal, newVal) {
    if (!this._instance || oldVal === newVal) return;
    if (name === 'size') {
      this._syncBoxSize();
      this._instance.setSize(Number(newVal) || 120);
    } else if (name === 'state') {
      this._instance.setState(newVal || 'idle');
    } else if (name === 'intensity') {
      this._instance.setIntensity(newVal || 'subtle');
    } else if (name === 'track-cursor') {
      this._instance.setTrackCursor(newVal !== 'false');
    } else if (name === 'paused') {
      this._instance.setPaused(newVal !== null && newVal !== 'false');
    }
  }

  disconnectedCallback() {
    if (this._instance) {
      this._instance.destroy();
      this._instance = null;
    }
  }
}

if (typeof customElements !== 'undefined' && !customElements.get('afi-bot-avatar')) {
  customElements.define('afi-bot-avatar', AfiBotAvatarElement);
}
