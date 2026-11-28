// "Lire au clic": reads aloud what the user clicks (or reaches with the
// keyboard), anywhere on the site, with one set of document-level listeners.
//
// 1. Find the clickable element behind the click: native controls, ARIA roles,
//    focusable elements, and any element styled as clickable (cursor: pointer),
//    such as cards, map markers or custom widgets.
// 2. Describe it like a screen reader would: kind ("Bouton", "Lien", "Onglet"…),
//    name (aria-label, label, visible text, title, image text), state (on/off,
//    open/closed, selected, current page, unavailable) and value (fields, lists).
// 3. Speak it once the page has handled the click (listeners in the capture
//    phase never block or alter the click), and only if the click did not start
//    another reading itself (e.g. "Lire la page", a chat "Écouter" button).

import { getActivity, read } from './speech';

const CLICKABLE = [
  'a[href]', 'button', 'summary', 'label', 'select', 'input:not([type="hidden"])', 'textarea',
  '[role="button"]', '[role="link"]', '[role="tab"]', '[role="menuitem"]', '[role="menuitemradio"]',
  '[role="menuitemcheckbox"]', '[role="option"]', '[role="switch"]', '[role="checkbox"]', '[role="radio"]',
  '[role="treeitem"]', '[role="slider"]', '[tabindex]:not([tabindex="-1"])', '[onclick]', '.leaflet-interactive',
].join(',');
const TEXT_BLOCK = 'h1,h2,h3,h4,h5,h6,p,li,td,th,dt,dd,figcaption,blockquote,caption,legend';
const FIELD = 'input:not([type="hidden"]),select,textarea';
const MAX_NAME = 160;

const clean = (s) => String(s || '').replace(/\s+/g, ' ').trim();
const meaningful = (s) => /[\p{L}]/u.test(s); // at least one letter: not just "154", "•" or an emoji

/** Visible text without decorative parts (aria-hidden), keeping sr-only labels. */
function visibleText(el) {
  if (!el.querySelector('[aria-hidden="true"]')) return clean(el.innerText);
  const copy = el.cloneNode(true);
  copy.querySelectorAll('[aria-hidden="true"]').forEach((x) => x.remove());
  // innerText of a detached node ignores layout; textContent is close enough here.
  return clean(copy.textContent);
}

/** The element the user meant to activate, or null for plain text / background. */
export function findClickable(target) {
  for (let el = target; el && el !== document.body && el !== document.documentElement; el = el.parentElement) {
    if (el.matches(CLICKABLE)) return el;
    const parent = el.parentElement;
    if (getComputedStyle(el).cursor === 'pointer' && (!parent || getComputedStyle(parent).cursor !== 'pointer')) return el;
  }
  return null;
}

function kindOf(el) {
  const role = el.getAttribute('role');
  const tag = el.tagName;
  if (tag === 'SELECT') return 'list';
  if (tag === 'TEXTAREA') return 'field';
  if (tag === 'INPUT') {
    const type = el.type;
    if (type === 'checkbox') return 'checkbox';
    if (type === 'radio') return 'radio';
    if (type === 'range') return 'slider';
    if (['button', 'submit', 'reset', 'image'].includes(type)) return 'button';
    return 'field';
  }
  if (role === 'switch') return 'switch';
  if (role === 'tab') return 'tab';
  if (role === 'checkbox') return 'checkbox';
  if (role === 'radio') return 'radio';
  if (role === 'option') return 'option';
  if (role === 'slider') return 'slider';
  if (role && role.startsWith('menuitem')) return 'menuitem';
  if (role === 'link' || (tag === 'A' && el.hasAttribute('href'))) return 'link';
  if (role === 'button' || tag === 'BUTTON' || tag === 'SUMMARY') return 'button';
  if (el.classList.contains('leaflet-marker-icon')) return 'marker';
  return 'clickable';
}

