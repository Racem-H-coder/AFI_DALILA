import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useApp } from '../state/AppContext';
import { paths } from '../lib/router';
import { a11yLang, ta } from './i18n';
import { parseCommand } from './commands';
import { collectBlocks } from './collect';
import { installClickToRead } from './clickToRead';
import * as speech from './speech';
import { applySettings, DEFAULTS, loadSettings, saveSettings, TEXT_MAX, TEXT_MIN, TEXT_STEP, RATE_MAX, RATE_MIN, RATE_STEP } from './settings';

// Accessibility center state, shared by every page: visual settings (applied
// as classes on <html>, see a11y.css), read-aloud, automatic reading and
// Dalila's local voice commands. Preferences are kept in localStorage.

const A11yCtx = createContext(null);

const PAGE_PATH = {
  home: paths.home(),
  search: paths.search(),
  advantages: paths.advantages(),
  services: paths.services(),
  compare: paths.compare(),
};

// Commands after which a reading paused for the microphone does not resume.
const NO_RESUME = new Set(['stop', 'pause', 'read', 'readHeadings', 'readSelection', 'nav', 'back', 'resume', 'reset']);

export function A11yProvider({ children }) {
  const { lang, route, navigate, openChat, toast } = useApp();
  const [settings, setSettings] = useState(loadSettings);
  const [panelOpen, setPanelOpen] = useState(false);
  const [speechState, setSpeechState] = useState(speech.getState);
  const [notice, setNotice] = useState(null); // { key, vars, at }
  const [announcement, setAnnouncement] = useState('');
  const [talkNonce, setTalkNonce] = useState(0);
  const lastSelection = useRef('');
  const autoPaused = useRef(false);
  const navByVoice = useRef(0);
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const L = a11yLang(lang);
  const t = useCallback((key, vars) => ta(lang, key, vars), [lang]);

  // ---------- settings ----------
  useEffect(() => {
    applySettings(settings);
    saveSettings(settings);
    speech.configure({ rate: settings.rate });
  }, [settings]);

  const set = useCallback((patch) => setSettings((s) => ({ ...s, ...(typeof patch === 'function' ? patch(s) : patch) })), []);
  const reset = useCallback(() => setSettings({ ...DEFAULTS }), []);
  const activeCount = useMemo(
    () =>
      Object.keys(DEFAULTS).filter((k) => !['rate', 'listenLang'].includes(k) && settings[k] !== DEFAULTS[k]).length,
    [settings]
  );

  // ---------- speech ----------
  const announce = useCallback((msg) => {
    // Re-set even an identical message so screen readers announce it again.
    setAnnouncement('');
    requestAnimationFrame(() => setAnnouncement(msg));
  }, []);

  useEffect(() => speech.subscribe(setSpeechState), []);
  useEffect(() => {
    speech.configure({
      fallbackLang: L,
      onNoVoice: (l) => {
        const msg = ta(lang, 'reader.noVoice', { l: ta(lang, `lang.${l}`) });
        setNotice({ text: msg, at: Date.now() });
        announce(msg);
      },
      onEnd: (src) => src === 'page' && announce(ta(lang, 'reader.done')),
    });
  }, [L, lang, announce]);

  /** Dalila speaks (and the text is announced to screen readers). */
  const sayDalila = useCallback(
    (text, o = {}) => {
      announce(text);
      if (!speech.ttsSupported) return false;
      return speech.say(text, { lang: o.lang || L, ...o });
    },
    [L, announce]
  );

  const notify = useCallback(
    (key) => {
      const msg = ta(lang, key);
      setNotice({ text: msg, at: Date.now() });
      announce(msg);
    },
    [lang, announce]
  );

  const readPage = useCallback(() => {
    if (!speech.ttsSupported) return notify('reader.unsupported');
    const blocks = collectBlocks(document.getElementById('main'), t);
    if (!speech.read(blocks, 'page')) notify('reader.nothing');
    return undefined;
  }, [t, notify]);

  const readHeadings = useCallback(() => {
    if (!speech.ttsSupported) return notify('reader.unsupported');
    const blocks = collectBlocks(document.getElementById('main'), t, { headingsOnly: true });
    if (!speech.read(blocks, 'headings')) notify('reader.nothing');
    return undefined;
  }, [t, notify]);

  const readSelection = useCallback(() => {
    if (!speech.ttsSupported) return notify('reader.unsupported');
    const txt = (window.getSelection()?.toString() || lastSelection.current || '').trim();
    if (!txt) return notify('reader.noSelection');
    speech.read([{ text: txt }], 'selection');
    return undefined;
  }, [notify]);

  // Keep the last text selected in the page (clicking a button may clear it).
  useEffect(() => {
    const on = () => {
      const sel = window.getSelection();
      const txt = sel?.toString().trim();
      if (txt && !sel.anchorNode?.parentElement?.closest('.a11y-ui')) lastSelection.current = txt;
    };
    document.addEventListener('selectionchange', on);
    return () => document.removeEventListener('selectionchange', on);
  }, []);

  // ---------- Dalila's local commands ----------
  /**
   * Runs a predefined command. Returns { action, reply, lang } or null when the
   * text is not a command (the caller then uses the existing chatbot).
   */
  const runCommand = useCallback(
    (text, { speak = true } = {}) => {
      const cmd = parseCommand(text);
      if (!cmd) return null;
      const replyLang = speech.detectLang(text, L);
      const r = (key, vars) => ta(replyLang, key, vars);
      const s = settingsRef.current;
      let reply = '';
      let after = null; // runs once the confirmation has been spoken
      const toggle = (key, on, onKey, offKey) => {
        set({ [key]: on });
        reply = r(on ? onKey : offKey);
      };
      switch (cmd.action) {
        case 'textUp':
          if (s.textScale >= TEXT_MAX) reply = r('r.textMax');
          else {
            set({ textScale: Math.min(TEXT_MAX, s.textScale + TEXT_STEP) });
            reply = r('r.textUp');
          }
          break;
        case 'textDown':
          if (s.textScale <= TEXT_MIN) reply = r('r.textMin');
          else {
            set({ textScale: Math.max(TEXT_MIN, s.textScale - TEXT_STEP) });
            reply = r('r.textDown');
          }
          break;
        case 'textReset':
          set({ textScale: 100 });
          reply = r('r.textReset');
          break;
        case 'contrastHigh':
          set({ contrast: 'high' });
          reply = r('r.contrastHigh');
          break;
        case 'contrastDark':
          set({ contrast: 'dark' });
          reply = r('r.contrastDark');
          break;
        case 'contrastLight':
          set({ contrast: 'light' });
          reply = r('r.contrastLight');
          break;
        case 'contrastOff':
          set({ contrast: 'none', strongText: false });
          reply = r('r.contrastOff');
          break;
        case 'cb':
          set({ colorBlind: cmd.arg });
          reply = r('r.cb', { m: ta(replyLang, `cb.${cmd.arg}`) });
          break;
        case 'cbOff':
          set({ colorBlind: 'none' });
          reply = r('r.cbOff');
          break;
        case 'readingOn':
          toggle('readingMode', true, 'r.readingOn');
          break;
        case 'readingOff':
          toggle('readingMode', false, null, 'r.readingOff');
          break;
        case 'cursorOn':
          toggle('bigCursor', true, 'r.cursorOn');
          break;
        case 'cursorOff':
          toggle('bigCursor', false, null, 'r.cursorOff');
          break;
        case 'linksOn':
          toggle('highlightLinks', true, 'r.linksOn');
          break;
        case 'linksOff':
          toggle('highlightLinks', false, null, 'r.linksOff');
          break;
        case 'clickablesOn':
          toggle('highlightClickables', true, 'r.clickablesOn');
          break;
        case 'clickablesOff':
          toggle('highlightClickables', false, null, 'r.clickablesOff');
          break;
        case 'spacingOn':
          toggle('lineSpacing', true, 'r.spacingOn');
          break;
        case 'spacingOff':
          toggle('lineSpacing', false, null, 'r.spacingOff');
          break;
        case 'fontOn':
          toggle('readableFont', true, 'r.fontOn');
          break;
        case 'fontOff':
          toggle('readableFont', false, null, 'r.fontOff');
          break;
        case 'focusOn':
          toggle('strongFocus', true, 'r.focusOn');
          break;
        case 'autoOn':
          toggle('autoRead', true, 'r.autoOn');
          break;
        case 'autoOff':
          toggle('autoRead', false, null, 'r.autoOff');
          break;
        case 'read':
          reply = r('r.read');
          after = readPage;
          break;
        case 'readHeadings':
          reply = r('r.readHeadings');
          after = readHeadings;
          break;
        case 'readSelection':
          after = readSelection;
          break;
        case 'stop':
          speech.stop();
          reply = r('r.stop');
          break;
        case 'pause':
          speech.pause();
          reply = r('r.pause');
          break;
        case 'resume':
          if (speech.hasReading()) {
            reply = r('r.resume');
            after = () => speech.resume();
          } else reply = r('r.nothingToResume');
          break;
        case 'slower':
        case 'faster': {
          const slower = cmd.action === 'slower';
          const next = Math.round((s.rate + (slower ? -RATE_STEP : RATE_STEP)) * 10) / 10;
          if (next < RATE_MIN || next > RATE_MAX) reply = r(slower ? 'r.rateMin' : 'r.rateMax');
          else {
            set({ rate: next });
            speech.configure({ rate: next });
            reply = r(slower ? 'r.slower' : 'r.faster');
            if (speech.hasReading()) autoPaused.current = true; // continue reading at the new speed
          }
          break;
        }
        case 'nav': {
          if (cmd.arg === 'chat') {
            reply = r('r.chat');
            after = () => openChat();
            break;
          }
          const name = ta(replyLang, `page.${cmd.arg}`);
          speech.stop();
          navByVoice.current = Date.now();
          navigate(PAGE_PATH[cmd.arg] || paths.home());
          reply = r('r.nav', { p: name });
          break;
        }
        case 'back':
          speech.stop();
          navByVoice.current = Date.now();
          window.history.back();
          reply = r('r.back');
          break;
        case 'scrollDown':
          window.scrollBy({ top: window.innerHeight * 0.8, behavior: 'smooth' });
          reply = r('r.scrollDown');
          break;
        case 'scrollUp':
          window.scrollBy({ top: -window.innerHeight * 0.8, behavior: 'smooth' });
          reply = r('r.scrollUp');
          break;
        case 'openPanel':
          setPanelOpen(true);
          reply = r('r.panelOpen');
          break;
        case 'closePanel':
          setPanelOpen(false);
          reply = r('r.panelClose');
          break;
        case 'reset':
          speech.stop();
          setSettings({ ...DEFAULTS, rate: s.rate, listenLang: s.listenLang });
          reply = r('r.reset');
          break;
        case 'help':
          reply = r('r.help');
          break;
        default:
          return null;
      }
      const resumeAfter = autoPaused.current && !NO_RESUME.has(cmd.action);
      autoPaused.current = false;
      if (speak && reply) {
        sayDalila(reply, { lang: replyLang, resume: resumeAfter, onDone: () => after?.() });
      } else {
        if (reply) announce(reply);
        after?.();
      }
      return { action: cmd.action, reply, lang: replyLang };
    },
    [L, set, sayDalila, announce, readPage, readHeadings, readSelection, navigate, openChat]
  );

  /** The microphone opens: pause the reading so Dalila doesn't hear herself. */
  const onListenStart = useCallback(() => {
    if (speech.getState().status === 'reading') {
      speech.pause();
      autoPaused.current = true;
    } else if (speech.getState().status === 'saying') speech.stop();
  }, []);
  /** Nothing usable was heard: continue a reading paused for the microphone. */
  const onListenCancel = useCallback(() => {
    if (autoPaused.current) speech.resume();
    autoPaused.current = false;
  }, []);

  const askChat = useCallback(
    (text) => {
      openChat({ prefill: text, send: true, speak: true });
    },
    [openChat]
  );

  // ---------- automatic reading & navigation feedback ----------
  const firstRoute = useRef(true);
  useEffect(() => {
    const name = ta(lang, `page.${route.name}`);
    document.title = route.name === 'home' ? 'Dalila — Conseillère IA Investisseurs | AFI Tunisie' : `${name} — Dalila | AFI Tunisie`;
    if (firstRoute.current) {
      firstRoute.current = false;
      return;
    }
    // The page changed: a page being read is gone. (A link read by "Lire au
    // clic" keeps being read while its page opens.)
    const src = speech.getState().source;
    if (speech.hasReading() && src !== 'click') speech.stop();
    const msg = ta(lang, 'nav.announce', { p: name });
    announce(msg);
    const recent = Date.now() - navByVoice.current < 4000; // Dalila already said it
    if (settingsRef.current.autoRead && !recent) speech.say(msg, { lang: L, dedupe: 4000, polite: true });
  }, [route.path]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (toast?.message && settingsRef.current.autoRead) speech.say(toast.message, { lang: L, dedupe: 6000, polite: true });
  }, [toast?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---------- read on click / on keyboard focus (whole site, see clickToRead.js) ----------
  useEffect(() => (settings.clickToRead ? installClickToRead(t) : undefined), [settings.clickToRead, t]);

  // ---------- keyboard shortcuts (Alt + Shift + letter) ----------
  useEffect(() => {
    const onKey = (e) => {
      if (!e.altKey || !e.shiftKey || e.ctrlKey || e.metaKey) return;
      const k = e.key.toLowerCase();
      if (k === 'a') setPanelOpen((o) => !o);
      else if (k === 'd') {
        setPanelOpen(true);
        setTalkNonce((n) => n + 1);
      } else if (k === 'r') readPage();
      else if (k === 's') speech.stop();
      else return;
      e.preventDefault();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [readPage]);

  const value = useMemo(
    () => ({
      settings, set, reset, activeCount, t, lang: L,
      panelOpen, setPanelOpen, talkNonce,
      speechState, notice, setNotice,
      readPage, readHeadings, readSelection,
      pause: speech.pause, resume: speech.resume, stop: speech.stop,
      setRate: (rate) => {
        set({ rate });
        speech.setRate(rate);
      },
      sayDalila, runCommand, askChat, onListenStart, onListenCancel, announce,
    }),
    [settings, set, reset, activeCount, t, L, panelOpen, talkNonce, speechState, notice, readPage, readHeadings, readSelection, sayDalila, runCommand, askChat, onListenStart, onListenCancel, announce]
  );

  return (
    <A11yCtx.Provider value={value}>
      {children}
      {/* Announcements for screen readers (confirmations, page changes, reading). */}
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>
    </A11yCtx.Provider>
  );
}

export function useA11y() {
  const v = useContext(A11yCtx);
  if (!v) throw new Error('useA11y outside A11yProvider');
  return v;
}
