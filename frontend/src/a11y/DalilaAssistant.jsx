import React, { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, Hand, Loader2, Mic, MicOff, Send, Square, X } from 'lucide-react';
import { useApp } from '../state/AppContext';
import { useVoice } from '../hooks/useVoice';
import DalilaAvatar from '../components/chat/DalilaAvatar';
import MicConsent from '../components/chat/MicConsent';
import { useA11y } from './A11yContext';
import { EXAMPLES } from './commands';
import { ta } from './i18n';

// Dalila as an accessibility assistant, using the existing animated character
// (DalilaAvatar) and the existing dictation (useVoice + mic consent).
// Predefined commands run locally (A11yContext.runCommand); anything else is a
// question sent to the existing chatbot, whose answer is read aloud.

const LISTEN_LANGS = ['auto', 'fr', 'en', 'ar'];

export default function DalilaAssistant() {
  const { lang: siteLang } = useApp();
  const a11y = useA11y();
  const { t, settings, set, speechState } = a11y;
  const [phase, setPhase] = useState('greeting'); // greeting | idle | listening | processing | done | forwarded
  const [heard, setHeard] = useState('');
  const [reply, setReply] = useState('');
  const [hint, setHint] = useState(null); // key of a short help message
  const [typed, setTyped] = useState('');
  const [consent, setConsent] = useState(() => localStorage.getItem('dalila.micConsent') === '1');
  const [askConsent, setAskConsent] = useState(false);
  const gotFinal = useRef(false);
  const doneTimer = useRef(null);
  const micBtn = useRef(null);

  const listenLang = settings.listenLang === 'auto' ? siteLang : settings.listenLang;

  const handle = useCallback(
    (text) => {
      const txt = String(text || '').trim();
      if (!txt) return;
      setHeard(txt);
      setHint(null);
      setPhase('processing');
      clearTimeout(doneTimer.current);
      // A short, visible "processing" step, then the action.
      setTimeout(() => {
        const res = a11y.runCommand(txt);
        if (res) {
          setReply(res.reply || '');
          setPhase('done');
          doneTimer.current = setTimeout(() => setPhase('idle'), 3500);
          return;
        }
        // Not a predefined command: a question for the existing chatbot.
        const msg = ta(siteLang, 'r.forward');
        setReply(msg);
        setPhase('forwarded');
        a11y.announce(msg);
        a11y.onListenCancel();
        a11y.askChat(txt);
        a11y.setPanelOpen(false);
      }, 350);
    },
    [a11y, siteLang]
  );

  const voice = useVoice({
    lang: listenLang,
    onFinal: (txt) => {
      gotFinal.current = true;
      handle(txt);
    },
  });

  // Listening ended without any recognized text.
  const wasListening = useRef(false);
  useEffect(() => {
    // In live mode the backend transcribes after recording stops: still waiting for text.
    if (voice.listening || voice.transcribing) {
      wasListening.current = true;
      setPhase('listening');
      return undefined;
    }
    if (!wasListening.current) return undefined;
    wasListening.current = false;
    const id = setTimeout(() => {
      if (gotFinal.current) return;
      setPhase('idle');
      if (!voice.error) setHint('as.noSpeech');
      a11y.onListenCancel();
    }, 400);
    return () => clearTimeout(id);
  }, [voice.listening, voice.transcribing]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = useCallback(() => {
    if (!consent) {
      setAskConsent(true);
      return;
    }
    gotFinal.current = false;
    setHint(null);
    setHeard('');
    setReply('');
    a11y.onListenStart();
    voice.startListening();
  }, [consent, a11y, voice]);

  const onMic = () => (voice.listening ? voice.stopListening() : start());

  // Alt+Shift+D (from anywhere): start listening.
  const firstNonce = useRef(a11y.talkNonce);
  useEffect(() => {
    if (a11y.talkNonce === firstNonce.current) return;
    micBtn.current?.focus();
    if (!voice.listening) start();
  }, [a11y.talkNonce]); // eslint-disable-line react-hooks/exhaustive-deps

  // Greeting when the panel opens (spoken only with automatic reading on).
  useEffect(() => {
    const id = setTimeout(() => setPhase((p) => (p === 'greeting' ? 'idle' : p)), 2600);
    if (settings.autoRead) a11y.sayDalila(t('as.intro'), { polite: true, dedupe: 60000 });
    return () => clearTimeout(id);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => clearTimeout(doneTimer.current), []);

  const speaking = speechState.status === 'saying' || speechState.status === 'reading';
  const avatarState =
    phase === 'listening' ? 'listening' : phase === 'processing' ? 'thinking' : speaking || phase === 'greeting' ? 'speaking' : 'idle';
  const status =
    phase === 'listening'
      ? t('as.listening')
      : phase === 'processing'
      ? t('as.processing')
      : speaking
      ? t('as.speaking')
      : phase === 'done'
      ? t('as.done')
      : '';
  const examples = EXAMPLES[a11y.lang] || EXAMPLES.fr;
  const micError = voice.error === 'denied' ? 'as.micDenied' : voice.error ? 'as.micUnavailable' : null;

  return (
    <section aria-labelledby="a11y-assistant-title" className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-afi-deep to-afi-blue p-4 text-white">
      <h3 id="a11y-assistant-title" className="sr-only">{t('sec.assistant')}</h3>
      <div className="flex items-start gap-3">
        <div className="relative shrink-0">
          <DalilaAvatar size={64} status animated state={avatarState} />
          {phase === 'greeting' && (
            <span className="a11y-wave absolute -end-1 -top-1 grid h-7 w-7 place-items-center rounded-full bg-afi-yellow text-afi-ink" aria-hidden>
              <Hand size={15} />
            </span>
          )}
          {phase === 'done' && (
            <span className="absolute -end-1 -top-1 grid h-7 w-7 place-items-center rounded-full bg-afi-green text-white" aria-hidden>
              <CheckCircle2 size={16} />
            </span>
          )}
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-bold">{t('sec.assistant')}</p>
          <div className="mt-1.5 rounded-2xl rounded-ss-md bg-white/15 px-3 py-2 text-sm leading-relaxed" dir="auto">
            {reply || t('as.intro')}
          </div>
        </div>
      </div>

      {/* Listening / processing / speaking indicator (announced). */}
      <div className={`flex items-center gap-2 text-xs font-bold ${status ? 'mt-3 min-h-[1.5rem]' : ''}`} role="status" aria-live="polite">
        {phase === 'listening' && (
          <span className="relative flex h-3 w-3" aria-hidden>
            <span className="absolute inline-flex h-full w-full animate-pulse-ring rounded-full bg-afi-orange" />
            <span className="relative inline-flex h-3 w-3 rounded-full bg-afi-orange" />
          </span>
        )}
        {phase === 'processing' && <Loader2 size={14} className="animate-spin" aria-hidden />}
        {phase === 'done' && <CheckCircle2 size={14} className="text-afi-yellow" aria-hidden />}
        {speaking && phase !== 'listening' && (
          <span className="flex items-end gap-0.5" aria-hidden>
            {[0, 1, 2, 3].map((i) => (
              <span key={i} className="w-1 animate-dot-bounce rounded-full bg-afi-yellow" style={{ height: 6 + (i % 2) * 5, animationDelay: `${i * 0.12}s` }} />
            ))}
          </span>
        )}
        <span>{status}</span>
      </div>

      {(voice.interim || heard) && (
        <p className="mt-1 rounded-xl bg-white/10 px-3 py-2 text-sm" dir="auto">
          <span className="font-bold">{t('as.heard')} : </span>
          {voice.interim || heard}
        </p>
      )}

      {(micError || hint) && (
        <div className="mt-2 flex items-start gap-2 rounded-xl bg-white px-3 py-2 text-xs text-afi-ink" role="alert">
          <MicOff size={14} className="mt-0.5 shrink-0 text-afi-orange" aria-hidden />
          <span className="flex-1">{t(micError || hint)}</span>
          <button
            type="button"
            onClick={() => {
              voice.setError(null);
              setHint(null);
            }}
            aria-label={t('close')}
            className="rounded p-0.5 hover:bg-afi-ice"
          >
            <X size={14} />
          </button>
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button
          ref={micBtn}
          data-a11y-noread
          type="button"
          onClick={onMic}
          aria-pressed={voice.listening}
          className={`relative inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-bold shadow-lift transition ${
            voice.listening ? 'bg-afi-orange text-white' : 'bg-white text-afi-deep hover:bg-afi-ice'
          }`}
        >
          {voice.listening && <span className="absolute inset-0 animate-pulse-ring rounded-xl bg-afi-orange/50" aria-hidden />}
          {voice.listening ? <Square size={16} className="relative" aria-hidden /> : <Mic size={17} aria-hidden />}
          <span className="relative">{voice.listening ? t('as.stopListening') : t('as.talk')}</span>
        </button>
        <label className="flex items-center gap-1.5 text-xs font-semibold">
          <span>{t('as.lang')}</span>
          <select
            value={settings.listenLang}
            onChange={(e) => set({ listenLang: e.target.value })}
            className="rounded-lg border border-white/40 bg-white/10 px-2 py-1.5 text-xs font-bold text-white [&>option]:text-afi-ink"
          >
            {LISTEN_LANGS.map((l) => (
              <option key={l} value={l}>
                {l === 'auto' ? t('as.langAuto') : l === 'fr' ? 'Français' : l === 'en' ? 'English' : 'العربية'}
              </option>
            ))}
          </select>
        </label>
      </div>

      {/* Same commands, typed: for users who can't or don't want to speak. */}
      <form
        data-a11y-noread
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          handle(typed);
          setTyped('');
        }}
      >
        <label className="sr-only" htmlFor="a11y-typed">{t('as.type')}</label>
        <input
          id="a11y-typed"
          dir="auto"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          placeholder={t('as.typePh')}
          className="min-w-0 flex-1 rounded-xl border border-white/40 bg-white px-3 py-2 text-sm text-afi-ink placeholder:text-slate-500"
        />
        <button type="submit" className="btn-accent px-3 py-2" disabled={!typed.trim()} aria-label={t('as.run')}>
          <Send size={16} className="rtl:-scale-x-100" aria-hidden />
        </button>
      </form>

      <details className="mt-3 text-xs" data-a11y-noread>
        <summary className="cursor-pointer font-bold text-white/90">{t('as.examples')}</summary>
        <ul className="mt-2 flex flex-wrap gap-1.5">
          {examples.map((ex) => (
            <li key={ex}>
              <button type="button" dir="auto" onClick={() => handle(ex)} className="rounded-full border border-white/40 bg-white/10 px-2.5 py-1 text-start text-xs hover:bg-white/20">
                « {ex} »
              </button>
            </li>
          ))}
        </ul>
      </details>

      {askConsent && (
        <MicConsent
          onAccept={() => {
            localStorage.setItem('dalila.micConsent', '1');
            setConsent(true);
            setAskConsent(false);
            gotFinal.current = false;
            a11y.onListenStart();
            voice.startListening();
          }}
          onDecline={() => setAskConsent(false)}
        />
      )}
    </section>
  );
}
