import React, { useMemo, useState } from 'react';
import { Check, Gavel, Plus, Search as SearchIcon } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { fmtNumber } from '../../lib/property';
import { lotItem, lotKey } from '../../lib/compareItems';

const PAGE = 30;

// Backend statuses (queries._lot_status_label): disponible | enchere | reserve | vendu
export function LotStatus({ status }) {
  const { t } = useApp();
  if (status === 'enchere') return <span className="chip bg-afi-orange/10 text-afi-warm"><Gavel size={12} aria-hidden /> {t('common.enchere')}</span>;
  if (status === 'disponible') return <span className="chip bg-afi-green/10 text-afi-green">{t('common.availableOne')}</span>;
  if (status === 'vendu') return <span className="chip bg-slate-100 text-slate-500">{t('common.sold')}</span>;
  return <span className="chip bg-afi-ice text-slate-500">{t('common.reserved')}</span>;
}

export default function LotTable({ zone, selectedLots = [], onSelect }) {
  const { t, lang, isCompared, toggleCompare } = useApp();
  const [availableOnly, setAvailableOnly] = useState(true);
  const [q, setQ] = useState('');
  const [showAll, setShowAll] = useState(false);
  const all = zone.lots || [];
  const lots = useMemo(
    () =>
      all.filter((l) => (!availableOnly || l.available) && (!q || String(l.lot_num).toLowerCase().includes(q.trim().toLowerCase()))),
    [all, availableOnly, q]
  );
  const shown = showAll ? lots : lots.slice(0, PAGE);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3">
        <label className="relative">
          <span className="sr-only">{t('zone.lotSearch')}</span>
          <SearchIcon size={15} className="pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden />
          <input type="search" className="input w-44 py-2 ps-9" placeholder={t('zone.lotSearch')} value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <label className="flex items-center gap-2 text-sm font-medium">
          <input type="checkbox" className="h-4 w-4 accent-afi-green" checked={availableOnly} onChange={(e) => setAvailableOnly(e.target.checked)} />
          {t('zone.availableOnly')}
        </label>
        <span className="ms-auto text-xs font-semibold text-slate-500">
          {t('zone.lotsShown', { n: lots.length, total: all.length })}
        </span>
      </div>

      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[560px] text-sm">
          <caption className="sr-only">{t('zone.tab.lots')}</caption>
          <thead>
            <tr className="border-b border-afi-mist text-xs uppercase tracking-wide text-slate-500">
              <th className="py-2 text-start font-semibold">Lot</th>
              <th className="py-2 text-start font-semibold">{t('common.surface')}</th>
              <th className="py-2 text-start font-semibold">{t('common.total')}</th>
              <th className="py-2 text-start font-semibold">{t('common.availability')}</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            {shown.map((l) => {
              const key = lotKey(zone.code_zone, l.lot_num);
              const inCmp = isCompared(key);
              const active = selectedLots.includes(String(l.lot_num));
              return (
                <tr key={l.lot_num} className={`border-b border-afi-mist/60 ${active ? 'bg-afi-orange/5' : ''}`} aria-selected={active || undefined}>
                  <td className="py-2.5">
                    <button type="button" onClick={() => onSelect?.(l)} className="font-bold text-afi-deep hover:underline">
                      {l.lot_num}
                    </button>
                  </td>
                  <td className="py-2.5">{l.surface_m2 != null ? `${fmtNumber(l.surface_m2, lang)} m²` : <span className="italic text-slate-400">{t('common.na')}</span>}</td>
                  <td className="py-2.5">{l.estimated_cost_dt != null ? `${fmtNumber(l.estimated_cost_dt, lang)} DT` : <span className="italic text-slate-400">{t('common.na')}</span>}</td>
                  <td className="py-2.5"><LotStatus status={l.lot_status} /></td>
                  <td className="py-2.5">
                    <div className="flex justify-end gap-1.5">
                      <button type="button" className="rounded-lg px-2 py-1 text-xs font-bold text-afi-blue hover:bg-afi-ice" onClick={() => onSelect?.(l)}>
                        {t('zone.selectLot')}
                      </button>
                      <button
                        type="button"
                        aria-pressed={inCmp}
                        onClick={() => toggleCompare(lotItem(zone, l))}
                        className={`flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-bold ${inCmp ? 'bg-afi-cyan/15 text-afi-deep' : 'text-afi-teal hover:bg-afi-ice'}`}
                      >
                        {inCmp ? <Check size={12} aria-hidden /> : <Plus size={12} aria-hidden />} {t('common.compare')}
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {lots.length === 0 && <p className="mt-4 text-sm italic text-slate-500">{t('zone.noLots')}</p>}
      {lots.length > PAGE && (
        <button type="button" className="btn-ghost mt-4 w-full" onClick={() => setShowAll((s) => !s)}>
          {showAll ? t('zone.showLess') : t('zone.showMore', { n: lots.length - PAGE })}
        </button>
      )}
    </div>
  );
}
