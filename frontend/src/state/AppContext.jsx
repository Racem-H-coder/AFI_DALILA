import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { LANG_BY_CODE } from '../i18n/languages';
import { translate } from '../i18n/strings';
import { hrefFor, readRoute } from '../lib/router';
import { migrate } from '../lib/compareItems';

const AppCtx = createContext(null);

function load(key, fallback) {
  try {
    const v = localStorage.getItem(key);
    return v ? JSON.parse(v) : fallback;
  } catch {
    return fallback;
  }
}

export function AppProvider({ children }) {
  // A language saved earlier but no longer offered falls back to French.
  const [lang, setLangState] = useState(() => {
    const saved = load('dalila.lang', 'fr');
    return LANG_BY_CODE[saved] ? saved : 'fr';
  });
  const [route, setRoute] = useState(readRoute);
  // Comparison: zones and lots, no limit (see src/lib/compareItems.js).
  const [compare, setCompare] = useState(() => migrate(load('dalila.compare', [])));
  const [toast, setToast] = useState(null);
  // Chat panel state lives here so any page can open Dalila with context.
  const [chat, setChat] = useState({ open: false, context: null, prefill: null, nonce: 0 });

  useEffect(() => {
    let lastPath = readRoute().path;
    const on = () => {
      const next = readRoute();
      setRoute(next);
      // Only a new page goes back to the top; a query change (filters, selected lot) keeps the scroll.
      if (next.path !== lastPath) window.scrollTo({ top: 0 });
      lastPath = next.path;
    };
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);

  useEffect(() => {
    const meta = LANG_BY_CODE[lang] || LANG_BY_CODE.fr;
    document.documentElement.lang = meta.speech.split('-')[0];
    document.documentElement.dir = meta.dir;
    localStorage.setItem('dalila.lang', JSON.stringify(lang));
  }, [lang]);

  useEffect(() => localStorage.setItem('dalila.compare', JSON.stringify(compare)), [compare]);

  const navigate = useCallback((path, params) => {
    window.location.hash = hrefFor(path, params).slice(1);
  }, []);

  const t = useCallback((key, vars) => translate(lang, key, vars), [lang]);

  /** Short confirmation message (with an optional link), dismissed automatically. */
  const showToast = useCallback((message, action) => {
    setToast({ id: Date.now(), message, action });
  }, []);
  const hideToast = useCallback(() => setToast(null), []);

  const isCompared = useCallback((key) => compare.some((i) => i.key === key), [compare]);

  /** Add or remove items; stays on the current page and confirms with a toast. */
  const toggleCompare = useCallback(
    (items) => {
      const list = Array.isArray(items) ? items : [items];
      const allIn = list.every((it) => compare.some((c) => c.key === it.key));
      setCompare((c) => (allIn ? c.filter((x) => !list.some((it) => it.key === x.key)) : [...c, ...list.filter((it) => !c.some((x) => x.key === it.key))]));
      const name = list.length === 1 ? list[0].name || list[0].key : `${list.length}`;
      showToast(translate(lang, allIn ? 'compare.removedToast' : 'compare.addedToast', { name }), allIn ? null : { label: translate(lang, 'compare.open'), href: '#/comparer' });
      return !allIn;
    },
    [compare, lang, showToast]
  );
  const removeCompare = useCallback((key) => setCompare((c) => c.filter((x) => x.key !== key)), []);
  const clearCompare = useCallback(() => setCompare([]), []);

  /**
   * Open Dalila. `context` = selected property (passed as `contexte` to the backend).
   * `send`: send `prefill` right away; `speak`: read that answer aloud (voice assistant).
   */
  const openChat = useCallback((opts = {}) => {
    setChat((s) => ({
      open: true, context: opts.context ?? s.context, prefill: opts.prefill ?? null,
      send: !!opts.send, speak: !!opts.speak, nonce: s.nonce + 1,
    }));
  }, []);
  const closeChat = useCallback(() => setChat((s) => ({ ...s, open: false })), []);
  const clearChatContext = useCallback(() => setChat((s) => ({ ...s, context: null })), []);

  const value = useMemo(
    () => ({
      lang, setLang: setLangState, t, dir: LANG_BY_CODE[lang]?.dir || 'ltr',
      route, navigate,
      compare, setCompare, isCompared, toggleCompare, removeCompare, clearCompare,
      toast, showToast, hideToast,
      chat, openChat, closeChat, clearChatContext,
    }),
    [lang, t, route, navigate, compare, isCompared, toggleCompare, removeCompare, clearCompare, toast, showToast, hideToast, chat, openChat, closeChat, clearChatContext]
  );
  return <AppCtx.Provider value={value}>{children}</AppCtx.Provider>;
}

export function useApp() {
  const v = useContext(AppCtx);
  if (!v) throw new Error('useApp outside AppProvider');
  return v;
}
