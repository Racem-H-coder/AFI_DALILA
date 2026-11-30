// ============================================================
// Front-end service layer. Components call these functions only;
// they never call fetch() directly. Two implementations:
//   - live (default): the FastAPI backend — backend/main.py routes
//     plus the read-only zone routes of backend/app_frontend.py
//   - mock: isolated demo data (src/mocks), with VITE_DATA_MODE=mock
// See frontend/INTEGRATION.md for the full contract.
// ============================================================
import { mockChat } from '../mocks/chat';
import { DEMO_ZONES } from '../mocks/zones';
import { DEMO_AUDIT, DEMO_SOURCES, DEMO_UNRECOGNIZED } from '../mocks/admin';

export const DATA_MODE = import.meta.env.VITE_DATA_MODE === 'mock' ? 'mock' : 'live';
const API_BASE = import.meta.env.VITE_API_BASE || '';

// Languages the backend chat accepts as `lang` (main.py _VALID_CHAT_LANGS).
const BACKEND_CHAT_LANGS = new Set('auto af ar bg bn ca cs cy da de el en es et fa fi fr gu he hi hr hu id it ja kn ko lt lv mk ml mr ne nl no pa pl pt ro ru sk sl so sq sv sw ta te th tl tr uk ur vi zh-cn zh-tw tn dz ly'.split(' '));

const clone = (x) => JSON.parse(JSON.stringify(x));
const delay = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- Staff token (X-AFI-Admin-Token) ----------
// Never bundled in the build: typed by the AFI agent, kept for the browser session only.
const TOKEN_KEY = 'dalila.adminToken';
export const adminToken = {
  get: () => sessionStorage.getItem(TOKEN_KEY) || '',
  set: (v) => (v ? sessionStorage.setItem(TOKEN_KEY, v.trim()) : sessionStorage.removeItem(TOKEN_KEY)),
};

