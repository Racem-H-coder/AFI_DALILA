// Universal property model used by AFIPropertyExplorer, search cards and comparison.
// Only the three categories confirmed by the cahier des charges and the
// backend exist: an industrial zone, an industrial lot, a group of lots
// (backend `regroupement_lots`). Nothing here is hardcoded per property.

export const KINDS = { ZONE: 'zone', LOT: 'lot', GROUP: 'group' };

function centroid(boundary) {
  if (!boundary?.length) return null;
  const lat = boundary.reduce((s, p) => s + p[0], 0) / boundary.length;
  const lng = boundary.reduce((s, p) => s + p[1], 0) / boundary.length;
  return { lat, long: lng };
}

function base(zone) {
  return {
    zoneId: zone.code_zone,
    zoneName: zone.zone_name_fr,
    zoneNameAr: zone.zone_name_ar,
    governorate: zone.governorate_fr,
    governorateAr: zone.governorate_ar,
    priceM2: zone.prix_m2_dt ?? null,
    devReg: zone.zone_devReg === 1,
    incentives: zone.incentives || null,
    nearby: zone.commodities || [],
    zoneGps: zone.gps?.lat != null ? zone.gps : null,
    zoneBoundary: zone.boundary || null,
    // live data: outline computed from the real lot polygons (lots_kml); demo: invented
    boundaryKind: zone._demo ? 'demo' : zone.boundary_kind || null,
    services: zone.services || [],
    zoneLots: zone.lots || [], // all lots of the zone, for context on the map
    videoUrl: zone.video || null,
    hasCahier: !!zone.has_cahier_des_charges,
    demo: !!zone._demo,
  };
}

export function fromZone(zone) {
  return {
    ...base(zone),
    kind: KINDS.ZONE,
    key: `zone:${zone.code_zone}`,
    reference: `Z-${zone.code_zone}`,
    name: zone.zone_name_fr,
    surfaceM2: zone.zone_sup_total_m2 ?? null,
    totalPrice: null,
    availableLots: zone.available_lots_count ?? null,
    availability:
      zone.available_lots_count == null ? null : zone.available_lots_count > 0 ? 'available' : 'unavailable',
    gps: zone.gps?.lat != null ? zone.gps : null,
    boundary: zone.boundary || null,
    lots: zone.lots || [],
  };
}

export function fromLot(zone, lot) {
  const gps = centroid(lot.boundary) || (zone.gps?.lat != null ? zone.gps : null);
  return {
    ...base(zone),
    kind: KINDS.LOT,
    key: `lot:${zone.code_zone}:${lot.lot_num}`,
    reference: `Z-${zone.code_zone} / Lot ${lot.lot_num}`,
    name: `Lot ${lot.lot_num} — ${zone.zone_name_fr}`,
    lotNum: lot.lot_num,
    surfaceM2: lot.surface_m2 ?? null,
    totalPrice: lot.estimated_cost_dt ?? null,
    // backend statuses: disponible | enchere | reserve | vendu
    availability:
      lot.lot_status === 'enchere' ? 'auction' : lot.lot_status === 'disponible' ? 'available' : lot.lot_status === 'vendu' ? 'sold' : 'reserved',
    gps,
    boundary: lot.boundary || null,
    lots: [lot],
  };
}

export function fromGroup(zone, lots) {
  const surface = lots.reduce((s, l) => s + (l.surface_m2 || 0), 0);
  const boundaries = lots.map((l) => l.boundary).filter(Boolean);
  const all = boundaries.flat();
  const gps = all.length ? centroid(all) : zone.gps?.lat != null ? zone.gps : null;
  const nums = lots.map((l) => l.lot_num);
  return {
    ...base(zone),
    kind: KINDS.GROUP,
    key: `group:${zone.code_zone}:${nums.join('+')}`,
    reference: `Z-${zone.code_zone} / Lots ${nums.join(' + ')}`,
    name: `Lots ${nums.join(' + ')} — ${zone.zone_name_fr}`,
    surfaceM2: Math.round(surface * 10) / 10,
    totalPrice: zone.prix_m2_dt ? Math.round(surface * zone.prix_m2_dt) : null,
    availability: 'available',
    gps,
    boundary: null,
    groupBoundaries: boundaries,
    lots,
  };
}

/** Choose the visualization mode for a property (cahier: video → map → simulated). */
export function pickMode(p, { videoOverride } = {}) {
  if (videoOverride || p.videoUrl) return 'video';
  if (p.gps) return 'map'; // real coordinates; outlines are drawn when lots_kml has them
  return 'sim';
}

export function fmtNumber(n, lang = 'fr', opts = {}) {
  if (n == null || Number.isNaN(n)) return null;
  const locale = { fr: 'fr-FR', en: 'en-US', de: 'de-DE', tr: 'tr-TR' }[lang] || 'fr-FR';
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 1, ...opts }).format(n);
}