function labelOfField(el) {
  const aria = el.getAttribute('aria-label');
  if (aria) return clean(aria);
  const by = el.getAttribute('aria-labelledby');
  if (by) return clean(by.split(/\s+/).map((id) => document.getElementById(id)?.textContent || '').join(' '));
  if (el.id) {
    const lab = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
    if (lab) return clean(lab.textContent);
  }
  const wrap = el.closest('label');
  if (wrap) {
    const copy = wrap.cloneNode(true);
    copy.querySelectorAll('select,input,textarea,[aria-hidden="true"]').forEach((x) => x.remove());
    const txt = clean(copy.textContent);
    if (txt) return txt;
  }
  return clean(el.getAttribute('placeholder') || el.getAttribute('title') || '');
}

function nameOf(el, t) {
  const aria = el.getAttribute('aria-label');
  if (aria && meaningful(aria)) return clean(aria);
  const by = el.getAttribute('aria-labelledby');
  if (by) {
    const txt = clean(by.split(/\s+/).map((id) => document.getElementById(id)?.textContent || '').join(' '));
    if (txt) return txt;
  }
  let text = visibleText(el);
  const title = clean(el.getAttribute('title') || el.querySelector('[title]')?.getAttribute('title'));
  // A number or a symbol alone (map marker "154", icon "•") is explained by its title.
  if (!meaningful(text)) {
    const img = clean(el.querySelector('img[alt]')?.getAttribute('alt') || el.querySelector('svg title')?.textContent);
    if (title && el.classList.contains('leaflet-marker-icon') && /^\d+$/.test(text)) return `${title} — ${t('marker.lots', { n: text })}`;
    text = title || img || (aria ? clean(aria) : '') || text;
  }
  if (!meaningful(text)) return '';
  if (text.length > MAX_NAME) {
    // A whole card: its title says what it is.
    const heading = el.querySelector('h1,h2,h3,h4,h5,[role="heading"]');
    if (heading && meaningful(heading.textContent)) return clean(heading.textContent);
    const cut = text.lastIndexOf(' ', MAX_NAME);
    text = `${text.slice(0, cut > 60 ? cut : MAX_NAME)}…`;
  }
  return text;
}

function stateOf(el, kind, t) {
  const parts = [];
  const checked = el.getAttribute('aria-checked') ?? (el.matches('input[type="checkbox"],input[type="radio"]') ? String(el.checked) : null);
  if (checked != null) {
    if (kind === 'switch') parts.push(t(checked === 'true' ? 'state.on' : 'state.off'));
    else if (kind === 'radio') { if (checked === 'true') parts.push(t('state.selected')); }
    else parts.push(t(checked === 'true' ? 'state.checked' : 'state.unchecked'));
  }
  const pressed = el.getAttribute('aria-pressed');
  if (pressed === 'true' || pressed === 'false') parts.push(t(pressed === 'true' ? 'state.on' : 'state.off'));
  const expanded = el.getAttribute('aria-expanded');
  if (expanded === 'true' || expanded === 'false') parts.push(t(expanded === 'true' ? 'state.expanded' : 'state.collapsed'));
  if (el.getAttribute('aria-selected') === 'true' && kind !== 'radio') parts.push(t('state.selected'));
  const current = el.getAttribute('aria-current');
  if (current && current !== 'false') parts.push(t('state.current'));
  if (el.disabled || el.getAttribute('aria-disabled') === 'true') parts.push(t('state.disabled'));
  return parts;
}

function valueOf(el, kind) {
  if (kind === 'list') return clean(el.selectedOptions?.[0]?.textContent);
  if (kind === 'slider') return clean(el.getAttribute('aria-valuetext') || el.value);
  if (kind === 'field') return clean(el.value);
  return '';
}

