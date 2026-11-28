// ============================================================
// DEMO DATA ONLY — fictitious values, isolated from production.
// Shapes mirror backend/db/queries.py (search_lots / compare_zones)
// so that the mock service can be swapped for the real API.
// Coordinates are approximate town locations; prices, lots and
// boundaries are invented for the demo and must never be shown
// as official AFI figures.
// ============================================================

const DR_INCENTIVE = {
  is_regional_development_zone: true,
  state_subsidy_eligible: true,
  max_land_subsidy_pct: 85,
  summary_fr:
    "Zone de développement régional : éligible à la subvention de l'État jusqu'à 85 % sur le prix du terrain (selon la zone et l'éligibilité du projet).",
  partner_agencies: ['APII', 'TIA', 'APIA', 'FIPA'],
};
const STD_INCENTIVE = {
  is_regional_development_zone: false,
  state_subsidy_eligible: false,
  max_land_subsidy_pct: 0,
  summary_fr: 'Zone littorale / Grand Tunis : tarif standard AFI applicable.',
  partner_agencies: ['AFI', 'APII', 'TIA', 'FIPA'],
};

function com(type, label, distance, value = '') {
  const ids = { aeroport: 1, port: 2, gare_ferroviaire: 3, autoroute: 4, gaz: 5, telecom_fibre: 6 };
  return { com_id: ids[type] ?? 9, type, label_fr: label, label_ar: '', distance, unite: distance != null ? 'km' : '', value };
}

// Rough rectangle around a point (≈ w × h metres) — demo outline only.
function box(lat, lng, wM, hM, dx = 0, dy = 0) {
  const dLat = hM / 111320 / 2;
  const dLng = wM / (111320 * Math.cos((lat * Math.PI) / 180)) / 2;
  const cLat = lat + dy / 111320;
  const cLng = lng + dx / (111320 * Math.cos((lat * Math.PI) / 180));
  return [
    [cLat - dLat, cLng - dLng],
    [cLat - dLat, cLng + dLng],
    [cLat + dLat, cLng + dLng],
    [cLat + dLat, cLng - dLng],
  ];
}

function lots(prefix, list, prix) {
  return list.map(([n, s, st], i) => ({
    lot_id: `${prefix}-${n}`,
    lot_num: String(n),
    surface_m2: s,
    lot_status: st || 'disponible',
    available: true,
    estimated_cost_dt: prix ? Math.round(s * prix) : null,
    // demo outline: lots laid out on a small grid around the zone centre
    _grid: i,
  }));
}