export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === 'string' ? detail : `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

async function http(path, { method = 'GET', body, raw = false, form, admin = false, query, signal, timeoutMs = 15000 } = {}) {
  const headers = {};
  if (body && !form) headers['Content-Type'] = 'application/json';
  if (admin && adminToken.get()) headers['X-AFI-Admin-Token'] = adminToken.get();
  let url = `${API_BASE}${path}`;
  if (query) {
    const qs = new URLSearchParams();
    Object.entries(query).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '' && v !== false) qs.set(k, String(v));
    });
    if ([...qs].length) url += `?${qs}`;
  }
  let res;
  try {
    res = await fetch(url, { method, headers, signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(timeoutMs)]) : AbortSignal.timeout(timeoutMs), body: form || (body ? JSON.stringify(body) : undefined) });
  } catch {
    throw new ApiError(0, 'network');
  }
  if (!res.ok) {
    let detail = null;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return raw ? res : res.json();
}

// ---------- Normalization of backend zone payloads ----------
const num = (v) => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

/** Make search_lots / zone_detail / compare_zones payloads uniform for the UI. */
export function normalizeZone(z) {
  if (!z) return z;
  const lat = num(z.gps?.lat);
  const lng = num(z.gps?.long);
  const price = num(z.prix_m2_dt);
  // compare_zones returns key_commodities {type: {...}} instead of commodities [].
  let commodities = z.commodities;
  if (!commodities && z.key_commodities) {
    commodities = Object.entries(z.key_commodities).map(([type, c]) => ({ type, label_fr: c.label, distance: c.distance, unite: c.unite, value: c.value }));
  }
  commodities = (commodities || []).map((c) => ({ ...c, distance: num(c.distance) }));
  const nearest = z.nearest || z._nearest || null;
  return {
    ...z,
    gps: { lat: lat && lng ? lat : null, long: lat && lng ? lng : null },
    prix_m2_dt: price && price > 0 ? price : null, // 0 = no published price
    zone_sup_total_m2: num(z.zone_sup_total_m2),
    commodities,
    _nearest: nearest ? { ...nearest, distance: num(nearest.distance) } : null,
    lots: z.lots || null, // full lot list only on zone detail
  };
}

// ---------- Conversation (POST /carte/chatbot & POST /carte/chatbot/stream) ----------
export function buildChatPayload({ message, history, lang, contexte }) {
  return {
    message: String(message).slice(0, 500),
    history: (history || []).slice(-20).map((m) => ({ role: m.role, content: String(m.content || '').slice(0, 4000) })),
    // The chat always sends 'auto' (ChatPanel): the backend detects the language
    // and script of each message and replies in it (arabizi → arabizi, BF3).
    // Any other value is only forwarded if the backend accepts it (fr/en/ar/tn).
    lang: BACKEND_CHAT_LANGS.has(lang) ? lang : 'auto',
    contexte: { ...contexte, request_id: contexte?.request_id || globalThis.crypto.randomUUID() },
  };
}

export async function sendChat({ message, history, lang, contexte, signal }) {
  const payload = buildChatPayload({ message, history, lang, contexte });
  if (DATA_MODE === 'live') return http('/carte/chatbot', { method: 'POST', body: payload, signal });
  return mockChat(payload);
}

export async function sendChatStream({ message, history, lang, contexte, signal }, { onToken } = {}) {
  const started = performance.now();
  const payload = buildChatPayload({ message, history, lang, contexte });
  if (DATA_MODE !== 'live') {
    const res = await mockChat(payload);
    if (res?.message) onToken?.(res.message);
    return res;
  }

  try {
    const res = await fetch(`${API_BASE}/carte/chatbot/stream`, {
      method: 'POST',
      signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(15000)]) : AbortSignal.timeout(15000),
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
      },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      let detail;
      try { detail = (await res.json()).detail; } catch { detail = 'Request failed'; }
      throw new ApiError(res.status, detail);
    }
    if (!res.body) {
      return sendChat({ ...payload, signal });
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let finalPayload = null;

    const processBlock = (rawBlock) => {
      const lines = rawBlock.split(/\r?\n/);
      let eventName = 'message';
      const dataLines = [];
      for (const line of lines) {
        if (line.startsWith('event:')) eventName = line.slice(6).trim();
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
      }
      if (!dataLines.length) return;
      const dataStr = dataLines.join('\n');
      let parsed = null;
      try {
        parsed = JSON.parse(dataStr);
      } catch {
        return;
      }
      if (eventName === 'token' && parsed?.delta) {
        onToken?.(parsed.delta);
      } else if (eventName === 'done') {
        finalPayload = parsed;
      } else if (eventName === 'error') {
        throw new Error(parsed?.detail || 'stream_error');
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() || '';
      for (const block of blocks) {
        if (block.trim()) processBlock(block);
      }
    }
    if (buffer.trim()) processBlock(buffer);
    if (finalPayload) return finalPayload;
    return sendChat({ ...payload, signal });
  } catch (err) {
    if (signal?.aborted || err instanceof ApiError || err?.name === 'AbortError' || err?.name === 'TimeoutError' || performance.now() - started > 4000) throw err;
    return sendChat({ ...payload, signal });
  }
}

// ---------- Feedback (POST /api/feedback) ----------
export async function sendFeedback({ log_id, avis, commentaire }) {
  if (DATA_MODE === 'live') return http('/api/feedback', { method: 'POST', body: { log_id, avis, commentaire } });
  await delay(250);
  return { ok: true, log_id, avis };
}

// ---------- Voice (POST /api/voice/stt, /api/voice/tts) ----------
export async function transcribe(blob, lang, { signal } = {}) {
  const form = new FormData();
  form.append('audio', blob, 'question.webm');
  if (lang) form.append('lang', lang);
  return http('/api/voice/stt', { method: 'POST', form, signal, timeoutMs: 17000 });
}

// Business-only insights. All routes use the existing staff authentication boundary.
export const getClientSummary = () => http('/api/admin/analytics/summary', { admin: true });
export const getClients = () => http('/api/admin/analytics/clients', { admin: true });
export const getClientDetail = (id) => http(`/api/admin/analytics/clients/${encodeURIComponent(id)}`, { admin: true });
export const recordClientOutcome = (id, body) => http(`/api/admin/analytics/clients/${encodeURIComponent(id)}/outcome`, { method: 'PATCH', body, admin: true });
export async function exportClients() {
  const res = await http('/api/admin/analytics/export.csv', { raw: true, admin: true });
  return res.blob();
}

/** Returns an object URL for MP3 audio, or null when the backend falls back to text. */
export async function synthesize({ text, lang, script, reply_id, session_id }) {
  const body = { text: text || '', lang: lang || 'fr', script: script || 'latin' };
  if (reply_id) body.reply_id = reply_id;
  if (session_id) body.session_id = session_id;
  const res = await http('/api/voice/tts', { method: 'POST', body, raw: true });
  const type = res.headers.get('content-type') || '';
  if (!type.includes('audio')) return null;
  return URL.createObjectURL(await res.blob());
}

// ---------- Pre-dossier PDF (POST /api/dossier/pdf) ----------
// backend/main.py accepts at most 10 zone codes per PDF (DossierPdfRequest).
export const PDF_MAX_ZONES = 10;
export async function downloadDossier({ investor_project, surface_m2, governorate, zone_codes, notes }) {
  if (DATA_MODE !== 'live') {
    const err = new Error('demo');
    err.demo = true;
    throw err;
  }
  const res = await http('/api/dossier/pdf', {
    method: 'POST',
    body: { investor_project, surface_m2, governorate, zone_codes, notes },
    raw: true,
  });
  return URL.createObjectURL(await res.blob());
}

// ---------- Zones (backend/app_frontend.py) ----------
export async function getGovernorates() {
  if (DATA_MODE === 'live') return (await http('/api/governorates')).governorates;
  const names = [...new Set(DEMO_ZONES.map((z) => z.governorate_fr))].sort();
  return names.map((fr) => ({ fr, ar: '', zones: DEMO_ZONES.filter((z) => z.governorate_fr === fr).length }));
}

export async function searchZones(filters = {}) {
  const { governorate, zoneName, minSurface, maxSurface, maxPrice, totalBudget, devRegOnly, enchereOnly, nearType, maxDistance, limit, includeHidden } = filters;
  if (DATA_MODE === 'live') {
    const res = await http('/api/zones', {
      query: {
        governorate,
        zone_name: zoneName,
        min_surface: minSurface,
        max_surface: maxSurface,
        max_price_m2: maxPrice,
        total_budget_dt: totalBudget,
        dev_regional_only: devRegOnly ? 'true' : undefined,
        enchere_only: enchereOnly ? 'true' : undefined,
        near: nearType,
        max_distance_km: maxDistance,
        limit: limit || 60,
        include_hidden: includeHidden ? 'true' : undefined,
      },
    });
    return { ...res, zones: (res.zones || []).map(normalizeZone) };
  }
  return mockSearch(filters);
}

/** Every zone in the AFI data, including those not shown on the public map (zone_show = 0). */
export async function getAllZones() {
  return searchZones({ limit: 5000, includeHidden: true });
}

// Zone details don't change during a visit: one request per zone, shared by
// the zone page, the lots in the comparison and the aerial view.
const zoneCache = new Map();

export async function getZone(code) {
  if (DATA_MODE === 'live') {
    const k = String(code);
    if (!zoneCache.has(k)) {
      const p = http(`/api/zones/${encodeURIComponent(code)}`)
        .then(normalizeZone)
        .catch((e) => {
          zoneCache.delete(k); // don't keep failures
          if (e.status === 404) return null;
          throw e;
        });
      zoneCache.set(k, p);
    }
    return zoneCache.get(k);
  }
  await delay(120);
  const z = DEMO_ZONES.find((x) => x.code_zone === Number(code));
  return z ? clone(z) : null;
}

// POST /api/zones/compare accepts 6 ids per request (backend/app_frontend.py).
// The interface has no limit: larger comparisons are sent in batches and merged.
const COMPARE_BATCH = 6;

export async function compareZones(ids) {
  if (DATA_MODE === 'live') {
    const batches = [];
    for (let i = 0; i < ids.length; i += COMPARE_BATCH) batches.push(ids.slice(i, i + COMPARE_BATCH));
    const results = await Promise.all(batches.map((b) => http('/api/zones/compare', { method: 'POST', body: { ids: b } })));
    const zones = results.flatMap((r) => r.zones || []).map(normalizeZone);
    const notFound = results.flatMap((r) => r.not_found || []);
    return { source: 'data/afi.db', compared_count: zones.length, zones, not_found: notFound };
  }
  await delay(200);
  const zones = clone(DEMO_ZONES.filter((z) => ids.includes(z.code_zone)));
  return { source: 'demo', compared_count: zones.length, zones, not_found: ids.filter((i) => !zones.some((z) => z.code_zone === i)) };
}

async function mockSearch(filters) {
  await delay(300);
  const { governorate, zoneName, minSurface, maxSurface, maxPrice, devRegOnly, enchereOnly, nearType, maxDistance } = filters;
  let zones = clone(DEMO_ZONES);
  if (governorate) zones = zones.filter((z) => z.governorate_fr === governorate);
  if (zoneName) zones = zones.filter((z) => z.zone_name_fr.toLowerCase().includes(zoneName.toLowerCase()));
  if (maxPrice) zones = zones.filter((z) => z.prix_m2_dt != null && z.prix_m2_dt <= Number(maxPrice));
  if (devRegOnly) zones = zones.filter((z) => z.zone_devReg === 1);
  zones = zones.map((z) => {
    let lots = z.lots.filter((l) => (enchereOnly ? l.lot_status === 'enchere' : true));
    if (minSurface) lots = lots.filter((l) => l.surface_m2 >= Number(minSurface));
    if (maxSurface) lots = lots.filter((l) => l.surface_m2 <= Number(maxSurface));
    let regroupement_lots = null;
    if (minSurface && !lots.length) {
      const sorted = [...z.lots].sort((a, b) => b.surface_m2 - a.surface_m2);
      const picked = [];
      let acc = 0;
      for (const l of sorted) {
        picked.push(l);
        acc += l.surface_m2;
        if (acc >= Number(minSurface)) break;
      }
      if (acc >= Number(minSurface) && picked.length >= 2) {
        regroupement_lots = { possible: true, requested_surface_m2: Number(minSurface), combined_surface_m2: acc, lots_count: picked.length, lots: picked };
      }
    }
    return { ...z, matching_lots: lots, matching_lots_count: lots.length, regroupement_lots };
  });
  if (minSurface || maxSurface || enchereOnly) zones = zones.filter((z) => z.matching_lots_count > 0 || z.regroupement_lots);
  if (nearType) {
    zones = zones
      .map((z) => {
        const c = z.commodities.filter((x) => x.type === nearType && x.distance != null).sort((a, b) => a.distance - b.distance)[0];
        return { ...z, _nearest: c || null };
      })
      .filter((z) => z._nearest && (!maxDistance || z._nearest.distance <= Number(maxDistance)))
      .sort((a, b) => a._nearest.distance - b._nearest.distance);
  }
  return { source: 'demo', total_zones_matched: zones.length, zones };
}

// ---------- AFI staff area (learning, sources) — X-AFI-Admin-Token ----------
export async function getAudit() {
  if (DATA_MODE === 'live') return http('/api/learning/audit', { admin: true });
  await delay(200);
  return clone(DEMO_AUDIT);
}
export async function rollback(auditId) {
  if (DATA_MODE === 'live') return http(`/api/learning/${auditId}/rollback`, { method: 'POST', admin: true });
  await delay(300);
  return { ok: true, audit_id: auditId };
}
export async function runLearning() {
  if (DATA_MODE === 'live') return http('/api/learning/run', { method: 'POST', body: {}, admin: true });
  await delay(800);
  return { processed: 4, published: 1, rejected: 3, results: [] };
}
export async function getUnrecognized() {
  if (DATA_MODE === 'live') return http('/api/learning/unrecognized', { admin: true, query: { limit: 30 } });
  await delay(200);
  return clone(DEMO_UNRECOGNIZED);
}
export async function getSources() {
  if (DATA_MODE === 'live') return http('/api/sources');
  await delay(200);
  return clone(DEMO_SOURCES);
}
export async function refreshSource(id) {
  if (DATA_MODE === 'live') return http(`/api/sources/${id}/refresh`, { method: 'POST', admin: true });
  await delay(900);
  return { id, status: 'ok', last_fetched_at: new Date().toISOString() };
}
export async function addSource({ name, url, acronym }) {
  if (DATA_MODE === 'live') return http('/api/sources', { method: 'POST', body: { name, url, acronym: acronym || null, fetch_now: true }, admin: true });
  await delay(600);
  return { id: Date.now(), name, url, acronym, status: 'pending' };
}
/** Cheap check that the token is accepted (used by the staff login form). */
export async function checkAdmin() {
  if (DATA_MODE !== 'live') return true;
  await http('/api/learning/unrecognized', { admin: true, query: { limit: 1 } });
  return true;
}
