// Voice layer: Web Speech API first (existing Dalila behaviour), backend
// STT/TTS (/api/voice/*) in live mode when the browser lacks support or
// a dialect voice. Text is always shown, voice is optional (BNF7).
import { useCallback, useEffect, useRef, useState } from 'react';
import { LANG_BY_CODE } from '../i18n/languages';
import { DATA_MODE, synthesize, transcribe } from '../services/api';
import { voiceResult } from '../lib/voiceResult';

const SR = typeof window !== 'undefined' ? window.SpeechRecognition || window.webkitSpeechRecognition : null;

// Dictation ends after this much silence once the user has started talking.
export const SILENCE_MS = 1800;
// Before the first word, wait longer so the user has time to start speaking.
const START_GRACE_MS = 8000;
// Mic level (RMS, 0..1) above which the recording fallback counts it as speech.
const SPEECH_LEVEL = 0.02;

/** Remove response markers so the synthesizer reads clean text. */
export function speakableText(msg) {
  return String(msg || '')
    .replace(/\[\[ZONE:[^:\]]+:([^\]]+)\]\]/g, '$1')
    .replace(/\[\[LOT:[^:\]]+:([^\]]+)\]\]/g, '$1')
    .replace(/\[\[CHOIX:([^\]]+)\]\]/g, '')
    .replace(/\[\[PDF:.*?:([^:\]]+)\]\]/g, '')
    .replace(/\*\*/g, '')
    .replace(/^\s*[-·]\s*/gm, '')
    .replace(/\s+\n/g, '\n')
    .trim();
}

function pickVoice(code) {
  const voices = window.speechSynthesis?.getVoices?.() || [];
  const exact = voices.find((v) => v.lang?.toLowerCase() === code.toLowerCase());
  if (exact) return exact;
  const base = code.split('-')[0].toLowerCase();
  return voices.find((v) => v.lang?.toLowerCase().startsWith(base)) || null;
}

/**
 * Calls onSilence once the mic has been quiet for SILENCE_MS after the user
 * started talking (or for START_GRACE_MS if they never do). Returns a cleanup.
 */
export function watchSilence(stream, onSilence) {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return () => {};
  const ctx = new Ctx();
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 2048;
  ctx.createMediaStreamSource(stream).connect(analyser);
  const buf = new Float32Array(analyser.fftSize);
  const started = Date.now();
  let spoke = false;
  let lastSound = started;
  const timer = setInterval(() => {
    analyser.getFloatTimeDomainData(buf);
    let sum = 0;
    for (let i = 0; i < buf.length; i += 1) sum += buf[i] * buf[i];
    const now = Date.now();
    if (Math.sqrt(sum / buf.length) > SPEECH_LEVEL) {
      spoke = true;
      lastSound = now;
    }
    if (spoke ? now - lastSound >= SILENCE_MS : now - started >= START_GRACE_MS) onSilence();
  }, 100);
  return () => {
    clearInterval(timer);
    ctx.close().catch(() => {});
  };
}