/** What to say for an element: "Bouton : Menu, déplié", "Liste : Gouvernorat — Sfax"… */
export function describe(el, t) {
  if (!el || !(el instanceof Element)) return '';
  if (el.getAttribute('data-a11y-label')) return clean(el.getAttribute('data-a11y-label'));
  // A label speaks for its field (clicking "Gouvernorat" reads the list).
  if (el.tagName === 'LABEL') {
    const field = el.control || el.querySelector(FIELD);
    if (field) return describe(field, t);
  }
  const kind = kindOf(el);
  const name = el.matches(FIELD) ? labelOfField(el) : nameOf(el, t);
  const value = valueOf(el, kind);
  if (!name && !value) return '';
  const prefix = kind === 'clickable' || kind === 'marker' ? '' : `${t(`prefix.${kind}`)} : `;
  let out = prefix + (name || '');
  if (value && value !== name) out += `${name ? ' — ' : ''}${value}`;
  else if (kind === 'field' && !value) out += ` — ${t('state.empty')}`;
  const state = stateOf(el, kind, t);
  if (state.length) out += `, ${state.join(', ')}`;
  return out;
}

/** Text of a non-clickable block the user clicked (a paragraph, a title…). */
function describeText(target) {
  const block = target.closest(TEXT_BLOCK);
  if (block) return clean(block.innerText).slice(0, 600);
  // Only the element's own text, never a whole section clicked in its margin.
  const own = [...target.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
  const txt = own ? clean(target.innerText) : '';
  return txt.length <= 400 ? txt : '';
}

/**
 * Installs the listeners. Returns a function that removes them.
 * Elements (or areas) marked data-a11y-noread are never read: audio controls,
 * microphones, the reading controls themselves.
 */
export function installClickToRead(t) {
  let keyboard = false;
  let last = { text: '', at: 0 };

  const speak = (el, getText) => {
    const before = getActivity();
    // After the page's own handlers (navigation, opening a panel…): their
    // effects never cut the reading, and a click that starts its own reading wins.
    setTimeout(() => {
      if (getActivity() !== before) return;
      const text = getText();
      if (!text || !meaningful(text)) return;
      const now = Date.now();
      if (text === last.text && now - last.at < 800) return; // label + field, focus + click
      last = { text, at: now };
      read([{ text, el: el?.isConnected ? el : null }], 'click');
    }, 80);
  };

  const onClick = (e) => {
    const target = e.target instanceof Element ? e.target : e.target?.parentElement;
    if (!target || target.closest('[data-a11y-noread]')) return;
    const el = findClickable(target);
    if (el) {
      const before = describe(el, t); // in case the click removes the element
      speak(el, () => (el.isConnected ? describe(el, t) : '') || before);
    } else {
      const text = describeText(target);
      speak(target.closest(TEXT_BLOCK) || target, () => text);
    }
  };
  // A new value chosen in a list, a box (un)checked, a slider released.
  const onChange = (e) => {
    const el = e.target;
    if (!(el instanceof Element) || !el.matches('select,input[type="checkbox"],input[type="radio"],input[type="range"]')) return;
    if (el.closest('[data-a11y-noread]')) return;
    speak(el, () => describe(el, t));
  };
  const onKey = (e) => {
    if (e.key === 'Tab' || e.key.startsWith('Arrow')) keyboard = true;
  };
  const onPointer = (e) => {
    keyboard = false;
    // A disabled control receives no click: say what it is and that it is unavailable.
    const target = e.target instanceof Element ? e.target : null;
    const off = target?.closest(':disabled,[aria-disabled="true"]');
    if (off && !off.closest('[data-a11y-noread]')) speak(off, () => describe(off, t));
  };
  const onFocus = (e) => {
    if (!keyboard) return;
    const el = e.target instanceof Element ? e.target : null;
    if (!el || el === document.body || el.closest('[data-a11y-noread]')) return;
    speak(el, () => describe(el, t));
  };

  document.addEventListener('click', onClick, true);
  document.addEventListener('change', onChange, true);
  document.addEventListener('keydown', onKey, true);
  document.addEventListener('pointerdown', onPointer, true);
  document.addEventListener('focusin', onFocus, true);
  return () => {
    document.removeEventListener('click', onClick, true);
    document.removeEventListener('change', onChange, true);
    document.removeEventListener('keydown', onKey, true);
    document.removeEventListener('pointerdown', onPointer, true);
    document.removeEventListener('focusin', onFocus, true);
  };
}
