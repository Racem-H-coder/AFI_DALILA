import React, { useCallback, useEffect, useState } from 'react';
import { AlertCircle, CheckCircle2, KeyRound, Loader2, LogOut, Play, Plus, RefreshCw, ShieldAlert, Undo2, XCircle } from 'lucide-react';
import { useApp } from '../state/AppContext';
import {
  DATA_MODE, addSource, adminToken, checkAdmin, getAudit, getSources, getUnrecognized, refreshSource, rollback, runLearning,
} from '../services/api';
import PageHeader from '../components/layout/PageHeader';
import ClientInsights from '../components/ClientInsights';
import { conversationCopy } from '../i18n/conversation';

// AFI staff area: after-the-fact supervision (BF12, BF15, BF21).
// Learning publishes on its own; this page reads the log and can undo.
// Staff routes require X-AFI-Admin-Token (backend/main.py require_afi_admin).
const fmtDate = (s) => (s ? new Date(s).toLocaleString() : '—');
const isAuthError = (e) => e?.status === 401 || e?.status === 403;

function Stat({ label, value, tone }) {
  return (
    <div className="card p-4">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      <p className={`mt-1 text-3xl font-bold ${tone}`}>{value ?? '—'}</p>
    </div>
  );
}

function StatusPill({ status }) {
  const { t } = useApp();
  const map = {
    published: ['bg-afi-green/10 text-afi-green', CheckCircle2, t('agent.published')],
    rejected: ['bg-afi-orange/10 text-afi-warm', XCircle, t('agent.rejected')],
    rolled_back: ['bg-slate-100 text-slate-500', Undo2, t('agent.rolledBack')],
    ok: ['bg-afi-green/10 text-afi-green', CheckCircle2, 'OK'],
    failed: ['bg-afi-orange/10 text-afi-warm', AlertCircle, t('agent.failed')],
    error: ['bg-afi-orange/10 text-afi-warm', AlertCircle, t('agent.failed')],
    captcha_blocked: ['bg-afi-orange/10 text-afi-warm', ShieldAlert, 'Captcha'],
    pending: ['bg-afi-ice text-afi-teal', Loader2, '…'],
  };
  const [cls, Icon, label] = map[status] || map.pending;
  return (
    <span className={`chip ${cls}`}>
      <Icon size={12} aria-hidden /> {label}
    </span>
  );
}

function ErrorBox({ error, onRetry }) {
  const { t } = useApp();
  return (
    <div className="card flex flex-col items-center p-8 text-center" role="alert">
      <AlertCircle size={24} className="text-afi-orange" aria-hidden />
      <p className="mt-2 text-sm font-semibold">{error?.status ? `${error.status} — ${error.message}` : t('common.backendDown')}</p>
      <button type="button" className="btn-ghost mt-4" onClick={onRetry}>{t('common.retry')}</button>
    </div>
  );
}

function useLoad(fn, onAuthError) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => {
    setError(null);
    return fn()
      .then(setData)
      .catch((e) => (isAuthError(e) ? onAuthError() : setError(e)));
  }, [fn, onAuthError]);
  useEffect(() => {
    load();
  }, [load]);
  return { data, setData, error, load };
}

