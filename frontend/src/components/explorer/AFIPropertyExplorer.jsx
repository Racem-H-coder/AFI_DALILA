import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import gsap from 'gsap';
import {
  ArrowLeft, ArrowRight, BadgePercent, Building2, ChevronDown, ChevronUp, ClipboardList, FastForward, Film, GitCompare, Info,
  Map as MapIcon, MapPin, MessageCircle, RotateCcw, Ruler, Shuffle, Sparkles, Upload,
} from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { fmtNumber, pickMode } from '../../lib/property';
import { paths } from '../../lib/router';
import { adminToken } from '../../services/api';
import { itemsForProperty } from '../../lib/compareItems';
import ZoneMap from '../map/ZoneMap';
import SimulatedLandscape from './SimulatedLandscape';

// ============================================================
// AFIPropertyExplorer — one reusable component for every AFI
// property category (zone, lot, group of lots). It receives a
// normalized property (src/lib/property.js), picks a visualization
// mode (video → map → simulated) and runs 3 stages:
//   1 overview  →  2 cinematic flight  →  3 arrival
// Nothing property-specific is hardcoded here.
// ============================================================

// Keep the highlighted boundary clear of the arrival panel (start side on desktop, bottom on mobile).
function panelPadding() {
  const wide = window.innerWidth >= 1024;
  const rtl = document.documentElement.dir === 'rtl';
  const side = wide ? 450 : 40;
  return wide
    ? { paddingTopLeft: [rtl ? 60 : side, 90], paddingBottomRight: [rtl ? side : 60, 60] }
    : { paddingTopLeft: [40, 90], paddingBottomRight: [40, 320] };
}

const KIND_LABEL = { zone: 'cat.zone', lot: 'cat.lot', group: 'cat.group' };
const INFRA_TYPES = ['port', 'aeroport', 'gare_ferroviaire', 'autoroute', 'gaz', 'telecom_fibre'];

function Fact({ icon: Icon, label, value, accent }) {
  const { t } = useApp();
  return (
    <div className="min-w-0">
      <dt className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-white/60">
        {Icon && <Icon size={12} aria-hidden />} {label}
      </dt>
      <dd className={`mt-0.5 truncate text-sm font-bold ${value == null ? 'italic text-white/50' : accent || 'text-white'}`}>
        {value ?? t('common.na')}
      </dd>
    </div>
  );
}

function availabilityLabel(p, t) {
  if (p.availability == null) return null;
  if (p.kind === 'zone') return `${p.availableLots ?? 0} ${t('common.availableLots')}`;
  return { auction: t('common.enchere'), available: t('common.availableOne'), sold: t('common.sold'), reserved: t('common.reserved') }[p.availability] || t('common.na');
}

