"""Business-only client insights, isolated from the authoritative AFI inventory.

Scores qualify opportunities; they are NOT conversion probabilities or profit forecasts.
No raw conversations, audio, names, contacts, or demographic traits are stored here.
"""
from __future__ import annotations

from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import math
from pathlib import Path
import sqlite3
import threading
from typing import Any
import uuid

from backend.config import settings

logger = logging.getLogger(__name__)
SCORE_VERSION = 'qualification-v1'
_ENUMS = {
    'market': {'local', 'export', 'both'},
    'project_stage': {'exploring', 'planning', 'ready_to_buy'},
    'objection': {'price', 'financing'},
    'decision_role': {'decision_maker'},
}

def qualification(profile: dict[str, Any]) -> dict[str, Any]:
    """Completeness/readiness only: no language, nationality, wealth or region preference weighting."""
    rules = [
        ('activity_defined', bool(profile.get('sector')), 20),
        ('location_defined', bool(profile.get('governorate') or profile.get('zone_code')), 15),
        ('area_defined', profile.get('surface_m2') is not None, 15),
        ('budget_defined', profile.get('total_budget_dt') is not None, 10),
        ('market_defined', profile.get('market') is not None, 10),
        ('timeline_defined', profile.get('timeline_months') is not None, 10),
        ('near_term_start', profile.get('timeline_months') is not None and profile['timeline_months'] <= 3, 10),
        ('explicit_purchase_intent', profile.get('project_stage') == 'ready_to_buy', 10),
    ]
    reasons = [{'criterion': name, 'points': points} for name, present, points in rules if present]
    score = sum(r['points'] for r in reasons)
    qualified = score >= 70 and bool(profile.get('sector')) and bool(profile.get('governorate') or profile.get('zone_code'))
    return {'score': score, 'version': SCORE_VERSION, 'kind': 'qualification_heuristic', 'stage': 'qualified' if qualified else 'discovery', 'reasons': reasons, 'predicted_probability': None, 'predicted_profit_dt': None}

def _number(value: Any, maximum: float = 1e12) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) and 0 < number <= maximum else None
    except (ValueError, TypeError):
        return None

def business_snapshot(state: Any) -> dict[str, Any]:
    slots = state.confirmed_slots
    data: dict[str, Any] = {}
    # Only canonical governorates, not arbitrary client-supplied free text.
    from backend.db.queries import GOVERNORATES
    canonical_govs = {str(v['fr']) for v in GOVERNORATES.values()}
    if slots.governorate in canonical_govs:
        data['governorate'] = slots.governorate
    if slots.zone_code and _number(slots.zone_code, 1e9):
        data['zone_code'] = int(slots.zone_code)
    # Sector originates from the bounded domain extractor, never a raw utterance.
    if slots.sector and re_safe_sector(slots.sector):
        data['sector'] = slots.sector
    for field in ('surface_m2', 'total_budget_dt', 'max_price_m2_dt'):
        val = _number(getattr(slots, field, None))
        if val is not None:
            data[field] = val
    prof = getattr(state, 'investor_profile', {}) or {}
    for field, values in _ENUMS.items():
        if prof.get(field) in values:
            data[field] = prof[field]
    if _number(prof.get('timeline_months'), 60):
        data['timeline_months'] = int(prof['timeline_months'])
    return data

def re_safe_sector(value: str) -> bool:
    return value.casefold() in {'agroalimentaire', 'textile', 'logistique', 'logistics', 'plasturgie', 'mécanique', 'mecanique', 'électronique', 'electronique', 'pharmaceutique', 'solaire', 'recyclage', 'huilerie', 'cuir', 'chimique', 'chimie', 'alimentaire', 'industrie', 'conserverie', 'stockage', 'mechanical', 'electronics', 'food', 'pharma'}

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')

