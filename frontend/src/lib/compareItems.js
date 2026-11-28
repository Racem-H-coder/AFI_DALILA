// Comparison items: zones and lots, no limit.
//   { key: 'zone:931006', kind: 'zone', zoneId: 931006, name: 'THYNA' }
//   { key: 'lot:931006:EFT', kind: 'lot', zoneId: 931006, lotNum: 'EFT', name: 'Lot EFT — THYNA' }

export const zoneKey = (zoneId) => `zone:${zoneId}`;
export const lotKey = (zoneId, lotNum) => `lot:${zoneId}:${lotNum}`;

export function zoneItem(zone) {
  return { key: zoneKey(zone.code_zone), kind: 'zone', zoneId: Number(zone.code_zone), name: zone.zone_name_fr };
}

export function lotItem(zone, lot) {
  return {
    key: lotKey(zone.code_zone, lot.lot_num),
    kind: 'lot',
    zoneId: Number(zone.code_zone),
    lotNum: String(lot.lot_num),
    name: `Lot ${lot.lot_num} — ${zone.zone_name_fr}`,
  };
}

/** Item for a normalized property (src/lib/property.js): zone or lot. Groups compare their lots. */
export function itemsForProperty(p) {
  if (p.kind === 'lot') return [{ key: lotKey(p.zoneId, p.lotNum), kind: 'lot', zoneId: Number(p.zoneId), lotNum: String(p.lotNum), name: p.name }];
  if (p.kind === 'group') return p.lots.map((l) => ({ key: lotKey(p.zoneId, l.lot_num), kind: 'lot', zoneId: Number(p.zoneId), lotNum: String(l.lot_num), name: `Lot ${l.lot_num} — ${p.zoneName}` }));
  return [{ key: zoneKey(p.zoneId), kind: 'zone', zoneId: Number(p.zoneId), name: p.zoneName }];
}

/** Accepts the stored list in any past format (plain zone numbers before Phase 3). */
export function migrate(list) {
  if (!Array.isArray(list)) return [];
  const out = [];
  const seen = new Set();
  list.forEach((x) => {
    let item = null;
    if (typeof x === 'number' || (typeof x === 'string' && /^\d+$/.test(x))) item = { key: zoneKey(Number(x)), kind: 'zone', zoneId: Number(x), name: null };
    else if (x && typeof x === 'object' && x.key && x.kind && x.zoneId != null) item = x;
    if (item && !seen.has(item.key)) {
      seen.add(item.key);
      out.push(item);
    }
  });
  return out;
}
