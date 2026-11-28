import React from 'react';
import { Minus, Pause, Play, Plus, Square, Volume2 } from 'lucide-react';
import { useA11y } from './A11yContext';
import { RATE_MAX, RATE_MIN } from './settings';

// Reading controls, on screen while a page is being read (even with the
// accessibility center closed).
export default function ReaderBar() {
  const { t, speechState: st, pause, resume, stop, settings, setRate } = useA11y();
  if (st.status !== 'reading' && st.status !== 'paused') return null;
  const paused = st.status === 'paused';
  const step = (d) => setRate(Math.min(RATE_MAX, Math.max(RATE_MIN, Math.round((settings.rate + d) * 10) / 10)));
  const btn = 'grid h-10 w-10 place-items-center rounded-xl hover:bg-white/15 disabled:opacity-40';
  return (
    <div
      role="region"
      data-a11y-noread
      aria-label={t('reader.title')}
      className="a11y-ui fixed bottom-5 start-1/2 z-[1140] flex -translate-x-1/2 items-center gap-1 rounded-2xl bg-afi-ink px-2 py-1.5 text-white shadow-lift rtl:translate-x-1/2 max-md:bottom-[4.75rem]"
    >
      <Volume2 size={16} className={`mx-1.5 shrink-0 text-afi-cyan ${paused ? '' : 'animate-pulse'}`} aria-hidden />
      <span className="me-1 text-xs font-bold max-sm:sr-only">
        {paused ? t('reader.paused') : t('reader.reading')} · {t('reader.progress', { i: Math.min(st.index + 1, st.total), n: st.total })}
      </span>
      {/* Language detected for the current text (its voice is chosen automatically). */}
      {st.lang && (
        <span className="me-1 rounded-md bg-white/15 px-1.5 py-0.5 text-[11px] font-bold" title={t('reader.lang')} aria-label={`${t('reader.lang')} : ${t(`lang.${st.lang}`)}`}>
          {st.lang.toUpperCase()}
        </span>
      )}
      {paused ? (
        <button type="button" className={btn} onClick={resume} aria-label={t('reader.resume')} title={t('reader.resume')}>
          <Play size={17} aria-hidden />
        </button>
      ) : (
        <button type="button" className={btn} onClick={pause} aria-label={t('reader.pause')} title={t('reader.pause')}>
          <Pause size={17} aria-hidden />
        </button>
      )}
      <button type="button" className={btn} onClick={stop} aria-label={t('reader.stop')} title={t('reader.stop')}>
        <Square size={15} aria-hidden />
      </button>
      <span className="mx-1 h-6 w-px bg-white/25" aria-hidden />
      <button type="button" className={btn} onClick={() => step(-0.1)} disabled={settings.rate <= RATE_MIN} aria-label={t('rate.slower')} title={t('rate.slower')}>
        <Minus size={16} aria-hidden />
      </button>
      <span className="w-10 text-center text-xs font-bold" aria-label={`${t('rate.title')} ×${settings.rate.toFixed(1)}`}>
        ×{settings.rate.toFixed(1)}
      </span>
      <button type="button" className={btn} onClick={() => step(0.1)} disabled={settings.rate >= RATE_MAX} aria-label={t('rate.faster')} title={t('rate.faster')}>
        <Plus size={16} aria-hidden />
      </button>
    </div>
  );
}