export function useVoice({ lang, onFinal }) {
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [interim, setInterim] = useState('');
  const [speakingId, setSpeakingId] = useState(null);
  const [autoplayBlocked, setAutoplayBlocked] = useState(null); // { id, text, opts } | null
  const [error, setError] = useState(null); // 'unavailable' | 'denied' | null
  const [dialectNotice, setDialectNotice] = useState(false);
  const recRef = useRef(null);
  const recognitionGenRef = useRef(0);
  const listeningIntentRef = useRef(false);
  const recognitionAbortRef = useRef(null);
  const recordingCleanupRef = useRef(null);
  const maxRecordTimerRef = useRef(null);
  const mediaRef = useRef(null);
  const audioRef = useRef(null);
  const audioUrlRef = useRef(null);
  const speechGenRef = useRef(0);
  const queueRef = useRef([]); // [{ id, text, opts }]
  const playingQueueRef = useRef(false);
  const finalRef = useRef(onFinal);
  finalRef.current = onFinal;

  const sttSupported = !!SR || (DATA_MODE === 'live' && typeof MediaRecorder !== 'undefined');
  const secure = typeof window !== 'undefined' && (window.isSecureContext || location.hostname === 'localhost');

  const cleanupAudio = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.onended = null;
      audioRef.current.onerror = null;
      audioRef.current.pause();
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      try {
        URL.revokeObjectURL(audioUrlRef.current);
      } catch {
        /* ignore */
      }
      audioUrlRef.current = null;
    }
  }, []);

  // Some browsers load voices asynchronously.
  useEffect(() => {
    if (!window.speechSynthesis) return undefined;
    const noop = () => {};
    window.speechSynthesis.addEventListener?.('voiceschanged', noop);
    window.speechSynthesis.getVoices();
    return () => window.speechSynthesis.removeEventListener?.('voiceschanged', noop);
  }, []);

  const stopSpeaking = useCallback(() => {
    speechGenRef.current += 1;
    queueRef.current = [];
    playingQueueRef.current = false;
    window.speechSynthesis?.cancel();
    cleanupAudio();
    setSpeakingId(null);
    setAutoplayBlocked(null);
  }, [cleanupAudio]);

  const stopListening = useCallback(() => {
    recRef.current?.stop?.();
    if (mediaRef.current?.state === 'recording') mediaRef.current.stop();
  }, []);

  const cancelListening = useCallback(() => {
    listeningIntentRef.current = false;
    recognitionGenRef.current += 1;
    recognitionAbortRef.current?.abort();
    clearTimeout(maxRecordTimerRef.current);
    recRef.current?.abort?.();
    if (mediaRef.current?.state === 'recording') mediaRef.current.stop();
    recordingCleanupRef.current?.();
    recordingCleanupRef.current = null;
    setListening(false);
    setTranscribing(false);
  }, []);

  const startListening = useCallback(async () => {
    cancelListening();
    const gen = recognitionGenRef.current;
    // Immediately interrupt any active TTS playback before recording
    stopSpeaking();
    setError(null);
    setInterim('');
    if (!secure || !sttSupported) {
      setError('unavailable');
      return;
    }
    listeningIntentRef.current = true;
    // In live mode, prefer MediaRecorder -> backend faster-whisper with lang='auto'
    // so the user can speak French, Tunisian, Arabic, or English freely without
    // Chrome's single-language Web Speech API locking to one language.
    if (DATA_MODE === 'live' && typeof MediaRecorder !== 'undefined') {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        if (gen !== recognitionGenRef.current) { stream.getTracks().forEach((tr) => tr.stop()); return; }
        const chunks = [];
        const mr = new MediaRecorder(stream);
        const stopSilenceWatch = watchSilence(stream, () => mr.state === 'recording' && mr.stop());
        recordingCleanupRef.current = () => { stopSilenceWatch(); stream.getTracks().forEach((tr) => tr.stop()); };
        mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
        mr.onstop = async () => {
          stopSilenceWatch();
          stream.getTracks().forEach((tr) => tr.stop());
          clearTimeout(maxRecordTimerRef.current);
          if (gen !== recognitionGenRef.current) return;
          listeningIntentRef.current = false;
          setListening(false);
          if (!chunks.length) return;
          setTranscribing(true);
          try {
            const controller = new AbortController();
            recognitionAbortRef.current = controller;
            const res = await transcribe(new Blob(chunks, { type: mr.mimeType }), 'auto', { signal: controller.signal });
            if (gen !== recognitionGenRef.current) return;
            if (res?.ok && res.text) {
              const parsed = voiceResult(res);
              finalRef.current?.(parsed.text, parsed.metadata);
            } else {
              setError(res?.error_code === 'STT_BUSY' ? 'busy' : 'unavailable');
            }
          } catch {
            if (gen === recognitionGenRef.current) setError('unavailable');
          } finally {
            if (gen === recognitionGenRef.current) setTranscribing(false);
          }
        };
        mediaRef.current = mr;
        mr.start();
        setListening(true);
        maxRecordTimerRef.current = setTimeout(() => mr.state === 'recording' && mr.stop(), 30000);
      } catch {
        if (gen === recognitionGenRef.current) listeningIntentRef.current = false;
        setError('denied');
      }
      return;
    }

    const meta = LANG_BY_CODE[lang] || { speech: lang || 'fr-FR' };
    if (SR) {
      const rec = new SR();
      rec.lang = meta.speech;
      rec.interimResults = true;
      // Continuous: the browser's own end-of-speech cut (~1-2 s) is too short,
      // so we end the dictation ourselves after SILENCE_MS without new words.
      rec.continuous = true;
      rec.maxAlternatives = 1;
      // Keep the whole transcript heard so far. Some browsers end recognition
      // (user presses stop, silence timeout) without ever flagging a result as
      // final: the last interim text is then what the user said.
      let heard = '';
      let silenceTimer = null;
      const stopAfter = (ms) => {
        clearTimeout(silenceTimer);
        silenceTimer = setTimeout(() => rec.stop(), ms);
      };
      rec.onresult = (e) => {
        let txt = '';
        for (let i = 0; i < e.results.length; i += 1) txt += e.results[i][0].transcript;
        heard = txt;
        setInterim(txt);
        stopAfter(SILENCE_MS);
      };
      rec.onerror = (e) => {
        if (e.error === 'not-allowed' || e.error === 'service-not-allowed') setError('denied');
        else if (e.error !== 'no-speech' && e.error !== 'aborted') setError('unavailable');
      };
      rec.onend = () => {
        clearTimeout(silenceTimer);
        if (gen !== recognitionGenRef.current) return;
        listeningIntentRef.current = false;
        setListening(false);
        recRef.current = null;
        setInterim('');
        if (heard.trim()) finalRef.current?.(heard.trim(), { provenance: 'voice' });
      };
      recRef.current = rec;
      try {
        rec.start();
        setListening(true);
        stopAfter(START_GRACE_MS);
      } catch {
        listeningIntentRef.current = false;
        setError('unavailable');
      }
    }
  }, [lang, secure, sttSupported, stopSpeaking, cancelListening]);

  const playSingleItem = useCallback(
    async (item, gen) => {
      if (listeningIntentRef.current) return false;
      const { id, text, opts = {} } = item;
      const code = opts.replyLang || lang || 'fr';
      const meta =
        LANG_BY_CODE[code] ||
        (code === 'tn'
          ? { speech: 'ar-TN', ttsFallback: 'ar-SA' }
          : { speech: code, ttsFallback: null });
      const clean = speakableText(text);
      if (!clean && !opts.reply_id) return true;
      if (gen !== speechGenRef.current) return false;
      setSpeakingId(id);

      if (DATA_MODE === 'live') {
        try {
          const url = await synthesize({
            text: clean,
            lang: code,
            script: opts.script || (code === 'tn' ? 'arabizi' : code === 'ar' ? 'arabic' : 'latin'),
            reply_id: opts.reply_id,
            session_id: opts.session_id,
          });
          if (gen !== speechGenRef.current) {
            if (url) URL.revokeObjectURL(url);
            return false;
          }
          if (url) {
            cleanupAudio();
            const a = new Audio(url);
            audioRef.current = a;
            audioUrlRef.current = url;
            return await new Promise((resolve) => {
              a.onended = () => {
                cleanupAudio();
                resolve(true);
              };
              a.onerror = () => {
                cleanupAudio();
                resolve(true);
              };
              a.play().catch((err) => {
                cleanupAudio();
                if (gen === speechGenRef.current) {
                  // Autoplay blocked by browser policy -> expose non-blocking one-click Replay
                  if (err?.name === 'NotAllowedError' || String(err?.message || '').toLowerCase().includes('play')) {
                    setAutoplayBlocked({ id, text: opts.fullText || text, opts });
                    setSpeakingId(null);
                    resolve(false);
                    return;
                  }
                }
                resolve(true);
              });
            });
          }
        } catch {
          /* fall back to browser voice below (BNF4) */
        }
      }

      if (gen !== speechGenRef.current) return false;
      if (!window.speechSynthesis || !clean) return true;
      return await new Promise((resolve) => {
        let voice = pickVoice(meta.speech);
        let usedLang = meta.speech;
        const isDialect = !!meta.ttsFallback;
        if (isDialect && (!voice || !voice.lang.toLowerCase().startsWith(meta.speech.toLowerCase()))) {
          voice = pickVoice(meta.ttsFallback) || voice;
          usedLang = meta.ttsFallback;
          setDialectNotice(true);
        } else {
          setDialectNotice(false);
        }
        const u = new SpeechSynthesisUtterance(clean);
        u.lang = usedLang;
        if (voice) u.voice = voice;
        u.rate = 1;
        u.onend = () => resolve(true);
        u.onerror = () => resolve(true);
        window.speechSynthesis.speak(u);
      });
    },
    [lang, cleanupAudio]
  );

  const drainQueue = useCallback(
    async (gen) => {
      if (playingQueueRef.current) return;
      playingQueueRef.current = true;
      try {
        while (queueRef.current.length > 0 && gen === speechGenRef.current) {
          const next = queueRef.current.shift();
          const ok = await playSingleItem(next, gen);
          if (!ok) {
            queueRef.current = [];
            break;
          }
        }
      } finally {
        playingQueueRef.current = false;
        if (gen === speechGenRef.current && queueRef.current.length === 0) {
          setSpeakingId(null);
        }
      }
    },
    [playSingleItem]
  );

  const speak = useCallback(
    async (id, text, opts = {}) => {
      stopSpeaking();
      const gen = speechGenRef.current;
      queueRef.current.push({ id, text, opts });
      await drainQueue(gen);
    },
    [stopSpeaking, drainQueue]
  );

  /** Queue a chunk (e.g. first sentence during streaming, then remainder on done) without cancelling current playback. */
  const enqueueSpeech = useCallback(
    (id, text, opts = {}) => {
      const clean = speakableText(text);
      if (!clean && !opts.reply_id) return;
      const gen = speechGenRef.current;
      queueRef.current.push({ id, text, opts });
      drainQueue(gen);
    },
    [drainQueue]
  );

  // On unmount, stop only what this hook started (other readings on the page,
  // such as the accessibility center's, keep going).
  const speakingRef = useRef(null);
  speakingRef.current = speakingId;
  useEffect(() => () => {
    recognitionGenRef.current += 1;
    recognitionAbortRef.current?.abort();
    recordingCleanupRef.current?.();
    clearTimeout(maxRecordTimerRef.current);
    speechGenRef.current += 1;
    queueRef.current = [];
    recRef.current?.abort?.();
    if (mediaRef.current?.state === 'recording') mediaRef.current.stop();
    if (speakingRef.current) window.speechSynthesis?.cancel();
    cleanupAudio();
  }, [cleanupAudio]);

  return {
    listening, transcribing, interim, error, setError, startListening, stopListening, cancelListening,
    speak, enqueueSpeech, stopSpeaking, speakingId, autoplayBlocked, dialectNotice,
    sttSupported: sttSupported && secure,
    ttsSupported: !!window.speechSynthesis || DATA_MODE === 'live',
  };
}
