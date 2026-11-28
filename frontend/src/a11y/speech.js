// Text-to-speech engine of the accessibility center (browser SpeechSynthesis).
//
// - Reading = a queue of blocks (page, headings, selection), read one sentence
//   at a time: long utterances are cut by some browsers, and a sentence is the
//   unit we can pause and resume reliably everywhere (pause = cancel and resume
//   from the start of the current sentence).
// - "say" = a short message from Dalila (confirmation, announcement). It pauses
//   the reading; `resume: true` continues the reading afterwards.
// - Each block is read with a voice of its own language (fr / en / ar,
//   detected from the text). Without a browser voice for that language, the
//   site's existing voice service (/api/voice/tts) is used in live mode;
//   otherwise the block is skipped and `onNoVoice` is reported (a visible
//   message), never a silent failure.

import { DATA_MODE, synthesize } from '../services/api';

const synth = typeof window !== 'undefined' ? window.speechSynthesis : null;
export const ttsSupported = !!synth && typeof window.SpeechSynthesisUtterance !== 'undefined';

const SPEECH_CODE = { fr: 'fr-FR', en: 'en-US', ar: 'ar-SA' };

// Function words plus the words of Dalila's commands (short commands have few function words).
const FR_WORDS = new Set(('le la les des un une du de et est sont pour avec dans sur au aux vous nous que qui pas plus ce cette ces mon ma mes votre vos moi ' +
  'terrain terrains bienvenue rechercher accueil texte agrandir agrandis réduire réduis lis lire arrête arrêter reprends reprendre parle lentement vite ' +
  'ouvre ouvrir retourne va active activer désactive désactiver curseur liens aide aide-moi naviguer mode lecture contraste élevé sombre clair police ' +
  'interligne surligne surligner descends monte réinitialiser zones industrielles avantages démarches comparaison').split(' '));
const EN_WORDS = new Set(('the and is are for with in on to of you we that which not more this these my your our me find land welcome search home what how ' +
  'text bigger smaller larger increase decrease read reading slower faster open go back turn off enable disable resume continue cursor links ' +
  'help navigate high contrast dark light font spacing highlight scroll down up reset industrial zones advantages procedures comparison please').split(' '));