const RAW = [
  {
    code_zone: 101, zone_name_fr: 'Sfax — Thyna', zone_name_ar: 'صفاقس — طينة', governorate_id: 20, governorate_fr: 'Sfax', governorate_ar: 'صفاقس',
    prix_m2_dt: 95, zone_sup_total_m2: 820000, zone_devReg: 0, gps: { lat: 34.676, long: 10.705 },
    commodities: [com('port', 'Port de Sfax', 9), com('aeroport', 'Aéroport Sfax-Thyna', 4), com('autoroute', 'A1', 3), com('gaz', 'Réseau STEG', 0.5, 'raccordé'), com('gare_ferroviaire', 'Gare de Sfax', 10)],
    lots: lots('101', [[12, 2850], [14, 3120], [15, 1600], [21, 5200, 'enchere'], [22, 980]], 95),
    video: null,
  },
  {
    code_zone: 102, zone_name_fr: 'Sfax — Agareb', zone_name_ar: 'صفاقس — عقارب', governorate_id: 20, governorate_fr: 'Sfax', governorate_ar: 'صفاقس',
    prix_m2_dt: 38, zone_sup_total_m2: 410000, zone_devReg: 1, gps: { lat: 34.741, long: 10.523 },
    commodities: [com('port', 'Port de Sfax', 28), com('aeroport', 'Aéroport Sfax-Thyna', 30), com('autoroute', 'A1', 12), com('telecom_fibre', 'Fibre', 1, 'disponible')],
    lots: lots('102', [[3, 3050], [4, 2400], [7, 4100], [9, 1200]], 38),
  },
  {
    code_zone: 103, zone_name_fr: 'Sidi Bouzid — Jelma', zone_name_ar: 'سيدي بوزيد — جلمة', governorate_id: 18, governorate_fr: 'Sidi Bouzid', governorate_ar: 'سيدي بوزيد',
    prix_m2_dt: 18, zone_sup_total_m2: 260000, zone_devReg: 1, gps: { lat: 35.272, long: 9.425 },
    commodities: [com('port', 'Port de Sfax', 118), com('autoroute', 'RN13', 2), com('gare_ferroviaire', 'Gare de Jelma', 1.5)],
    lots: lots('103', [[1, 1500], [2, 1500], [5, 2200], [6, 1800]], 18),
  },
  {
    code_zone: 104, zone_name_fr: 'Ben Arous — Mghira', zone_name_ar: 'بن عروس — المغيرة', governorate_id: 3, governorate_fr: 'Ben Arous', governorate_ar: 'بن عروس',
    prix_m2_dt: 165, zone_sup_total_m2: 1250000, zone_devReg: 0, gps: { lat: 36.701, long: 10.236 },
    commodities: [com('port', 'Port de Radès', 15), com('aeroport', 'Tunis-Carthage', 22), com('autoroute', 'A1', 1), com('gaz', 'Réseau STEG', 0.2, 'raccordé'), com('telecom_fibre', 'Fibre', 0.1, 'disponible')],
    lots: lots('104', [[31, 1100], [32, 1250]], 165),
  },
  {
    code_zone: 105, zone_name_fr: 'Nabeul — Soliman', zone_name_ar: 'نابل — سليمان', governorate_id: 17, governorate_fr: 'Nabeul', governorate_ar: 'نابل',
    prix_m2_dt: 120, zone_sup_total_m2: 540000, zone_devReg: 0, gps: { lat: 36.695, long: 10.486 },
    commodities: [com('port', 'Port de Radès', 30), com('aeroport', 'Tunis-Carthage', 38), com('autoroute', 'A1', 9)],
    lots: lots('105', [[8, 2000], [10, 3400, 'enchere']], 120),
  },
  {
    code_zone: 106, zone_name_fr: 'Bizerte — Utique', zone_name_ar: 'بنزرت — أوتيك', governorate_id: 6, governorate_fr: 'Bizerte', governorate_ar: 'بنزرت',
    prix_m2_dt: 85, zone_sup_total_m2: 690000, zone_devReg: 0, gps: { lat: 37.054, long: 10.062 },
    commodities: [com('port', 'Port de Bizerte', 27), com('aeroport', 'Tunis-Carthage', 35), com('autoroute', 'A4', 4), com('gare_ferroviaire', 'Gare d’Utique', 6)],
    lots: lots('106', [[2, 4500], [3, 6000], [11, 2500]], 85),
  },
  {
    code_zone: 107, zone_name_fr: 'Kairouan — Sbikha', zone_name_ar: 'القيروان — السبيخة', governorate_id: 10, governorate_fr: 'Kairouan', governorate_ar: 'القيروان',
    prix_m2_dt: 22, zone_sup_total_m2: 300000, zone_devReg: 1, gps: { lat: 35.933, long: 10.021 },
    commodities: [com('port', 'Port de Sousse', 70), com('aeroport', 'Enfidha-Hammamet', 45), com('autoroute', 'A1 (Enfidha)', 40)],
    lots: lots('107', [[4, 2600], [5, 2600], [6, 3000], [12, 5000]], 22),
  },
  {
    code_zone: 108, zone_name_fr: 'Gabès — Ghannouch', zone_name_ar: 'قابس — غنوش', governorate_id: 7, governorate_fr: 'Gabès', governorate_ar: 'قابس',
    prix_m2_dt: 30, zone_sup_total_m2: 980000, zone_devReg: 1, gps: { lat: 33.932, long: 10.059 },
    commodities: [com('port', 'Port de Gabès', 3), com('aeroport', 'Gabès-Matmata', 12), com('gaz', 'Réseau STEG', 0.3, 'raccordé'), com('gare_ferroviaire', 'Gare de Gabès', 6)],
    lots: lots('108', [[18, 3300], [19, 7200], [20, 2100]], 30),
  },
  {
    code_zone: 109, zone_name_fr: 'Kasserine — Ezzouhour', zone_name_ar: 'القصرين — الزهور', governorate_id: 11, governorate_fr: 'Kasserine', governorate_ar: 'القصرين',
    prix_m2_dt: 12, zone_sup_total_m2: 210000, zone_devReg: 1, gps: { lat: 35.18, long: 8.85 },
    commodities: [com('gare_ferroviaire', 'Gare de Kasserine', 3), com('autoroute', 'RN13', 1)],
    lots: lots('109', [[1, 1000], [2, 2000], [3, 3000]], 12),
  },
  {
    code_zone: 110, zone_name_fr: 'Tozeur — Zone industrielle', zone_name_ar: 'توزر — المنطقة الصناعية', governorate_id: 23, governorate_fr: 'Tozeur', governorate_ar: 'توزر',
    prix_m2_dt: null, zone_sup_total_m2: 120000, zone_devReg: 1, gps: { lat: null, long: null },
    commodities: [com('aeroport', 'Tozeur-Nefta', 6)],
    lots: lots('110', [[1, 1800], [2, 2400]], null),
  },
];

export const DEMO_ZONES = RAW.map((z) => {
  const hasGps = z.gps.lat != null && z.gps.long != null;
  const available = z.lots.filter((l) => l.lot_status === 'disponible' || l.lot_status === 'enchere');
  const surfs = available.map((l) => l.surface_m2).sort((a, b) => a - b);
  const zoneSide = Math.sqrt(z.zone_sup_total_m2 || 200000);
  return {
    ...z,
    zone_show: 1,
    incentives: z.zone_devReg === 1 ? DR_INCENTIVE : STD_INCENTIVE,
    total_lots_count: z.lots.length + 12,
    available_lots_count: available.length,
    enchere_lots_count: available.filter((l) => l.lot_status === 'enchere').length,
    min_available_surface_m2: surfs[0] ?? null,
    max_available_surface_m2: surfs[surfs.length - 1] ?? null,
    has_cahier_des_charges: z.code_zone % 2 === 1,
    cahier_pdf: z.code_zone % 2 === 1 ? `cahier_zone_${z.code_zone}.pdf` : null,
    nearby_services_sample: [],
    // Front-only enrichments for the explorer (demo outlines)
    _demo: true,
    boundary: hasGps ? box(z.gps.lat, z.gps.long, zoneSide, zoneSide * 0.7) : null,
    lots: z.lots.map((l) => {
      if (!hasGps) return { ...l, boundary: null };
      const side = Math.sqrt(l.surface_m2);
      const col = l._grid % 3;
      const row = Math.floor(l._grid / 3);
      return {
        ...l,
        boundary: box(z.gps.lat, z.gps.long, side, side, (col - 1) * (side + 40), (row - 0.5) * (side + 40)),
      };
    }),
  };
});

export const DEMO_STATS = { zones: 50, governorates: 24, languages: 8 };
