import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, Gavel, BadgePercent, Factory, MapPin, Radar, SlidersHorizontal, X } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { fmtNumber } from '../../lib/property';

// Infrastructure types offered as proximity filter (zone_commodites types
// accepted by GET /api/zones?near=…). Same list as the former Proximity page.
export const NEAR_TYPES = ['port', 'aeroport', 'gare_ferroviaire', 'autoroute', 'gaz', 'telecom_fibre'];
export const DISTANCES = ['5', '15', '30', '60', '120'];

// Fields typed by the user: applied after a short pause, not at every keystroke.
const TYPED = ['minSurface', 'maxSurface', 'maxPrice', 'budget'];

/**
 * Controlled by URL params (strings). `onChange(patch)` writes them back.
 * Keys: governorate, zone (code_zone), minSurface, maxSurface, maxPrice, budget,
 *       devRegOnly, enchereOnly, near, dist, hidden.
 * `zones`: zones matching the other filters, offered in the zone list
 * (only those of the chosen governorate, since the backend already filtered them).
 */
export default function FilterBar({ params, onChange, governorates, zones = [] }) {
  const { t, lang } = useApp();
  const [draft, setDraft] = useState(() => Object.fromEntries(TYPED.map((k) => [k, params[k] || ''])));
  const [more, setMore] = useState(() => !!(params.maxSurface || params.maxPrice || params.hidden));
  // Mobile only: criteria beyond governorate + zone fold behind one button,
  // so the results are visible without scrolling past a screen of filters.
  const [mobileOpen, setMobileOpen] = useState(false);
  const advancedActive = ['near', 'minSurface', 'maxSurface', 'maxPrice', 'budget', 'devRegOnly', 'enchereOnly', 'hidden'].filter((k) => params[k]).length;
  const mobileHide = mobileOpen ? '' : 'max-md:hidden';
  const timer = useRef(null);

  // Keep drafts in sync when the URL changes from elsewhere (chips, Back button).
  useEffect(() => {
    setDraft(Object.fromEntries(TYPED.map((k) => [k, params[k] || ''])));
  }, [params.minSurface, params.maxSurface, params.maxPrice, params.budget]); // eslint-disable-line react-hooks/exhaustive-deps

  const type = (k) => (e) => {
    const v = e.target.value;
    setDraft((d) => ({ ...d, [k]: v }));
    clearTimeout(timer.current);
    timer.current = setTimeout(() => onChange({ [k]: v }), 450);
  };
  useEffect(() => () => clearTimeout(timer.current), []);

  const toggle = (k) => () => onChange({ [k]: params[k] === 'true' ? '' : 'true' });
  const isAr = ['ar', 'tn', 'dz', 'ly'].includes(lang);
  const zoneLabel = (z) => (isAr ? z.zone_name_ar || z.zone_name_fr : z.zone_name_fr);
  const govLabel = (z) => (isAr ? z.governorate_ar || z.governorate_fr : z.governorate_fr);
  const byName = (a, b) => zoneLabel(a).localeCompare(zoneLabel(b), lang);

  // One governorate chosen: a flat list. All governorates: grouped by governorate.
  const zoneGroups = useMemo(() => {
    const groups = new Map();
    zones.forEach((z) => {
      const g = govLabel(z) || '—';
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(z);
    });
    return [...groups.entries()]
      .sort(([a], [b]) => a.localeCompare(b, lang))
      .map(([g, list]) => [g, list.sort(byName)]);
  }, [zones, lang]); // eslint-disable-line react-hooks/exhaustive-deps
  const selectedMissing = params.zone && !zones.some((z) => String(z.code_zone) === params.zone);
  const gov = governorates.find((g) => g.fr === params.governorate);
  const govName = gov && isAr ? gov.ar || gov.fr : params.governorate;

  const zoneOption = (z) => (
    <option key={z.code_zone} value={String(z.code_zone)}>
      {zoneLabel(z)}
      {z.available_lots_count ? ` · ${t('land.zoneLots', { n: z.available_lots_count })}` : ''}
    </option>
  );

  return (
    <div className="card p-4">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-[1fr_1.4fr_1fr_0.8fr]">
        <label className="relative block">
          <span className="sr-only">{t('common.governorate')}</span>
          <MapPin size={16} className="pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden />
          <select
            className="input ps-9"
            value={params.governorate || ''}
            // A zone belongs to one governorate: changing it resets the zone.
            onChange={(e) => onChange({ governorate: e.target.value, zone: '' })}
          >
            <option value="">{t('common.allGovernorates')}</option>
            {governorates
              .filter((g) => g.zones > 0)
              .map((g) => (
                <option key={g.fr} value={g.fr}>{isAr ? g.ar || g.fr : g.fr}</option>
              ))}
          </select>
        </label>
        <label className="relative block">
          <span className="sr-only">{t('common.zone')}</span>
          <Factory size={16} className="pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden />
          <select
            className="input ps-9"
            value={params.zone || ''}
            disabled={!zones.length && !params.zone}
            onChange={(e) => onChange({ zone: e.target.value })}
          >
            <option value="">
              {params.governorate ? t('land.allZonesOf', { g: govName, n: zones.length }) : t('land.allZones', { n: zones.length })}
            </option>
            {selectedMissing && <option value={params.zone}>{params.zone}</option>}
            {params.governorate
              ? zoneGroups.flatMap(([, list]) => list).map(zoneOption)
              : zoneGroups.map(([g, list]) => (
                  <optgroup key={g} label={g}>
                    {list.map(zoneOption)}
                  </optgroup>
                ))}
          </select>
        </label>
        {/* Mobile-only toggle (display:none from md up, so it takes no grid cell on PC). */}
        <button
          type="button"
          className="btn-ghost w-full justify-center md:hidden"
          aria-expanded={mobileOpen}
          onClick={() => setMobileOpen((o) => !o)}
        >
          <SlidersHorizontal size={15} aria-hidden /> {t('land.mobileFilters')}
          {advancedActive > 0 && <span className="rounded-full bg-afi-orange px-1.5 text-xs font-bold text-white">{advancedActive}</span>}
          <ChevronDown size={14} aria-hidden className={`transition-transform ${mobileOpen ? 'rotate-180' : ''}`} />
        </button>
        <label className={`flex items-center gap-2 ${mobileHide}`}>
          <Radar size={16} className="shrink-0 text-afi-teal" aria-hidden />
          <span className="sr-only">{t('land.near')}</span>
          <select className="input" value={params.near || ''} onChange={(e) => onChange({ near: e.target.value, dist: e.target.value ? params.dist || '30' : '' })}>
            <option value="">{t('land.nearAny')}</option>
            {NEAR_TYPES.map((k) => <option key={k} value={k}>{t('land.nearOf', { x: t(`infra.${k}`) })}</option>)}
          </select>
        </label>
        <label className={`block ${mobileHide}`}>
          <span className="sr-only">{t('prox.maxDist')}</span>
          <select className="input" value={params.dist || ''} disabled={!params.near} onChange={(e) => onChange({ dist: e.target.value })}>
            <option value="">{t('land.anyDist')}</option>
            {DISTANCES.map((d) => <option key={d} value={d}>≤ {d} km</option>)}
          </select>
        </label>
      </div>

      <div className={`mt-3 flex flex-wrap items-end gap-3 ${mobileHide}`}>
        <label className="w-36 max-md:w-[calc(50%-0.375rem)]">
          <span className="label">{t('search.minSurface')}</span>
          <input type="number" min="0" inputMode="numeric" className="input" value={draft.minSurface} onChange={type('minSurface')} />
        </label>
        <label className="w-44 max-md:w-[calc(50%-0.375rem)]">
          <span className="label">{t('land.budget')}</span>
          <input type="number" min="0" inputMode="numeric" className="input" value={draft.budget} onChange={type('budget')} />
        </label>
        <button
          type="button"
          aria-pressed={params.devRegOnly === 'true'}
          onClick={toggle('devRegOnly')}
          className={`btn px-3 py-2.5 ${params.devRegOnly === 'true' ? 'bg-afi-green text-white' : 'border border-afi-mist bg-white text-afi-ink hover:bg-afi-ice'}`}
        >
          <BadgePercent size={15} aria-hidden /> {t('common.devReg')}
        </button>
        <button
          type="button"
          aria-pressed={params.enchereOnly === 'true'}
          onClick={toggle('enchereOnly')}
          className={`btn px-3 py-2.5 ${params.enchereOnly === 'true' ? 'bg-afi-warm text-white' : 'border border-afi-mist bg-white text-afi-ink hover:bg-afi-ice'}`}
        >
          <Gavel size={15} aria-hidden /> {t('common.enchere')}
        </button>
        {/* On mobile the "Plus de critères" panel already shows every criterion. */}
        <button type="button" className="btn-ghost ms-auto px-3 py-2.5 max-md:hidden" aria-expanded={more} onClick={() => setMore((m) => !m)}>
          <SlidersHorizontal size={15} aria-hidden /> {more ? t('land.less') : t('land.more')}
          <ChevronDown size={14} aria-hidden className={`transition-transform ${more ? 'rotate-180' : ''}`} />
        </button>
      </div>

      {(more || mobileOpen) && (
        <div className={`mt-3 flex flex-wrap items-end gap-3 border-t border-afi-mist pt-3 ${mobileHide} ${more ? '' : 'md:hidden'}`}>
          <label className="w-36 max-md:w-[calc(50%-0.375rem)]">
            <span className="label">{t('search.maxSurface')}</span>
            <input type="number" min="0" inputMode="numeric" className="input" value={draft.maxSurface} onChange={type('maxSurface')} />
          </label>
          <label className="w-40 max-md:w-[calc(50%-0.375rem)]">
            <span className="label">{t('search.maxPrice')}</span>
            <input type="number" min="0" inputMode="numeric" className="input" value={draft.maxPrice} onChange={type('maxPrice')} />
          </label>
          <label className="flex items-center gap-2.5 pb-2.5 text-sm font-medium">
            <input type="checkbox" className="h-4 w-4 accent-afi-blue" checked={params.hidden === 'true'} onChange={toggle('hidden')} />
            {t('land.hidden')}
          </label>
        </div>
      )}
    </div>
  );
}

