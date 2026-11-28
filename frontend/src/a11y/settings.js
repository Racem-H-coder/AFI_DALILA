// Accessibility preferences: defaults, storage and how they are applied.
// Every visual option is a class or data attribute on <html> (styles in
// a11y.css); with everything off, <html> carries none of them, so the site
// looks exactly as designed. index.html applies the same classes before the
// app starts, so a refresh never flashes the original look.

export const STORAGE_KEY = 'dalila.a11y';

export const TEXT_MIN = 100;
export const TEXT_MAX = 200;
export const TEXT_STEP = 25;
export const TEXT_PRESETS = [
  { value: 100, key: 'text.normal' },
  { value: 125, key: 'text.large' },
  { value: 150, key: 'text.xlarge' },
];
export const RATE_MIN = 0.5;
export const RATE_MAX = 2;
export const RATE_STEP = 0.2;

export const DEFAULTS = {
  textScale: 100, // % of the normal text size
  contrast: 'none', // 'none' | 'high' | 'dark' | 'light'
  strongText: false,
  colorBlind: 'none', // 'none' | 'protanopia' | 'deuteranopia' | 'tritanopia'
  bigCursor: false,
  highlightClickables: false,
  highlightLinks: false,
  readableFont: false,
  lineSpacing: false,
  readingMode: false,
  strongFocus: false,
  clickToRead: false,
  autoRead: false,
  rate: 1,
  listenLang: 'auto', // 'auto' (site language) | 'fr' | 'en' | 'ar'
};

// Boolean options shown as a class "a11y-<name>" on <html>.
export const CLASS_OPTIONS = ['strongText', 'bigCursor', 'highlightClickables', 'highlightLinks', 'readableFont', 'lineSpacing', 'readingMode', 'strongFocus'];

export function loadSettings() {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return raw && typeof raw === 'object' ? { ...DEFAULTS, ...raw } : { ...DEFAULTS };
  } catch {
    return { ...DEFAULTS };
  }
}

export function saveSettings(s) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(s));
  } catch {
    /* private mode: settings last for this visit */
  }
}

export function applySettings(s, root = document.documentElement) {
  for (const k of CLASS_OPTIONS) root.classList.toggle(`a11y-${k}`, !!s[k]);
  // Texts grow by the scale; big titles by half of it (they are already large).
  const scale = Math.min(TEXT_MAX, Math.max(TEXT_MIN, Number(s.textScale) || 100)) / 100;
  root.classList.toggle('a11y-text-scaled', scale > 1);
  if (scale > 1) {
    root.style.setProperty('--a11y-scale', String(scale));
    root.style.setProperty('--a11y-scale-h', String(1 + (scale - 1) / 2));
  } else {
    root.style.removeProperty('--a11y-scale');
    root.style.removeProperty('--a11y-scale-h');
  }
  if (s.contrast && s.contrast !== 'none') root.dataset.a11yContrast = s.contrast;
  else delete root.dataset.a11yContrast;
  if (s.colorBlind && s.colorBlind !== 'none') root.dataset.a11yCb = s.colorBlind;
  else delete root.dataset.a11yCb;
  // One filter for both (they combine): stronger colors and/or color correction.
  const filters = [];
  if (s.contrast === 'high') filters.push('contrast(1.18) saturate(1.15)');
  if (s.colorBlind && s.colorBlind !== 'none') filters.push(`url(#a11y-cb-${s.colorBlind})`);
  if (filters.length) root.style.filter = filters.join(' ');
  else root.style.removeProperty('filter');
}