function Audit({ onAuthError }) {
  const { t } = useApp();
  const { data, setData, error, load } = useLoad(getAudit, onAuthError);
  const [busy, setBusy] = useState(null);
  const [msg, setMsg] = useState('');
  const guard = async (key, fn) => {
    setBusy(key);
    setMsg('');
    try {
      await fn();
    } catch (e) {
      if (isAuthError(e)) onAuthError();
      else setMsg(`${e.status || ''} ${e.message}`);
    } finally {
      setBusy(null);
    }
  };
  const undo = (id) =>
    guard(id, async () => {
      await rollback(id);
      await load();
    });
  const run = () =>
    guard('run', async () => {
      const r = await runLearning();
      setMsg(`${t('agent.published')}: ${r.published ?? 0} · ${t('agent.rejected')}: ${r.rejected ?? 0}`);
      await load();
    });
  if (error) return <ErrorBox error={error} onRetry={load} />;
  if (!data) return <div className="card h-64 animate-pulse" />;
  return (
    <>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label={t('agent.published')} value={data.summary?.published} tone="text-afi-green" />
        <Stat label={t('agent.rejected')} value={data.summary?.rejected} tone="text-afi-warm" />
        <Stat label={t('agent.rolledBack')} value={data.summary?.rolled_back} tone="text-slate-500" />
        <Stat label="Total" value={data.summary?.total} tone="text-afi-deep" />
      </div>
      <div className="mt-4 flex flex-wrap items-center justify-end gap-3">
        {msg && <p className="text-sm font-semibold text-afi-deep" role="status">{msg}</p>}
        <button type="button" className="btn-primary" onClick={run} disabled={busy === 'run'}>
          {busy === 'run' ? <Loader2 size={15} className="animate-spin" aria-hidden /> : <Play size={15} aria-hidden />} {t('agent.runLearning')}
        </button>
      </div>
      <div className="card mt-4 overflow-x-auto">
        <table className="w-full min-w-[760px] text-sm">
          <thead>
            <tr className="border-b border-afi-mist text-xs uppercase tracking-wide text-slate-500">
              {['agent.date', 'agent.kind', 'agent.content', 'agent.check', 'agent.status', ''].map((k, i) => (
                <th key={i} className="p-3 text-start font-semibold">{k ? t(k) : ''}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(data.entries || []).map((e) => (
              <tr key={e.id} className="border-b border-afi-mist/60 align-top">
                <td className="p-3 text-xs text-slate-500">{fmtDate(e.created_at)}</td>
                <td className="p-3"><span className="chip bg-afi-ice text-afi-deep">{e.candidate_type}</span></td>
                <td className="p-3">
                  <p className="font-semibold" dir="auto">« {e.term} » → {e.target_concept || '—'}</p>
                  <p className="text-xs text-slate-500">{e.lang_tag || '—'} · {e.distinct_sessions} sessions · {e.source_ref || '—'}</p>
                </td>
                <td className="p-3 text-xs text-slate-600">{e.rejection_reason || '✓'}</td>
                <td className="p-3"><StatusPill status={e.status} /></td>
                <td className="p-3 text-end">
                  {e.status === 'published' && (
                    <button type="button" className="btn-ghost px-3 py-1.5 text-xs" onClick={() => undo(e.id)} disabled={busy === e.id}>
                      <Undo2 size={13} aria-hidden /> {t('agent.rollback')}
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {(data.entries || []).length === 0 && (
              <tr><td colSpan={6} className="p-6 text-center text-sm italic text-slate-400">—</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Sources({ onAuthError }) {
  const { t } = useApp();
  const { data, setData, error, load } = useLoad(getSources, onAuthError);
  const [busy, setBusy] = useState(null);
  const [form, setForm] = useState({ name: '', url: '', acronym: '' });
  const [err, setErr] = useState('');
  const refresh = async (id) => {
    setBusy(id);
    try {
      const r = await refreshSource(id);
      setData((d) => ({ ...d, sources: d.sources.map((s) => (s.id === id ? { ...s, status: r.status ?? s.status, last_fetched_at: r.last_fetched_at ?? r.fetched_at ?? s.last_fetched_at, last_error: r.error ?? r.last_error ?? null } : s)) }));
    } catch (e) {
      if (isAuthError(e)) onAuthError();
      else setErr(`${e.status || ''} ${e.message}`);
    } finally {
      setBusy(null);
    }
  };
  const add = async (e) => {
    e.preventDefault();
    setErr('');
    try {
      const u = new URL(form.url);
      if (!/^https?:$/.test(u.protocol)) throw new Error();
    } catch {
      setErr('URL invalide (http/https).');
      return;
    }
    setBusy('add');
    try {
      await addSource(form);
      setForm({ name: '', url: '', acronym: '' });
      await load();
    } catch (ex) {
      if (isAuthError(ex)) onAuthError();
      else setErr(`${ex.status || ''} ${ex.message}`);
    } finally {
      setBusy(null);
    }
  };
  if (error) return <ErrorBox error={error} onRetry={load} />;
  if (!data) return <div className="card h-64 animate-pulse" />;
  return (
    <>
      <div className="card overflow-x-auto">
        <table className="w-full min-w-[720px] text-sm">
          <thead>
            <tr className="border-b border-afi-mist text-xs uppercase tracking-wide text-slate-500">
              {['agent.name', 'agent.url', 'agent.lastRead', 'agent.status', ''].map((k, i) => (
                <th key={i} className="p-3 text-start font-semibold">{k ? t(k) : ''}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(data.sources || []).map((s) => (
              <tr key={s.id} className="border-b border-afi-mist/60">
                <td className="p-3 font-semibold">{s.acronym && <span className="me-2 chip bg-afi-deep/10 text-afi-deep">{s.acronym}</span>}{s.name}</td>
                <td className="p-3 text-xs text-afi-blue"><a href={s.url} target="_blank" rel="noreferrer" className="break-all hover:underline">{s.url}</a></td>
                <td className="p-3 text-xs text-slate-500">{fmtDate(s.last_fetched_at)}{s.last_error && <span className="block text-afi-warm">{s.last_error}</span>}</td>
                <td className="p-3"><StatusPill status={s.status} /></td>
                <td className="p-3 text-end">
                  <button type="button" className="btn-ghost px-3 py-1.5 text-xs" onClick={() => refresh(s.id)} disabled={busy === s.id}>
                    <RefreshCw size={13} className={busy === s.id ? 'animate-spin' : ''} aria-hidden /> {t('agent.refresh')}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <form onSubmit={add} className="card mt-4 grid gap-3 p-4 md:grid-cols-[1fr_120px_1.4fr_auto] md:items-end">
        <div>
          <label className="label" htmlFor="s-name">{t('agent.name')}</label>
          <input id="s-name" required maxLength={200} className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        </div>
        <div>
          <label className="label" htmlFor="s-acr">Sigle</label>
          <input id="s-acr" maxLength={40} className="input" value={form.acronym} onChange={(e) => setForm({ ...form, acronym: e.target.value })} />
        </div>
        <div>
          <label className="label" htmlFor="s-url">{t('agent.url')}</label>
          <input id="s-url" required type="url" className="input" placeholder="https://" value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} aria-invalid={!!err} />
        </div>
        <button type="submit" className="btn-primary" disabled={busy === 'add'}>
          {busy === 'add' ? <Loader2 size={15} className="animate-spin" aria-hidden /> : <Plus size={15} aria-hidden />} {t('agent.add')}
        </button>
        {err && <p className="text-xs font-semibold text-afi-orange md:col-span-4" role="alert">{err}</p>}
      </form>
    </>
  );
}

function Unrecognized({ onAuthError }) {
  const { t } = useApp();
  const { data, error, load } = useLoad(getUnrecognized, onAuthError);
  if (error) return <ErrorBox error={error} onRetry={load} />;
  if (!data) return <div className="card h-64 animate-pulse" />;
  return (
    <div className="card divide-y divide-afi-mist">
      {(data.items || []).map((q) => (
        <div key={q.log_id} className="flex flex-wrap items-start gap-3 p-4">
          <span className="chip bg-afi-deep/10 uppercase text-afi-deep">{q.lang || '—'}</span>
          <p className="min-w-0 flex-1 font-medium" dir="auto">{q.question_anonymized}</p>
          <span className="text-xs text-slate-500">{fmtDate(q.created_at)}</span>
          {q.avis === -1 && <span className="chip bg-afi-orange/10 text-afi-warm">{t('chat.notUseful')}</span>}
        </div>
      ))}
      {(data.items || []).length === 0 && <p className="p-6 text-center text-sm italic text-slate-400">—</p>}
    </div>
  );
}

function TokenGate({ onDone, reason }) {
  const { t } = useApp();
  const [value, setValue] = useState('');
  const [state, setState] = useState(reason || null); // null | 'checking' | 'invalid' | 'unset' | 'down'
  const submit = async (e) => {
    e.preventDefault();
    setState('checking');
    adminToken.set(value);
    try {
      await checkAdmin();
      onDone();
    } catch (err) {
      adminToken.set('');
      setState(err.status === 503 ? 'unset' : isAuthError(err) ? 'invalid' : 'down');
    }
  };
  return (
    <form onSubmit={submit} className="card mx-auto max-w-md p-6">
      <span className="grid h-12 w-12 place-items-center rounded-2xl bg-afi-deep/10 text-afi-deep">
        <KeyRound size={22} aria-hidden />
      </span>
      <h2 className="mt-4 text-lg font-bold text-afi-deep">{t('agent.tokenTitle')}</h2>
      <p className="mt-1 text-sm text-slate-600">{t('agent.tokenText')}</p>
      <label className="label mt-5" htmlFor="admin-token">{t('agent.tokenLabel')}</label>
      <input
        id="admin-token"
        type="password"
        autoComplete="off"
        required
        className="input"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        aria-invalid={state === 'invalid'}
      />
      {state && state !== 'checking' && (
        <p className="mt-2 text-xs font-semibold text-afi-orange" role="alert">
          {state === 'invalid' ? t('agent.tokenInvalid') : state === 'unset' ? t('agent.tokenUnset') : t('common.backendDown')}
        </p>
      )}
      <button type="submit" className="btn-primary mt-5 w-full" disabled={state === 'checking'}>
        {state === 'checking' && <Loader2 size={15} className="animate-spin" aria-hidden />} {t('agent.tokenSubmit')}
      </button>
    </form>
  );
}

export default function Agent() {
  const { t, lang } = useApp();
  const [tab, setTab] = useState('audit');
  const [authed, setAuthed] = useState(() => DATA_MODE !== 'live' || !!adminToken.get());
  const [reason, setReason] = useState(null);
  const onAuthError = useCallback(() => {
    adminToken.set('');
    setReason('invalid');
    setAuthed(false);
  }, []);
  const tabs = [
    ['audit', 'agent.tab.audit'],
    ['sources', 'agent.tab.sources'],
    ['unrecognized', 'agent.tab.unrecognized'],
  ];
  return (
    <>
      <PageHeader title={t('agent.title')} subtitle={t('agent.subtitle')} />
      <div className="container-afi mt-8">
        {!authed ? (
          <TokenGate reason={reason} onDone={() => setAuthed(true)} />
        ) : (
          <>
            <div className="mb-5 flex flex-wrap items-center gap-2" role="tablist">
              {tabs.map(([k, l]) => (
                <button
                  key={k}
                  type="button"
                  role="tab"
                  aria-selected={tab === k}
                  onClick={() => setTab(k)}
                  className={`rounded-xl px-4 py-2 text-sm font-semibold ${tab === k ? 'bg-afi-deep text-white' : 'bg-white text-slate-600 hover:bg-afi-ice'}`}
                >
                  {t(l)}
                </button>
              ))}
              <button type="button" role="tab" aria-selected={tab === 'clients'} onClick={() => setTab('clients')} className={`rounded-xl px-4 py-2 text-sm font-semibold ${tab === 'clients' ? 'bg-afi-deep text-white' : 'bg-white text-slate-600'}`}>{conversationCopy(lang, 'clients')}</button>
              {DATA_MODE === 'live' && (
                <button
                  type="button"
                  className="btn-ghost ms-auto px-3 py-2 text-xs"
                  onClick={() => {
                    adminToken.set('');
                    setReason(null);
                    setAuthed(false);
                  }}
                >
                  <LogOut size={14} aria-hidden /> {t('agent.logout')}
                </button>
              )}
            </div>
            {tab === 'audit' && <Audit onAuthError={onAuthError} />}
            {tab === 'sources' && <Sources onAuthError={onAuthError} />}
            {tab === 'unrecognized' && <Unrecognized onAuthError={onAuthError} />}
            {tab === 'clients' && <ClientInsights onAuthError={onAuthError} />}
          </>
        )}
      </div>
    </>
  );
}
