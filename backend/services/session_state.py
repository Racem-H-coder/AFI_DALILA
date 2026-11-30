"""Structured Session State & Validated Slot Patching for Dalila (AFI).

Guarantees:
  - Bounded in-memory store with TTL expiry (default 30 min) and LRU eviction (max 500 sessions).
  - Latest explicit user correction wins for the changed fields while unchanged confirmed slots persist.
  - Assistant-offered parcel areas NEVER overwrite confirmed_slots.surface_m2.
  - Resolves ordinal references ("el oula" / "la première", "el thenya" / "la deuxième") against
    validated selected/compared zone codes in the session.
  - Builds grounded pdf_inputs directly from the single confirmed SessionState + Decision.
"""

from __future__ import annotations

import math
import re
import threading
import time
from typing import Any, Callable, Optional

from backend.domain.contracts import ConfirmedSlots, InputAnalysis, SessionState
from backend.services.discovery import restart_requested, tentative_location

SESSION_TTL_SECONDS = 1800.0  # 30 minutes
MAX_ACTIVE_SESSIONS = 500
ZONE_TAG_RE = re.compile(r"\[\[ZONE:(\d+):([^\]]+)\]\]")

_ORDINAL_FIRST_RE = re.compile(
    r"(?:\b(?:el\s+oula|l['’]?oula|la\s+premi[eè]re|le\s+premier|first\s+one|option\s*1|n°?\s*1)\b|الأولى|الاولى|الأول)",
    flags=re.I,
)
_ORDINAL_SECOND_RE = re.compile(
    r"(?:\b(?:el\s+thenya|eth-?thenya|la\s+deuxi[eè]me|le\s+deuxi[eè]me|second\s+one|option\s*2|n°?\s*2)\b|الثانية|الثاني)",
    flags=re.I,
)
_ORDINAL_THIRD_RE = re.compile(
    r"(?:\b(?:el\s+theltha|la\s+troisi[eè]me|le\s+troisi[eè]me|third\s+one|option\s*3|n°?\s*3)\b|الثالثة|الثالث)",
    flags=re.I,
)


def default_investor_profile() -> dict[str, Any]:
    """Strictly non-PII investor discovery profile stored on SessionState."""
    return {
        "home_location": None,
        "prefer_near_home": None,
        "export_oriented": None,
        "incentive_priority": None,
        "asked_questions": [],
        "pending_question": None,
        "declined_questions": [],
        "market": None,
        "timeline_months": None,
        "project_stage": None,
        "objection": None,
        "decision_role": None,
        "discovery_mode": False,
        "preferred_governorates": [],
    }


def ensure_investor_profile(state: SessionState) -> dict[str, Any]:
    """Ensure `state.investor_profile` exists with all 5 non-PII discovery keys."""
    prof = getattr(state, "investor_profile", None)
    if not isinstance(prof, dict):
        prof = default_investor_profile()
        setattr(state, "investor_profile", prof)
    else:
        for k, v in default_investor_profile().items():
            if k not in prof:
                prof[k] = list(v) if isinstance(v, list) else v
    return prof


def update_investor_profile(state: SessionState, patch: dict[str, Any]) -> dict[str, Any]:
    """Merge non-PII discovery signals into `state.investor_profile` without wiping prior fields."""
    prof = ensure_investor_profile(state)
    if patch.get("home_location"):
        prof["home_location"] = str(patch["home_location"])
    if patch.get("prefer_near_home") is not None:
        prof["prefer_near_home"] = bool(patch["prefer_near_home"])
    if patch.get("export_oriented") is not None:
        prof["export_oriented"] = bool(patch["export_oriented"])
    if patch.get("incentive_priority") is not None:
        prof["incentive_priority"] = bool(patch["incentive_priority"])
    for key in ('market', 'timeline_months', 'project_stage', 'objection', 'decision_role', 'open_regions'):
        if patch.get(key) is not None:
            prof[key] = patch[key]
    for qk in patch.get("asked_questions") or []:
        if qk and qk not in prof["asked_questions"]:
            prof["asked_questions"].append(str(qk))
    return prof


