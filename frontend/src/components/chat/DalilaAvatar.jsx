import React, { useEffect, useRef, useState } from 'react';

// Official Dalila character: the 3D animated bust (public/assets/dalila/afi-*.png
// rendered by afi-bot-avatar.js with Three.js: head motion, blinking, breathing,
// lips when speaking). Three.js is loaded on demand; until it is ready — or if
// WebGL is unavailable — the still portrait is shown instead.
// - `animated` (launcher, chat header): its own renderer, so it can follow
//   `state` ('idle' | 'listening' | 'thinking' | 'speaking').
// - Default (small avatars next to every message, landing page): ONE shared
//   renderer drawn into each avatar. Browsers allow ~16 WebGL contexts, so one
//   context per message would break long chats; this way any number of avatars
//   costs a single context, and avatars outside the screen are not redrawn.

const BASE = '/assets/dalila';
// The bust portrait is zoomed so the face fills the circle like the former crop.
const ZOOM = 1.7;
const EYES_Y = 0.3; // eyes at ~30% from the top of the rendered portrait
const EYES_TARGET = 0.42; // ...placed at ~42% of the circle

/** Position of the zoomed portrait inside a circle of `size` px (face centred). */
function portraitBox(size) {
  const w = Math.round(size * ZOOM);
  return { w, box: { width: w, height: w, left: (size - w) / 2, top: EYES_TARGET * size - EYES_Y * w } };
}

function AnimatedBust({ size, state }) {
  const host = useRef(null);
  const inst = useRef(null);
  const [ready, setReady] = useState(false);
  const { w, box } = portraitBox(size);

  useEffect(() => {
    let alive = true;
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    import('./afi-bot-avatar.js')
      .then(({ createAfiBotAvatar }) => {
        if (!alive || !host.current) return;
        try {
          inst.current = createAfiBotAvatar(host.current, {
            basePath: BASE,
            size: w,
            state,
            intensity: 'subtle',
            trackCursor: true,
            paused: !!reduced,
            glowColor: '#00a3c4',
          });
          setReady(true);
        } catch {
          /* WebGL unavailable: keep the still portrait */
        }
      })
      .catch(() => {});
    return () => {
      alive = false;
      inst.current?.destroy();
      inst.current = null;
    };
  }, [w]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    inst.current?.setState(state);
  }, [state]);

  return (
    <>
      {!ready && (
        <img src={`${BASE}/afi-idle.png`} alt="" aria-hidden className="absolute max-w-none" style={box} draggable={false} />
      )}
      <span ref={host} className="absolute block" style={box} aria-hidden />
    </>
  );
}

// ---------- Shared renderer for the small avatars ----------
const SHARED_SIZE = 72; // css px of the shared render (x devicePixelRatio, max 2)
const shared = { subs: new Set(), inst: null, canvas: null, raf: 0, gen: 0, starting: false, idleTimer: 0 };

function startShared() {
  if (shared.inst || shared.starting) return;
  shared.starting = true;
  const gen = ++shared.gen;
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  import('./afi-bot-avatar.js')
    .then(({ createAfiBotAvatar }) => {
      shared.starting = false;
      if (!shared.subs.size || shared.inst) return;
      if (gen !== shared.gen) {
        startShared(); // stopped while loading, then needed again
        return;
      }
      try {
        const host = document.createElement('div'); // off-document: drawn into each avatar below
        shared.inst = createAfiBotAvatar(host, {
          // 'normal' (a preset of the kit): at 32 px the 'subtle' motion is barely visible.
          basePath: BASE, size: SHARED_SIZE, state: 'idle', intensity: 'normal', trackCursor: false, paused: !!reduced,
        });
        shared.canvas = host.querySelector('canvas');
        // Registered after the avatar's own frame callback, so each frame is copied
        // right after it is rendered (the WebGL buffer is still valid at that point).
        const loop = () => {
          shared.raf = requestAnimationFrame(loop);
          shared.subs.forEach((draw) => draw(shared.canvas));
        };
        shared.raf = requestAnimationFrame(loop);
      } catch {
        /* WebGL unavailable: avatars keep the still portrait */
      }
    })
    .catch(() => {
      shared.starting = false;
    });
}

function stopShared() {
  shared.gen += 1;
  cancelAnimationFrame(shared.raf);
  shared.inst?.destroy();
  shared.inst = null;
  shared.canvas = null;
}

function subscribeShared(draw) {
  clearTimeout(shared.idleTimer);
  shared.subs.add(draw);
  startShared();
  return () => {
    shared.subs.delete(draw);
    // Keep it alive briefly: avatars unmount/remount when the chat re-renders or reopens.
    if (!shared.subs.size) shared.idleTimer = setTimeout(() => !shared.subs.size && stopShared(), 4000);
  };
}

function SharedBust({ size }) {
  const ref = useRef(null);
  const [ready, setReady] = useState(false);
  const { w, box } = portraitBox(size);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return undefined;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(w * dpr);
    const ctx = canvas.getContext('2d');
    let visible = true;
    let shown = false;
    const io = 'IntersectionObserver' in window ? new IntersectionObserver(([e]) => { visible = e.isIntersecting; }) : null;
    io?.observe(canvas);
    const unsubscribe = subscribeShared((src) => {
      if (!visible || !src) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(src, 0, 0, canvas.width, canvas.height);
      if (!shown) {
        shown = true;
        setReady(true);
      }
    });
    return () => {
      unsubscribe();
      io?.disconnect();
    };
  }, [w]);

  return (
    <>
      {!ready && <img src={`${BASE}/afi-idle.png`} alt="" aria-hidden className="absolute max-w-none" style={box} draggable={false} />}
      <canvas ref={ref} className="absolute" style={box} aria-hidden />
    </>
  );
}

export default function DalilaAvatar({ size = 40, ring = true, status, animated = false, state = 'idle' }) {
  return (
    <span
      className={`relative inline-block shrink-0 overflow-hidden rounded-full bg-gradient-to-b from-afi-softcyan to-white ${
        ring ? 'ring-2 ring-afi-cyan ring-offset-2 ring-offset-white' : ''
      }`}
      style={{ width: size, height: size }}
      role="img"
      aria-label="Dalila"
    >
      {animated ? (
        <AnimatedBust size={size} state={state} />
      ) : (
        <SharedBust size={size} />
      )}
      {status && (
        <span
          className="absolute bottom-0 end-0 h-3 w-3 rounded-full border-2 border-white bg-afi-green"
          aria-hidden
        />
      )}
    </span>
  );
}
