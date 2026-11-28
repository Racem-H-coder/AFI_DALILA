// Lets a floating window be moved with the mouse (or a finger / pen) by its
// handle, e.g. the chat window by its header.
// - Only on screens wide enough for a floating window (below `minWidth` the
//   window is full screen and stays put).
// - The window always stays fully inside the screen (also after a resize).
// - Clicks on buttons/links/fields inside the handle keep working normally.
// - Double-click on the handle: back to the original place.
// - The position is kept for the browser session.
import { useCallback, useEffect, useRef, useState } from 'react';

const MARGIN = 8; // px kept between the window and the screen edges
const INTERACTIVE = 'button,a,input,select,textarea,label,[role="button"]';

function loadPos(key) {
  try {
    const p = JSON.parse(sessionStorage.getItem(key));
    return p && Number.isFinite(p.x) && Number.isFinite(p.y) ? p : { x: 0, y: 0 };
  } catch {
    return { x: 0, y: 0 };
  }
}

export function useDraggableWindow({ enabled = true, storageKey, minWidth = 640 }) {
  const ref = useRef(null);
  const [pos, setPos] = useState(() => (storageKey ? loadPos(storageKey) : { x: 0, y: 0 }));
  const [dragging, setDragging] = useState(false);
  const [wide, setWide] = useState(() => typeof window !== 'undefined' && window.innerWidth >= minWidth);
  const posRef = useRef(pos);
  posRef.current = pos;
  const drag = useRef(null);
  const active = enabled && wide;

  /** The offset closest to (x, y) that keeps the whole window on screen. */
  const clamp = useCallback((x, y) => {
    const el = ref.current;
    if (!el) return { x, y };
    const r = el.getBoundingClientRect();
    const baseLeft = r.left - posRef.current.x; // where the window sits without offset
    const baseTop = r.top - posRef.current.y;
    const minX = MARGIN - baseLeft;
    const maxX = window.innerWidth - MARGIN - (baseLeft + r.width);
    const minY = MARGIN - baseTop;
    const maxY = window.innerHeight - MARGIN - (baseTop + r.height);
    return {
      x: Math.round(Math.max(minX, Math.min(maxX, x))),
      y: Math.round(Math.max(minY, Math.min(maxY, y))),
    };
  }, []);

  // Screen resized: switch on/off, and pull the window back inside if needed.
  useEffect(() => {
    const onResize = () => {
      setWide(window.innerWidth >= minWidth);
      setPos((p) => clamp(p.x, p.y));
    };
    window.addEventListener('resize', onResize);
    // A position saved on a bigger screen may be off this one.
    requestAnimationFrame(() => setPos((p) => clamp(p.x, p.y)));
    return () => window.removeEventListener('resize', onResize);
  }, [clamp, minWidth]);

  useEffect(() => {
    if (!storageKey || dragging) return;
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(pos));
    } catch {
      /* storage unavailable: the position lasts until the window closes */
    }
  }, [pos, dragging, storageKey]);

  const onPointerDown = (e) => {
    if (!active || e.button !== 0 || e.target.closest(INTERACTIVE)) return;
    e.preventDefault(); // no text selection while dragging
    try {
      e.currentTarget.setPointerCapture(e.pointerId); // keep following the mouse outside the header
    } catch {
      /* pointer already gone: the drag still works while over the header */
    }
    drag.current = { sx: e.clientX, sy: e.clientY, ox: posRef.current.x, oy: posRef.current.y };
    setDragging(true);
  };
  const onPointerMove = (e) => {
    const d = drag.current;
    if (!d) return;
    setPos(clamp(d.ox + e.clientX - d.sx, d.oy + e.clientY - d.sy));
  };
  const end = (e) => {
    if (!drag.current) return;
    drag.current = null;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      /* not captured */
    }
    setDragging(false);
  };
  const onDoubleClick = (e) => {
    if (!active || e.target.closest(INTERACTIVE)) return;
    setPos({ x: 0, y: 0 });
  };

  return {
    ref,
    dragging,
    style: active && (pos.x || pos.y) ? { transform: `translate(${pos.x}px, ${pos.y}px)` } : undefined,
    handleProps: active
      ? { onPointerDown, onPointerMove, onPointerUp: end, onPointerCancel: end, onDoubleClick }
      : {},
    handleClass: active ? (dragging ? 'cursor-grabbing select-none' : 'cursor-grab') : '',
  };
}
