import React, { useState } from 'react';
import { ArrowRight, ChevronUp, GitCompare, Trash2, X } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { paths } from '../../lib/router';

// Sticky comparison tray: visible on every page (except the comparison page
// itself) as soon as one item is selected. Sits on the start side, opposite
// Dalila's launcher (end side), so they never overlap.
export default function CompareTray() {
  const { t, compare, removeCompare, clearCompare, route } = useApp();
  const [open, setOpen] = useState(false);
  if (!compare.length || route.name === 'compare' || route.name === 'chat' || route.name === 'admin') return null;

  return (
    <div className="fixed bottom-5 start-3 z-[880] w-[min(26rem,calc(100vw-7.5rem))] sm:start-5 max-md:bottom-3 max-md:w-[calc(100vw-6rem)]">
      {open && (
        <div className="mb-2 max-h-72 overflow-y-auto rounded-2xl border border-afi-mist bg-white p-2 shadow-lift">
          <ul className="divide-y divide-afi-mist">
            {compare.map((it) => (
              <li key={it.key} className="flex items-center gap-2 px-2 py-1.5 text-sm">
                <span className="rounded bg-afi-ice px-1.5 text-[11px] font-bold uppercase text-afi-teal">{t(it.kind === 'lot' ? 'cat.lot' : 'cat.zone')}</span>
                <span className="min-w-0 flex-1 truncate">{it.name || `Z-${it.zoneId}`}</span>
                <button type="button" onClick={() => removeCompare(it.key)} className="rounded p-1 text-slate-400 hover:bg-afi-ice hover:text-afi-orange" aria-label={`${t('compare.remove')} ${it.name || it.key}`}>
                  <X size={14} />
                </button>
              </li>
            ))}
          </ul>
          <button type="button" onClick={clearCompare} className="mt-1 flex w-full items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs font-semibold text-afi-warm hover:bg-afi-orange/10">
            <Trash2 size={13} aria-hidden /> {t('compare.clear')}
          </button>
        </div>
      )}
      <div className="flex items-center gap-2 rounded-2xl bg-afi-deep p-2 text-white shadow-lift">
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          // On phones only the count is visible: the full sentence stays the button's name.
          aria-label={t('compare.trayCount', { n: compare.length })}
          className="flex min-w-0 flex-1 items-center gap-2 rounded-xl px-2 py-1.5 text-start hover:bg-white/10"
        >
          <GitCompare size={18} className="shrink-0 text-afi-cyan" aria-hidden />
          <span className="min-w-0 truncate text-sm font-semibold max-md:hidden">{t('compare.trayCount', { n: compare.length })}</span>
          {/* Mobile: the sentence doesn't fit next to the button, so just the count. */}
          <span className="rounded-full bg-afi-cyan px-2 text-sm font-bold text-afi-deep md:hidden">{compare.length}</span>
          <ChevronUp size={15} aria-hidden className={`shrink-0 transition-transform ${open ? '' : 'rotate-180'}`} />
        </button>
        <a href={`#${paths.compare()}`} className="btn shrink-0 bg-white px-3 py-2 text-afi-deep hover:bg-afi-ice">
          {t('compare.open')} <ArrowRight size={15} className="rtl:-scale-x-100" aria-hidden />
        </a>
      </div>
    </div>
  );
}
