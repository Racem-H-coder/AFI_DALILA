import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle, History, Mic, MicOff, Plus, RotateCcw, Send, Square, ThumbsDown, ThumbsUp,
  Volume2, VolumeX, X, MapPin, Languages, Hand,
} from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { buildChatPayload, DATA_MODE, sendChatStream, sendFeedback } from '../../services/api';
import { useVoice } from '../../hooks/useVoice';
import { LANG_BY_CODE } from '../../i18n/languages';
import DalilaAvatar from './DalilaAvatar';
import MessageContent from './MessageContent';
import MicConsent from './MicConsent';
import { useA11y } from '../../a11y/A11yContext';
import { useDraggableWindow } from '../../hooks/useDraggableWindow';
import { conversationCopy, openingMessage } from '../../i18n/conversation';

// Loaded only when "LSF" is first used (it brings Three.js).
const DalilaSignView = React.lazy(() => import('./DalilaSignView'));

const DETECTED_LANG_META = {
  ...LANG_BY_CODE,
  tn: { code: 'tn', native: 'تونسي (Derja)', speech: 'ar-TN' },
  dz: { code: 'dz', native: 'الجزائرية', speech: 'ar-DZ' },
  ly: { code: 'ly', native: 'الليبية', speech: 'ar-LY' },
};

const MAX = 500;
const SESS_KEY = 'dalila.sessions';
const CUR_KEY = 'dalila.currentSession';
const uid = () => globalThis.crypto.randomUUID();

function interruptMessages(messages) {
  return messages.map((m, i) => m.streaming
    ? { ...m, streaming: false, error: true, interrupted: true, retry: m.retry || messages[i - 1]?.content || '', content: '' }
    : m);
}

function loadSessions() {
  try {
    const saved = JSON.parse(localStorage.getItem(SESS_KEY));
    return Array.isArray(saved)
      ? saved.filter((s) => s && Array.isArray(s.messages)).map((s) => ({ ...s, messages: interruptMessages(s.messages) }))
      : [];
  } catch {
    return [];
  }
}

function newSession() {
  return { id: uid(), title: '', updatedAt: Date.now(), messages: [] };
}

function fmtTime(ts, lang) {
  return new Intl.DateTimeFormat(LANG_BY_CODE[lang]?.speech || 'fr-FR', { hour: '2-digit', minute: '2-digit' }).format(ts);
}

function Feedback({ msg, onRate }) {
  const { t } = useApp();
  const [comment, setComment] = useState('');
  if (msg.feedback?.sent) return <p className="mt-1 text-[11px] font-semibold text-afi-green">{t('chat.thanks')}</p>;
  return (
    <div className="mt-1.5">
      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={() => onRate(msg, 1)}
          aria-label={t('chat.useful')}
          title={t('chat.useful')}
          className="rounded-md p-1 text-slate-400 hover:bg-afi-green/10 hover:text-afi-green"
        >
          <ThumbsUp size={14} />
        </button>
        <button
          type="button"
          onClick={() => onRate(msg, -1, null, true)}
          aria-label={t('chat.notUseful')}
          title={t('chat.notUseful')}
          className={`rounded-md p-1 hover:bg-afi-orange/10 hover:text-afi-orange ${msg.feedback?.pendingNegative ? 'text-afi-orange' : 'text-slate-400'}`}
        >
          <ThumbsDown size={14} />
        </button>
      </div>
      {msg.feedback?.pendingNegative && (
        <form
          className="mt-1.5 flex gap-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            onRate(msg, -1, comment);
          }}
        >
          <input
            className="input py-1.5 text-xs"
            value={comment}
            maxLength={300}
            onChange={(e) => setComment(e.target.value)}
            placeholder={t('chat.commentPh')}
            aria-label={t('chat.commentPh')}
          />
          <button type="submit" className="btn-primary px-3 py-1.5 text-xs">{t('chat.send')}</button>
        </form>
      )}
    </div>
  );
}

