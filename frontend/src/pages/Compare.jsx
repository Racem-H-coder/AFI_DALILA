import React, { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, FileDown, GitCompare, Loader2, Rows3, Columns3, Star, Trash2, AlertTriangle } from 'lucide-react';
import { useApp } from '../state/AppContext';
import { compareZones, downloadDossier, getAllZones, getZone, PDF_MAX_ZONES } from '../services/api';
import { fmtNumber } from '../lib/property';
import { hrefFor, paths } from '../lib/router';
import PageHeader from '../components/layout/PageHeader';
import AddItemSearch from '../components/compare/AddItemSearch';
import CompareTable, { rowDiffers } from '../components/compare/CompareTable';
import { ErrorState } from '../components/shared/StateViews';

// Comparison of zones and lots, no limit. Zones: POST /api/zones/compare
// (sent in batches by api.js). Lots: their zone's GET /api/zones/{id}.
// Missing values are shown as "Non disponible" — never estimated.

const INFRA = ['port', 'aeroport', 'autoroute', 'gare_ferroviaire'];

function zoneFacts(z) {
  const dist = (type) => z.commodities.find((c) => c.type === type)?.distance ?? null;
  return {
    governorate: z.governorate_fr,
    zoneName: z.zone_name_fr,
    priceM2: z.prix_m2_dt,
    availableLots: z.available_lots_count ?? null,
    minLot: z.min_available_surface_m2 ?? null,
    maxLot: z.max_available_surface_m2 ?? null,
    devReg: z.zone_devReg === 1,
    subsidy: z.incentives?.max_land_subsidy_pct ?? null,
    cahier: !!z.has_cahier_des_charges,
    ...Object.fromEntries(INFRA.map((k) => [k, dist(k)])),
  };
}