export default function AFIPropertyExplorer({ property, properties = [], onSelect, onDetails, height = 'h-[min(760px,calc(100vh-10rem))] min-h-[540px]' }) {
  const { t, lang, openChat, navigate, isCompared, toggleCompare } = useApp();
  const [stage, setStage] = useState('overview'); // overview | flight | arrived
  const [videoOverrides, setVideoOverrides] = useState({});
  const [modeOverride, setModeOverride] = useState(null);
  const [picker, setPicker] = useState(false);
  // Mobile only: the arrival panel can fold down to the title so the aerial map is visible.
  const [infoOpen, setInfoOpen] = useState(true);
  const infoHide = infoOpen ? '' : 'max-md:hidden';
  const [progress, setProgress] = useState(0);
  const root = useRef(null);
  const overviewRef = useRef(null);
  const arrivedRef = useRef(null);
  const videoRef = useRef(null);
  const mapRef = useRef(null);
  const simRef = useRef(null);
  const runId = useRef(0);
  const reduceMotion = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  // Never leave content hidden waiting for an animation that cannot run
  // (reduced motion, or a background tab where animation frames are paused).
  const noAnim = () => reduceMotion || document.visibilityState !== 'visible';
  // Developer tools (local MP4 upload) only for AFI staff or an explicit build flag.
  const devTools = import.meta.env.VITE_SHOW_DEV_TOOLS === 'true' || !!adminToken.get();

  const videoUrl = property ? videoOverrides[property.key] || property.videoUrl : null;
  const autoMode = property ? pickMode(property, { videoOverride: videoOverrides[property.key] }) : 'sim';
  const available = useMemo(
    () => ({
      video: !!videoUrl,
      map: !!property?.gps,
      sim: true,
    }),
    [videoUrl, property]
  );
  const mode = modeOverride && available[modeOverride] ? modeOverride : autoMode;

  // ---------- property switching: reset everything ----------
  useEffect(() => {
    runId.current += 1;
    setStage('overview');
    setModeOverride(null);
    setPicker(false);
    setProgress(0);
    simRef.current?.reset();
    mapRef.current?.reset(false);
    const v = videoRef.current;
    if (v) {
      v.pause();
      v.currentTime = 0;
    }
  }, [property?.key]);

  useEffect(() => () => Object.values(videoOverrides).forEach((u) => URL.revokeObjectURL(u)), []); // eslint-disable-line

  // ---------- GSAP transitions for the UI layers ----------
  useEffect(() => {
    const el = stage === 'overview' ? overviewRef.current : stage === 'arrived' ? arrivedRef.current : null;
    if (!el) return;
    if (noAnim()) {
      gsap.set(el.querySelectorAll('[data-anim]'), { autoAlpha: 1, y: 0 });
      return;
    }
    gsap.fromTo(
      el.querySelectorAll('[data-anim]'),
      { autoAlpha: 0, y: 24 },
      { autoAlpha: 1, y: 0, duration: 0.6, stagger: 0.07, ease: 'power3.out' }
    );
  }, [stage, property?.key, reduceMotion]);

  // ---------- map shapes per stage ----------
  const shapes = useMemo(() => {
    if (!property || mode !== 'map' || stage !== 'arrived') return [];
    const s = [];
    if (property.zoneBoundary) s.push({ coords: property.zoneBoundary, kind: 'zone' });
    // Every lot of the zone (real lots_kml outlines): available lots in green, clickable.
    const current = new Set((property.kind === 'zone' ? [] : property.lots || []).map((l) => l.lot_num));
    (property.zoneLots || []).forEach((l) => {
      if (!l.boundary || current.has(l.lot_num)) return;
      s.push({
        coords: l.boundary,
        kind: l.available ? 'available' : 'muted',
        label: `Lot ${l.lot_num}`,
        onClick: () => onSelect?.({ kind: 'lot', zoneId: property.zoneId, lotNum: l.lot_num }),
      });
    });
    if (property.boundary && property.kind !== 'zone') s.push({ coords: property.boundary, kind: 'lot', label: `Lot ${property.lotNum}` });
    (property.groupBoundaries || []).forEach((b, i) => s.push({ coords: b, kind: 'group', label: `Lot ${property.lots[i]?.lot_num}` }));
    return s;
  }, [property, mode, stage, onSelect]);

  // Nearby services with real coordinates (zone_services), shown on arrival.
  const serviceMarkers = useMemo(() => {
    if (!property || mode !== 'map' || stage !== 'arrived') return [];
    return (property.services || [])
      .filter((s) => s.lat != null && s.lng != null)
      .map((s) => ({ lat: s.lat, lng: s.lng, type: s.categorie, label: `${t(`svc.cat.${s.categorie}`)}${s.nom ? ` · ${s.nom}` : ''}${s.distance_km != null ? ` — ${s.distance_km} km` : ''}` }));
  }, [property, mode, stage, t]);

  // ---------- STAGE 2: cinematic flight, synced to the real media ----------
  const explore = useCallback(async () => {
    if (!property) return;
    const my = ++runId.current;
    if (!noAnim() && overviewRef.current) {
      await gsap.to(overviewRef.current.querySelectorAll('[data-anim]'), { autoAlpha: 0, y: -16, duration: 0.35, stagger: 0.04 });
    }
    if (my !== runId.current) return;
    setStage('flight');
    setProgress(0);

    if (mode === 'video') {
      const v = videoRef.current;
      if (!v) return;
      v.currentTime = 0;
      const onTime = () => v.duration && setProgress(v.currentTime / v.duration);
      v.addEventListener('timeupdate', onTime);
      await new Promise((resolve) => {
        v.onended = resolve; // hold on final frame (no loop)
        v.play().catch(resolve);
      });
      v.removeEventListener('timeupdate', onTime);
    } else if (mode === 'map') {
      const target = [property.gps.lat, property.gps.long];
      const m = mapRef.current;
      if (!m) return;
      setProgress(0.15);
      await m.flyTo([property.gps.lat + 0.6, property.gps.long - 0.4], 8, { duration: 2.2 });
      if (my !== runId.current) return;
      setProgress(0.55);
      const coords = property.boundary || property.groupBoundaries?.flat() || property.zoneBoundary;
      if (coords?.length) await m.fitBounds(coords, { maxZoom: property.kind === 'zone' ? 15 : 17, duration: 2.4, ...panelPadding() });
      else await m.flyTo(target, 15, { duration: 2.4 });
    } else {
      setProgress(0.3);
      await simRef.current?.play();
    }
    if (my !== runId.current) return;
    setProgress(1);
    setStage('arrived');
  }, [property, mode, reduceMotion]);

  const skip = () => {
    if (mode === 'video' && videoRef.current?.duration) {
      videoRef.current.currentTime = videoRef.current.duration;
    } else if (mode === 'sim') simRef.current?.skip();
    else if (mode === 'map' && property?.gps) {
      const coords = property.boundary || property.groupBoundaries?.flat() || property.zoneBoundary;
      runId.current += 1;
      const my = runId.current;
      mapRef.current?.map?.stop();
      const done = () => my === runId.current && (setProgress(1), setStage('arrived'));
      if (coords?.length) mapRef.current.fitBounds(coords, { animate: false, ...panelPadding() }).then(done);
      else mapRef.current.flyTo([property.gps.lat, property.gps.long], 15).then(done);
      return;
    }
  };

  // ---------- back to overview: reverse / reset ----------
  const backToOverview = useCallback(async () => {
    const my = ++runId.current;
    if (!noAnim() && arrivedRef.current) {
      await gsap.to(arrivedRef.current.querySelectorAll('[data-anim]'), { autoAlpha: 0, y: 16, duration: 0.3, stagger: 0.03 });
    }
    if (mode === 'video' && videoRef.current) {
      const v = videoRef.current;
      v.pause();
      setStage('flight');
      // Smooth reverse by stepping currentTime (browsers cannot play backwards natively).
      await new Promise((resolve) => {
        if (noAnim()) {
          v.currentTime = 0;
          return resolve();
        }
        let last = performance.now();
        const step = (now) => {
          if (my !== runId.current) return resolve();
          const dt = (now - last) / 1000;
          last = now;
          v.currentTime = Math.max(0, v.currentTime - dt * 2.5);
          setProgress(v.duration ? v.currentTime / v.duration : 0);
          if (v.currentTime <= 0.02) return resolve();
          return requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
      });
    } else if (mode === 'sim') {
      setStage('flight');
      await simRef.current?.reverse();
    } else {
      mapRef.current?.reset(!reduceMotion);
    }
    if (my !== runId.current) return;
    setProgress(0);
    setStage('overview');
  }, [mode, reduceMotion]);

  const onUpload = (e) => {
    const f = e.target.files?.[0];
    if (!f || !property) return;
    const url = URL.createObjectURL(f);
    setVideoOverrides((o) => ({ ...o, [property.key]: url }));
    setModeOverride('video');
    setStage('overview');
    e.target.value = '';
  };

  if (!property) return null;

  const priceM2 = property.priceM2 != null ? `${fmtNumber(property.priceM2, lang)} DT/m²` : null;
  const total = property.totalPrice != null ? `${fmtNumber(property.totalPrice, lang)} DT` : null;
  const surface = property.surfaceM2 != null ? `${fmtNumber(property.surfaceM2, lang)} m²` : null;
  const infra = (property.nearby || []).filter((c) => INFRA_TYPES.includes(c.type));
  const compareItems = itemsForProperty(property);
  const inCompare = compareItems.every((i) => isCompared(i.key));
  const modeIcon = { video: Film, map: MapIcon, sim: Sparkles };

  return (
    <div ref={root} className={`relative isolate w-full overflow-hidden rounded-3xl bg-afi-ink text-white shadow-lift ${height}`}>
      {/* ===== Visualization layer ===== */}
      <div className="absolute inset-0 -z-10">
        {mode === 'video' && videoUrl && (
          <video
            key={videoUrl}
            ref={videoRef}
            src={videoUrl}
            className="h-full w-full object-cover"
            muted
            playsInline
            preload="metadata"
            aria-label={t('explorer.mode.video')}
          />
        )}
        {mode === 'map' && (
          <ZoneMap
            ref={mapRef}
            aerial
            interactive={stage === 'arrived'}
            zones={[]}
            shapes={shapes}
            infra={serviceMarkers}
            className="!bg-afi-ink"
          />
        )}
        {mode === 'sim' && <SimulatedLandscape ref={simRef} property={property} />}
      </div>
      {/* readability gradients */}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-afi-ink/90 via-afi-ink/10 to-afi-ink/60" aria-hidden />
      {stage === 'overview' && <div className="pointer-events-none absolute inset-0 bg-afi-ink/25" aria-hidden />}

      {/* ===== Top bar ===== */}
      {/* Mobile (max-md): one line — no logo, inactive modes as icons, picker as an icon. */}
      <div className="absolute inset-x-0 top-0 z-10 flex flex-wrap items-center gap-2 p-4 sm:p-5 max-md:flex-nowrap max-md:p-2.5">
        <span className="rounded-xl bg-white/95 px-2.5 py-1.5 max-md:hidden">
          <img src="/assets/logo-afi.png" alt="AFI" className="h-7 w-auto" />
        </span>
        {/* Only modes that actually exist for this property are offered. */}
        {['video', 'map', 'sim'].filter((m) => available[m]).length > 1 && (
        <div className="glass flex items-center gap-1 rounded-xl p-1" role="tablist" aria-label="Mode">
          {['video', 'map', 'sim'].filter((m) => available[m]).map((m) => {
            const Icon = modeIcon[m];
            return (
              <button
                key={m}
                type="button"
                role="tab"
                aria-selected={mode === m}
                disabled={!available[m] || stage === 'flight'}
                onClick={() => {
                  setModeOverride(m);
                  setStage('overview');
                }}
                title={t(`explorer.mode.${m}`)}
                className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition disabled:opacity-35 ${
                  mode === m ? 'bg-white text-afi-deep' : 'text-white hover:bg-white/15'
                }`}
              >
                <Icon size={14} aria-hidden />
                <span className={mode === m ? 'max-md:whitespace-nowrap' : 'max-md:sr-only'}>{t(`explorer.mode.${m}`)}</span>
              </button>
            );
          })}
        </div>
        )}
        {devTools && (
        <label className="btn-glass cursor-pointer px-3 py-1.5 text-xs" title={t('explorer.upload')}>
          <Upload size={14} aria-hidden />
          <span className="hidden lg:inline">{t('explorer.upload')}</span>
          <input type="file" accept="video/mp4" className="sr-only" onChange={onUpload} aria-label={t('explorer.upload')} />
        </label>
        )}
        <div className="ms-auto flex items-center gap-2">
          {property.demo && <span className="demo-badge">{t('common.demo')}</span>}
          {/* Mobile: picker as an icon only (text-[0px] hides the label without changing the markup; aria-label keeps the name). */}
          {properties.length > 1 && (
            <button type="button" className="btn-glass px-3 py-1.5 text-xs max-md:gap-0 max-md:px-2.5 max-md:py-2 max-md:text-[0px]" onClick={() => setPicker((p) => !p)} aria-expanded={picker} aria-label={t('explorer.pick')}>
              <Shuffle size={14} aria-hidden /> {t('explorer.pick')}
            </button>
          )}
        </div>
      </div>

      {mode === 'sim' && (
        <div className="absolute start-4 top-[4.5rem] z-10 flex items-center gap-1.5 rounded-lg bg-afi-yellow px-2.5 py-1 text-xs font-bold text-afi-ink sm:start-5 max-md:start-2.5 max-md:top-[3.75rem]">
          <Info size={13} aria-hidden /> {t('explorer.simulated')}
        </div>
      )}
      {mode === 'map' && stage === 'arrived' && (property.zoneBoundary || property.boundary || property.groupBoundaries?.length) && (
        <div className="absolute start-4 top-[4.5rem] z-10 flex flex-wrap gap-2 sm:start-5 max-md:end-2.5 max-md:start-2.5 max-md:top-[3.75rem] max-md:gap-1.5 max-md:[&>span]:text-[11px]">
          {(property.demo || property.boundaryKind === 'derived_from_lots') && (
            <span className="rounded-lg bg-white/90 px-2.5 py-1 text-xs font-bold text-afi-deep">
              {property.demo ? t('explorer.boundaryDemo') : t('explorer.boundaryDerived')}
            </span>
          )}
          {property.kind === 'lot' && !property.boundary && !property.demo && (
            <span className="rounded-lg bg-afi-yellow px-2.5 py-1 text-xs font-bold text-afi-ink">{t('explorer.noLotOutline')}</span>
          )}
          {property.zoneLots?.some((l) => l.available && l.boundary) && (
            <span className="flex items-center gap-1.5 rounded-lg bg-afi-ink/70 px-2.5 py-1 text-xs font-semibold text-white">
              <span className="h-2.5 w-2.5 rounded-sm bg-afi-green" aria-hidden /> {t('explorer.lotsLegend')}
            </span>
          )}
        </div>
      )}

      {/* Property picker */}
      {picker && (
        <div className="absolute end-4 top-16 z-30 max-h-[60%] w-80 max-w-[calc(100%-2rem)] overflow-y-auto rounded-2xl bg-white p-2 text-afi-ink shadow-lift sm:end-5">
          {properties.map((p) => (
            <button
              key={p.key}
              type="button"
              onClick={() => {
                onSelect?.(p);
                setPicker(false);
              }}
              className={`flex w-full items-start gap-3 rounded-xl px-3 py-2 text-start hover:bg-afi-ice ${p.key === property.key ? 'bg-afi-ice' : ''}`}
            >
              <span className="mt-0.5 rounded bg-afi-deep/10 px-1.5 py-0.5 text-[10px] font-bold uppercase text-afi-deep">{t(KIND_LABEL[p.kind])}</span>
              <span className="min-w-0">
                <span className="block truncate text-sm font-semibold">{p.name}</span>
                <span className="text-xs text-slate-500">{p.governorate} · {p.surfaceM2 != null ? `${fmtNumber(p.surfaceM2, lang)} m²` : '—'}</span>
              </span>
            </button>
          ))}
        </div>
      )}

      {/* ===== STAGE 1 — overview ===== */}
      {stage === 'overview' && (
        <div ref={overviewRef} className="absolute inset-x-0 bottom-0 z-10 p-4 sm:p-8">
          <div className="max-w-xl">
            <p data-anim className="mb-3 inline-flex items-center gap-2 rounded-full bg-afi-cyan/25 px-3 py-1 text-xs font-bold uppercase tracking-wider text-white backdrop-blur">
              <MapPin size={13} aria-hidden /> {property.governorate} · {t(KIND_LABEL[property.kind])}
            </p>
            <h2 data-anim className="text-3xl font-bold leading-tight drop-shadow sm:text-5xl">{property.name}</h2>
            <div data-anim className="glass mt-5 rounded-2xl p-4 sm:p-5">
              <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3">
                <Fact icon={Building2} label={t('common.zone')} value={property.zoneName} />
                <Fact icon={MapPin} label={t('common.governorate')} value={property.governorate} />
                <Fact icon={Ruler} label={t('common.surface')} value={surface} />
                <Fact label={t('common.price')} value={priceM2} />
                {property.kind !== 'zone' && <Fact label={t('common.total')} value={total} />}
                <Fact label={t('common.availability')} value={availabilityLabel(property, t)} accent="text-afi-cyan" />
              </dl>
            </div>
            <button data-anim type="button" onClick={explore} className="btn-accent mt-5 px-6 py-3 text-base">
              {t('explorer.cta')} <ArrowRight size={18} className="rtl:-scale-x-100" aria-hidden />
            </button>
          </div>
        </div>
      )}

      {/* ===== STAGE 2 — flight HUD ===== */}
      {stage === 'flight' && (
        <div className="absolute inset-x-0 bottom-0 z-10 flex flex-wrap items-end gap-4 p-4 pb-24 sm:p-8 sm:pb-24 lg:pb-8 max-md:pb-6">
          <div className="w-full max-w-md">
            <p className="mb-2 text-sm font-semibold text-white/85">{property.name}</p>
            <div className="h-1.5 overflow-hidden rounded-full bg-white/20" role="progressbar" aria-valuenow={Math.round(progress * 100)} aria-valuemin={0} aria-valuemax={100}>
              <div className="h-full rounded-full bg-afi-cyan transition-[width] duration-500" style={{ width: `${Math.max(4, progress * 100)}%` }} />
            </div>
          </div>
          <button type="button" className="btn-glass shrink-0" onClick={skip}>
            <FastForward size={15} aria-hidden /> {t('explorer.skip')}
          </button>
        </div>
      )}

      {/* ===== STAGE 3 — arrival ===== */}
      {stage === 'arrived' && (
        <div ref={arrivedRef} className="pointer-events-none absolute inset-0 z-10 flex flex-col justify-end p-4 pb-24 sm:p-6 sm:pb-24 lg:flex-row lg:items-end lg:justify-start lg:pb-6 max-md:p-2.5 max-md:pb-2.5">
          {/* Mobile (max-md): a bottom sheet capped at half the screen, foldable to its title so the map shows. */}
          <aside className="glass pointer-events-auto w-full max-h-[78%] overflow-y-auto rounded-2xl bg-afi-ink/55 p-5 lg:w-[400px] max-md:relative max-md:max-h-[52%] max-md:bg-afi-ink/80 max-md:p-4">
            <button
              type="button"
              onClick={() => setInfoOpen((o) => !o)}
              aria-expanded={infoOpen}
              // z-10: the GSAP-animated texts below get their own layer and would otherwise cover the button.
              className="btn-glass absolute end-3 top-3 z-10 px-2.5 py-1.5 text-xs md:hidden"
            >
              {infoOpen ? <><MapIcon size={14} aria-hidden /> {t('explorer.hideInfo')} <ChevronDown size={14} aria-hidden /></> : <><Info size={14} aria-hidden /> {t('explorer.showInfo')} <ChevronUp size={14} aria-hidden /></>}
            </button>
            <p data-anim className="text-xs font-bold uppercase tracking-wider text-afi-cyan">{t('explorer.arrived')}</p>
            <h3 data-anim className="mt-1 text-xl font-bold leading-snug max-md:pe-24 max-md:text-lg">{property.name}</h3>
            <p data-anim className={`mt-1 text-xs text-white/70 ${infoHide}`}>{t('common.reference')} · {property.reference}</p>
            <dl data-anim className={`mt-4 grid grid-cols-2 gap-x-5 gap-y-3 ${infoHide}`}>
              <Fact label={t('common.category')} value={t(KIND_LABEL[property.kind])} />
              <Fact label={t('common.governorate')} value={property.governorate} />
              <Fact label={t('common.zone')} value={property.zoneName} />
              <Fact label={t('common.surface')} value={surface} />
              <Fact label={t('common.price')} value={priceM2} />
              <Fact label={t('common.availability')} value={availabilityLabel(property, t)} accent="text-afi-cyan" />
              {property.kind !== 'zone' && <Fact label={t('common.total')} value={total} />}
            </dl>
            {property.incentives?.is_regional_development_zone && (
              <p data-anim className={`mt-4 flex items-start gap-2 rounded-xl bg-afi-green/25 p-3 text-xs leading-relaxed ${infoHide}`}>
                <BadgePercent size={15} className="mt-0.5 shrink-0 text-afi-yellow" aria-hidden />
                <span>
                  <strong>{t('common.devReg')}</strong> — {property.incentives.summary_fr}
                </span>
              </p>
            )}
            {infra.length > 0 && (
              <div data-anim className={`mt-4 ${infoHide}`}>
                <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-white/60">{t('explorer.nearby')}</p>
                <ul className="grid grid-cols-2 gap-1.5 text-xs">
                  {infra.map((c, i) => (
                    <li key={i} className="flex items-center justify-between gap-2 rounded-lg bg-white/10 px-2.5 py-1.5">
                      <span className="truncate">{t(`infra.${c.type}`)}</span>
                      <span className="shrink-0 font-bold">{c.distance != null ? `${c.distance} km` : c.value || '—'}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <div data-anim className={`mt-5 grid grid-cols-2 gap-2 ${infoHide}`}>
              <button
                type="button"
                className="btn-accent col-span-2"
                onClick={() => openChat({ context: property, prefill: t('explorer.askPrefill', { name: property.name }) })}
              >
                <MessageCircle size={16} aria-hidden /> {t('common.askDalila')}
              </button>
              <button
                type="button"
                className="btn-glass"
                // Qualification is run by the backend agent through the conversation
                // (no separate endpoint): open Dalila prefilled, nothing re-implemented here.
                onClick={() => openChat({ context: property, prefill: t('explorer.qualifyPrefill', { name: property.name }) })}
              >
                <ClipboardList size={15} aria-hidden /> {t('common.qualify')}
              </button>
              <button type="button" className={`btn-glass ${inCompare ? '!bg-white !text-afi-deep' : ''}`} onClick={() => toggleCompare(compareItems)} aria-pressed={inCompare}>
                <GitCompare size={15} aria-hidden /> {inCompare ? t('common.inCompare') : t('common.compare')}
              </button>
              <button type="button" className="btn-glass" onClick={() => (onDetails ? onDetails(property) : navigate(paths.search()))}>
                <Info size={15} aria-hidden /> {t('common.details')}
              </button>
              {properties.length > 1 ? (
                <button type="button" className="btn-glass" onClick={() => setPicker(true)}>
                  <Shuffle size={15} aria-hidden /> {t('explorer.another')}
                </button>
              ) : (
                <button type="button" className="btn-glass" onClick={explore}>
                  <RotateCcw size={15} aria-hidden /> {t('explorer.replay')}
                </button>
              )}
              <button type="button" className="btn-glass col-span-2" onClick={backToOverview}>
                <ArrowLeft size={15} className="rtl:-scale-x-100" aria-hidden /> {t('explorer.overview')}
              </button>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
