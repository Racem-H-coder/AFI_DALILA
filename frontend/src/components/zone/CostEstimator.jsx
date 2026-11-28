import React, { forwardRef, useEffect, useState } from 'react';
import { Calculator, MessageCircle } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { fmtNumber } from '../../lib/property';

// Indicative cost = surface × zone price per m² — the same formula as the
// backend's estimate_lot_cost (queries.py), which has no HTTP route. No subsidy
// amount is computed here: the backend's own incentive text is shown instead.
const CostEstimator = forwardRef(function CostEstimator({ zone, property, initialSurface }, ref) {
  const { t, lang, openChat } = useApp();
  const [surface, setSurface] = useState(initialSurface ? String(Math.round(initialSurface)) : '');
  useEffect(() => {
    if (initialSurface) setSurface(String(Math.round(initialSurface)));
  }, [initialSurface]);

  const s = Number(surface);
  const price = zone.prix_m2_dt;
  const total = price != null && s > 0 ? s * price : null;

  return (
    <section className="card p-5" aria-labelledby="estimate-title">
      <h2 id="estimate-title" className="flex items-center gap-2 font-bold text-afi-deep">
        <Calculator size={18} className="text-afi-teal" aria-hidden /> {t('zone.estimate')}
      </h2>
      <label className="mt-3 block">
        <span className="label">{t('common.surface')} (m²)</span>
        <input ref={ref} type="number" min="0" inputMode="numeric" className="input" value={surface} onChange={(e) => setSurface(e.target.value)} />
      </label>
      {price == null ? (
        <p className="mt-3 rounded-lg bg-afi-ice px-3 py-2 text-sm text-slate-600">{t('zone.noPrice')}</p>
      ) : (
        <div className="mt-3 rounded-xl bg-afi-ice/70 p-3">
          <p className="text-xs text-slate-500">
            {s > 0 ? `${fmtNumber(s, lang)} m² × ${fmtNumber(price, lang)} DT/m²` : t('zone.enterSurface')}
          </p>
          <p className="mt-1 text-2xl font-bold text-afi-ink">{total != null ? `${fmtNumber(total, lang)} DT` : '—'}</p>
        </div>
      )}
      {zone.incentives?.is_regional_development_zone && (
        <p className="mt-3 text-xs leading-relaxed text-afi-green" dir="auto">{zone.incentives.summary_fr}</p>
      )}
      <p className="mt-3 text-[11px] leading-relaxed text-slate-500">{t('zone.estimateNote')}</p>
      <button
        type="button"
        className="btn-ghost mt-3 w-full"
        onClick={() => openChat({ context: property, prefill: t('zone.estimatePrefill', { s: s > 0 ? fmtNumber(s, lang) : '…', zone: zone.zone_name_fr }) })}
      >
        <MessageCircle size={15} aria-hidden /> {t('zone.askOfficialCost')}
      </button>
    </section>
  );
});

export default CostEstimator;