/** Removable chips for every active filter. */
export function ActiveFilterChips({ params, onChange, onClear, zones = [] }) {
  const { t, lang } = useApp();
  const n = (v) => fmtNumber(Number(v), lang);
  const isAr = ['ar', 'tn', 'dz', 'ly'].includes(lang);
  const chips = [];
  if (params.q) chips.push(['q', `« ${params.q} »`]);
  // Removing the governorate also removes the zone chosen inside it.
  if (params.governorate) chips.push([['governorate', 'zone'], params.governorate]);
  if (params.zone) {
    const z = zones.find((x) => String(x.code_zone) === params.zone);
    chips.push(['zone', z ? (isAr ? z.zone_name_ar || z.zone_name_fr : z.zone_name_fr) : params.zone]);
  }
  if (params.near) chips.push([['near', 'dist'], params.dist ? t('chip.near', { x: t(`infra.${params.near}`), d: params.dist }) : t('land.nearOf', { x: t(`infra.${params.near}`) })]);
  if (params.minSurface) chips.push(['minSurface', `≥ ${n(params.minSurface)} m²`]);
  if (params.maxSurface) chips.push(['maxSurface', `≤ ${n(params.maxSurface)} m²`]);
  if (params.maxPrice) chips.push(['maxPrice', `≤ ${n(params.maxPrice)} DT/m²`]);
  if (params.budget) chips.push(['budget', t('chip.budget', { v: n(params.budget) })]);
  if (params.devRegOnly === 'true') chips.push(['devRegOnly', t('common.devReg')]);
  if (params.enchereOnly === 'true') chips.push(['enchereOnly', t('common.enchere')]);
  if (params.hidden === 'true') chips.push(['hidden', t('land.hiddenChip')]);
  if (!chips.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-2" aria-label={t('land.activeFilters')}>
      {chips.map(([k, label]) => {
        const keys = Array.isArray(k) ? k : [k];
        return (
          <button
            key={keys.join('+')}
            type="button"
            onClick={() => onChange(Object.fromEntries(keys.map((x) => [x, ''])))}
            className="chip border border-afi-cyan/50 bg-afi-cyan/10 py-1.5 text-afi-deep hover:bg-afi-cyan/20"
            aria-label={`${t('compare.remove')} ${label}`}
          >
            {label} <X size={12} aria-hidden />
          </button>
        );
      })}
      <button type="button" onClick={onClear} className="text-xs font-bold text-afi-blue hover:underline">
        {t('land.clearAll')}
      </button>
    </div>
  );
}