def profile_summary_line(state: SessionState) -> str:
    """Compact <= 35 token non-PII profile summary for LLM prompt grounding."""
    prof = ensure_investor_profile(state)
    slots = state.confirmed_slots
    parts: list[str] = []
    if prof.get("home_location"):
        parts.append(f"lives={prof['home_location']}")
    if prof.get("prefer_near_home") is not None:
        parts.append(f"near_home={'yes' if prof['prefer_near_home'] else 'no'}")
    if prof.get("export_oriented") is not None:
        parts.append(f"export={'yes' if prof['export_oriented'] else 'no'}")
    if prof.get("incentive_priority"):
        parts.append("incentives=priority")
    if slots.sector:
        parts.append(f"project={slots.sector}")
    if slots.surface_m2:
        parts.append(f"area={int(slots.surface_m2)}m2")
    if slots.total_budget_dt:
        parts.append(f"budget={int(slots.total_budget_dt)}DT")
    return " | ".join(parts)


class SessionStore:
    """Thread-safe, TTL-expiring, bounded session store."""

    def __init__(self, ttl_seconds: float = SESSION_TTL_SECONDS, max_sessions: int = MAX_ACTIVE_SESSIONS) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, SessionState] = {}
        self._ttl = ttl_seconds
        self._max_sessions = max_sessions

    def _evict_expired_locked(self, now: float) -> None:
        expired = [sid for sid, st in self._sessions.items() if st.expires_at_ts and st.expires_at_ts < now]
        for sid in expired:
            self._sessions.pop(sid, None)
        if len(self._sessions) > self._max_sessions:
            # Evict oldest updated sessions first
            by_age = sorted(self._sessions.items(), key=lambda kv: kv[1].updated_at_ts)
            for sid, _ in by_age[: len(self._sessions) - self._max_sessions]:
                self._sessions.pop(sid, None)

    def get_or_create(self, session_id: str) -> SessionState:
        now = time.time()
        with self._lock:
            self._evict_expired_locked(now)
            st = self._sessions.get(session_id)
            if st is None:
                st = SessionState(
                    session_id=session_id,
                    revision=0,
                    created_at_ts=now,
                    updated_at_ts=now,
                    expires_at_ts=now + self._ttl,
                )
                self._sessions[session_id] = st
            else:
                st.expires_at_ts = now + self._ttl
            ensure_investor_profile(st)
            return st

    def save(self, state: SessionState) -> None:
        now = time.time()
        with self._lock:
            state.revision += 1
            state.updated_at_ts = now
            state.expires_at_ts = now + self._ttl
            self._sessions[state.session_id] = state
            self._evict_expired_locked(now)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()

    def count(self) -> int:
        with self._lock:
            self._evict_expired_locked(time.time())
            return len(self._sessions)


_DEFAULT_STORE = SessionStore()


def get_session_store() -> SessionStore:
    return _DEFAULT_STORE


def reset_project(state: SessionState) -> None:
    """Forget business requirements and offered options after an explicit restart."""
    state.confirmed_slots = ConfirmedSlots()
    state.slot_sources.clear()
    state.selected_zone_codes.clear()
    state.compared_zone_codes.clear()
    state.pending_followup_action = None
    state.investor_profile = default_investor_profile()
    state.investor_profile['discovery_mode'] = True


def resolve_ordinal_zone(text: str, candidate_zone_codes: list[int]) -> Optional[int]:
    """Resolve 'el oula'/'la première', 'el thenya'/'la deuxième', 'el theltha' against actual session zones."""
    if not candidate_zone_codes:
        return None
    if _ORDINAL_FIRST_RE.search(text) and len(candidate_zone_codes) >= 1:
        return candidate_zone_codes[0]
    if _ORDINAL_SECOND_RE.search(text) and len(candidate_zone_codes) >= 2:
        return candidate_zone_codes[1]
    if _ORDINAL_THIRD_RE.search(text) and len(candidate_zone_codes) >= 3:
        return candidate_zone_codes[2]
    return None


