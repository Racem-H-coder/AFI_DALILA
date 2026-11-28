import React, { useEffect, useMemo, useState } from 'react';
import { ArrowRight, BadgePercent, Building2, EyeOff, MessageCircle, Search as SearchIcon } from 'lucide-react';
import { useApp } from '../state/AppContext';
import { searchZones } from '../services/api';
import { paths } from '../lib/router';
import { fmtNumber } from '../lib/property';
import PageHeader from '../components/layout/PageHeader';
import { ErrorState, SkeletonCards } from '../components/shared/StateViews';

// "Mes avantages" — built only from what the backend already returns for each
// zone (incentives = queries._incentive_summary, zone_devReg). No rule is
// written here: texts are shown as the backend provides them.
export default function Advantages() {
  const { t, lang, navigate, openChat } = useApp();
  const [zones, setZones] = useState(null);
  const [error, setError] = useState(false);
  const [onlyAvailable, setOnlyAvailable] = useState(true);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    setError(false);
    setZones(null);
    searchZones({ limit: 5000, includeHidden: true })
      .then((r) => setZones(r.zones))
      .catch(() => setError(true));
  }, [retry]);

  const dr = useMemo(() => (zones || []).filter((z) => z.zone_devReg === 1), [zones]);
  const std = useMemo(() => (zones || []).filter((z) => z.zone_devReg !== 1), [zones]);
  const drIncentive = dr[0]?.incentives;
  const stdIncentive = std[0]?.incentives;
  const listed = (onlyAvailable ? dr.filter((z) => z.available_lots_count > 0) : dr).sort((a, b) =>
    a.governorate_fr === b.governorate_fr ? a.zone_name_fr.localeCompare(b.zone_name_fr) : a.governorate_fr.localeCompare(b.governorate_fr)
  );
  const officialFr = lang !== 'fr' && <span className="ms-2 text-[11px] font-semibold text-slate-400">({t('adv.officialFr')})</span>;

  return (
    <>
      <PageHeader title={t('nav.advantages')} subtitle={t('adv.subtitle')} />
      <div className="container-afi mt-8 space-y-8">
        {error ? (
          <ErrorState onRetry={() => setRetry((r) => r + 1)} />
        ) : !zones ? (
          <div className="grid gap-5 md:grid-cols-2"><SkeletonCards n={2} /></div>
        ) : (
          <>
            <div className="grid gap-5 md:grid-cols-2">
              {drIncentive && (
                <section className="card border-afi-green/40 p-6">
                  <span className="grid h-11 w-11 place-items-center rounded-xl bg-afi-green text-white"><BadgePercent size={22} aria-hidden /></span>
                  <h2 className="mt-4 text-lg font-bold text-afi-deep">{t('common.devReg')}</h2>
                  {drIncentive.max_land_subsidy_pct > 0 && (
                    <p className="mt-2 text-3xl font-bold text-afi-green">
                      {t('adv.upTo')} {drIncentive.max_land_subsidy_pct} %
                      <span className="ms-2 text-sm font-semibold text-slate-500">{t('adv.onLand')}</span>
                    </p>
                  )}
                  <p className="mt-3 text-sm leading-relaxed text-slate-700" dir="auto">{drIncentive.summary_fr}{officialFr}</p>
                  <p className="mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">{t('adv.partners')}</p>
                  <p className="mt-1.5 flex flex-wrap gap-1.5">
                    {drIncentive.partner_agencies.map((a) => <span key={a} className="chip bg-afi-ice text-afi-deep">{a}</span>)}
                  </p>
                  <p className="mt-4 text-sm font-semibold text-afi-ink">{t('adv.zonesCount', { n: dr.length })}</p>
                </section>
              )}
              {stdIncentive && (
                <section className="card p-6">
                  <span className="grid h-11 w-11 place-items-center rounded-xl bg-afi-blue text-white"><Building2 size={22} aria-hidden /></span>
                  <h2 className="mt-4 text-lg font-bold text-afi-deep">{t('adv.standard')}</h2>
                  <p className="mt-3 text-sm leading-relaxed text-slate-700" dir="auto">{stdIncentive.summary_fr}{officialFr}</p>
                  <p className="mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">{t('adv.partners')}</p>
                  <p className="mt-1.5 flex flex-wrap gap-1.5">
                    {stdIncentive.partner_agencies.map((a) => <span key={a} className="chip bg-afi-ice text-afi-deep">{a}</span>)}
                  </p>
                  <p className="mt-4 text-sm font-semibold text-afi-ink">{t('adv.zonesCount', { n: std.length })}</p>
                </section>
              )}
            </div>

            <div className="card flex flex-col items-start gap-4 bg-afi-sage/60 p-5 sm:flex-row sm:items-center">
              <MessageCircle size={22} className="shrink-0 text-afi-green" aria-hidden />
              <p className="flex-1 text-sm font-medium text-afi-ink">{t('adv.eligibility')}</p>
              <button type="button" className="btn-primary" onClick={() => openChat({ prefill: t('adv.eligibilityQ') })}>
                {t('common.askDalila')}
              </button>
            </div>

            <section>
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h2 className="section-title">{t('adv.listTitle')}</h2>
                  <p className="mt-1 text-sm text-slate-600">{t('adv.listText')}</p>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <label className="flex items-center gap-2 text-sm font-medium">
                    <input type="checkbox" className="h-4 w-4 accent-afi-green" checked={onlyAvailable} onChange={(e) => setOnlyAvailable(e.target.checked)} />
                    {t('adv.onlyAvailable')}
                  </label>
                  <button type="button" className="btn-ghost" onClick={() => navigate(paths.search(), { devRegOnly: 'true', hidden: 'true' })}>
                    <SearchIcon size={15} aria-hidden /> {t('adv.searchDr')}
                  </button>
                </div>
              </div>
              <ul className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {listed.map((z) => (
                  <li key={z.code_zone}>
                    <a href={`#${paths.zone(z.code_zone)}`} className="card flex items-center gap-3 p-4 hover:border-afi-cyan">
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-bold text-afi-deep">{z.zone_name_fr}</p>
                        <p className="text-xs text-slate-500">
                          {z.governorate_fr} · {z.available_lots_count} {t('common.availableLots')}
                          {z.prix_m2_dt != null ? ` · ${fmtNumber(z.prix_m2_dt, lang)} DT/m²` : ''}
                        </p>
                        {z.zone_show === 0 && (
                          <p className="mt-1 flex items-center gap-1 text-[11px] font-semibold text-slate-400">
                            <EyeOff size={11} aria-hidden /> {t('compare.hidden')}
                          </p>
                        )}
                      </div>
                      <ArrowRight size={16} className="shrink-0 text-afi-blue rtl:-scale-x-100" aria-hidden />
                    </a>
                  </li>
                ))}
              </ul>
              {listed.length === 0 && <p className="mt-4 text-sm italic text-slate-500">{t('common.noResults')}</p>}
            </section>
          </>
        )}
      </div>
    </>
  );
}
