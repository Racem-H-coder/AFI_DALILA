import React, { useEffect, useRef, useState } from 'react';
import { useApp } from '../../state/AppContext';

// Dalila on the landing hero — the "Dalila Hero Mascot" kit (dalila-hero-mascot.js,
// Three.js): 4 full-body poses cross-faded (rest, speaking, wave, AFI tablet),
// a speech bubble typing a looping script with a pose per sentence, lips synced
// to the typing, blinking, breathing, body sway and the head following the cursor.
//
// Integration choices:
// - the kit starts only when the mascot is on screen (below lg the hero hides it,
//   so phones never load it);
// - the kit's texts come from the site's translations;
// - until it is ready — and with reduced motion or without WebGL — the still
//   rest pose is shown, with the former static bubble.

const BASE = '/assets/dalila-hero';
const SOURCES = {
  idleSrc: `${BASE}/dalila-full-idle.png`,
  openSrc: `${BASE}/dalila-full-open.png`,
  waveSrc: `${BASE}/dalila-full-wave.png`,
  presentSrc: `${BASE}/dalila-full-present.png`,
};
// Kit geometry: canvas height H, width from the 718×958 images; the kit adds 135 px for the bubble.
const H = 470;
const W = Math.round(H * (718 / 958));
const ROOT_W = Math.max(W + 135, 430);
// The kit's camera (fov 28°, distance 4.18) draws the 2-unit-tall image at ~96% of its canvas.
const KIT_SCALE = 2 / (2 * 4.18 * Math.tan((14 * Math.PI) / 180));

const preload = (src) =>
  new Promise((resolve) => {
    const img = new Image();
    img.onload = img.onerror = resolve;
    img.src = src;
  });

// On large screens (where the hero shows the mascot), start downloading the kit
// as soon as the app starts, in parallel with everything else.
const isLarge = typeof window !== 'undefined' && !!window.matchMedia?.('(min-width: 1024px)').matches;
const wantsKit = isLarge && !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
let kitModule = wantsKit ? import('./dalila-hero-mascot.js') : null;
const loadKit = () => (kitModule ??= import('./dalila-hero-mascot.js'));

/** Resolves once the kit's canvas really shows Dalila (its textures are drawn). */
function whenDrawn(host, timeoutMs = 3000) {
  return new Promise((resolve) => {
    const probe = document.createElement('canvas');
    probe.width = 24;
    probe.height = 32;
    const g = probe.getContext('2d', { willReadFrequently: true });
    const t0 = performance.now();
    const check = () => {
      const cv = host.querySelector('canvas');
      if (cv && cv.width) {
        g.clearRect(0, 0, probe.width, probe.height);
        g.drawImage(cv, 0, 0, probe.width, probe.height); // same frame as the kit's render
        const d = g.getImageData(0, 0, probe.width, probe.height).data;
        for (let i = 3; i < d.length; i += 4) if (d[i] > 0) return resolve();
      }
      if (performance.now() - t0 > timeoutMs) return resolve();
      requestAnimationFrame(check);
    };
    requestAnimationFrame(check);
  });
}

export default function DalilaHero({ alt }) {
  const { t, lang } = useApp();
  const wrapRef = useRef(null);
  const hostRef = useRef(null);
  const [ready, setReady] = useState(false);
  const [still, setStill] = useState(() => !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);

  useEffect(() => {
    if (still) return undefined;
    const wrap = wrapRef.current;
    if (!wrap) return undefined;
    let alive = true;
    let ctrl = null;
    const script = [
      { prompt: t('mascot.s0'), highlight: t('mascot.h0'), pose: 'wave', idlePoseAfter: 'rest', holdMs: 2400 },
      { prompt: '« n7eb terrain f Sfax » →', highlight: t('cap.lang.t'), pose: 'present', idlePoseAfter: 'present', holdMs: 3400 },
      { prompt: t('mascot.s2'), highlight: t('mascot.h2'), pose: 'rest', idlePoseAfter: 'rest', holdMs: 3000 },
    ];
    const io = new IntersectionObserver(([e]) => {
      if (!e.isIntersecting) return;
      io.disconnect();
      // Images first (cached), so the kit never shows an empty frame.
      Promise.all([loadKit(), ...Object.values(SOURCES).map(preload)])
        .then(([{ createDalilaHeroMascot }]) => {
          if (!alive || !hostRef.current) return;
          try {
            ctrl = createDalilaHeroMascot(hostRef.current, {
              ...SOURCES,
              height: H,
              theme: 'dark',
              trackCursor: true,
              autoPlay: true,
              typingSpeedMs: 38,
              script,
              labels: { online: t('mascot.online'), greeting: t('mascot.greeting'), speaking: t('mascot.speaking') },
            });
            // Swap from the still image only once the animation is actually drawn: no blank frame.
            whenDrawn(hostRef.current).then(() => alive && setReady(true));
          } catch {
            setStill(true); // WebGL unavailable
          }
        })
        .catch(() => setStill(true));
    });
    io.observe(wrap);
    return () => {
      alive = false;
      io.disconnect();
      ctrl?.destroy();
      setReady(false);
    };
  }, [lang, still]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div ref={wrapRef} className="absolute inset-x-0 bottom-0 flex justify-center">
      <div className="relative max-w-full" style={{ width: ROOT_W, height: H }}>
        {!still && <div ref={hostRef} className="absolute inset-0" aria-hidden />}
        {/* Still image while the animation loads (and as the fallback): the kit's first
            frame — wave pose (rest pose for the static fallback), same place and same
            ~96% scale as the kit draws it — so the swap to the animation is seamless. */}
        {/* Only rendered on large screens (below lg the hero hides the mascot): phones
            never download it, and on desktop it loads eagerly with high priority. */}
        {(!ready || still) && isLarge && (
          <div className="absolute inset-0 flex justify-end">
            <img
              src={still ? SOURCES.idleSrc : SOURCES.waveSrc}
              alt={alt}
              fetchpriority="high"
              style={{ width: W, height: H, transform: `scale(${KIT_SCALE})` }}
              className="max-w-none"
              draggable={false}
            />
          </div>
        )}
        {ready && <span className="sr-only">{alt}</span>}
        {still && (
          <div className="glass absolute start-0 top-16 max-w-[230px] rounded-2xl rounded-es-md p-3 text-sm shadow-lift">
            « n7eb terrain f Sfax » → <strong>{t('cap.lang.t')}</strong>
          </div>
        )}
      </div>
    </div>
  );
}