def hydrate_session_from_history(
    state: SessionState,
    history: list[dict[str, Any]],
    contexte: dict[str, Any],
    *,
    extract_surface_fn: Callable[[str], Optional[float]],
    extract_gov_fn: Callable[[str], Optional[str]],
) -> dict[str, Any]:
    """Hydrate session context from stored SessionState, explicit contexte, and history.

    CRITICAL INVARIANT:
      - User requirements (surface_m2, governorate) are extracted STRICTLY from `role == "user"` turns
        or explicit `contexte` — NEVER from assistant messages (offered parcel cards)!
      - Zone IDs offered by assistant (`[[ZONE:id:name]]`) populate `selected_zone_codes` and
        `compared_zone_codes` only, never `confirmed_slots.surface_m2`.
    """
    slots = state.confirmed_slots

    # Explicit validated contexte overrides
    raw_ctx_surf = contexte.get("surface_m2") if contexte.get("surface_m2") is not None else contexte.get("surface")
    safe_ctx_surf: Optional[float] = None
    if raw_ctx_surf is not None:
        try:
            v = float(raw_ctx_surf)
            if math.isfinite(v) and v > 0:
                safe_ctx_surf = v
        except (TypeError, ValueError):
            safe_ctx_surf = None

    zone_codes = list(state.selected_zone_codes)
    compared_zones = list(state.compared_zone_codes)
    zone_name = contexte.get("zone_name") or slots.zone_name
    governorate = contexte.get("governorate") or slots.governorate
    surface = safe_ctx_surf if safe_ctx_surf is not None else slots.surface_m2
    sector = contexte.get("sector") or slots.sector

    if contexte.get("zone_id"):
        try:
            zid = int(contexte["zone_id"])
            if zid > 0 and zid not in zone_codes:
                zone_codes.insert(0, zid)
        except (TypeError, ValueError):
            pass

    # A frontend may send the whole transcript after the user starts another project.
    # Older user requirements must not reappear through hydration on the next turn.
    for index in range(len(history) - 1, -1, -1):
        turn = history[index]
        content = str(turn.get('content') or turn.get('message') or turn.get('text') or '')
        if str(turn.get('role') or '').lower().strip() == 'user' and restart_requested(content):
            history = history[index + 1:]
            break

    for turn in reversed(history):
        content = str(turn.get("content") or turn.get("message") or turn.get("text") or "")
        if not content:
            continue
        role = str(turn.get("role") or "").lower().strip()
        found_zones = ZONE_TAG_RE.findall(content)
        if found_zones:
            if not zone_codes:
                zone_codes = [int(z[0]) for z in found_zones]
                zone_name = zone_name or found_zones[0][1]
            for zc, _ in found_zones:
                if int(zc) not in compared_zones:
                    compared_zones.append(int(zc))

        # STRICT INVARIANT: Only user turns may hydrate user-requested surface or governorate!
        if role == "user":
            if surface is None:
                s = extract_surface_fn(content)
                if s is not None:
                    surface = s
            if governorate is None and not tentative_location(content):
                g = extract_gov_fn(content)
                if g is not None:
                    governorate = g

    return {
        "zone_codes": zone_codes,
        "compared_zones": compared_zones,
        "zone_name": zone_name,
        "governorate": governorate,
        "surface": surface,
        "sector": sector,
        "total_budget_dt": slots.total_budget_dt,
        "max_price_m2_dt": slots.max_price_m2_dt,
        "excluded_governorates": list(slots.excluded_governorates),
        "wants_dev_reg": bool(slots.wants_dev_reg),
        "near_commodity": slots.near_commodity,
        "pending_followup_action": state.pending_followup_action,
        "governorates": list(ensure_investor_profile(state).get('preferred_governorates') or []),
        "investor_profile": ensure_investor_profile(state),
    }