export default function Compare() {
  const { t, lang, compare, setCompare, removeCompare, clearCompare, navigate } = useApp();
  const [data, setData] = useState({ zones: {}, details: {} });
  const [state, setState] = useState('idle'); // idle | loading | ready | error
  const [retry, setRetry] = useState(0);
  const [all, setAll] = useState([]);
  const [diffOnly, setDiffOnly] = useState(false);
  const [orientation, setOrientation] = useState(null); // null = automatic
  const [pdf, setPdf] = useState({ state: 'idle' }); // idle | busy | done | error | demo

  useEffect(() => {
    getAllZones().then((r) => setAll(r.zones)).catch(() => setAll([]));
  }, []);

  const zoneIds = useMemo(() => [...new Set(compare.filter((i) => i.kind === 'zone').map((i) => i.zoneId))], [compare]);
  const lotZoneIds = useMemo(() => [...new Set(compare.filter((i) => i.kind === 'lot').map((i) => i.zoneId))], [compare]);
  const loadKey = JSON.stringify([zoneIds, lotZoneIds, retry]);

  useEffect(() => {
    if (!compare.length) {
      setState('idle');
      return undefined;
    }
    let live = true;
    setState('loading');
    Promise.all([
      zoneIds.length ? compareZones(zoneIds) : Promise.resolve({ zones: [], not_found: [] }),
      Promise.all(lotZoneIds.map((id) => getZone(id).then((z) => [id, z]))),
    ])
      .then(([cmp, details]) => {
        if (!live) return;
        const zones = Object.fromEntries(cmp.zones.map((z) => [z.code_zone, z]));
        const det = Object.fromEntries(details);
        setData({ zones, details: det });
        // Items that no longer exist in AFI data (e.g. saved from demo mode) are dropped.
        const gone = compare.filter((i) =>
          i.kind === 'zone'
            ? (cmp.not_found || []).map(Number).includes(i.zoneId)
            : !det[i.zoneId] || !(det[i.zoneId].lots || []).some((l) => String(l.lot_num) === i.lotNum)
        );
        if (gone.length) setCompare((c) => c.filter((x) => !gone.some((g) => g.key === x.key)));
        setState('ready');
      })
      .catch(() => live && setState('error'));
    return () => {
      live = false;
    };
  }, [loadKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Table items, in the order the user added them.
  const items = useMemo(
    () =>
      compare
        .map((it) => {
          if (it.kind === 'zone') {
            const z = data.zones[it.zoneId];
            if (!z) return null;
            return { key: it.key, kind: 'zone', title: z.zone_name_fr, subtitle: z.governorate_fr, hidden: z.zone_show === 0, href: `#${paths.zone(z.code_zone)}`, facts: zoneFacts(z) };
          }
          const z = data.details[it.zoneId];
          const lot = z?.lots?.find((l) => String(l.lot_num) === it.lotNum);
          if (!z || !lot) return null;
          return {
            key: it.key,
            kind: 'lot',
            title: `Lot ${lot.lot_num}`,
            subtitle: `${z.zone_name_fr} · ${z.governorate_fr}`,
            hidden: z.zone_show === 0,
            href: hrefFor(paths.zone(z.code_zone), { lot: lot.lot_num }),
            facts: { ...zoneFacts(z), surface: lot.surface_m2, totalPrice: lot.estimated_cost_dt, status: lot.lot_status, availableLots: null, minLot: null, maxLot: null },
          };
        })
        .filter(Boolean),
    [compare, data]
  );

  const m2 = (v) => `${fmtNumber(v, lang)} m²`;
  const km = (v) => `${fmtNumber(v, lang)} km`;
  const statusLabel = { disponible: t('common.availableOne'), enchere: t('common.enchere'), reserve: t('common.reserved'), vendu: t('common.sold') };
  const lotsOnly = (k) => k === 'lot';
  const zonesOnly = (k) => k === 'zone';
  const allRows = [
    { id: 'gov', group: 'compare.g.general', label: t('common.governorate'), get: (f) => f.governorate },
    { id: 'zone', group: 'compare.g.general', label: t('common.zone'), get: (f) => f.zoneName, applies: lotsOnly },
    { id: 'price', group: 'compare.g.price', label: t('common.price'), get: (f) => f.priceM2, fmt: (v) => `${fmtNumber(v, lang)} DT/m²`, best: 'min' },
    { id: 'total', group: 'compare.g.price', label: t('common.total'), get: (f) => f.totalPrice, fmt: (v) => `${fmtNumber(v, lang)} DT`, best: 'min', applies: lotsOnly },
    { id: 'surface', group: 'compare.g.lots', label: t('compare.lotSurface'), get: (f) => f.surface, fmt: m2, applies: lotsOnly },
    { id: 'status', group: 'compare.g.lots', label: t('common.availability'), get: (f) => (f.status ? statusLabel[f.status] || f.status : null), applies: lotsOnly },
    { id: 'avail', group: 'compare.g.lots', label: t('common.availableLots'), get: (f) => f.availableLots, best: 'max', applies: zonesOnly },
    { id: 'minLot', group: 'compare.g.lots', label: t('compare.minLot'), get: (f) => f.minLot, fmt: m2, applies: zonesOnly },
    { id: 'maxLot', group: 'compare.g.lots', label: t('compare.maxLot'), get: (f) => f.maxLot, fmt: m2, best: 'max', applies: zonesOnly },
    { id: 'devReg', group: 'compare.g.advantages', label: t('common.devReg'), get: (f) => (f.devReg ? '✓' : '—') },
    { id: 'subsidy', group: 'compare.g.advantages', label: t('compare.subsidy'), get: (f) => f.subsidy, fmt: (v) => (v ? `${v} %` : '—'), best: 'max' },
    ...INFRA.map((k) => ({ id: k, group: 'compare.g.infra', label: t(`infra.${k}`), get: (f) => f[k], fmt: km, best: 'min' })),
    { id: 'cahier', group: 'compare.g.docs', label: t('common.cahier'), get: (f) => (f.cahier ? '✓' : null) },
  ];
  const rows = diffOnly && items.length > 1 ? allRows.filter((r) => rowDiffers(r, items)) : allRows;
  const orient = orientation || (items.length > 6 ? 'rows' : 'cols');

  // PDF pre-dossier: the backend accepts 10 zones per file → one file per batch of 10.
  const pdfZones = [...new Set(compare.map((i) => i.zoneId))];
  const pdfFiles = Math.ceil(pdfZones.length / PDF_MAX_ZONES);
  const onPdf = async () => {
    setPdf({ state: 'busy', done: 0, total: pdfFiles });
    try {
      for (let i = 0; i < pdfFiles; i += 1) {
        const batch = pdfZones.slice(i * PDF_MAX_ZONES, (i + 1) * PDF_MAX_ZONES);
        const url = await downloadDossier({ investor_project: 'Projet industriel', zone_codes: batch });
        const a = document.createElement('a');
        a.href = url;
        a.download = pdfFiles > 1 ? `dalila_predossier_afi_${i + 1}.pdf` : 'dalila_predossier_afi.pdf';
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 15000);
        setPdf({ state: 'busy', done: i + 1, total: pdfFiles });
      }
      setPdf({ state: 'done', total: pdfFiles });
    } catch (e) {
      setPdf({ state: e.demo ? 'demo' : 'error' });
    }
  };

  return (
    <>
      <PageHeader title={t('compare.title')} subtitle={t('compare.subtitle')} />
      <div className="container-afi mt-6 space-y-4">
        <div className="relative z-40 flex flex-col gap-3 lg:flex-row lg:items-center">
          <AddItemSearch zones={all} />
          <p className="text-xs text-slate-500 lg:flex-1">{t('compare.lotsHint')}</p>
          {compare.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-slate-600">{t('compare.trayCount', { n: compare.length })}</span>
              <button type="button" className="btn-ghost px-3 py-2 text-xs" onClick={clearCompare}>
                <Trash2 size={14} aria-hidden /> {t('compare.clear')}
              </button>
            </div>
          )}
        </div>

        {compare.length === 0 ? (
          <div className="card flex flex-col items-center p-12 text-center">
            <span className="grid h-14 w-14 place-items-center rounded-2xl bg-afi-ice text-afi-teal"><GitCompare size={26} aria-hidden /></span>
            <p className="mt-4 font-semibold text-afi-ink">{t('compare.empty')}</p>
            <button type="button" className="btn-primary mt-5" onClick={() => navigate(paths.search())}>{t('nav.findLand')}</button>
          </div>
        ) : state === 'error' ? (
          <ErrorState onRetry={() => setRetry((r) => r + 1)} />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex rounded-xl border border-afi-mist bg-white p-1" role="group" aria-label={t('compare.layout')}>
                {[
                  ['cols', Columns3, 'compare.asColumns'],
                  ['rows', Rows3, 'compare.asRows'],
                ].map(([v, Icon, k]) => (
                  <button
                    key={v}
                    type="button"
                    aria-pressed={orient === v}
                    onClick={() => setOrientation(v)}
                    className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold ${orient === v ? 'bg-afi-deep text-white' : 'text-slate-600'}`}
                  >
                    <Icon size={14} aria-hidden /> {t(k)}
                  </button>
                ))}
              </div>
              <label className="flex items-center gap-2 text-sm font-medium">
                <input type="checkbox" className="h-4 w-4 accent-afi-blue" checked={diffOnly} onChange={(e) => setDiffOnly(e.target.checked)} />
                {t('compare.diffOnly')}
              </label>
              <p className="flex items-center gap-1.5 text-xs text-slate-500">
                <Star size={13} className="fill-afi-green text-afi-green" aria-hidden /> {t('compare.legend')}
              </p>
              {state === 'loading' && <Loader2 size={16} className="animate-spin text-afi-teal" aria-label={t('common.loading')} />}
            </div>

            <div className="relative z-0">
              {items.length > 0 ? (
                <CompareTable items={items} rows={rows} orientation={orient} onRemove={removeCompare} />
              ) : (
                <div className="card h-64 animate-pulse" aria-busy="true" />
              )}
            </div>

            {/* PDF pre-dossier with visible progress and result */}
            <div className="card flex flex-col gap-3 p-4 sm:flex-row sm:items-center">
              <div className="flex-1 text-sm">
                <p className="font-bold text-afi-deep">{t('compare.dossier')}</p>
                <p className="text-xs text-slate-500">
                  {t('compare.dossierDesc', { n: pdfZones.length })}
                  {pdfFiles > 1 && ` ${t('compare.dossierSplit', { n: pdfFiles, max: PDF_MAX_ZONES })}`}
                </p>
              </div>
              <div className="flex flex-col items-start gap-1 sm:items-end">
                <button type="button" className="btn-accent" onClick={onPdf} disabled={pdf.state === 'busy' || !pdfZones.length}>
                  {pdf.state === 'busy' ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <FileDown size={16} aria-hidden />}
                  {pdf.state === 'busy' ? t('compare.pdfBusy', { d: pdf.done, n: pdf.total }) : pdfFiles > 1 ? t('compare.pdfMany', { n: pdfFiles }) : t('compare.pdfOne')}
                </button>
                <p className="text-xs" role="status" aria-live="polite">
                  {pdf.state === 'done' && <span className="flex items-center gap-1 font-semibold text-afi-green"><CheckCircle2 size={13} aria-hidden /> {t('compare.pdfDone', { n: pdf.total })}</span>}
                  {pdf.state === 'error' && <span className="flex items-center gap-1 font-semibold text-afi-orange"><AlertTriangle size={13} aria-hidden /> {t('chat.error')}</span>}
                  {pdf.state === 'demo' && <span className="text-slate-500">POST /api/dossier/pdf — VITE_DATA_MODE=live</span>}
                </p>
              </div>
            </div>
          </>
        )}
      </div>
    </>
  );
}
