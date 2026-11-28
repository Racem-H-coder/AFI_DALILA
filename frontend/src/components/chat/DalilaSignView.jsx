import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Hand, Loader2, Pause, Play, RotateCcw, X } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { speakableText } from '../../hooks/useVoice';
import { stop as stopA11ySpeech } from '../../a11y/speech';
import { createDalilaSignAvatar } from './dalila-sign-avatar.js';
import { buildSignSequence } from './lsfSigns';

// "LSF": Dalila signs one answer of the chat with the 3D signing avatar —
// key signs, names and numbers fingerspelled (see lsfSigns.js). The captions
// show the whole answer: the word being signed is highlighted, signed words are
// underlined, so nothing is hidden from the reader.

const SPEEDS = [
  { v: 0.7, k: 'sign.slow' },
  { v: 1, k: 'sign.normal' },
  { v: 1.3, k: 'sign.fast' },
];

export default function DalilaSignView({ message, onClose }) {
  const { t } = useApp();
  const hostRef = useRef(null);
  const avatar = useRef(null);
  const closeRef = useRef(null);
  const [status, setStatus] = useState('loading'); // loading | playing | paused | done
  const [pos, setPos] = useState({ i: -1, frame: 0 }); // sign index and frame (letter / digit)
  const [speed, setSpeed] = useState(1);
  const [run, setRun] = useState(0);

  const text = useMemo(() => speakableText(message.content), [message.content]);
  const { sequence, words, sentences, signedWords } = useMemo(() => buildSignSequence(text), [text]);

  // The avatar (Three.js scene with articulated hands).
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return undefined;
    stopA11ySpeech();
    const w = host.clientWidth || 360;
    try {
      avatar.current = createDalilaSignAvatar(host, {
        basePath: '/assets/dalila',
        width: w,
        height: Math.round(w * 0.86),
        trackCursor: false,
        // Closer framing on the signing space: hands ~40 % larger, easier to read.
        camera: { fov: 19, x: -0.06, y: 0.0 },
        onGlossIndex: (i, frame) => setPos({ i, frame }),
      });
    } catch {
      avatar.current = null;
      setStatus('done');
    }
    return () => {
      avatar.current?.destroy();
      avatar.current = null;
    };
  }, []);

  // Play (again) the answer's signs.
  useEffect(() => {
    const a = avatar.current;
    if (!a) return undefined;
    setPos({ i: -1, frame: 0 });
    setStatus('loading');
    // Short pause so the hands start from rest once the images are drawn.
    const id = setTimeout(() => {
      setStatus(sequence.length ? 'playing' : 'done');
      a.setSpeed(speed);
      a.playSequence(sequence, {
        onDone: () => {
          setStatus('done');
          setPos({ i: sequence.length, frame: 0 });
        },
      });
    }, 500);
    return () => {
      clearTimeout(id);
      a.stopSigns();
    };
  }, [run, sequence]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => avatar.current?.setSpeed(speed), [speed]);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  const togglePause = () => {
    if (status === 'done') return setRun((r) => r + 1);
    if (status === 'playing') {
      avatar.current?.setPaused(true);
      setStatus('paused');
    } else if (status === 'paused') {
      avatar.current?.setPaused(false);
      setStatus('playing');
    }
    return undefined;
  };

  const sign = pos.i >= 0 && pos.i < sequence.length ? sequence[pos.i] : null;
  const current = sign ? sign.wordIndex : pos.i >= sequence.length ? words.length : -1;
  const sentenceIdx = current >= 0 && current < words.length ? words[current].si : current >= words.length ? sentences.length - 1 : 0;
  const shown = words.map((w, i) => ({ ...w, i })).filter((w) => w.si === sentenceIdx);

  // What the hands are doing now, in words.
  let now = null;
  if (sign) {
    if (sign.kind === 'sign') now = `${t('sign.word')} : ${sign.label}`;
    else {
      const letters = sign.label.split('');
      const at = sign.frames[pos.frame]?.li ?? 0;
      now = (
        <>
          {sign.kind === 'spell' ? t('sign.spell') : t('sign.number')} :{' '}
          {letters.map((l, k) => (
            <span key={k} className={k === at ? 'mx-0.5 rounded bg-afi-yellow px-1 text-afi-ink' : 'mx-0.5 opacity-70'}>
              {l}
            </span>
          ))}
        </>
      );
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={t('sign.title')}
      data-a11y-noread
      className="absolute inset-0 z-30 flex flex-col overflow-hidden bg-afi-ink text-white sm:rounded-3xl"
    >
      <div className="flex items-center gap-2 px-4 py-3">
        <Hand size={18} className="shrink-0 text-afi-cyan" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-bold">{t('sign.title')}</p>
          <p className="truncate text-[11px] text-white/70">{t('sign.subtitle')}</p>
        </div>
        <button ref={closeRef} type="button" onClick={onClose} aria-label={t('common.close')} className="rounded-lg p-2 hover:bg-white/15">
          <X size={18} aria-hidden />
        </button>
      </div>

      <div className="relative mx-3 overflow-hidden rounded-2xl bg-[radial-gradient(ellipse_at_50%_30%,#ffffff_0%,#dbeafe_55%,#bfdbfe_100%)]">
        <div ref={hostRef} className="relative w-full" aria-hidden />
        {status === 'loading' && (
          <div className="absolute inset-0 grid place-items-center">
            <Loader2 size={26} className="animate-spin text-afi-deep" aria-hidden />
          </div>
        )}
        {now && (
          <p className="absolute inset-x-2 bottom-2 rounded-xl bg-afi-ink/85 px-3 py-1.5 text-center text-sm font-bold" aria-live="polite">
            {now}
          </p>
        )}
      </div>

      {/* Captions: the whole sentence; signed words underlined, the current one highlighted. */}
      <div className="mx-3 mt-3 min-h-[4.5rem] flex-1 overflow-y-auto rounded-2xl bg-white/10 px-4 py-3" dir="auto">
        <p className="text-lg font-semibold leading-relaxed">
          {shown.map((w) => (
            <span
              key={w.i}
              className={`rounded px-0.5 ${w.i === current ? 'bg-afi-yellow text-afi-ink' : w.i < current ? 'text-white' : 'text-white/50'} ${
                signedWords.has(w.i) ? 'underline decoration-afi-cyan decoration-2 underline-offset-4' : ''
              }`}
            >
              {w.w}{' '}
            </span>
          ))}
        </p>
        {!sequence.length && <p className="mt-2 text-xs font-semibold text-afi-yellow">{t('sign.none')}</p>}
        <p className="mt-2 text-[11px] leading-snug text-white/60">{t('sign.disclaimer')}</p>
      </div>

      <div className="flex flex-wrap items-center justify-center gap-2 px-3 py-3">
        <button
          type="button"
          onClick={togglePause}
          disabled={status === 'loading'}
          className="inline-flex min-w-[8.5rem] items-center justify-center gap-2 rounded-xl bg-white px-4 py-2.5 text-sm font-bold text-afi-deep hover:bg-afi-ice disabled:opacity-50"
        >
          {status === 'playing' ? <Pause size={16} aria-hidden /> : status === 'done' ? <RotateCcw size={16} aria-hidden /> : <Play size={16} aria-hidden />}
          {status === 'playing' ? t('presenter.pause') : status === 'done' ? t('presenter.replay') : t('presenter.resume')}
        </button>
        <button
          type="button"
          onClick={() => setRun((r) => r + 1)}
          className="grid h-10 w-10 place-items-center rounded-xl border border-white/30 hover:bg-white/15"
          aria-label={t('presenter.replay')}
          title={t('presenter.replay')}
        >
          <RotateCcw size={16} aria-hidden />
        </button>
        <div role="radiogroup" aria-label={t('sign.speed')} className="flex overflow-hidden rounded-xl border border-white/30 text-xs font-bold">
          {SPEEDS.map((s) => (
            <button
              key={s.v}
              type="button"
              role="radio"
              aria-checked={speed === s.v}
              onClick={() => setSpeed(s.v)}
              className={`px-2.5 py-2 ${speed === s.v ? 'bg-white text-afi-deep' : 'hover:bg-white/15'}`}
            >
              {t(s.k)}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