export default function ChatPanel({ variant = 'drawer' }) {
  const { t, lang, chat, closeChat, clearChatContext, route } = useApp();
  const a11y = useA11y();
  const [sessions, setSessions] = useState(loadSessions);
  const [currentId, setCurrentId] = useState(() => localStorage.getItem(CUR_KEY) || null);
  const [input, setInput] = useState('');
  const [pendingVoice, setPendingVoice] = useState(null);
  const [allowInsights, setAllowInsights] = useState(() => localStorage.getItem('dalila.allowInsights') !== '0');
  const [busy, setBusy] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [autoRead, setAutoRead] = useState(() => localStorage.getItem('dalila.autoRead') === '1');
  const [consent, setConsent] = useState(() => localStorage.getItem('dalila.micConsent') === '1');
  const [askConsent, setAskConsent] = useState(false);
  const listRef = useRef(null);
  const inputRef = useRef(null);
  const sendRef = useRef(null);
  // The floating window can be moved by its header (not the full-page chat).
  const win = useDraggableWindow({ enabled: variant === 'drawer', storageKey: 'dalila.chatPos' });
  const [signing, setSigning] = useState(null); // message signed by Dalila (LSF)
  const requestGenRef = useRef(0);
  const abortRef = useRef(null);
  const busyRef = useRef(false);

  useEffect(() => { localStorage.setItem('dalila.allowInsights', allowInsights ? '1' : '0'); }, [allowInsights]);
  useEffect(() => () => { requestGenRef.current += 1; abortRef.current?.abort(); }, []);

  const session = useMemo(() => sessions.find((s) => s.id === currentId) || null, [sessions, currentId]);
  const messages = session?.messages || [];
  const context = chat.context;

  useEffect(() => {
    localStorage.setItem(SESS_KEY, JSON.stringify(sessions.slice(0, 12)));
  }, [sessions]);
  useEffect(() => {
    if (currentId) localStorage.setItem(CUR_KEY, currentId);
  }, [currentId]);
  useEffect(() => localStorage.setItem('dalila.autoRead', autoRead ? '1' : '0'), [autoRead]);

  // Language is detected by the backend from each message (lang: 'auto').
  // The last detected language drives dictation, so the mic follows the conversation.
  const detectedLang = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const d = messages[i].meta?.detected_lang;
      if (d) return d;
    }
    return null;
  }, [messages]);
  // Dictated text is sent right away with provenance='voice' so Dalila replies with voice + streaming text.
  // If it can't be sent (a reply is still loading), it lands in the input so the user can send it with one click.
  const voice = useVoice({
    lang: detectedLang || lang,
    onFinal: async (txt, voiceMeta = {}) => {
      if (voiceMeta.needs_confirmation) {
        setPendingVoice({ text: txt, meta: voiceMeta });
        setInput(txt);
        return;
      }
      const generation = requestGenRef.current;
      const sent = await sendRef.current?.(txt, {
        provenance: 'voice',
        voiceLang: voiceMeta.detected_lang || null,
        voiceScript: voiceMeta.script || null,
        asrMeta: voiceMeta,
      });
      if (sent === false && generation === requestGenRef.current) setInput(txt);
    },
  });

  // Auto-scroll on new content & live streaming tokens.
  const lastMsgLen = messages.length ? (messages[messages.length - 1]?.content?.length || 0) : 0;
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  }, [messages.length, lastMsgLen, busy, voice.interim, voice.transcribing]);

  // Prefill from other pages ("Ask Dalila about this property"), or a question
  // passed on by the voice assistant (sent right away, answer read aloud).
  const sentNonce = useRef(null);
  useEffect(() => {
    if (chat.send && chat.prefill) {
      if (sentNonce.current !== chat.nonce) {
        sentNonce.current = chat.nonce;
        sendRef.current?.(chat.prefill, { speak: chat.speak });
      }
    } else if (chat.prefill) setInput(chat.prefill);
    if (chat.open) setTimeout(() => inputRef.current?.focus(), 60);
  }, [chat.nonce]); // eslint-disable-line react-hooks/exhaustive-deps

  const patchSession = useCallback((id, fn) => {
    setSessions((all) => all.map((s) => (s.id === id ? { ...fn(s), updatedAt: Date.now() } : s)));
  }, []);

  // Replies are read aloud with the chat's own toggle or the accessibility center's automatic reading.
  const speakReplies = autoRead || a11y.settings.autoRead;

  const send = useCallback(
    async (raw, { provenance = 'typed', voiceLang = null, voiceScript = null, asrMeta = null, voiceReviewed = false, retryMessage = null, speak = false } = {}) => {
      const text = String(raw || '').trim().slice(0, MAX);
      if (!text || busyRef.current) return false;
      // Accessibility commands ("agrandir le texte", "lis cette page"…) run locally:
      // never sent to the backend. Dalila confirms in the conversation (and aloud
      // when the command was dictated or automatic reading is on).
      if (!retryMessage) {
        const local = a11y.runCommand(text, { speak: provenance === 'voice' || speakReplies || speak });
        if (local) {
          let lsid = currentId;
          let lbase = session;
          if (!lbase) {
            lbase = newSession();
            lsid = lbase.id;
            setCurrentId(lsid);
          }
          const localMsgs = [
            { id: uid(), role: 'user', content: text, provenance, ts: Date.now() },
            { id: uid(), role: 'assistant', content: local.reply || '✓', ts: Date.now(), meta: { local: true, detected_lang: local.lang } },
          ];
          setSessions((all) => {
            const list = all.some((s) => s.id === lsid) ? all : [lbase, ...all];
            return list.map((s) => (s.id === lsid
              ? { ...s, title: s.title || text.slice(0, 60), messages: [...s.messages, ...localMsgs], updatedAt: Date.now() }
              : s));
          });
          setInput('');
          setPendingVoice(null);
          return true;
        }
      }
      // An older failed turn cannot be reinserted after the conversation has moved on.
      if (retryMessage && session?.messages.at(-1)?.id !== retryMessage.id) return false;
      if (!retryMessage && pendingVoice && provenance === 'typed') {
        provenance = 'voice'; asrMeta = pendingVoice.meta; voiceReviewed = true;
        voiceLang = asrMeta.detected_lang; voiceScript = asrMeta.script;
      }
      busyRef.current = true;
      const gen = ++requestGenRef.current;
      const controller = new AbortController();
      abortRef.current = controller;
      const isVoiceTurn = provenance === 'voice';
      const shouldAutoSpeak = isVoiceTurn || speakReplies || speak;
      let sid = currentId;
      let base = session;
      if (!base) {
        base = newSession();
        sid = base.id;
        setSessions((all) => [base, ...all]);
        setCurrentId(sid);
      }
      const userMsg = retryMessage ? null : { id: uid(), role: 'user', content: text, provenance, ts: Date.now() };
      const botId = retryMessage?.id || uid();
      const retryIndex = retryMessage ? base.messages.findIndex((m) => m.id === retryMessage.id) : -1;
      const retryUser = retryIndex > 0 && base.messages[retryIndex - 1].role === 'user' ? base.messages[retryIndex - 1] : null;
      const history = (retryMessage ? base.messages.slice(0, retryIndex - (retryUser ? 1 : 0)) : base.messages)
        .filter((m) => !m.error && !m.streaming);
      const contexte = {
        session_id: sid,
        request_id: uid(),
        analytics_consent: allowInsights,
        recognition_id: asrMeta?.recognition_id || null,
        asr_uncertainty: asrMeta?.uncertainty || null,
        voice_reviewed: voiceReviewed,
        page: route.path,
        provenance: isVoiceTurn ? 'asr' : 'typed',
        ...(context
          ? {
              zone: context.zoneId,
              zone_id: context.zoneId,
              lot: context.lotNum ?? null,
              property: { kind: context.kind, reference: context.reference, zoneId: context.zoneId, name: context.name },
            }
          : {}),
      };
      // Keep the exact failed request, including its idempotency key. It may have
      // completed server-side even if the browser never received the response.
      const savedRequest = retryMessage?.retry_request;
      const request = buildChatPayload(savedRequest?.contexte?.session_id === sid
        ? savedRequest
        : { message: text, history, lang: 'auto', contexte });
      // The current consent choice also applies when retrying an older request.
      // A changed payload needs a new key rather than reusing a different request.
      if (request.contexte.analytics_consent !== allowInsights) {
        request.contexte = { ...request.contexte, request_id: uid(), analytics_consent: allowInsights };
      }
      const streamingBotMsg = {
        id: botId, role: 'assistant', content: '', streaming: true, provenance, ts: Date.now(), meta: {},
        retry: text, retry_request: request,
      };
      setSessions((all) => {
        const exists = all.some((s) => s.id === sid);
        const list = exists ? all : [base, ...all];
        return list.map((s) =>
          s.id === sid
            ? {
                ...s,
                title: s.title || text.slice(0, 60),
                messages: retryMessage
                  ? s.messages.map((m) => (m.id === botId ? streamingBotMsg : m))
                  // Only the latest failed turn remains retryable; don't persist
                  // a copy of the entire request history on every old error.
                  : [...s.messages.map(({ retry_request, ...m }) => m), userMsg, streamingBotMsg],
                updatedAt: Date.now(),
              }
            : s
        );
      });
      setInput('');
      setPendingVoice(null);
      setBusy(true);
      voice.stopSpeaking();

      try {
        // Always 'auto': the backend detects the language of this message and streams the reply live.
        const res = await sendChatStream(
          { ...request, signal: controller.signal },
          {
            onToken: (delta) => {
              if (gen !== requestGenRef.current) return;
              patchSession(sid, (s) => ({
                ...s,
                messages: s.messages.map((m) => (m.id === botId ? { ...m, content: `${m.content}${delta}` } : m)),
              }));
              // Speech waits for the verified plan and its actual reply language in the done event.
            },
          }
        );
        if (gen !== requestGenRef.current) return false;
        const finalBotMsg = {
          id: botId,
          role: 'assistant',
          content: res.message,
          streaming: false,
          provenance,
          ts: Date.now(),
          meta: {
            detected_lang: res.detected_lang,
            reply_lang: res.reply_lang || res.detected_lang,
            script: res.script,
            rtl: res.rtl,
            provider: res.provider,
            latency_ms: res.latency_ms,
            log_id: res.log_id,
            sources: res.sources || [],
            action: res.action,
            zones: res.zones || [],
            choices: res.choices || [],
            pdf_inputs: res.pdf_inputs || null,
            reply_id: res.reply_id || null,
            session_id: sid,
          },
        };
        patchSession(sid, (s) => ({
          ...s,
          messages: s.messages.map((m) => (m.id === botId ? finalBotMsg : m)),
        }));
        if (shouldAutoSpeak) {
          voice.speak(finalBotMsg.id, finalBotMsg.content, {
            replyLang: res.reply_lang || res.detected_lang,
            script: res.script,
            reply_id: res.reply_id,
            session_id: sid,
          });
        }
      } catch {
        if (gen !== requestGenRef.current || controller.signal.aborted) return false;
        patchSession(sid, (s) => ({
          ...s,
          messages: s.messages.map((m) =>
            m.id === botId
              ? { id: botId, role: 'assistant', error: true, retry: text, retry_request: request, provenance, content: t('chat.error'), ts: Date.now() }
              : m
          ),
        }));
      } finally {
        if (gen === requestGenRef.current) { busyRef.current = false; setBusy(false); }
      }
    },
    [currentId, session, lang, detectedLang, context, route.path, speakReplies, voice, patchSession, t, pendingVoice, allowInsights, a11y]
  );
  sendRef.current = send;

  const rate = async (msg, avis, comment, openComment) => {
    if (openComment) {
      patchSession(currentId, (s) => ({
        ...s,
        messages: s.messages.map((m) => (m.id === msg.id ? { ...m, feedback: { pendingNegative: true } } : m)),
      }));
      return;
    }
    try {
      if (msg.meta?.log_id) await sendFeedback({ log_id: msg.meta.log_id, avis, commentaire: comment || null });
    } catch {
      /* feedback is best-effort */
    }
    patchSession(currentId, (s) => ({
      ...s,
      messages: s.messages.map((m) => (m.id === msg.id ? { ...m, feedback: { sent: true, avis } } : m)),
    }));
  };

  const retry = (msg) => {
    send(msg.retry, { provenance: msg.provenance || 'typed', retryMessage: msg });
  };

  const startNew = () => {
    requestGenRef.current += 1;
    abortRef.current?.abort();
    busyRef.current = false;
    setBusy(false);
    setPendingVoice(null);
    setInput('');
    voice.cancelListening();
    voice.stopSpeaking();
    patchSession(currentId, (s) => ({ ...s, messages: interruptMessages(s.messages) }));
    const s = newSession();
    setSessions((all) => [s, ...all]);
    setCurrentId(s.id);
    setShowHistory(false);
    clearChatContext();
    inputRef.current?.focus();
  };

  const onMic = () => {
    if (voice.listening) return voice.stopListening();
    if (!consent) return setAskConsent(true);
    return voice.startListening();
  };

  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent?.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      send(input);
    }
    if (e.key === 'Escape' && variant === 'drawer') closeChat();
  };

  const isDrawer = variant === 'drawer';
  const shell = isDrawer
    ? 'fixed inset-0 z-[1300] flex flex-col bg-white sm:inset-auto sm:bottom-5 sm:end-5 sm:h-[min(720px,calc(100vh-2.5rem))] sm:w-[420px] sm:rounded-3xl sm:border sm:border-afi-mist sm:shadow-lift'
    : 'relative flex h-[calc(100vh-10rem)] min-h-[560px] flex-col overflow-hidden rounded-3xl border border-afi-mist bg-white shadow-card';

  const suggestions = ['sugg.1', 'sugg.2', 'sugg.3', 'sugg.4'].map((k) => t(k));
  const pastSessions = sessions.filter((s) => s.messages.length > 0);

  return (
    <section ref={win.ref} style={win.style} className={shell} role={isDrawer ? 'dialog' : 'region'} aria-label="Dalila" aria-modal={isDrawer || undefined}>
      {/* Header (also the handle to move the floating window with the mouse) */}
      <header
        {...win.handleProps}
        title={isDrawer ? t('chat.dragHint') : undefined}
        className={`relative flex touch-none items-center gap-3 overflow-hidden bg-gradient-to-r from-afi-deep to-afi-blue px-4 py-3 text-white sm:rounded-t-3xl ${win.handleClass}`}
      >
        {/* Animated Dalila: her expression follows the conversation. */}
        <DalilaAvatar
          size={44}
          status
          animated
          state={voice.listening ? 'listening' : busy || voice.transcribing ? 'thinking' : voice.speakingId ? 'speaking' : 'idle'}
        />
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-bold leading-tight">{t('chat.title')}</h2>
          <p className="truncate text-xs text-white/80">{t('chat.subtitle')}</p>
        </div>
        {isDrawer && (
          <button type="button" onClick={closeChat} aria-label={t('common.close')} className="rounded-lg p-2 hover:bg-white/15">
            <X size={18} />
          </button>
        )}
      </header>

      {/* Toolbar: every chat action has a visible label */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-afi-mist bg-afi-ice/50 px-3 py-2">
        <span
          className="flex items-center gap-1.5 rounded-lg bg-white px-2 py-1.5 text-xs font-semibold text-afi-teal"
          title={t('chat.autoLangHint')}
          aria-live="polite"
        >
          <Languages size={14} aria-hidden />
          {detectedLang ? t('chat.detectedLang', { l: DETECTED_LANG_META[detectedLang]?.native || detectedLang }) : t('chat.autoLang')}
        </span>
        <button
          type="button"
          onClick={() => setShowHistory((h) => !h)}
          aria-expanded={showHistory}
          className={`flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-semibold ${showHistory ? 'bg-afi-deep text-white' : 'text-afi-deep hover:bg-white'}`}
        >
          <History size={14} aria-hidden /> {t('chat.history')}
        </button>
        <button type="button" onClick={startNew} className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-semibold text-afi-deep hover:bg-white">
          <Plus size={14} aria-hidden /> {t('chat.newShort')}
        </button>
        <button
          type="button"
          onClick={() => {
            setAutoRead((a) => !a);
            voice.stopSpeaking();
          }}
          aria-pressed={autoRead}
          className={`ms-auto flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-semibold ${autoRead ? 'bg-afi-green/15 text-afi-green' : 'text-slate-600 hover:bg-white'}`}
        >
          {autoRead ? <Volume2 size={14} aria-hidden /> : <VolumeX size={14} aria-hidden />}
          <span title={autoRead ? t('chat.voiceOn') : t('chat.voiceOff')}>{autoRead ? t('chat.voiceShortOn') : t('chat.voiceShortOff')}</span>
        </button>
        {DATA_MODE === 'mock' && <span className="demo-badge">{t('common.demo')}</span>}
      </div>

      {/* History drawer */}
      {showHistory && (
        <div className="max-h-[45%] shrink-0 overflow-y-auto border-b border-afi-mist bg-white p-3 shadow-card">
          <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500">{t('chat.history')}</h3>
          {pastSessions.length === 0 && <p className="text-sm text-slate-500">{t('chat.noHistory')}</p>}
          <ul className="space-y-1">
            {pastSessions.map((s) => (
              <li key={s.id}>
                <button
                  type="button"
                  onClick={() => {
                    requestGenRef.current += 1;
                    abortRef.current?.abort();
                    busyRef.current = false;
                    setBusy(false);
                    voice.cancelListening();
                    voice.stopSpeaking();
                    patchSession(currentId, (active) => ({ ...active, messages: interruptMessages(active.messages) }));
                    setInput('');
                    setPendingVoice(null);
                    clearChatContext();
                    setCurrentId(s.id);
                    setShowHistory(false);
                  }}
                  className={`w-full rounded-lg px-3 py-2 text-start text-sm hover:bg-afi-ice ${s.id === currentId ? 'bg-afi-ice font-semibold' : ''}`}
                >
                  <span className="line-clamp-1">{s.title || '…'}</span>
                  <span className="text-[11px] text-slate-400">
                    {new Date(s.updatedAt).toLocaleString()} · {s.messages.length}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Messages */}
      <div ref={listRef} className="flex-1 space-y-4 overflow-y-auto px-4 py-4" aria-live="polite" aria-relevant="additions">
        {/* Welcome */}
        <div className="flex items-start gap-2.5">
          <DalilaAvatar size={32} ring={false} />
          <div className="max-w-[85%] rounded-2xl rounded-ss-md border border-afi-mist bg-white px-3.5 py-2.5 text-sm shadow-sm">
            {openingMessage(detectedLang || lang)}
          </div>
        </div>
        {messages.length === 0 && (
          <div className="ps-10">
            <p className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-400">{t('chat.suggestions')}</p>
            <div className="flex flex-col items-start gap-2">
              {suggestions.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => send(s)}
                  className="rounded-xl border border-afi-mist bg-afi-ice/60 px-3 py-2 text-start text-sm text-afi-deep hover:border-afi-cyan hover:bg-white"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m, i) =>
          m.role === 'user' ? (
            <div key={m.id} className="flex flex-col items-end">
              <div dir="auto" className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-se-md bg-afi-deep px-3.5 py-2.5 text-sm text-white shadow-sm">
                {m.content}
              </div>
              <span className="mt-1 text-[10px] text-slate-400">{fmtTime(m.ts, lang)}</span>
            </div>
          ) : (
            <div key={m.id} className="flex items-start gap-2.5">
              <DalilaAvatar size={32} ring={false} />
              <div className="min-w-0 max-w-[88%]">
                <div
                  dir={m.meta?.rtl ? 'rtl' : 'auto'}
                  className={`rounded-2xl rounded-ss-md border px-3.5 py-2.5 text-sm shadow-sm ${
                    m.error ? 'border-afi-orange/40 bg-afi-orange/5 text-afi-ink' : 'border-afi-mist bg-white'
                  }`}
                >
                  {m.error ? (
                    <div className="flex items-start gap-2">
                      <AlertTriangle size={16} className="mt-0.5 shrink-0 text-afi-orange" aria-hidden />
                      <div>
                        <p>{m.interrupted ? conversationCopy(lang, 'interrupted') : m.content}</p>
                        <button type="button" disabled={busy || i < messages.length - 1} onClick={() => retry(m)} className="mt-2 inline-flex items-center gap-1 text-xs font-bold text-afi-deep hover:underline disabled:opacity-50">
                          <RotateCcw size={12} /> {t('common.retry')}
                        </button>
                      </div>
                    </div>
                  ) : m.streaming && !m.content ? (
                    <div className="flex items-center gap-2 py-0.5" aria-label={t('chat.typing')}>
                      {[0, 1, 2].map((d) => (
                        <span key={d} className="h-2 w-2 animate-dot-bounce rounded-full bg-afi-teal" style={{ animationDelay: `${d * 0.15}s` }} />
                      ))}
                      <span className="ms-1 text-xs text-slate-500">{t('chat.typing')}</span>
                    </div>
                  ) : (
                    <>
                      <MessageContent
                        text={m.content}
                        disabled={busy || m.streaming || i < messages.length - 1}
                        onChoice={(c) => send(c)}
                        onNavigate={() => isDrawer && window.innerWidth < 640 && closeChat()}
                      />
                      {m.streaming && (
                        <span
                          className="ms-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-afi-teal align-middle"
                          aria-hidden
                        />
                      )}
                    </>
                  )}
                </div>
                {!m.error && !m.streaming && (
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 px-1 text-[10px] text-slate-400">
                    <span>{fmtTime(m.ts, lang)}</span>
                    {m.meta?.detected_lang && <span className="uppercase">{m.meta.detected_lang}{m.meta.script ? ` · ${m.meta.script}` : ''}</span>}
                    {m.meta?.latency_ms != null && <span>{t('chat.latency', { s: (m.meta.latency_ms / 1000).toFixed(1) })}</span>}
                    {voice.ttsSupported && (
                      <button
                        type="button"
                        data-a11y-noread
                        onClick={() =>
                          voice.speakingId === m.id
                            ? voice.stopSpeaking()
                            : voice.speak(m.id, m.content, {
                                replyLang: m.meta?.reply_lang || m.meta?.detected_lang,
                                script: m.meta?.script,
                                reply_id: m.meta?.reply_id,
                                session_id: m.meta?.session_id || currentId,
                              })
                        }
                        className="inline-flex items-center gap-1 font-semibold text-afi-teal hover:text-afi-deep"
                      >
                        {voice.speakingId === m.id ? <Square size={11} /> : <Volume2 size={12} />}
                        {voice.speakingId === m.id ? t('chat.stop') : t('chat.play')}
                      </button>
                    )}
                    {/* Dalila signs this answer (key signs + fingerspelled names and numbers). */}
                    <button
                      type="button"
                      data-a11y-noread
                      onClick={() => {
                        voice.stopSpeaking();
                        setSigning(m);
                      }}
                      title={t('chat.signHint')}
                      className="inline-flex items-center gap-1 font-semibold text-afi-teal hover:text-afi-deep"
                    >
                      <Hand size={12} aria-hidden />
                      {t('chat.sign')}
                    </button>
                    {voice.autoplayBlocked?.id === m.id && (
                      <button
                        type="button"
                        onClick={() =>
                          voice.speak(m.id, m.content, {
                            replyLang: m.meta?.reply_lang || m.meta?.detected_lang,
                            script: m.meta?.script,
                            reply_id: m.meta?.reply_id,
                            session_id: m.meta?.session_id || currentId,
                          })
                        }
                        className="inline-flex items-center gap-1 rounded-md bg-afi-teal/10 px-2 py-0.5 font-semibold text-afi-teal hover:bg-afi-teal/20"
                      >
                        <Volume2 size={11} />
                        {t('chat.play')}
                      </button>
                    )}
                  </div>
                )}
                {voice.speakingId === m.id && voice.dialectNotice && (
                  <p className="px-1 text-[10px] font-semibold text-afi-warm">{t('chat.dialectVoice')}</p>
                )}
                {!m.error && m.meta?.log_id && <div className="px-1"><Feedback msg={m} onRate={rate} /></div>}
              </div>
            </div>
          )
        )}

        {busy && !messages.some((m) => m.streaming) && (
          <div className="flex items-center gap-2.5" aria-label={t('chat.typing')}>
            <DalilaAvatar size={32} ring={false} />
            <div className="flex items-center gap-2 rounded-2xl rounded-ss-md border border-afi-mist bg-white px-3.5 py-3">
              {[0, 1, 2].map((d) => (
                <span key={d} className="h-2 w-2 animate-dot-bounce rounded-full bg-afi-teal" style={{ animationDelay: `${d * 0.15}s` }} />
              ))}
              <span className="ms-1 text-xs text-slate-500">{t('chat.typing')}</span>
            </div>
          </div>
        )}
      </div>

      {/* Voice status / transcribing / recognized text */}
      {(voice.listening || voice.transcribing || voice.interim) && (
        <div className="mx-3 mb-2 rounded-xl border border-afi-cyan/40 bg-afi-cyan/5 px-3 py-2" aria-live="assertive">
          <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-wide text-afi-blue">
            <span className="relative flex h-2.5 w-2.5">
              <span className={`absolute inline-flex h-full w-full animate-pulse-ring rounded-full ${voice.transcribing ? 'bg-afi-teal' : 'bg-afi-orange'}`} />
              <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${voice.transcribing ? 'bg-afi-teal' : 'bg-afi-orange'}`} />
            </span>
            {voice.transcribing ? 'Transcription...' : voice.listening ? t('chat.listening') : t('chat.recognized')}
          </p>
          {voice.interim && <p dir="auto" className="mt-1 text-sm text-afi-ink">{voice.interim}</p>}
        </div>
      )}
      {voice.error && (
        <div className="mx-3 mb-2 flex items-start gap-2 rounded-xl border border-afi-orange/30 bg-afi-orange/5 px-3 py-2 text-xs text-afi-ink" role="alert">
          <MicOff size={14} className="mt-0.5 shrink-0 text-afi-orange" aria-hidden />
          <span className="flex-1">{voice.error === 'busy' ? conversationCopy(lang, 'busy') : voice.error === 'denied' ? t('chat.micDenied') : t('chat.micUnavailable')}</span>
          <button type="button" onClick={() => voice.setError(null)} aria-label={t('common.close')}><X size={14} /></button>
        </div>
      )}

      {/* Context of the selected property */}
      {context && (
        <div className="mx-3 mb-2 flex items-center gap-2 rounded-xl bg-afi-sage px-3 py-1.5 text-xs text-afi-ink">
          <MapPin size={13} className="shrink-0 text-afi-green" aria-hidden />
          <span className="font-semibold">{t('chat.context')}:</span>
          <span className="min-w-0 flex-1 truncate">{context.name}</span>
          <button type="button" onClick={clearChatContext} aria-label={t('common.close')} className="rounded p-0.5 hover:bg-white/60">
            <X size={13} />
          </button>
        </div>
      )}

      {/* Composer */}
      {pendingVoice && <section className="mx-3 mb-2 rounded-xl border border-afi-orange/40 bg-amber-50 p-3 text-sm" role="status"><p className="font-semibold">{conversationCopy(lang, 'review')}</p><p className="mt-1 text-xs">{conversationCopy(lang, 'reviewHint')}</p><div className="mt-2 flex gap-2"><button type="button" className="btn-primary px-3 py-2 text-xs" disabled={busy || !input.trim()} onClick={() => send(input, { provenance: 'voice', voiceLang: pendingVoice.meta.detected_lang, voiceScript: pendingVoice.meta.script, asrMeta: pendingVoice.meta, voiceReviewed: true })}>{conversationCopy(lang, 'confirm')}</button><button type="button" className="btn-ghost px-3 py-2 text-xs" onClick={() => { setPendingVoice(null); setInput(''); }}>{conversationCopy(lang, 'discard')}</button></div></section>}
      {voice.listening && <p className="px-3 pb-2 text-xs text-slate-500">{conversationCopy(lang, 'recordingHint')}</p>}
      <details className="border-t border-afi-mist px-3 py-2 text-xs text-slate-500"><summary>{conversationCopy(lang, 'insights')}</summary><p className="mt-2">{conversationCopy(lang, 'insightsHint')}</p><label className="mt-2 flex items-center gap-2"><input type="checkbox" checked={allowInsights} onChange={(e) => setAllowInsights(e.target.checked)} />{conversationCopy(lang, 'insights')}</label></details>
      <form
        className="flex items-end gap-2 border-t border-afi-mist p-3"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <button
          type="button"
          onClick={onMic}
          data-a11y-noread
          aria-pressed={voice.listening}
          aria-label={voice.listening ? t('chat.micStop') : t('chat.mic')}
          title={voice.listening ? t('chat.micStop') : t('chat.mic')}
          className={`relative grid h-11 w-11 shrink-0 place-items-center rounded-xl border transition ${
            voice.listening
              ? 'border-afi-orange bg-afi-orange text-white'
              : voice.sttSupported
              ? 'border-afi-mist bg-white text-afi-deep hover:border-afi-cyan'
              : 'border-afi-mist bg-afi-ice text-slate-400'
          }`}
        >
          {voice.listening && <span className="absolute inset-0 animate-pulse-ring rounded-xl bg-afi-orange/50" aria-hidden />}
          {voice.listening ? <Square size={16} className="relative" /> : <Mic size={18} />}
        </button>
        <div className="relative flex-1">
          <textarea
            ref={inputRef}
            dir="auto"
            rows={1}
            value={input}
            maxLength={MAX}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={t('chat.placeholder')}
            aria-label={t('chat.placeholder')}
            className="input max-h-32 min-h-[44px] resize-none pe-12"
          />
          <span className={`pointer-events-none absolute bottom-1.5 end-2 text-[10px] ${input.length > 450 ? 'text-afi-orange' : 'text-slate-400'}`}>
            {input.length}/{MAX}
          </span>
        </div>
        <button type="submit" disabled={!input.trim() || busy} className="btn-accent h-11 w-11 shrink-0 p-0" aria-label={t('chat.send')}>
          <Send size={17} className="rtl:-scale-x-100" />
        </button>
      </form>

      {signing && (
        <React.Suspense fallback={null}>
          <DalilaSignView key={signing.id} message={signing} onClose={() => setSigning(null)} />
        </React.Suspense>
      )}

      {askConsent && (
        <MicConsent
          onAccept={() => {
            localStorage.setItem('dalila.micConsent', '1');
            setConsent(true);
            setAskConsent(false);
            voice.startListening();
          }}
          onDecline={() => setAskConsent(false)}
        />
      )}
    </section>
  );
}
