import React, { forwardRef, useImperativeHandle, useMemo, useRef } from 'react';
import gsap from 'gsap';

// MODE C — illustrative industrial landscape (SVG). Generated from the
// property's data (category, lot count, nearby port) with a seeded layout so
// each property looks different. ALWAYS labelled as simulated by the parent.
const W = 1600;
const H = 900;

function rng(seed) {
  let s = seed % 2147483647;
  if (s <= 0) s += 2147483646;
  return () => (s = (s * 16807) % 2147483647) / 2147483647;
}

function hash(str) {
  let h = 0;
  for (let i = 0; i < str.length; i += 1) h = (h * 31 + str.charCodeAt(i)) | 0;
  return Math.abs(h) + 1;
}

const SimulatedLandscape = forwardRef(function SimulatedLandscape({ property }, ref) {
  const cam = useRef(null);
  const highlight = useRef(null);
  const tl = useRef(null);

  const layout = useMemo(() => {
    const r = rng(hash(property?.key || 'afi'));
    const cols = 6;
    const rows = 4;
    const zx = 430;
    const zy = 250;
    const cw = 120;
    const ch = 95;
    const gap = 18;
    const plots = [];
    for (let row = 0; row < rows; row += 1) {
      for (let col = 0; col < cols; col += 1) {
        const built = r() > 0.45;
        plots.push({ x: zx + col * (cw + gap), y: zy + row * (ch + gap), w: cw, h: ch, built, h3: 20 + r() * 40 });
      }
    }
    const kind = property?.kind || 'zone';
    const count = kind === 'group' ? Math.min(property.lots?.length || 2, 3) : 1;
    const startIdx = Math.floor(r() * (cols - count)) + cols * (1 + Math.floor(r() * 2));
    const targets = kind === 'zone' ? [] : Array.from({ length: count }, (_, i) => startIdx + i);
    targets.forEach((i) => (plots[i].built = false));
    const zoneRect = { x: zx - 30, y: zy - 30, w: cols * (cw + gap) - gap + 60, h: rows * (ch + gap) - gap + 60 };
    let focus;
    if (targets.length) {
      const a = plots[targets[0]];
      const b = plots[targets[targets.length - 1]];
      focus = { x: a.x, y: a.y, w: b.x + b.w - a.x, h: a.h };
    } else focus = zoneRect;
    const port = (property?.nearby || []).some((c) => c.type === 'port' && c.distance != null && c.distance <= 15);
    const trees = Array.from({ length: 70 }, () => ({ x: r() * W, y: r() * H, rad: 6 + r() * 10 }));
    return { plots, targets, zoneRect, focus, port, trees };
  }, [property]);

  const camFor = (f, padding = 2.2) => {
    const scale = Math.min(W / (f.w * padding), H / (f.h * padding), 6);
    const cx = f.x + f.w / 2;
    const cy = f.y + f.h / 2;
    return { scale, x: W / 2 - cx * scale, y: H / 2 - cy * scale };
  };

  useImperativeHandle(ref, () => ({
    play() {
      return new Promise((resolve) => {
        tl.current?.kill();
        // Skip the animation when it cannot run (reduced motion or background tab).
        const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches || document.visibilityState !== 'visible';
        const mid = camFor(layout.zoneRect, 1.25);
        const end = camFor(layout.focus, layout.targets.length ? 3 : 1.15);
        // Leave room for the arrival panel (start side on desktop).
        if (window.innerWidth >= 1024) end.x += (document.documentElement.dir === 'rtl' ? -1 : 1) * W * 0.16;
        if (reduce) {
          gsap.set(cam.current, { attr: { transform: `translate(${end.x} ${end.y}) scale(${end.scale})` } });
          gsap.set(highlight.current, { opacity: 1 });
          return resolve();
        }
        const state = { x: 0, y: 0, s: 1 };
        const apply = () => cam.current?.setAttribute('transform', `translate(${state.x} ${state.y}) scale(${state.s})`);
        tl.current = gsap
          .timeline({ onComplete: resolve })
          .to(state, { x: mid.x, y: mid.y, s: mid.scale, duration: 0.55, ease: 'power2.inOut', onUpdate: apply })
          .to(state, { x: end.x, y: end.y, s: end.scale, duration: 0.55, ease: 'power3.inOut', onUpdate: apply })
          .fromTo(highlight.current, { opacity: 0 }, { opacity: 1, duration: 0.25 }, '-=0.15');
      });
    },
    reverse() {
      return new Promise((resolve) => {
        if (!tl.current) return resolve();
        tl.current.eventCallback('onReverseComplete', resolve);
        tl.current.timeScale(1.8).reverse();
      });
    },
    reset() {
      tl.current?.kill();
      tl.current = null;
      cam.current?.setAttribute('transform', 'translate(0 0) scale(1)');
      if (highlight.current) highlight.current.style.opacity = 0;
    },
    skip() {
      tl.current?.progress(1);
    },
  }));

  const { plots, targets, zoneRect, port, trees } = layout;
  const hl = layout.focus;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid slice" className="h-full w-full" role="img" aria-label="Simulated industrial landscape">
      <defs>
        <linearGradient id="sim-ground" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#C6DBAE" />
          <stop offset="1" stopColor="#B0C09A" />
        </linearGradient>
        <linearGradient id="sim-sea" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#2C89AA" />
          <stop offset="1" stopColor="#17598B" />
        </linearGradient>
        <pattern id="sim-field" width="22" height="22" patternUnits="userSpaceOnUse" patternTransform="rotate(30)">
          <rect width="22" height="22" fill="#D7E6B5" />
          <line x1="0" y1="0" x2="0" y2="22" stroke="#B7D599" strokeWidth="6" />
        </pattern>
      </defs>
      <g ref={cam}>
        <rect width={W} height={H} fill="url(#sim-ground)" />
        <rect x="0" y="0" width="360" height={H} fill="url(#sim-field)" opacity=".8" />
        <rect x="1240" y="620" width="360" height="280" fill="url(#sim-field)" opacity=".7" />
        {port && (
          <g>
            <path d={`M1380 0 L${W} 0 L${W} ${H} L1300 ${H} Q1340 600 1360 420 Q1390 200 1380 0Z`} fill="url(#sim-sea)" />
            <rect x="1330" y="380" width="90" height="26" fill="#A4B3B9" />
            <rect x="1330" y="470" width="110" height="26" fill="#A4B3B9" />
            {[0, 1, 2].map((i) => (
              <g key={i} transform={`translate(${1350 + i * 28} 360)`}>
                <rect width="4" height="40" fill="#E94E1B" />
                <rect x="-14" width="34" height="4" fill="#E94E1B" />
              </g>
            ))}
          </g>
        )}
        {/* roads */}
        <path d={`M0 200 L${W} 170`} stroke="#E6E8F0" strokeWidth="26" />
        <path d={`M0 200 L${W} 170`} stroke="#FFED00" strokeWidth="2" strokeDasharray="24 18" />
        <path d={`M380 ${H} L420 0`} stroke="#E6E8F0" strokeWidth="18" />
        <path d={`M0 760 Q800 700 ${W} 790`} stroke="#B3B4B1" strokeWidth="6" strokeDasharray="2 10" />
        {/* zone */}
        <rect x={zoneRect.x} y={zoneRect.y} width={zoneRect.w} height={zoneRect.h} rx="14" fill="#E6E8F0" stroke="#04B4E3" strokeWidth="4" strokeDasharray="14 10" />
        {plots.map((p, i) => (
          <g key={i}>
            <rect x={p.x} y={p.y} width={p.w} height={p.h} rx="4" fill={targets.includes(i) ? '#F4E9DF' : '#D4DFE4'} stroke="#BAD4DB" strokeWidth="2" />
            {p.built && (
              <g>
                <rect x={p.x + 14} y={p.y + 14} width={p.w - 28} height={p.h - 28} fill="#ffffff" stroke="#A4B3B9" />
                <rect x={p.x + 14} y={p.y + 14} width={p.w - 28} height={(p.h - 28) * 0.35} fill="#BAD4DB" />
              </g>
            )}
          </g>
        ))}
        {trees.map((tr, i) => (
          <circle key={i} cx={tr.x} cy={tr.y} r={tr.rad} fill="#008D36" opacity={tr.x > zoneRect.x && tr.x < zoneRect.x + zoneRect.w && tr.y > zoneRect.y && tr.y < zoneRect.y + zoneRect.h ? 0 : 0.35} />
        ))}
        <g ref={highlight} style={{ opacity: 0 }}>
          <rect x={hl.x - 4} y={hl.y - 4} width={hl.w + 8} height={hl.h + 8} rx="6" fill="#E94E1B" fillOpacity=".25" stroke="#E94E1B" strokeWidth="5" />
        </g>
      </g>
    </svg>
  );
});

export default SimulatedLandscape;
