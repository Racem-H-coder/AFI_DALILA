import React from 'react';
import { RotateCcw, SearchX, ServerCrash } from 'lucide-react';
import { useApp } from '../../state/AppContext';

// Shared loading / empty / error blocks (same look on every page).

export function SkeletonCards({ n = 3 }) {
  return Array.from({ length: n }, (_, i) => (
    <div key={i} className="card h-72 animate-pulse p-4" aria-hidden>
      <div className="h-4 w-1/3 rounded bg-afi-ice" />
      <div className="mt-3 h-6 w-2/3 rounded bg-afi-ice" />
      <div className="mt-6 h-20 rounded bg-afi-ice" />
    </div>
  ));
}

export function ErrorState({ onRetry }) {
  const { t } = useApp();
  return (
    <div className="card col-span-full flex flex-col items-center p-10 text-center" role="alert">
      <span className="grid h-14 w-14 place-items-center rounded-2xl bg-afi-orange/10 text-afi-orange">
        <ServerCrash size={26} aria-hidden />
      </span>
      <p className="mt-4 font-bold text-afi-ink">{t('common.backendDown')}</p>
      <button type="button" className="btn-primary mt-5" onClick={onRetry}>
        <RotateCcw size={15} aria-hidden /> {t('common.retry')}
      </button>
    </div>
  );
}

export function EmptyState({ onReset }) {
  const { t } = useApp();
  return (
    <div className="card col-span-full flex flex-col items-center p-10 text-center">
      <span className="grid h-14 w-14 place-items-center rounded-2xl bg-afi-ice text-afi-teal">
        <SearchX size={26} aria-hidden />
      </span>
      <p className="mt-4 font-bold text-afi-ink">{t('common.noResults')}</p>
      <p className="mt-1 text-sm text-slate-500">{t('common.noResultsHint')}</p>
      {onReset && (
        <button type="button" className="btn-ghost mt-5" onClick={onReset}>
          <RotateCcw size={15} aria-hidden /> {t('common.reset')}
        </button>
      )}
    </div>
  );
}
