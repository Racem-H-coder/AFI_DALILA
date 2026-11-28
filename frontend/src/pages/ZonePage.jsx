import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle, BadgePercent, Calculator, Check, ClipboardCheck, EyeOff, FileText, Gavel, Layers, MapPin,
  MessageCircle, Plane, Plus, RotateCcw, X,
} from 'lucide-react';
import { useApp } from '../state/AppContext';
import { getZone } from '../services/api';
import { hrefFor, paths } from '../lib/router';
import { fmtNumber, fromGroup, fromLot, fromZone } from '../lib/property';
import { itemsForProperty, zoneItem, zoneKey } from '../lib/compareItems';
import LandTabs from '../components/layout/LandTabs';
import ZoneMap from '../components/map/ZoneMap';
import LotTable, { LotStatus } from '../components/zone/LotTable';
import CostEstimator from '../components/zone/CostEstimator';
import AerialViewModal from '../components/zone/AerialViewModal';

// Zone page: facts and actions first; the aerial animation only on request.
// Data: GET /api/zones/{code} (all lots, lot outlines, nearby services).

const TABS = ['lots', 'infra', 'services', 'advantages', 'cahier'];

function Fact({ label, value, accent = 'text-afi-ink' }) {
  const { t } = useApp();
  return (
    <div className="min-w-0">
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className={`mt-0.5 text-lg font-bold ${value == null ? 'text-sm italic font-normal text-slate-400' : accent}`}>{value ?? t('common.na')}</dd>
    </div>
  );
}

