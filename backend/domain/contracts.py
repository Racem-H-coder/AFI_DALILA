"""Small Shared Typed Domain Contracts for Dalila (AFI).

Provides four lightweight, serializable contracts with clear ownership:
  1. InputAnalysis — immutable raw input, provenance, protected spans, quantities, pragmatics, entities, conflicts
  2. SessionState  — user-confirmed slots with turn/source provenance, selected/compared IDs, TTL & revision
  3. Decision      — deterministic intent, canonical activity verdict, evidence refs, tool outputs
  4. ReplyPlan     — single verified plan driving display prose, structured cards, tags, citations, PDF inputs & speech
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional
import threading

ActivityVerdict = Literal["prohibited", "conditional", "permitted", "needs_verification"]
InputProvenance = Literal["typed", "asr"]


@dataclass
class InputAnalysis:
    original_text: str
    clean_text: str
    effective_slot_text: str
    provenance: InputProvenance = "typed"
    lang: str = "fr"
    script: str = "latin"
    rtl: bool = False
    protected_spans: list[dict[str, Any]] = field(default_factory=list)
    quantities: dict[str, Any] = field(default_factory=dict)
    pragmatics: dict[str, Any] = field(default_factory=dict)
    governorates: list[str] = field(default_factory=list)
    excluded_governorate: Optional[str] = None
    zone_name: Optional[str] = None
    zone_code: Optional[int] = None
    sector: Optional[str] = None
    negated_activities: list[str] = field(default_factory=list)
    near_commodity: Optional[str] = None
    surface_m2: Optional[float] = None
    total_budget_dt: Optional[float] = None
    max_price_m2_dt: Optional[float] = None
    wants_cheapest: bool = False
    wants_dev_reg: bool = False
    wants_enchere: bool = False
    wants_activity: bool = False
    has_unspecified_location: bool = False
    unresolved_conflicts: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "original_text": self.original_text,
            "clean_text": self.clean_text,
            "effective_slot_text": self.effective_slot_text,
            "provenance": self.provenance,
            "lang": self.lang,
            "script": self.script,
            "rtl": self.rtl,
            "protected_spans": self.protected_spans,
            "quantities": self.quantities,
            "pragmatics": self.pragmatics,
            "governorates": self.governorates,
            "excluded_governorate": self.excluded_governorate,
            "zone_name": self.zone_name,
            "zone_code": self.zone_code,
            "sector": self.sector,
            "negated_activities": self.negated_activities,
            "near_commodity": self.near_commodity,
            "surface_m2": self.surface_m2,
            "total_budget_dt": self.total_budget_dt,
            "max_price_m2_dt": self.max_price_m2_dt,
            "wants_cheapest": self.wants_cheapest,
            "wants_dev_reg": self.wants_dev_reg,
            "wants_enchere": self.wants_enchere,
            "wants_activity": self.wants_activity,
            "has_unspecified_location": self.has_unspecified_location,
            "unresolved_conflicts": self.unresolved_conflicts,
        }


@dataclass
class ConfirmedSlots:
    """User-confirmed requirements ONLY. Assistant-offered parcel areas NEVER populate this."""

    governorate: Optional[str] = None
    zone_name: Optional[str] = None
    zone_code: Optional[int] = None
    surface_m2: Optional[float] = None
    sector: Optional[str] = None
    total_budget_dt: Optional[float] = None
    max_price_m2_dt: Optional[float] = None
    near_commodity: Optional[str] = None
    excluded_governorates: list[str] = field(default_factory=list)
    wants_dev_reg: bool = False
    preferred_lang: Optional[str] = None
    preferred_script: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "governorate": self.governorate,
            "zone_name": self.zone_name,
            "zone_code": self.zone_code,
            "surface_m2": self.surface_m2,
            "sector": self.sector,
            "total_budget_dt": self.total_budget_dt,
            "max_price_m2_dt": self.max_price_m2_dt,
            "near_commodity": self.near_commodity,
            "excluded_governorates": list(self.excluded_governorates),
            "wants_dev_reg": self.wants_dev_reg,
            "preferred_lang": self.preferred_lang,
            "preferred_script": self.preferred_script,
        }


@dataclass
class SessionState:
    session_id: str
    revision: int = 0
    created_at_ts: float = 0.0
    updated_at_ts: float = 0.0
    expires_at_ts: float = 0.0
    confirmed_slots: ConfirmedSlots = field(default_factory=ConfirmedSlots)
    slot_sources: dict[str, str] = field(default_factory=dict)
    selected_zone_codes: list[int] = field(default_factory=list)
    compared_zone_codes: list[int] = field(default_factory=list)
    pending_followup_action: Optional[str] = None
    investor_profile: dict[str, Any] = field(default_factory=dict)
    recent_responses: dict[str, Any] = field(default_factory=dict, repr=False)
    turn_lock: Any = field(default_factory=threading.RLock, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "revision": self.revision,
            "confirmed_slots": self.confirmed_slots.to_dict(),
            "slot_sources": dict(self.slot_sources),
            "selected_zone_codes": list(self.selected_zone_codes),
            "compared_zone_codes": list(self.compared_zone_codes),
            "pending_followup_action": self.pending_followup_action,
            "investor_profile": dict(self.investor_profile),
        }


@dataclass
class EvidenceRef:
    title: str
    url: str
    article: Optional[str] = None
    page: Optional[int] = None
    source_kind: str = "official"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"title": self.title, "url": self.url}
        if self.article:
            out["article"] = self.article
        if self.page is not None:
            out["page"] = self.page
        return out


@dataclass
class Decision:
    action: str
    activity_verdict: Optional[ActivityVerdict] = None
    zones: list[dict[str, Any]] = field(default_factory=list)
    lots: list[dict[str, Any]] = field(default_factory=list)
    comparison: Optional[dict[str, Any]] = None
    cost_estimate: Optional[dict[str, Any]] = None
    service_res: Optional[dict[str, Any]] = None
    activity_check: Optional[dict[str, Any]] = None
    knowledge_res: Optional[dict[str, Any]] = None
    afi_stats: Optional[dict[str, Any]] = None
    evidence_refs: list[EvidenceRef] = field(default_factory=list)
    required_clarification: Optional[str] = None
    extra_note: Optional[str] = None


@dataclass
class ReplyPlan:
    action: str
    lang: str
    script: str
    rtl: bool
    rendered_message: str
    structured_cards: dict[str, Any] = field(default_factory=dict)
    choices: list[str] = field(default_factory=list)
    interactive_tags: list[str] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    pdf_inputs: dict[str, Any] = field(default_factory=dict)
    spoken_plan: str = ""

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "lang": self.lang,
            "script": self.script,
            "rtl": self.rtl,
            "choices": list(self.choices),
            "interactive_tags": list(self.interactive_tags),
            "citations": list(self.citations),
            "pdf_inputs": dict(self.pdf_inputs),
            "spoken_plan": self.spoken_plan,
        }
