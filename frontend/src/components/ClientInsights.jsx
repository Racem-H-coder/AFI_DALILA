import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Download, RefreshCw } from 'lucide-react';
import { getClientSummary, getClients, getClientDetail, recordClientOutcome, exportClients, DATA_MODE } from '../services/api';
import { useApp } from '../state/AppContext';
import { conversationCopy } from '../i18n/conversation';

function Bars({ title, items }) {
  const max = Math.max(1, ...items.map((x) => x.count));
  return <section className="card p-4"><h3 className="font-semibold text-afi-deep">{title}</h3><ul className="mt-3 space-y-3">{items.map((x) => <li key={x.label}><div className="flex justify-between gap-3 text-xs"><span dir="auto">{x.label}</span><span>{x.count}</span></div><progress aria-label={`${x.label}: ${x.count}`} className="mt-1 h-2 w-full accent-afi-teal" value={x.count} max={max} /></li>)}{!items.length && <li className="text-sm text-slate-500">—</li>}</ul></section>;
}

export default function ClientInsights({ onAuthError }) {
  const { lang } = useApp();
  const fr = lang === 'fr';
  const [summary, setSummary] = useState(null);
  const [clients, setClients] = useState(null);
  const [detail, setDetail] = useState(null);
  const detailRef = useRef(null);
  useEffect(() => { if (detail) detailRef.current?.scrollIntoView({ block: 'start', behavior: 'instant' }); }, [detail?.client_id]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [outcome, setOutcome] = useState('open');
  const [revenue, setRevenue] = useState('');
  const [cost, setCost] = useState('');
  const handleError = useCallback((e) => {
    if (e.status === 401 || e.status === 403) onAuthError();
    else setError(e.message || 'Request failed');
  }, [onAuthError]);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { const [a, b] = await Promise.all([getClientSummary(), getClients()]); setSummary(a); setClients(b); }
    catch (e) { handleError(e); }
    finally { setLoading(false); }
  }, [handleError]);
  useEffect(() => { if (DATA_MODE === 'live') load(); }, [load]);
  const open = async (id) => {
    try { const d = await getClientDetail(id); setDetail(d); setOutcome(d.outcome); setRevenue(d.revenue_dt ?? ''); setCost(d.cost_dt ?? ''); }
    catch (e) { handleError(e); }
  };
  const save = async (e) => {
    e.preventDefault(); setError('');
    try {
      const data = await recordClientOutcome(detail.client_id, { outcome, revenue_dt: outcome === 'won' && revenue !== '' ? Number(revenue) : null, cost_dt: outcome === 'won' && cost !== '' ? Number(cost) : null });
      setDetail(data); await load();
    } catch (err) { handleError(err); }
  };
  const download = async () => {
    try {
      const url = URL.createObjectURL(await exportClients());
      const a = document.createElement('a'); a.href = url; a.download = 'client-opportunities.csv'; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { handleError(e); }
  };
  if (DATA_MODE !== 'live') return <p className="card p-5">{fr ? 'Les statistiques nécessitent des conversations réelles. Aucune donnée de démonstration n’est présentée comme réelle.' : 'Client insights require live conversations. Demo data is not reported as real activity.'}</p>;
  return <div className="space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-xl font-bold text-afi-deep">{conversationCopy(lang, 'clients')}</h2><div className="flex gap-2"><button className="btn-ghost" onClick={load} disabled={loading}><RefreshCw size={15} />{fr ? 'Actualiser' : 'Refresh'}</button><button className="btn-primary" onClick={download}><Download size={15} />CSV</button></div></div>
    <p className="rounded-xl bg-afi-ice p-3 text-sm text-afi-deep">{fr ? 'Score explicable de qualification commerciale, sans prédiction de bénéfice. Le budget déclaré n’est pas un chiffre d’affaires. Une session ne représente pas forcément une personne unique.' : 'An explainable sales qualification score, with no profit prediction. Declared budget is not revenue. A session is not necessarily a unique person.'}</p>
    {error && <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-800">{error}</p>}
    {summary && <>
      <p className="text-xs text-slate-500">{fr ? 'Sessions actives sur les 30 derniers jours' : 'Sessions active during the last 30 days'}</p>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{[[fr ? 'Sessions' : 'Sessions', summary.clients], [fr ? 'Opportunités qualifiées' : 'Qualified opportunities', summary.qualified], [fr ? 'Messages' : 'Turns', summary.turns], [fr ? 'Revenu enregistré (DT)' : 'Recorded revenue (DT)', summary.recorded_revenue_dt]].map(([label,value]) => <div className="card p-4" key={label}><p className="text-xs text-slate-500">{label}</p><p className="mt-1 text-2xl font-bold text-afi-deep">{value}</p></div>)}</div>
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3"><Bars title={fr ? 'Secteurs' : 'Sectors'} items={summary.by_sector} /><Bars title={fr ? 'Régions recherchées' : 'Requested regions'} items={summary.by_governorate} /><Bars title={fr ? 'Budgets déclarés' : 'Declared budgets'} items={summary.by_budget} /><Bars title={fr ? 'Marchés ciblés' : 'Target markets'} items={summary.by_market} /><Bars title={fr ? 'Qualification' : 'Qualification'} items={summary.by_stage} /><Bars title={fr ? 'Langue des messages' : 'Turn languages'} items={summary.by_language} /></div>
      <p className="text-xs text-slate-500">{fr ? 'Latence des réponses p50 / p95' : 'Reply latency p50 / p95'}: {summary.latency_ms.p50 ?? '—'} / {summary.latency_ms.p95 ?? '—'} ms · {fr ? 'Échecs de stockage' : 'Storage failures'}: {summary.storage_write_failures} · {fr ? 'Modèle prédictif entraîné' : 'Predictive model trained'}: {summary.qualification_model.trained ? '✓' : '—'}</p>
    </>}
    {clients && <div className="card overflow-x-auto"><table className="w-full min-w-[700px] text-sm"><caption className="p-3 text-start font-semibold">{fr ? 'Opportunités récentes — 50 premiers résultats, toutes dates' : 'Recent opportunities — top 50, all dates'}</caption><thead><tr className="border-b text-start">{['Session', fr ? 'Secteur' : 'Sector', fr ? 'Région' : 'Region', 'Budget (DT)', 'Score / 100', fr ? 'Résultat' : 'Outcome'].map((s) => <th className="p-3 text-start" key={s}>{s}</th>)}</tr></thead><tbody>{clients.items.map((c) => <tr key={c.client_id} className="border-b"><td className="p-3"><button className="font-semibold text-afi-teal underline" onClick={() => open(c.client_id)}>{c.client_id.slice(0,12)}</button></td><td className="p-3">{c.profile.sector || '—'}</td><td className="p-3">{c.profile.governorate || '—'}</td><td className="p-3">{c.profile.total_budget_dt ?? '—'}</td><td className="p-3">{c.score}</td><td className="p-3">{c.outcome}</td></tr>)}</tbody></table>{!clients.total && <p className="p-4 text-sm text-slate-500">{fr ? 'Aucune conversation enregistrée pour le moment.' : 'No recorded conversations yet.'}</p>}</div>}
    {detail && <section ref={detailRef} className="card scroll-mt-24 p-5"><div className="flex flex-wrap justify-between gap-3"><h3 className="min-w-0 flex-1 break-all font-bold text-afi-deep">{detail.client_id}</h3><button className="btn-ghost shrink-0" onClick={() => setDetail(null)}>{fr ? 'Fermer' : 'Close'}</button></div><ul className="mt-3 text-sm">{detail.qualification.reasons.map((r) => <li key={r.criterion}>{r.criterion}: +{r.points}</li>)}</ul>
      <form className="mt-4 flex flex-wrap items-end gap-3" onSubmit={save}><label className="text-sm">{fr ? 'Résultat vérifié par un agent' : 'Staff-verified outcome'}<select className="input mt-1" value={outcome} onChange={(e) => setOutcome(e.target.value)}><option value="open">Open</option><option value="won">Won</option><option value="lost">Lost</option></select></label>{outcome === 'won' && <><label className="text-sm">{fr ? 'Revenu réel (DT)' : 'Actual revenue (DT)'}<input className="input mt-1" type="number" min="0" step="0.001" value={revenue} onChange={(e) => setRevenue(e.target.value)} /></label><label className="text-sm">{fr ? 'Coûts réels (DT), facultatif' : 'Actual costs (DT), optional'}<input className="input mt-1" type="number" min="0" step="0.001" value={cost} onChange={(e) => setCost(e.target.value)} /></label></>}<button type="submit" className="btn-primary">{fr ? 'Enregistrer' : 'Save outcome'}</button></form>
      <h4 className="mt-5 font-semibold">{fr ? 'Historique des informations extraites' : 'Extracted information history'}</h4><ul className="mt-2 space-y-2 text-xs">{detail.observations.map((o,i) => <li key={i} className="rounded-lg bg-afi-ice p-2"><strong>{o.field}</strong>: {o.value_json} · {o.source} · {o.created_at}</li>)}</ul>
    </section>}
  </div>;
}
