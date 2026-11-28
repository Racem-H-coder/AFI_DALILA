import React from 'react';
import { ArrowLeft } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { paths } from '../../lib/router';

// Shown on zone pages: back to the last search (with its filters) + breadcrumb.
// FindLand stores its current URL in sessionStorage under LAST_SEARCH_KEY.
export const LAST_SEARCH_KEY = 'dalila.lastSearch';

export function lastSearchHref() {
  const saved = sessionStorage.getItem(LAST_SEARCH_KEY);
  return saved && saved.startsWith(`#${paths.search()}`) ? saved : `#${paths.search()}`;
}

export default function LandTabs({ zoneName }) {
  const { t } = useApp();
  return (
    <div className="border-b border-afi-mist bg-white">
      <div className="container-afi flex flex-wrap items-center gap-2 py-2">
        <a href={lastSearchHref()} className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm font-semibold text-afi-blue hover:bg-afi-ice">
          <ArrowLeft size={15} className="rtl:-scale-x-100" aria-hidden /> {t('land.back')}
        </a>
        {zoneName && (
          <nav aria-label="Breadcrumb" className="ms-auto min-w-0 truncate text-sm text-slate-500">
            <a href={lastSearchHref()} className="hover:text-afi-blue hover:underline">{t('nav.findLand')}</a>
            <span className="mx-1.5" aria-hidden>›</span>
            <strong className="text-afi-deep" aria-current="page">{zoneName}</strong>
          </nav>
        )}
      </div>
    </div>
  );
}
