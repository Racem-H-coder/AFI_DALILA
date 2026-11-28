import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Info, LayoutList, Map as MapIcon, X } from 'lucide-react';
import { useApp } from '../state/AppContext';
import { getGovernorates, searchZones } from '../services/api';
import { hrefFor, paths } from '../lib/router';
import { fmtNumber } from '../lib/property';
import PageHeader from '../components/layout/PageHeader';
import { LAST_SEARCH_KEY } from '../components/layout/LandTabs';
import FilterBar, { ActiveFilterChips } from '../components/search/FilterBar';
import ZoneCard from '../components/property/ZoneCard';
import ZoneMap from '../components/map/ZoneMap';
import { EmptyState, ErrorState, SkeletonCards } from '../components/shared/StateViews';

// "Trouver un terrain": one page for search by criteria, proximity and the map.
// Every filter, the sort order and the mobile view live in the URL
// (shareable, restored by Back). Data: GET /api/zones (backend/app_frontend.py).

const FILTER_KEYS = ['q', 'governorate', 'zone', 'minSurface', 'maxSurface', 'maxPrice', 'budget', 'devRegOnly', 'enchereOnly', 'near', 'dist', 'hidden'];
const SORTS = ['relevance', 'price_asc', 'price_desc', 'lots_desc', 'surface_desc', 'name_asc', 'distance_asc'];

const norm = (s) =>
  String(s || '')
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase();

function sortZones(list, sort) {
  const byNum = (get, dir) => (a, b) => {
    const x = get(a);
    const y = get(b);
    if (x == null && y == null) return 0;
    if (x == null) return 1; // missing values always last
    if (y == null) return -1;
    return dir * (x - y);
  };
  const arr = [...list];
  switch (sort) {
    case 'price_asc': return arr.sort(byNum((z) => z.prix_m2_dt, 1));
    case 'price_desc': return arr.sort(byNum((z) => z.prix_m2_dt, -1));
    case 'lots_desc': return arr.sort(byNum((z) => z.available_lots_count, -1));
    case 'surface_desc': return arr.sort(byNum((z) => z.zone_sup_total_m2, -1));
    case 'name_asc': return arr.sort((a, b) => a.zone_name_fr.localeCompare(b.zone_name_fr));
    case 'distance_asc': return arr.sort(byNum((z) => z._nearest?.distance, 1));
    default: return arr; // backend order (visible zones first, then relevance)
  }
}