class ClientInsights:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._init_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._initialized = False
        self.write_failures = 0

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), timeout=0.2)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        if not self._initialized:
            with self._init_lock:
                if not self._initialized:
                    conn.execute('PRAGMA journal_mode=WAL')
                    conn.executescript('''
                    CREATE TABLE IF NOT EXISTS clients (
                        client_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                        profile_json TEXT NOT NULL, provenance_json TEXT NOT NULL, score INTEGER NOT NULL,
                        stage TEXT NOT NULL, outcome TEXT NOT NULL DEFAULT 'open', revenue_dt REAL,
                        cost_dt REAL, outcome_at TEXT
                    );
                    CREATE TABLE IF NOT EXISTS turns (
                        event_id TEXT PRIMARY KEY, client_id TEXT NOT NULL REFERENCES clients(client_id) ON DELETE CASCADE,
                        created_at TEXT NOT NULL, action TEXT NOT NULL, lang TEXT NOT NULL, provenance TEXT NOT NULL,
                        latency_ms REAL NOT NULL, provider TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS clients_rank ON clients(score DESC, updated_at DESC);
                    CREATE INDEX IF NOT EXISTS clients_time ON clients(updated_at);
                    CREATE INDEX IF NOT EXISTS turns_client ON turns(client_id, created_at);
                    CREATE INDEX IF NOT EXISTS turns_time ON turns(created_at);
                    CREATE TABLE IF NOT EXISTS observations (
                        id INTEGER PRIMARY KEY, client_id TEXT NOT NULL REFERENCES clients(client_id) ON DELETE CASCADE,
                        event_id TEXT NOT NULL, field TEXT NOT NULL, value_json TEXT NOT NULL,
                        source TEXT NOT NULL, created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS observations_client ON observations(client_id, id);
                    CREATE TABLE IF NOT EXISTS outcome_audit (
                        id INTEGER PRIMARY KEY, client_id TEXT NOT NULL REFERENCES clients(client_id) ON DELETE CASCADE,
                        created_at TEXT NOT NULL, previous_json TEXT NOT NULL, current_json TEXT NOT NULL,
                        source TEXT NOT NULL DEFAULT 'authenticated_staff'
                    );
                    PRAGMA user_version=1;
                    ''')
                    conn.commit()
                    self._initialized = True
        return conn

    def record(self, session_id: str, event_id: str, state: Any, analysis: dict[str, Any], response: dict[str, Any]) -> bool:
        cid = 'c_' + hashlib.sha256(session_id.encode()).hexdigest()[:32]
        eid = hashlib.sha256((session_id + ':' + event_id).encode()).hexdigest()
        now = _now()
        snapshot = business_snapshot(state)
        try:
            with self._write_lock, closing(self._connect()) as conn, conn:
                conn.execute('BEGIN IMMEDIATE')
                if conn.execute('SELECT 1 FROM turns WHERE event_id=?', (eid,)).fetchone():
                    return True
                previous = conn.execute('SELECT profile_json, provenance_json FROM clients WHERE client_id=?', (cid,)).fetchone()
                old_profile = json.loads(previous['profile_json']) if previous else {}
                provenance = json.loads(previous['provenance_json']) if previous else {}
                score = qualification(snapshot)
                conn.execute('''INSERT INTO clients(client_id,created_at,updated_at,profile_json,provenance_json,score,stage)
                    VALUES (?,?,?,?,?,?,?) ON CONFLICT(client_id) DO UPDATE SET updated_at=excluded.updated_at,
                    profile_json=excluded.profile_json,score=excluded.score,stage=excluded.stage''',
                    (cid, now, now, json.dumps(snapshot, ensure_ascii=False), '{}', score['score'], score['stage']))
                for field in sorted(set(snapshot) | set(old_profile)):
                    value = snapshot.get(field)
                    if old_profile.get(field) == value:
                        continue
                    explicit = (analysis.get(field) == value or (field == 'governorate' and analysis.get('governorates') == [value])) and value is not None
                    if field in (analysis.get('pragmatics') or {}).get('context_inherited_fields', []):
                        explicit = False
                    source = 'user_stated' if explicit else ('user_stated_business_signal' if field in _ENUMS or field == 'timeline_months' else 'conversation_context')
                    if analysis.get('provenance') == 'asr' and explicit:
                        source = 'reviewed_voice' if response.get('voice_reviewed') else 'asr_extracted'
                    provenance[field] = {'event_id': eid, 'source': source, 'created_at': now}
                    conn.execute('INSERT INTO observations(client_id,event_id,field,value_json,source,created_at) VALUES (?,?,?,?,?,?)', (cid, eid, field, json.dumps(value, ensure_ascii=False), source, now))
                conn.execute('UPDATE clients SET provenance_json=? WHERE client_id=?', (json.dumps(provenance), cid))
                conn.execute('INSERT INTO turns VALUES (?,?,?,?,?,?,?,?)', (eid, cid, now, str(response.get('action', 'unknown'))[:60], str(response.get('detected_lang', 'und'))[:12], str(analysis.get('provenance', 'typed'))[:12], max(0, float(response.get('latency_ms', 0))), str(response.get('provider', 'unknown'))[:80]))
            return True
        except (sqlite3.Error, OSError, ValueError, TypeError):
            self.write_failures += 1
            logger.warning('Client insights write failed; qualification data was not recorded')
            return False

    def clients(self, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        with closing(self._connect()) as conn:
            total = conn.execute('SELECT COUNT(*) FROM clients').fetchone()[0]
            rows = conn.execute('SELECT * FROM clients ORDER BY score DESC, updated_at DESC LIMIT ? OFFSET ?', (limit, offset)).fetchall()
        return {'total': total, 'limit': limit, 'offset': offset, 'items': [self._client(row) for row in rows]}

    @staticmethod
    def _client(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data['profile'] = json.loads(data.pop('profile_json'))
        data['provenance'] = json.loads(data.pop('provenance_json'))
        data['qualification'] = qualification(data['profile'])
        data['profit_dt'] = data['revenue_dt'] - data['cost_dt'] if data['revenue_dt'] is not None and data['cost_dt'] is not None else None
        return data

    def detail(self, client_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT * FROM clients WHERE client_id=?', (client_id,)).fetchone()
            if not row:
                return None
            data = self._client(row)
            data['observations'] = [dict(r) for r in conn.execute('SELECT event_id,field,value_json,source,created_at FROM observations WHERE client_id=? ORDER BY id DESC LIMIT 200', (client_id,))]
            data['outcome_audit'] = [dict(r) for r in conn.execute('SELECT created_at,previous_json,current_json,source FROM outcome_audit WHERE client_id=? ORDER BY id DESC LIMIT 100', (client_id,))]
            return data

    def set_outcome(self, client_id: str, outcome: str, revenue_dt: float | None, cost_dt: float | None) -> dict[str, Any] | None:
        if outcome not in ('open', 'won', 'lost') or any(v is not None and (isinstance(v, bool) or not math.isfinite(v) or v < 0 or v > 1e12) for v in (revenue_dt, cost_dt)):
            raise ValueError('Invalid outcome or monetary value')
        if outcome != 'won' and (revenue_dt is not None or cost_dt is not None):
            raise ValueError('Revenue and costs require a recorded won outcome')
        with closing(self._connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            old = conn.execute('SELECT outcome,revenue_dt,cost_dt,outcome_at FROM clients WHERE client_id=?', (client_id,)).fetchone()
            if not old:
                return None
            now = _now()
            current = {'outcome': outcome, 'revenue_dt': revenue_dt, 'cost_dt': cost_dt}
            conn.execute('UPDATE clients SET outcome=?,revenue_dt=?,cost_dt=?,outcome_at=? WHERE client_id=?', (outcome, revenue_dt, cost_dt, now, client_id))
            conn.execute('INSERT INTO outcome_audit(client_id,created_at,previous_json,current_json) VALUES (?,?,?,?)', (client_id, now, json.dumps(dict(old)), json.dumps(current)))
        return self.detail(client_id)

    def delete(self, client_id: str) -> bool:
        with closing(self._connect()) as conn, conn:
            return conn.execute('DELETE FROM clients WHERE client_id=?', (client_id,)).rowcount > 0

    def summary(self, days: int = 30) -> dict[str, Any]:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec='milliseconds')
        with closing(self._connect()) as conn:
            rows = conn.execute('SELECT * FROM clients WHERE updated_at>=?', (cutoff,)).fetchall()
            events = conn.execute('SELECT action,lang,latency_ms,provider FROM turns WHERE created_at>=?', (cutoff,)).fetchall()
        clients = [self._client(r) for r in rows]
        def buckets(field):
            return [{'label': k, 'count': v} for k, v in Counter(str(c['profile'].get(field, 'unknown')) for c in clients).most_common()]
        language_counts = Counter(e['lang'] for e in events)
        latencies = sorted(e['latency_ms'] for e in events)
        won = [c for c in clients if c['outcome'] == 'won']
        profits = [c['profit_dt'] for c in won if c['profit_dt'] is not None]
        bands = Counter('unknown' if c['profile'].get('total_budget_dt') is None else '<100k DT' if c['profile']['total_budget_dt'] < 100000 else '100k–500k DT' if c['profile']['total_budget_dt'] < 500000 else '500k–1m DT' if c['profile']['total_budget_dt'] < 1000000 else '≥1m DT' for c in clients)
        return {
            'window_days': days, 'cohort': 'sessions active during the window; sessions are not verified unique people',
            'clients': len(clients), 'turns': len(events), 'qualified': sum(c['stage'] == 'qualified' for c in clients),
            'recorded_revenue_dt': sum(c['revenue_dt'] for c in won if c['revenue_dt'] is not None),
            'recorded_profit_dt': sum(profits) if profits else None,
            'won_with_revenue': sum(c['revenue_dt'] is not None for c in won), 'won_with_costs': len(profits),
            'by_sector': buckets('sector'), 'by_governorate': buckets('governorate'), 'by_market': buckets('market'),
            'by_stage': [{'label': k, 'count': v} for k,v in Counter(c['stage'] for c in clients).items()],
            'by_outcome': [{'label': k, 'count': v} for k,v in Counter(c['outcome'] for c in clients).items()],
            'by_budget': [{'label': k, 'count': v} for k,v in bands.items()],
            'by_language': [{'label': k, 'count': v} for k,v in language_counts.items()],
            'latency_ms': {'p50': latencies[len(latencies)//2] if latencies else None, 'p95': latencies[min(len(latencies)-1, int(len(latencies)*.95))] if latencies else None},
            'qualification_model': {'version': SCORE_VERSION, 'kind': 'explainable_heuristic', 'target': 'qualified_sales_opportunities', 'trained': False, 'closed_outcomes': sum(c['outcome'] != 'open' for c in clients), 'note': 'Budget is declared interest, not revenue. Profit prediction requires verified outcomes and costs plus held-out evaluation.'},
            'storage_write_failures': self.write_failures,
        }

_STORES: dict[str, ClientInsights] = {}
_STORES_LOCK = threading.Lock()

def get_insights() -> ClientInsights:
    path = str(settings.analytics_db_file)
    with _STORES_LOCK:
        if path not in _STORES:
            _STORES[path] = ClientInsights(path)
        return _STORES[path]
