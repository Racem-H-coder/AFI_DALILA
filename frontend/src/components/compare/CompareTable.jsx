import React from 'react';
import { ArrowRight, EyeOff, Star, X } from 'lucide-react';
import { useApp } from '../../state/AppContext';

// Generic comparison table.
//   items: [{ key, kind, title, subtitle, href, hidden, facts: {...} }]
//   rows:  [{ id, group, label, get(facts), fmt?(v), best?: 'min'|'max', applies?(kind) }]
//   orientation: 'cols' (items as columns) | 'rows' (items as rows, for large sets)
// Missing value on an applicable row → "Non disponible"; row not applicable → "—".

function bestOf(row, items) {
  if (!row.best) return null;
  const vals = items.filter((it) => !row.applies || row.applies(it.kind)).map((it) => row.get(it.facts)).filter((v) => typeof v === 'number');
  if (vals.length < 2 || new Set(vals).size === 1) return null;
  return row.best === 'min' ? Math.min(...vals) : Math.max(...vals);
}

export function rowDiffers(row, items) {
  const vals = items.filter((it) => !row.applies || row.applies(it.kind)).map((it) => JSON.stringify(row.get(it.facts) ?? null));
  return new Set(vals).size > 1;
}

function Cell({ row, item, best }) {
  const { t } = useApp();
  if (row.applies && !row.applies(item.kind)) return <span className="text-slate-300" aria-label={t('compare.notApplicable')}>—</span>;
  const v = row.get(item.facts);
  if (v == null || v === '') return <span className="italic text-slate-400">{t('common.na')}</span>;
  const isBest = best != null && v === best;
  return (
    <span className={`inline-flex items-center gap-1 ${isBest ? 'font-bold text-afi-green' : ''}`}>
      {isBest && <Star size={13} className="fill-afi-green text-afi-green" aria-hidden />}
      {row.fmt ? row.fmt(v) : v}
      {isBest && <span className="sr-only">({t('compare.best')})</span>}
    </span>
  );
}

function ItemHead({ item, onRemove }) {
  const { t } = useApp();
  return (
    <div className="flex items-start gap-2">
      <div className="min-w-0 flex-1">
        <span className="rounded bg-afi-ice px-1.5 text-[11px] font-bold uppercase text-afi-teal">{t(item.kind === 'lot' ? 'cat.lot' : 'cat.zone')}</span>
        <p className="mt-1 truncate text-sm font-bold text-afi-deep" title={item.title}>{item.title}</p>
        {item.subtitle && <p className="truncate text-xs text-slate-500">{item.subtitle}</p>}
        {item.hidden && (
          <p className="mt-0.5 flex items-center gap-1 text-[11px] font-semibold text-slate-400"><EyeOff size={11} aria-hidden /> {t('land.offMap')}</p>
        )}
        <a href={item.href} className="mt-1 inline-flex items-center gap-1 text-xs font-bold text-afi-blue hover:underline">
          {t('card.viewZone')} <ArrowRight size={12} className="rtl:-scale-x-100" aria-hidden />
        </a>
      </div>
      <button type="button" onClick={() => onRemove(item.key)} className="rounded p-1 text-slate-400 hover:bg-afi-ice hover:text-afi-orange" aria-label={`${t('compare.remove')} ${item.title}`}>
        <X size={15} />
      </button>
    </div>
  );
}

export default function CompareTable({ items, rows, orientation, onRemove }) {
  const { t } = useApp();
  const bests = Object.fromEntries(rows.map((r) => [r.id, bestOf(r, items)]));
  const groups = [...new Set(rows.map((r) => r.group))];
  const stickyHead = 'sticky top-0 z-20 bg-white shadow-[0_1px_0_#D4DFE4]';
  const stickyStart = 'sticky start-0 z-10 bg-white';

  if (orientation === 'rows') {
    return (
      <div className="card isolate max-h-[75vh] overflow-auto">
        <table className="w-max min-w-full border-separate border-spacing-0 text-sm">
          <caption className="sr-only">{t('compare.title')}</caption>
          <thead>
            <tr>
              <th scope="col" className={`${stickyHead} ${stickyStart} z-30 min-w-[220px] p-3 text-start text-xs uppercase tracking-wide text-slate-500`}>
                {t('compare.items')}
              </th>
              {rows.map((r) => (
                <th key={r.id} scope="col" className={`${stickyHead} min-w-[130px] border-s border-afi-mist p-3 text-start align-bottom text-xs font-semibold text-slate-600`}>
                  <span className="block text-[10px] uppercase tracking-wide text-slate-400">{t(r.group)}</span>
                  {r.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {items.map((it) => (
              <tr key={it.key}>
                <th scope="row" className={`${stickyStart} border-t border-afi-mist p-3 text-start font-normal`}>
                  <ItemHead item={it} onRemove={onRemove} />
                </th>
                {rows.map((r) => (
                  <td key={r.id} className="border-s border-t border-afi-mist p-3">
                    <Cell row={r} item={it} best={bests[r.id]} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  return (
    <div className="card isolate max-h-[75vh] overflow-auto">
      <table className="w-max min-w-full border-separate border-spacing-0 text-sm">
        <caption className="sr-only">{t('compare.title')}</caption>
        <thead>
          <tr>
            <th scope="col" className={`${stickyHead} ${stickyStart} z-30 min-w-[190px] p-3`} />
            {items.map((it) => (
              <th key={it.key} scope="col" className={`${stickyHead} w-[210px] min-w-[190px] max-w-[240px] border-s border-afi-mist p-3 text-start align-top font-normal`}>
                <ItemHead item={it} onRemove={onRemove} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => (
            <React.Fragment key={g}>
              <tr>
                <th colSpan={items.length + 1} scope="colgroup" className="sticky start-0 border-t border-afi-mist bg-afi-ice/80 px-3 py-1.5 text-start text-[11px] font-bold uppercase tracking-wider text-afi-teal">
                  {t(g)}
                </th>
              </tr>
              {rows
                .filter((r) => r.group === g)
                .map((r) => (
                  <tr key={r.id}>
                    <th scope="row" className={`${stickyStart} border-t border-afi-mist p-3 text-start text-xs font-semibold text-slate-600`}>{r.label}</th>
                    {items.map((it) => (
                      <td key={it.key} className="border-s border-t border-afi-mist p-3">
                        <Cell row={r} item={it} best={bests[r.id]} />
                      </td>
                    ))}
                  </tr>
                ))}
            </React.Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}