def apply_slot_patches(
    state: SessionState,
    analysis: InputAnalysis,
    *,
    persisted_zones: list[int],
    compared_zones: list[int],
    next_pending_action: Optional[str],
) -> SessionState:
    """Apply validated slot patches from the current user turn onto SessionState.

    - Latest explicit user value replaces only that slot; unchanged confirmed slots persist.
    - Explicit exclusions are appended without wiping unrelated slots.
    - Never reads assistant text into confirmed_slots.
    """
    slots = state.confirmed_slots
    rev_tag = f"user_turn_rev_{state.revision + 1}"

    if analysis.pragmatics.get('clear_industrial_sector'):
        slots.sector = None
        state.slot_sources.pop('sector', None)

    if analysis.pragmatics.get('clear_prior_region_for_zone') or analysis.pragmatics.get('clear_location_preference'):
        slots.governorate = None
        slots.zone_name = None
        slots.zone_code = None
        ensure_investor_profile(state)['preferred_governorates'] = []
        state.slot_sources.pop('governorate', None)

    if analysis.governorates and 'governorate' not in analysis.pragmatics.get('context_inherited_fields', []):
        # Alternatives are explicit, equally valid requirements, not a choice of the first.
        ensure_investor_profile(state)['preferred_governorates'] = list(analysis.governorates)
        slots.governorate = analysis.governorates[0] if len(analysis.governorates) == 1 else None
        state.slot_sources["governorate"] = rev_tag
        # If user explicitly switched governorate without specifying a zone, clear stale zone_name/code
        if not analysis.zone_name:
            slots.zone_name = None
            slots.zone_code = None

    if analysis.zone_name:
        slots.zone_name = analysis.zone_name
        slots.zone_code = analysis.zone_code
        state.slot_sources["zone_name"] = rev_tag

    if analysis.surface_m2 is not None:
        slots.surface_m2 = analysis.surface_m2
        state.slot_sources["surface_m2"] = rev_tag

    if analysis.sector:
        slots.sector = analysis.sector
        state.slot_sources["sector"] = rev_tag

    if analysis.total_budget_dt is not None:
        slots.total_budget_dt = analysis.total_budget_dt
        state.slot_sources["total_budget_dt"] = rev_tag

    if analysis.max_price_m2_dt is not None:
        slots.max_price_m2_dt = analysis.max_price_m2_dt
        state.slot_sources["max_price_m2_dt"] = rev_tag

    if analysis.near_commodity:
        slots.near_commodity = analysis.near_commodity
        state.slot_sources["near_commodity"] = rev_tag

    if analysis.excluded_governorate and analysis.excluded_governorate not in slots.excluded_governorates:
        slots.excluded_governorates.append(analysis.excluded_governorate)
        state.slot_sources["excluded_governorates"] = rev_tag
    if analysis.excluded_governorate:
        from backend.db.queries import REGION_GROUPS
        excluded = set(REGION_GROUPS.get(analysis.excluded_governorate, [analysis.excluded_governorate]))
        profile = ensure_investor_profile(state)
        profile['preferred_governorates'] = [g for g in profile.get('preferred_governorates', []) if g not in excluded]
        if slots.governorate in excluded:
            slots.governorate = None
            slots.zone_name = None
            slots.zone_code = None
            state.slot_sources.pop('governorate', None)
            state.slot_sources.pop('zone_name', None)

    if analysis.wants_dev_reg:
        slots.wants_dev_reg = True
        state.slot_sources["wants_dev_reg"] = rev_tag

    slots.preferred_lang = analysis.lang
    slots.preferred_script = analysis.script

    state.selected_zone_codes = list(persisted_zones)
    state.compared_zone_codes = list(compared_zones[-6:])
    state.pending_followup_action = next_pending_action
    return state


def build_pdf_inputs(state: SessionState, zones: list[dict[str, Any]]) -> dict[str, Any]:
    """Derive grounded PDF pre-dossier inputs strictly from confirmed SessionState + verified zones."""
    slots = state.confirmed_slots
    zone_codes = [int(z["code_zone"]) for z in zones[:4] if z.get("code_zone")] or list(state.selected_zone_codes[:4])
    return {
        "investor_project": slots.sector or "Projet industriel",
        "surface_m2": slots.surface_m2,
        "governorate": slots.governorate,
        "zone_codes": zone_codes,
    }
