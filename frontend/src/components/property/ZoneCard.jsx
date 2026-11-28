import React from 'react';
import { BadgePercent, Compass, EyeOff, FileText, GitCompare, Gavel, MapPin, MessageCircle, Layers } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { fmtNumber, fromZone } from '../../lib/property';
import { paths } from '../../lib/router';
import { zoneItem, zoneKey } from '../../lib/compareItems';

// showMatches: true when lot criteria (surface, budget, auction) are active, so the
// lot list really is "matching"; otherwise it is labelled as a preview of available lots.
export default function ZoneCard({ zone, active, onHover, extra, showMatches = true, cardRef, className = '' }) {
  const { t, lang, navigate, isCompared, toggleCompare, openChat } = useApp();
  const inCompare = isCompared(zoneKey(zone.code_zone));
  const lots = zone.matching_lots ?? zone.lots ?? [];
  const group = zone.regroupement_lots;
  const property = fromZone(zone);

  return (
    <article
      ref={cardRef}
      onMouseEnter={() => onHover?.(zone.code_zone)}
      onFocus={() => onHover?.(zone.code_zone)}
      className={`card flex flex-col overflow-hidden transition ${active ? 'ring-2 ring-afi-cyan' : 'hover:shadow-lift'} ${className}`}
    >
      <div className="flex items-start gap-3 p-4 pb-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {zone.zone_devReg === 1 && (
              <span className="chip bg-afi-green/10 text-afi-green">
                <BadgePercent size={12} aria-hidden /> {t('common.devReg')}
              </span>
            )}
            {zone.enchere_lots_count > 0 && (
              <span className="chip bg-afi-orange/10 text-afi-warm">
                <Gavel size={12} aria-hidden /> {t('common.enchere')}
              </span>
            )}
            {zone.zone_show === 0 && (
              <span className="chip bg-slate-100 text-slate-500" title={t('compare.hidden')}>
                <EyeOff size={12} aria-hidden /> {t('land.offMap')}
              </span>
            )}
            {zone.has_cahier_des_charges && (
              <span className="chip bg-afi-ice text-afi-teal">
                <FileText size={12} aria-hidden /> {t('common.cahier')}
              </span>
            )}
          </div>
          <h3 className="mt-2 text-lg font-bold leading-snug text-afi-deep">{zone.zone_name_fr}</h3>
          <p className="mt-0.5 flex items-center gap-1 text-sm text-slate-500">
            <MapPin size={13} aria-hidden /> {lang === 'ar' || lang === 'tn' || lang === 'dz' || lang === 'ly' ? zone.governorate_ar || zone.governorate_fr : zone.governorate_fr}
          </p>
        </div>
        <div className="shrink-0 text-end">
          {zone.prix_m2_dt != null ? (
            <>
              <p className="text-2xl font-bold text-afi-ink">{fmtNumber(zone.prix_m2_dt, lang)}</p>
              <p className="text-xs font-semibold text-slate-500">DT/m²</p>
            </>
          ) : (
            <p className="text-xs italic text-slate-400">{t('common.price')} : {t('common.na')}</p>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-px border-y border-afi-mist bg-afi-mist text-center text-xs">
        <div className="bg-white px-3 py-2">
          <p className="font-bold text-afi-ink">{zone.available_lots_count ?? '—'}</p>
          <p className="text-slate-500">{t('common.availableLots')}</p>
        </div>
        <div className="bg-white px-3 py-2">
          <p className="font-bold text-afi-ink">
            {zone._nearest ? `${zone._nearest.distance} km` : zone.zone_sup_total_m2 ? `${fmtNumber(zone.zone_sup_total_m2 / 10000, lang)} ha` : '—'}
          </p>
          <p className="text-slate-500">{zone._nearest ? t(`infra.${zone._nearest.type}`) : t('common.surface')}</p>
        </div>
      </div>

      <div className="flex-1 p-4 pt-3">
        {lots.length > 0 && (
          <>
            <p className="mb-2 text-xs font-semibold text-slate-500">
              {showMatches ? t('search.matching', { n: zone.matching_lots_count ?? lots.length }) : t('land.availablePreview')}
            </p>
            <div className="flex flex-wrap gap-1.5">
              {lots.slice(0, 6).map((l, i) => (
                <button
                  key={l.lot_num}
                  type="button"
                  onClick={() => navigate(paths.zone(zone.code_zone), { lot: l.lot_num })}
                  // Mobile: 3 lots in the preview (the full list is on the zone page), taller to tap.
                  className={`rounded-lg border px-2 py-1 text-xs font-semibold transition hover:border-afi-orange hover:text-afi-warm max-md:py-2 ${
                    i >= 3 ? 'max-md:hidden' : ''
                  } ${
                    l.lot_status === 'enchere' ? 'border-afi-orange/40 bg-afi-orange/5' : 'border-afi-mist bg-afi-ice/50'
                  }`}
                  title={`${t('explorer.cta')} — Lot ${l.lot_num}`}
                >
                  Lot {l.lot_num} · {fmtNumber(l.surface_m2, lang)} m²
                </button>
              ))}
            </div>
          </>
        )}
        {group && (
          <button
            type="button"
            onClick={() => navigate(paths.zone(zone.code_zone), { group: group.lots.map((l) => l.lot_num).join(',') })}
            className="mt-2 flex w-full items-center gap-2 rounded-lg border border-dashed border-afi-cyan bg-afi-cyan/5 px-3 py-2 text-start text-xs font-semibold text-afi-deep hover:bg-afi-cyan/10"
          >
            <Layers size={14} aria-hidden />
            {t('search.group', { n: group.lots_count, s: fmtNumber(group.combined_surface_m2, lang) })}
          </button>
        )}
        {extra}
      </div>

      {/* Every action has a visible label (no icon-only buttons). */}
      <div className="grid grid-cols-2 gap-2 border-t border-afi-mist p-3">
        <button type="button" className="btn-primary col-span-2 px-3 py-2 max-md:py-3" onClick={() => navigate(paths.zone(zone.code_zone))}>
          <Compass size={15} aria-hidden /> {t('card.viewZone')}
        </button>
        <button
          type="button"
          className={`btn-ghost px-2 py-2 text-xs max-md:py-2.5 ${inCompare ? '!border-afi-cyan !bg-afi-cyan/10' : ''}`}
          onClick={() => toggleCompare(zoneItem(zone))}
          aria-pressed={inCompare}
        >
          <GitCompare size={14} aria-hidden /> {inCompare ? `✓ ${t('common.inCompare')}` : `+ ${t('common.compare')}`}
        </button>
        <button
          type="button"
          className="btn-ghost px-2 py-2 text-xs max-md:py-2.5"
          onClick={() => openChat({ context: property, prefill: t('explorer.askPrefill', { name: zone.zone_name_fr }) })}
        >
          <MessageCircle size={14} aria-hidden /> {t('common.askDalila')}
        </button>
      </div>
    </article>
  );
}