export default function ZonePage() {
  const { t, lang, route, openChat, isCompared, toggleCompare } = useApp();
  const { zone: code, lot: lotParam, group: groupParam } = route.params;
  const [zone, setZone] = useState(null);
  const [state, setState] = useState('loading');
  const [retry, setRetry] = useState(0);
  const [tab, setTab] = useState(() => (TABS.includes(route.params.tab) ? route.params.tab : 'lots'));
  const [aerial, setAerial] = useState(false);
  const [activity, setActivity] = useState('');
  const estimateRef = useRef(null);
  const activityRef = useRef(null);

  useEffect(() => {
    let live = true;
    setState('loading');
    getZone(code)
      .then((z) => {
        if (!live) return;
        if (!z) return setState('notfound');
        setZone(z);
        setState('ready');
      })
      .catch(() => live && setState('error'));
    return () => {
      live = false;
    };
  }, [code, retry]);

  const property = useMemo(() => {
    if (!zone) return null;
    const lots = zone.lots || [];
    if (groupParam) {
      const nums = String(groupParam).split(',');
      const picked = lots.filter((l) => nums.includes(String(l.lot_num)));
      if (picked.length > 1) return fromGroup(zone, picked);
    }
    if (lotParam) {
      const lot = lots.find((l) => String(l.lot_num) === String(lotParam));
      if (lot) return fromLot(zone, lot);
    }
    return fromZone(zone);
  }, [zone, lotParam, groupParam]);

  // Aerial view picker: the zone and its available lots.
  const aerialProperties = useMemo(() => {
    if (!zone) return [];
    return [fromZone(zone), ...(zone.lots || []).filter((l) => l.available).slice(0, 60).map((l) => fromLot(zone, l))];
  }, [zone]);

  /** Select a lot / group / the whole zone without adding history entries. */
  const selectParams = useCallback(
    (p) => window.location.replace(hrefFor(paths.zone(code), { ...p, tab: tab !== 'lots' ? tab : undefined })),
    [code, tab]
  );
  const selectProperty = (p) => {
    if (p.kind === 'lot') selectParams({ lot: p.lotNum });
    else if (p.kind === 'group') selectParams({ group: p.lots.map((l) => l.lot_num).join(',') });
    else selectParams({});
  };

  if (state === 'error' || state === 'notfound') {
    return (
      <>
        <LandTabs />
        <div className="container-afi py-16">
          <div className="card flex flex-col items-center p-10 text-center" role="alert">
            <AlertTriangle size={28} className="text-afi-orange" aria-hidden />
            <p className="mt-3 font-semibold">{state === 'error' ? t('common.backendDown') : t('common.notFound')}</p>
            {state === 'error' && (
              <button type="button" className="btn-primary mt-5" onClick={() => setRetry((r) => r + 1)}>
                <RotateCcw size={15} aria-hidden /> {t('common.retry')}
              </button>
            )}
          </div>
        </div>
      </>
    );
  }
  if (state === 'loading' || !property) {
    return (
      <div className="container-afi py-8" aria-busy="true">
        <div className="h-8 w-64 animate-pulse rounded-lg bg-afi-mist" />
        <div className="mt-4 h-40 animate-pulse rounded-2xl bg-white" />
        <div className="mt-4 h-96 animate-pulse rounded-2xl bg-white" />
      </div>
    );
  }

  const inCompareZone = isCompared(zoneKey(zone.code_zone));
  const selItems = property.kind === 'zone' ? [] : itemsForProperty(property);
  const selInCompare = selItems.length > 0 && selItems.every((i) => isCompared(i.key));
  const selectedLots = property.kind === 'zone' ? [] : property.lots.map((l) => String(l.lot_num));
  const services = zone.services || [];
  const serviceMarkers = services
    .filter((s) => s.lat != null && s.lng != null)
    .map((s) => ({ lat: s.lat, lng: s.lng, type: s.categorie, label: `${t(`svc.cat.${s.categorie}`)}${s.nom ? ` · ${s.nom}` : ''}` }));
  const cahierHref = zone.has_cahier_des_charges && zone.cahier_pdf ? `/data/cahier_charges/${encodeURIComponent(zone.cahier_pdf)}` : null;
  const focus = (ref) => {
    ref.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    setTimeout(() => ref.current?.focus(), 350);
  };

  return (
    <>
      <LandTabs zoneName={zone.zone_name_fr} />
      <div className="container-afi space-y-5 py-6">
        {/* ===== Header: facts + actions, immediately ===== */}
        <section className="card p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                {zone.zone_devReg === 1 && <span className="chip bg-afi-green/10 text-afi-green"><BadgePercent size={12} aria-hidden /> {t('common.devReg')}</span>}
                {zone.enchere_lots_count > 0 && <span className="chip bg-afi-orange/10 text-afi-warm"><Gavel size={12} aria-hidden /> {t('common.enchere')}</span>}
                {zone.zone_show === 0 && <span className="chip bg-slate-100 text-slate-500"><EyeOff size={12} aria-hidden /> {t('land.offMap')}</span>}
              </div>
              <h1 className="mt-2 text-3xl font-bold tracking-tight text-afi-deep">{zone.zone_name_fr}</h1>
              <p className="mt-1 flex flex-wrap items-center gap-x-3 text-sm text-slate-600">
                <span className="flex items-center gap-1"><MapPin size={14} aria-hidden /> {zone.governorate_fr}</span>
                {zone.zone_name_ar && <span dir="rtl" className="text-slate-500">{zone.zone_name_ar}</span>}
                <span className="text-slate-400">Z-{zone.code_zone}</span>
              </p>
            </div>
          </div>
          <dl className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Fact label={t('common.price')} value={zone.prix_m2_dt != null ? `${fmtNumber(zone.prix_m2_dt, lang)} DT/m²` : null} />
            <Fact label={t('common.availableLots')} value={`${zone.available_lots_count} / ${zone.total_lots_count}`} accent="text-afi-green" />
            <Fact label={t('zone.zoneSurface')} value={zone.zone_sup_total_m2 ? `${fmtNumber(zone.zone_sup_total_m2 / 10000, lang)} ha` : null} />
            <Fact label={t('compare.subsidy')} value={zone.incentives?.max_land_subsidy_pct ? `${zone.incentives.max_land_subsidy_pct} %` : '—'} accent="text-afi-green" />
          </dl>

          {/* Action bar: every key action, visible at once (mobile: tidy 2-column grid, main action full width) */}
          <div className="mt-5 flex flex-wrap gap-2 border-t border-afi-mist pt-4 max-md:grid max-md:grid-cols-2 max-md:[&>*:first-child]:col-span-2 max-md:[&>*]:justify-center max-md:[&>*]:px-2 max-md:[&>*]:text-[13px]">
            <button type="button" className="btn-primary" onClick={() => focus(estimateRef)}>
              <Calculator size={16} aria-hidden /> {t('zone.estimate')}
            </button>
            <button type="button" className="btn-ghost" onClick={() => focus(activityRef)}>
              <ClipboardCheck size={16} aria-hidden /> {t('zone.checkActivity')}
            </button>
            {cahierHref ? (
              <a className="btn-ghost" href={cahierHref} target="_blank" rel="noreferrer">
                <FileText size={16} aria-hidden /> {t('common.cahier')} (PDF)
              </a>
            ) : (
              <span className="btn border border-dashed border-afi-mist bg-white text-slate-400" title={t('zone.noCahier')}>
                <FileText size={16} aria-hidden /> {t('zone.noCahierShort')}
              </span>
            )}
            <button type="button" aria-pressed={inCompareZone} onClick={() => toggleCompare(zoneItem(zone))} className={`btn-ghost ${inCompareZone ? '!border-afi-cyan !bg-afi-cyan/10' : ''}`}>
              {inCompareZone ? <Check size={16} aria-hidden /> : <Plus size={16} aria-hidden />} {inCompareZone ? t('common.inCompare') : t('zone.compareZone')}
            </button>
            <button type="button" className="btn-ghost" onClick={() => openChat({ context: fromZone(zone), prefill: t('explorer.askPrefill', { name: zone.zone_name_fr }) })}>
              <MessageCircle size={16} aria-hidden /> {t('common.askDalila')}
            </button>
            <button type="button" className="btn-ghost" onClick={() => setAerial(true)}>
              <Plane size={16} aria-hidden /> {t('zone.aerial')}
            </button>
          </div>
        </section>

        {/* ===== Selected lot / group ===== */}
        {property.kind !== 'zone' && (
          <section className="card border-afi-orange/40 bg-afi-orange/5 p-5" aria-label={property.name}>
            <div className="flex flex-wrap items-start gap-4">
              <div className="min-w-0 flex-1">
                <p className="text-xs font-bold uppercase tracking-wide text-afi-warm">{t(property.kind === 'lot' ? 'cat.lot' : 'cat.group')}</p>
                <h2 className="mt-1 text-xl font-bold text-afi-deep">{property.name}</h2>
                <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
                  <Fact label={t('common.surface')} value={property.surfaceM2 != null ? `${fmtNumber(property.surfaceM2, lang)} m²` : null} />
                  <Fact label={t('common.total')} value={property.totalPrice != null ? `${fmtNumber(property.totalPrice, lang)} DT` : null} />
                  <div>
                    <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('common.availability')}</dt>
                    <dd className="mt-1 flex flex-wrap gap-1">{property.lots.map((l) => <LotStatus key={l.lot_num} status={l.lot_status} />)}</dd>
                  </div>
                </dl>
                {property.kind === 'lot' && !property.boundary && <p className="mt-3 text-xs text-slate-500">{t('explorer.noLotOutline')}</p>}
              </div>
              <button type="button" onClick={() => selectParams({})} className="rounded-lg p-1.5 text-slate-400 hover:bg-white" aria-label={t('common.close')}>
                <X size={18} />
              </button>
            </div>
            <div className="mt-4 flex flex-wrap gap-2 max-md:grid max-md:grid-cols-2 max-md:[&>*]:justify-center max-md:[&>*]:px-2 max-md:[&>*]:text-[13px]">
              <button type="button" aria-pressed={selInCompare} onClick={() => toggleCompare(selItems)} className={`btn-ghost ${selInCompare ? '!border-afi-cyan !bg-afi-cyan/10' : ''}`}>
                {selInCompare ? <Check size={16} aria-hidden /> : <Plus size={16} aria-hidden />} {selInCompare ? t('common.inCompare') : t('common.compare')}
              </button>
              <button type="button" className="btn-ghost" onClick={() => focus(estimateRef)}>
                <Calculator size={16} aria-hidden /> {t('zone.estimate')}
              </button>
              <button type="button" className="btn-ghost" onClick={() => setAerial(true)}>
                <Plane size={16} aria-hidden /> {t('zone.aerial')}
              </button>
              <button type="button" className="btn-ghost" onClick={() => openChat({ context: property, prefill: t('explorer.askPrefill', { name: property.name }) })}>
                <MessageCircle size={16} aria-hidden /> {t('common.askDalila')}
              </button>
            </div>
          </section>
        )}

        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
          {/* ===== Tabs ===== */}
          <section className="card min-w-0 p-5">
            <div role="tablist" aria-label={zone.zone_name_fr} className="-mx-1 flex flex-wrap gap-1 border-b border-afi-mist pb-3 max-md:flex-nowrap max-md:overflow-x-auto max-md:[scrollbar-width:none]">
              {TABS.map((k) => (
                <button
                  key={k}
                  type="button"
                  role="tab"
                  id={`tab-${k}`}
                  aria-selected={tab === k}
                  aria-controls={`panel-${k}`}
                  onClick={() => setTab(k)}
                  className={`rounded-lg px-3 py-1.5 text-sm font-semibold max-md:shrink-0 max-md:whitespace-nowrap max-md:py-2.5 ${tab === k ? 'bg-afi-deep text-white' : 'text-slate-600 hover:bg-afi-ice'}`}
                >
                  {t(`zone.tab.${k}`)}
                  {k === 'lots' && <span className="ms-1.5 text-xs opacity-80">{zone.available_lots_count}</span>}
                </button>
              ))}
            </div>
            <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="pt-4">
              {tab === 'lots' && <LotTable zone={zone} selectedLots={selectedLots} onSelect={(l) => selectParams({ lot: l.lot_num })} />}

              {tab === 'infra' && (
                <ul className="divide-y divide-afi-mist text-sm">
                  {zone.commodities.map((c, i) => (
                    <li key={i} className="flex justify-between gap-3 py-2.5">
                      <span>
                        {t(`infra.${c.type}`) === `infra.${c.type}` ? c.label_fr || c.type : t(`infra.${c.type}`)}
                        {c.label_fr && <span className="text-slate-400"> · {c.label_fr}</span>}
                      </span>
                      <span className="shrink-0 font-semibold">{c.distance != null ? `${c.distance} ${c.unite || 'km'}` : c.value || '—'}</span>
                    </li>
                  ))}
                  {zone.commodities.length === 0 && <li className="py-2 italic text-slate-400">{t('common.na')}</li>}
                </ul>
              )}

              {tab === 'services' && (
                <div className="grid gap-4 xl:grid-cols-[1fr_1fr]">
                  <ul className="divide-y divide-afi-mist text-sm">
                    {services.map((s, i) => (
                      <li key={i} className="flex justify-between gap-3 py-2.5">
                        <span>{t(`svc.cat.${s.categorie}`)}{s.nom && <span className="text-slate-400"> · {s.nom}</span>}</span>
                        <span className="shrink-0 font-semibold">{s.distance_km != null ? `${fmtNumber(s.distance_km, lang)} km` : '—'}</span>
                      </li>
                    ))}
                    {services.length === 0 && <li className="py-2 italic text-slate-400">{t('common.na')}</li>}
                  </ul>
                  {zone.gps?.lat != null && (
                    <div className="h-72 overflow-hidden rounded-xl border border-afi-mist">
                      <ZoneMap zones={[zone]} activeId={zone.code_zone} infra={serviceMarkers} fitKey={zone.code_zone} />
                    </div>
                  )}
                </div>
              )}

              {tab === 'advantages' && (
                <div className="space-y-3 text-sm">
                  <p className="leading-relaxed text-slate-700" dir="auto">{zone.incentives?.summary_fr}</p>
                  <p className="flex flex-wrap gap-1.5">
                    {(zone.incentives?.partner_agencies || []).map((a) => <span key={a} className="chip bg-afi-ice text-afi-deep">{a}</span>)}
                  </p>
                  <a href={`#${paths.advantages()}`} className="inline-flex items-center gap-1.5 font-bold text-afi-blue hover:underline">
                    <BadgePercent size={15} aria-hidden /> {t('nav.advantages')}
                  </a>
                </div>
              )}

              {tab === 'cahier' &&
                (cahierHref ? (
                  <a href={cahierHref} target="_blank" rel="noreferrer" className="flex items-center gap-3 rounded-xl border border-afi-mist p-4 hover:border-afi-cyan">
                    <FileText size={22} className="text-afi-orange" aria-hidden />
                    <div className="min-w-0 flex-1 text-sm">
                      <p className="font-bold">{t('common.cahier')}</p>
                      <p className="truncate text-xs text-slate-500">{zone.cahier_pdf}</p>
                    </div>
                  </a>
                ) : (
                  <p className="text-sm italic text-slate-500">{t('zone.noCahier')}</p>
                ))}
            </div>
          </section>

          {/* ===== Side: estimate, activity, Dalila ===== */}
          <aside className="space-y-5">
            <CostEstimator ref={estimateRef} zone={zone} property={property} initialSurface={property.kind !== 'zone' ? property.surfaceM2 : undefined} />
            <section className="card p-5" aria-labelledby="activity-title">
              <h2 id="activity-title" className="flex items-center gap-2 font-bold text-afi-deep">
                <ClipboardCheck size={18} className="text-afi-teal" aria-hidden /> {t('zone.checkActivity')}
              </h2>
              <p className="mt-1 text-xs text-slate-500">{t('zone.activityHelp')}</p>
              <form
                className="mt-3 flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!activity.trim()) return activityRef.current?.focus();
                  return openChat({ context: property, prefill: t('zone.activityPrefill', { a: activity.trim(), zone: property.name }) });
                }}
              >
                <input ref={activityRef} className="input" maxLength={120} placeholder={t('zone.activityPh')} value={activity} onChange={(e) => setActivity(e.target.value)} aria-label={t('zone.activityPh')} />
                <button type="submit" className="btn-primary shrink-0 px-3">{t('zone.check')}</button>
              </form>
            </section>
            <section className="card flex items-center gap-3 bg-afi-sage/60 p-4">
              <Layers size={20} className="shrink-0 text-afi-green" aria-hidden />
              <p className="flex-1 text-sm">{t('zone.sideHelp')}</p>
            </section>
          </aside>
        </div>
      </div>

      <AerialViewModal open={aerial} onClose={() => setAerial(false)} property={property} properties={aerialProperties} onSelect={selectProperty} />
    </>
  );
}