/** 'ar' | 'fr' | 'en' for a text (Arabic script, else French/English function words). */
export function detectLang(text, fallback = 'fr') {
  const s = String(text || '');
  const arabic = (s.match(/[؀-ۿݐ-ݿ]/g) || []).length;
  const latin = (s.match(/[A-Za-zÀ-ÿ]/g) || []).length;
  if (arabic && arabic >= latin * 0.5) return 'ar';
  if (!latin) return fallback;
  let fr = 0;
  let en = 0;
  for (const w of s.toLowerCase().split(/[^a-zà-ÿ']+/)) {
    if (FR_WORDS.has(w)) fr += 1;
    if (EN_WORDS.has(w)) en += 1;
  }
  if (/[àâçéèêëîïôûùüÿœ]/i.test(s)) fr += 1;
  if (fr === en) return fallback === 'ar' ? 'fr' : fallback;
  return fr > en ? 'fr' : 'en';
}

let voicesCache = [];
function loadVoices() {
  voicesCache = synth?.getVoices?.() || [];
  return voicesCache;
}
if (synth) {
  loadVoices();
  synth.addEventListener?.('voiceschanged', () => {
    loadVoices();
    emit();
  });
}

/** Voices available for a language ('fr' | 'en' | 'ar'). */
export function voicesFor(lang) {
  const base = String(lang || 'fr').slice(0, 2).toLowerCase();
  return (voicesCache.length ? voicesCache : loadVoices()).filter((v) => v.lang?.toLowerCase().replace('_', '-').startsWith(base));
}

// Preferred regional variants, best first (Tunisian Arabic first for this site).
const REGIONS = { fr: ['fr-fr', 'fr-be', 'fr-ch', 'fr-ca'], en: ['en-us', 'en-gb'], ar: ['ar-tn', 'ar-sa', 'ar-eg'] };

/** The best installed voice for a language, chosen automatically. */
function pickVoice(lang) {
  const list = voicesFor(lang);
  if (!list.length) return null;
  const regions = REGIONS[lang] || [];
  const score = (v) => {
    const code = v.lang?.toLowerCase().replace('_', '-');
    const r = regions.indexOf(code);
    let s = r < 0 ? 0 : (regions.length - r) * 2; // right regional variant
    if (/natural|neural|online|google|premium|enhanced/i.test(v.name)) s += 10; // natural-sounding voices
    if (v.default) s += 1;
    return s;
  };
  return [...list].sort((a, b) => score(b) - score(a))[0];
}

/** The voice that will be used for each language (shown in the accessibility center). */
export function autoVoice(lang) {
  return pickVoice(lang);
}

/** Sentences of at most ~220 characters (keeps a whole sentence when possible). */
function sentences(text) {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  if (!clean) return [];
  const parts = clean.match(/[^.!?؟…]+[.!?؟…]*\s*/g) || [clean];
  const out = [];
  for (const p of parts) {
    let s = p.trim();
    while (s.length > 220) {
      let cut = s.lastIndexOf(' ', 220);
      if (cut < 80) cut = 220;
      out.push(s.slice(0, cut));
      s = s.slice(cut).trim();
    }
    if (s) out.push(s);
  }
  return out;
}

// ---------------- state ----------------
const state = {
  status: 'idle', // 'idle' | 'reading' | 'paused' | 'saying'
  index: 0, // current block
  total: 0,
  source: null, // 'page' | 'headings' | 'selection' | 'click' | …
  lang: null, // language detected for the text being spoken ('fr' | 'en' | 'ar')
};
let queue = []; // [{ text, lang, el, parts: [..], part }]
let saying = null; // { text, lang, resume }
let token = 0; // invalidates callbacks of cancelled utterances
let opts = { rate: 1, fallbackLang: 'fr', onNoVoice: null, onEnd: null };
let currentEl = null;
let lastSay = { text: '', at: 0 };
const listeners = new Set();

function emit() {
  const snap = { ...state };
  listeners.forEach((fn) => fn(snap));
}
export function subscribe(fn) {
  listeners.add(fn);
  fn({ ...state });
  return () => listeners.delete(fn);
}
export function getState() {
  return { ...state };
}
export function configure(next) {
  opts = { ...opts, ...next };
}

function mark(el) {
  if (currentEl === el) return;
  currentEl?.classList.remove('a11y-reading-now');
  currentEl = el || null;
  if (currentEl?.isConnected) {
    currentEl.classList.add('a11y-reading-now');
    const r = currentEl.getBoundingClientRect();
    if (r.top < 70 || r.bottom > window.innerHeight - 20) currentEl.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }
}

let audio = null; // backend voice being played (fallback)
function cancelAudio() {
  synth?.cancel();
  if (audio) {
    audio.onended = null;
    audio.pause();
    audio = null;
  }
}

/** Fallback: the site's existing voice service (POST /api/voice/tts, live mode only). */
async function utterWithBackend(text, lang, my, onDone) {
  try {
    const url = await synthesize({ text, lang, script: lang === 'ar' ? 'arabic' : 'latin' });
    if (my !== token) return;
    if (!url) throw new Error('no audio');
    const a = new Audio(url);
    audio = a;
    a.playbackRate = Math.min(2, Math.max(0.5, opts.rate || 1));
    a.onended = () => {
      URL.revokeObjectURL(url);
      if (my === token) onDone(true);
    };
    await a.play();
  } catch {
    if (my !== token) return;
    opts.onNoVoice?.(lang);
    onDone(false);
  }
}

function utter(text, lang, onDone) {
  const my = ++token;
  const voice = pickVoice(lang);
  if (state.lang !== lang) {
    state.lang = lang;
    emit();
  }
  if (!voice && voicesCache.length) {
    // The browser has voices, but none for this language: use the site's voice
    // service when available, else say so instead of mispronouncing.
    if (DATA_MODE === 'live') utterWithBackend(text, lang, my, onDone);
    else {
      opts.onNoVoice?.(lang);
      setTimeout(() => my === token && onDone(false), 0);
    }
    return;
  }
  const u = new SpeechSynthesisUtterance(text);
  u.lang = voice?.lang || SPEECH_CODE[lang] || 'fr-FR';
  if (voice) u.voice = voice;
  u.rate = opts.rate || 1;
  u.onend = () => my === token && onDone(true);
  u.onerror = (e) => {
    if (my !== token) return;
    if (e.error === 'interrupted' || e.error === 'canceled') return;
    onDone(false);
  };
  synth.speak(u);
}

function playCurrent() {
  if (state.status !== 'reading') return;
  const block = queue[state.index];
  if (!block) {
    finishReading(true);
    return;
  }
  mark(block.el);
  const part = block.parts[block.part];
  if (part == null) {
    state.index += 1;
    emit();
    playCurrent();
    return;
  }
  utter(part, block.lang, (ok) => {
    if (ok) block.part += 1;
    else block.part = block.parts.length; // skip a block that cannot be read
    if (block.part >= block.parts.length) {
      state.index += 1;
      emit();
    }
    playCurrent();
  });
}

function finishReading(natural) {
  mark(null);
  const src = state.source;
  queue = [];
  Object.assign(state, { status: 'idle', index: 0, total: 0, source: null, lang: null });
  emit();
  if (natural) opts.onEnd?.(src);
}

/**
 * Read blocks aloud: [{ text, el?, lang? }]. Replaces any current reading.
 */
export function read(blocks, source = 'page') {
  if (!ttsSupported) return false;
  activity += 1;
  token += 1;
  cancelAudio();
  saying = null;
  queue = blocks
    .map((b) => ({ ...b, lang: b.lang || detectLang(b.text, opts.fallbackLang), parts: sentences(b.text), part: 0 }))
    .filter((b) => b.parts.length);
  if (!queue.length) return false;
  Object.assign(state, { status: 'reading', index: 0, total: queue.length, source });
  emit();
  playCurrent();
  return true;
}

export function pause() {
  if (state.status !== 'reading') return false;
  token += 1;
  cancelAudio();
  state.status = 'paused';
  emit();
  return true;
}

export function resume() {
  if (state.status !== 'paused' || !queue.length) return false;
  state.status = 'reading';
  emit();
  playCurrent();
  return true;
}

export function stop() {
  token += 1;
  cancelAudio();
  saying = null;
  finishReading(false);
}

/** Apply a new speed now: the current sentence restarts at that speed. */
export function setRate(rate) {
  opts.rate = rate;
  if (state.status === 'reading') {
    token += 1;
    cancelAudio();
    playCurrent();
  }
}

export const hasReading = () => queue.length > 0 && (state.status === 'reading' || state.status === 'paused');

// Counts every reading or message started: lets "Lire au clic" see that a click
// started a reading of its own (and not override it).
let activity = 0;
export const getActivity = () => activity;

/**
 * A short message from Dalila. Pauses the reading; `resume` continues it after.
 * `dedupe` (ms): skip if the same text was said that recently.
 * `polite`: don't interrupt an ongoing reading or message; skip instead.
 */
export function say(text, { lang, resume: resumeAfter = false, dedupe = 0, polite = false, onDone } = {}) {
  const clean = String(text || '').trim();
  if (!ttsSupported || !clean) return false;
  const now = Date.now();
  if (dedupe && lastSay.text === clean && now - lastSay.at < dedupe) return false;
  if (polite && (state.status === 'reading' || state.status === 'saying')) return false;
  lastSay = { text: clean, at: now };
  activity += 1;
  const wasReading = state.status === 'reading';
  token += 1;
  cancelAudio();
  if (wasReading) state.status = 'paused';
  const prevStatus = state.status;
  const l = lang || detectLang(clean, opts.fallbackLang);
  saying = { text: clean, lang: l, resume: resumeAfter && (wasReading || prevStatus === 'paused') };
  state.status = 'saying';
  emit();
  const parts = sentences(clean);
  let i = 0;
  const next = (ok) => {
    if (ok && i < parts.length) {
      utter(parts[i++], l, next);
      return;
    }
    const s = saying;
    saying = null;
    if (queue.length) {
      state.status = 'paused';
      emit();
      if (s?.resume) resume();
    } else {
      Object.assign(state, { status: 'idle', index: 0, total: 0, source: null, lang: null });
      emit();
    }
    onDone?.(ok);
  };
  next(true);
  return true;
}