export default function FindLand() {
  const { t, lang, route } = useApp();
  const params = route.params;
  const [govs, setGovs] = useState([]);
  const [res, setRes] = useState(null);
  const [state, setState] = useState('loading'); // loading | ready | error
  const [retry, setRetry] = useState(0);
  const [hover, setHover] = useState(null);
  const [selected, setSelected] = useState(null);
  const cardRefs = useRef({});
  const restored = useRef(false);
  const hashRef = useRef(window.location.hash);
  hashRef.current = window.location.hash;

  const view = params.view === 'map' ? 'map' : 'list'; // mobile only; desktop shows both
  const sort = SORTS.includes(params.sort) ? params.sort : 'relevance';

  /** Write params to the URL without adding history entries (Back leaves the page). */
  const setParams = useCallback(
    (patch) => {
      const next = { ...params, ...patch };
      Object.keys(next).forEach((k) => (next[k] === '' || next[k] == null) && delete next[k]);
      window.location.replace(hrefFor(paths.search(), next));
    },
    [params]
  );
  const clearFilters = () => setParams(Object.fromEntries(FILTER_KEYS.map((k) => [k, ''])));

  useEffect(() => {
    getGovernorates().then(setGovs).catch(() => setGovs([]));
  }, []);

  // Remember this search for the zone page's "Retour à la recherche".
  useEffect(() => {
    sessionStorage.setItem(LAST_SEARCH_KEY, window.location.hash);
  }, [route.params]);

  // Backend query: every filter except the client-side ones (q, sort, view).
  const backendKey = JSON.stringify([
    params.governorate, params.minSurface, params.maxSurface, params.maxPrice, params.budget,
    params.devRegOnly, params.enchereOnly, params.near, params.dist, params.hidden, retry,
  ]);
  useEffect(() => {
    let live = true;
    setState('loading');
    searchZones({
      governorate: params.governorate,
      minSurface: params.minSurface,
      maxSurface: params.maxSurface,
      maxPrice: params.maxPrice,
      totalBudget: params.budget,
      devRegOnly: params.devRegOnly === 'true',
      enchereOnly: params.enchereOnly === 'true',
      nearType: params.near,
      maxDistance: params.near ? params.dist : undefined,
      includeHidden: params.hidden === 'true',
      limit: 5000,
    })
      .then((r) => {
        if (!live) return;
        setRes(r);
        setState('ready');
      })
      .catch(() => live && setState('error'));
    return () => {
      live = false;
    };
  }, [backendKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Text search over zones hidden from the public map, to suggest including them.
  const [offMapMatches, setOffMapMatches] = useState(0);
  useEffect(() => {
    const q = norm(params.q);
    if (!q || params.hidden === 'true') {
      setOffMapMatches(0);
      return undefined;
    }
    let live = true;
    searchZones({
      governorate: params.governorate, minSurface: params.minSurface, maxSurface: params.maxSurface, maxPrice: params.maxPrice,
      totalBudget: params.budget, devRegOnly: params.devRegOnly === 'true', enchereOnly: params.enchereOnly === 'true',
      nearType: params.near, maxDistance: params.near ? params.dist : undefined, includeHidden: true, limit: 5000,
    })
      .then((r) => {
        if (!live) return;
        const n = r.zones.filter(
          (z) => z.zone_show === 0 && [z.zone_name_fr, z.zone_name_ar, z.governorate_fr, z.governorate_ar].some((v) => norm(v).includes(q))
        ).length;
        setOffMapMatches(n);
      })
      .catch(() => live && setOffMapMatches(0));
    return () => {
      live = false;
    };
  }, [params.q, backendKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Client-side zone choice (zone list), text search (old shared links) + sorting.
  const zones = useMemo(() => {
    const q = norm(params.q);
    const list = (res?.zones || []).filter(
      (z) =>
        (!params.zone || String(z.code_zone) === params.zone) &&
        (!q || [z.zone_name_fr, z.zone_name_ar, z.governorate_fr, z.governorate_ar].some((v) => norm(v).includes(q)))
    );
    return sortZones(list, sort);
  }, [res, params.q, params.zone, sort]);

  // Mobile only: the list shows MOBILE_PAGE zones, then "show more" (desktop always shows them all).
  const MOBILE_PAGE = 12;
  const [mobileShown, setMobileShown] = useState(MOBILE_PAGE);
  useEffect(() => setMobileShown(MOBILE_PAGE), [backendKey, params.zone, params.q, sort]); // eslint-disable-line react-hooks/exhaustive-deps

  const lotCriteria = !!(params.minSurface || params.maxSurface || params.budget || params.enchereOnly === 'true');
  const withoutGps = zones.filter((z) => z.gps?.lat == null).length;
  const fitKey = `${zones.map((z) => z.code_zone).join(',')}|${view}`;
  const selectedZone = zones.find((z) => z.code_zone === selected) || null;

  // Restore the scroll position when coming back to the same search.
  useEffect(() => {
    if (state !== 'ready' || restored.current) return;
    restored.current = true;
    const y = Number(sessionStorage.getItem(`dalila.scroll:${hashRef.current}`));
    if (y > 0) requestAnimationFrame(() => window.scrollTo(0, y));
  }, [state]);
  useEffect(() => {
    // Ignore the scroll-to-top caused by leaving the page (the hash already changed).
    const save = () => {
      if (window.location.hash === hashRef.current) sessionStorage.setItem(`dalila.scroll:${hashRef.current}`, String(window.scrollY));
    };
    window.addEventListener('scroll', save, { passive: true });
    return () => window.removeEventListener('scroll', save);
  }, []);

  const selectFromMap = (z) => {
    setSelected(z.code_zone);
    cardRefs.current[z.code_zone]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  };

  const sortOptions = SORTS.filter((s) => s !== 'distance_asc' || params.near);

  return (
    <>
      <PageHeader title={t('nav.findLand')} subtitle={t('land.subtitle')} />
      <div className="container-afi mt-6 space-y-4">
        <FilterBar params={params} onChange={setParams} governorates={govs} zones={res?.zones || []} />
        <ActiveFilterChips params={params} onChange={setParams} onClear={clearFilters} zones={res?.zones || []} />

        {/* Backend policy: when no zone of the public map matches, results widen to the other zones. */}
        {state === 'ready' && res?.visibility_policy === 'zone_show_1_fallback_all' && params.hidden !== 'true' && (
          <p className="flex items-start gap-2 rounded-xl border border-afi-cyan/40 bg-afi-cyan/5 px-3 py-2 text-sm text-afi-deep" role="status">
            <Info size={16} className="mt-0.5 shrink-0" aria-hidden /> {t('land.fallbackNote')}
          </p>
        )}
        {state === 'ready' && offMapMatches > 0 && (
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-afi-cyan/40 bg-afi-cyan/5 px-3 py-2 text-sm text-afi-deep" role="status">
            <Info size={16} className="shrink-0" aria-hidden />
            <span className="flex-1">{t('land.offMapMatches', { n: offMapMatches })}</span>
            <button type="button" className="btn-primary px-3 py-1.5 text-xs" onClick={() => setParams({ hidden: 'true' })}>
              {t('land.includeThem')}
            </button>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm font-semibold text-slate-600" aria-live="polite">
            {state === 'loading' ? t('common.loading') : state === 'ready' ? t('common.results', { n: zones.length }) : ''}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 text-sm">
              <span className="font-semibold text-slate-500">{t('land.sort')}</span>
              <select className="input w-auto py-2" value={sort} onChange={(e) => setParams({ sort: e.target.value === 'relevance' ? '' : e.target.value })}>
                {sortOptions.map((s) => <option key={s} value={s}>{t(`sort.${s}`)}</option>)}
              </select>
            </label>
            <div className="flex rounded-xl border border-afi-mist bg-white p-1 lg:hidden" role="tablist" aria-label={t('land.viewLabel')}>
              {[
                ['list', LayoutList, 'search.list'],
                ['map', MapIcon, 'search.map'],
              ].map(([v, Icon, k]) => (
                <button
                  key={v}
                  type="button"
                  role="tab"
                  aria-selected={view === v}
                  onClick={() => setParams({ view: v === 'list' ? '' : v })}
                  className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold max-md:px-4 max-md:py-2.5 max-md:text-sm ${view === v ? 'bg-afi-deep text-white' : 'text-slate-600'}`}
                >
                  <Icon size={14} aria-hidden /> {t(k)}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          {/* List */}
          <section aria-label={t('search.list')} className={view === 'map' ? 'hidden lg:block' : ''}>
            {state === 'error' ? (
              <ErrorState onRetry={() => setRetry((r) => r + 1)} />
            ) : state === 'loading' && !res ? (
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2"><SkeletonCards n={4} /></div>
            ) : zones.length === 0 ? (
              <EmptyState onReset={clearFilters} />
            ) : (
              <div className={`grid gap-4 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2 ${state === 'loading' ? 'opacity-60' : ''}`}>
                {zones.map((z, i) => (
                  <ZoneCard
                    key={z.code_zone}
                    className={i >= mobileShown ? 'max-md:hidden' : ''}
                    zone={z}
                    cardRef={(el) => (cardRefs.current[z.code_zone] = el)}
                    active={hover === z.code_zone || selected === z.code_zone}
                    onHover={setHover}
                    showMatches={lotCriteria}
                    extra={
                      z._nearest && (
                        <p className="mt-3 rounded-lg bg-afi-cyan/10 px-3 py-2 text-xs font-semibold text-afi-deep">
                          {t('prox.nearest', { d: `${z._nearest.label_fr || t(`infra.${z._nearest.type}`)} — ${z._nearest.distance} km` })}
                        </p>
                      )
                    }
                  />
                ))}
              </div>
            )}
            {state === 'ready' && zones.length > mobileShown && (
              <button type="button" className="btn-ghost mt-4 w-full justify-center py-3 md:hidden" onClick={() => setMobileShown((n) => n + MOBILE_PAGE)}>
                {t('land.showMoreZones', { n: Math.min(MOBILE_PAGE, zones.length - mobileShown), shown: mobileShown, total: zones.length })}
              </button>
            )}
          </section>

          {/* Map */}
          <section aria-label={t('search.map')} className={view === 'list' ? 'hidden lg:block' : ''}>
            <div className="card relative h-[70vh] overflow-hidden lg:sticky lg:top-20 lg:h-[calc(100vh-6.5rem)]">
              <ZoneMap zones={zones} activeId={hover ?? selected} onSelect={selectFromMap} fitKey={fitKey} />
              {withoutGps > 0 && (
                <p className="absolute start-3 top-3 z-[500] rounded-lg bg-white/95 px-2.5 py-1 text-xs font-semibold text-slate-600 shadow-card">
                  {t('land.noGps', { n: withoutGps })}
                </p>
              )}
              {selectedZone && (
                <div className="absolute inset-x-3 bottom-3 z-[500] flex items-center gap-3 rounded-2xl bg-white p-3 shadow-lift">
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-bold text-afi-deep">{selectedZone.zone_name_fr}</p>
                    <p className="text-xs text-slate-500">
                      {selectedZone.governorate_fr} · {selectedZone.available_lots_count} {t('common.availableLots')}
                      {selectedZone.prix_m2_dt != null ? ` · ${fmtNumber(selectedZone.prix_m2_dt, lang)} DT/m²` : ''}
                    </p>
                  </div>
                  <a href={`#${paths.zone(selectedZone.code_zone)}`} className="btn-primary shrink-0 px-3 py-2">
                    {t('card.viewZone')} <ArrowRight size={15} className="rtl:-scale-x-100" aria-hidden />
                  </a>
                  <button type="button" onClick={() => setSelected(null)} className="rounded-lg p-1.5 text-slate-400 hover:bg-afi-ice" aria-label={t('common.close')}>
                    <X size={16} />
                  </button>
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    </>
  );
}
