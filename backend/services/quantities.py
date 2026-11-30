"""Unified Exact Quantity Parser for Dalila (AFI).

Single authoritative parser shared by backend/services/derja.py and backend/services/agent.py.
Uses exact Decimal arithmetic and integer millimes (1 TND = 1,000 millimes) internally.

Distinguishes non-overlapping spans for:
  - duration      (e.g., "60 jours", "4 mois", "30 days") -> NEVER misread as price/budget
  - percentage    (e.g., "85%", "30 %")
  - unit_price_m2 (e.g., "32 DT/m²", "moins de 50 DT/m²", "a9al men 40 dt")
  - area_m2       (e.g., "2000m2", "2000 m²", "2 ha", "nos hektar", "٢٠٠٠ متر مربع")
  - total_budget  (e.g., "budget 500 DT", "2 millions de dinars", "1 milliard DT",
                         "50 melyoun", "2 malyar", "500 millimes", "150k DT")

Context & ambiguity policy:
  - Explicit dinars ("2 millions de dinars", "2 مليون دينار", "1 million DT", "1 milliard DT",
    "1 milliard de dinars", "1 مليار دينار") -> exact stated dinar amount.
  - Clear Tunisian millime idiom ("50 melyoun", "2 malyar", or bare "مليون"/"مليار"/"million"/"milliard"
    inside a clear Tunisian context) -> Tunisian millime convention (1 melyoun = 1,000 DT;
    1 malyar = 1,000,000 DT).
  - Bare ambiguous "million"/"milliard"/"مليون"/"مليار" WITHOUT explicit dinar AND WITHOUT clear
    Tunisian cues -> flagged with needs_confirmation=True and both candidate interpretations.
  - Ambiguous grouping separator ("50.000 DT" / "50,000 DT" with 3 trailing digits) -> flagged
    with needs_confirmation=True and both candidate interpretations (50 TND vs 50,000 TND).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

# Unicode Arabic-Indic (U+0660..0669) and Eastern Arabic-Indic (U+06F0..06F9) digits -> ASCII
_DIGIT_TRANSLATION = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# Strong Tunisian cues that disambiguate bare million/milliard/مليون/مليار as millimes
_TN_CONTEXT_RE = re.compile(
    r"(?:\b(?:3andi|3ndi|andi|n7eb|nheb|n7b|7achti|hachti|fama|famma|fammech|famechi|"
    r"9at3a|gat3a|ardh|bo93a|blasa|soum|flous|barcha|barsha|tounes|sfks|sfe9es|mghira|"
    r"kifech|9addeh|brabbi|y3aychek|nechri|nlawej|nfarkes|machrou3|ma3mel|sghir|kbir)\b|"
    r"(?:عندي|نحب|حاجتي|فما|فماش|برشا|قداش|سوم|فلوس|بلاصة|قطعة|بقعة|نلوج|نشري|مشروع صغير))",
    flags=re.I,
)

# 1. Duration (must be claimed BEFORE budget/unit_price so "60 jours" is never a 60 DT cap)
_DURATION_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(jours?|j\b|days?|mois|months?|ans?|years?|semaines?|weeks?|"
    r"يوم(?:اً|ا)?|أيام|ايام|شهر(?:اً|ا)?|أشهر|اشهر|سنة|سنوات)(?![A-Za-z0-9])",
    flags=re.I,
)

# 2. Percentage
_PERCENT_RE = re.compile(r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*%")

# 3. Unit price (DT/m²)
_UNIT_PRICE_EXPLICIT_RE = re.compile(
    r"(?:(?:max|maximum|moins\s+de|under|below|a9al\s+men|أقل\s+من|<=|<)\s*)?"
    r"(\d+(?:[.,]\d+)?)\s*(?:dt|tnd|dinars?(?:\s+tunisiens?)?|دينار(?:اً|ا)?)\s*"
    r"(?:/|par|per|للمتر|el\s+mitrou|l['’]?\s*m[²2])\s*"
    r"(?:m[²2]|m[eè]tres?\s*(?:au\s+)?carr[eé]s?|square\s*meters?|متر\s*مربع|م2)?",
    flags=re.I,
)

# Contextual unit price cap without /m² ("a9al men 40 dt", "moins de 50 DT", NOT followed by duration/area)
_UNIT_PRICE_CAP_RE = re.compile(
    r"(?:a9al\s+men|moins\s+de|under|below|أقل\s+من)\s*"
    r"(\d+(?:[.,]\d+)?)\s*(?:dt|tnd|dinars?|دينار)?\b(?!\s*(?:m[²2]|ha\b|hectar|jours?|days?|mois|months?|ans?|millions?|milliards?|melyoun|malyoun|malyar|melyar|k\b|مليون|مليار|يوم|أشهر|هكتار))",
    flags=re.I,
)

# 4. Area (half-hectare, hectares, m²)
_HALF_HECTARE_RE = re.compile(
    r"(?:demi[\-\s]hectare|half\s+(?:a\s+)?hectare|noss?\s+hektar|nous\s+hektar|نص\s*هكتار|نصف\s*هكتار)",
    flags=re.I,
)
_HECTARE_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(?:ha\b|hectares?|hektar|هكتار(?:ات)?)",
    flags=re.I,
)
_AREA_M2_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d(?:[\d\s\u00a0.,]*\d)?)\s*"
    r"(?:m2|m²|sqm|sq\.?\s*m|m[eè]tres?\s*(?:au\s+)?carr[eé]s?|square\s*met(?:er|re)s?|mitrou?(?:et)?|متر\s*مربع|م2|م²|m\b(?!\s*(?:de|dt|tnd|dinars?|illions?|illiards?|elyoun|alyoun|alyar)))",
    flags=re.I,
)

# 5. Money / Total budget patterns (ordered from most explicit to least explicit)
_EXPLICIT_MILLIARD_DINAR_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(?:milliards?|مليار(?:ات)?)\s*(?:(?:de\s+|d['’])?(?:dt|tnd|dinars?(?:\s+tunisiens?)?)|دينار(?:اً|ا)?)(?!\s*/\s*m)",
    flags=re.I,
)
_EXPLICIT_MILLION_DINAR_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(?:(?:millions?|مليون|ملايين)\s*(?:(?:de\s+|d['’])?(?:dt|tnd|dinars?(?:\s+tunisiens?)?)|دينار(?:اً|ا)?)|mdt\b)(?!\s*/\s*m)",
    flags=re.I,
)
# "300 ألف دينار", "300 mille dinars", "300 thousand dinars": explicit dinar unit, so never ambiguous.
_EXPLICIT_THOUSAND_DINAR_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(?:mille|thousand|alf|ألف|الف|آلاف|الاف)\s*(?:(?:de\s+|d['’])?(?:dt|tnd|dinars?(?:\s+tunisiens?)?)|دينار(?:اً|ا)?)(?!\s*/\s*m)",
    flags=re.I,
)
# Square feet: exact legal definition 1 ft² = 0.09290304 m² (a unit conversion, not an estimate).
_SQUARE_FEET_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d(?:[\d\s .,]*\d)?)\s*(?:square\s*(?:foot|feet)|sq\.?\s*f(?:ee)?t|ft²|ft2|pieds?\s+carr[ée]s?)\b",
    flags=re.I,
)
_EXPLICIT_MILLIMES_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(?:millimes?|millims?|مليم(?:ات)?)\b",
    flags=re.I,
)
_TN_MALYAR_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(?:melyar|malyar)(?!\s*(?:(?:de\s+)?(?:dt|tnd|dinars?)|دينار))\b",
    flags=re.I,
)
_TN_MELYOUN_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(?:melyoun|malyoun|milyoun|mlayen)(?!\s*(?:(?:de\s+)?(?:dt|tnd|dinars?)|دينار))\b",
    flags=re.I,
)
_BARE_MILLIARD_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(?:milliards?|مليار(?:ات)?)(?!\s*(?:(?:de\s+|d['’])?(?:dt|tnd|dinars?)|دينار))(?![A-Za-z])",
    flags=re.I,
)
_BARE_MILLION_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*(?:millions?|مليون|ملايين)(?!\s*(?:(?:de\s+|d['’])?(?:dt|tnd|dinars?)|دينار))(?![A-Za-z])",
    flags=re.I,
)
_K_DT_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*k\s*(?:dt|tnd|dinars?)\b(?!\s*/\s*m)",
    flags=re.I,
)
_EXPLICIT_DT_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d(?:[\d\s\u00a0.,]*\d)?)\s*(?:dt|tnd|dinars?(?:\s+tunisiens?)?|دينار(?:اً|ا)?)(?!\s*(?:/|par|per|للمتر)\s*m)(?![A-Za-z])",
    flags=re.I,
)


def normalize_digits(text: str) -> str:
    """Convert Arabic-Indic and Eastern Arabic-Indic digits to ASCII digits (length-preserving)."""
    return (text or "").translate(_DIGIT_TRANSLATION)


def _parse_number_token(raw_num: str) -> tuple[Optional[Decimal], bool, list[Decimal]]:
    """Parse a numeric token with spaces/dots/commas into exact Decimal.

    Returns (value, is_ambiguous_separator, alternatives).
    Flags e.g. '50.000' or '50,000' (1-3 digits, single dot/comma, exactly 3 digits) as ambiguous
    because in Tunisia TND has 3 decimal places (millimes) while '.'/',' can also be a thousands separator.
    """
    s = raw_num.strip().replace("\u00a0", " ")
    # Space-grouped thousands (e.g. "50 000" or "1 500 000") -> unambiguous
    if " " in s:
        compact = s.replace(" ", "").replace(",", ".")
        try:
            return Decimal(compact), False, []
        except InvalidOperation:
            return None, False, []

    # Multiple separators of the same kind (e.g., "1,000,000" or "1.000.000") -> thousands grouping
    if s.count(",") >= 2 and "." not in s:
        try:
            return Decimal(s.replace(",", "")), False, []
        except InvalidOperation:
            return None, False, []
    if s.count(".") >= 2 and "," not in s:
        try:
            return Decimal(s.replace(".", "")), False, []
        except InvalidOperation:
            return None, False, []

    # Mixed separators (e.g. "1,500.25" or "1.500,25") -> last separator is decimal
    if "," in s and "." in s:
        if s.rfind(".") > s.rfind(","):
            clean = s.replace(",", "")
        else:
            clean = s.replace(".", "").replace(",", ".")
        try:
            return Decimal(clean), False, []
        except InvalidOperation:
            return None, False, []

    # Single '.' or ',' followed by EXACTLY 3 digits (e.g., "50.000", "50,000", "1.500")
    m_amb = re.match(r"^(\d{1,3})([.,])(\d{3})$", s)
    if m_amb:
        left, _sep, right = m_amb.groups()
        as_decimal = Decimal(f"{left}.{right}")
        as_thousands = Decimal(f"{left}{right}")
        # "0.500" is unambiguously 0.500 (never 0500 thousands)
        if left == "0":
            return as_decimal, False, []
        return as_thousands, True, [as_thousands, as_decimal]

    # Regular decimal or integer
    try:
        return Decimal(s.replace(",", ".")), False, []
    except InvalidOperation:
        return None, False, []


@dataclass
class QuantityMatch:
    kind: str  # total_budget | unit_price_m2 | area_m2 | duration | percentage
    raw_text: str
    start: int
    end: int
    value: Decimal
    unit: str
    millimes: Optional[int] = None
    interpretation_mode: str = "exact"
    needs_confirmation: bool = False
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "raw_text": self.raw_text,
            "start": self.start,
            "end": self.end,
            "value": float(self.value),
            "value_exact": str(self.value),
            "unit": self.unit,
            "millimes": self.millimes,
            "interpretation_mode": self.interpretation_mode,
            "needs_confirmation": self.needs_confirmation,
            "alternatives": self.alternatives,
            "note": self.note,
        }


@dataclass
class QuantityParseResult:
    items: list[QuantityMatch] = field(default_factory=list)
    total_budget_dt: Optional[Decimal] = None
    total_budget_millimes: Optional[int] = None
    unit_price_m2_dt: Optional[Decimal] = None
    area_m2: Optional[Decimal] = None
    durations: list[QuantityMatch] = field(default_factory=list)
    percentages: list[QuantityMatch] = field(default_factory=list)
    needs_confirmation: bool = False
    ambiguities: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "items": [it.to_dict() for it in self.items],
            "total_budget_dt": float(self.total_budget_dt) if self.total_budget_dt is not None else None,
            "total_budget_millimes": self.total_budget_millimes,
            "unit_price_m2_dt": float(self.unit_price_m2_dt) if self.unit_price_m2_dt is not None else None,
            "area_m2": float(self.area_m2) if self.area_m2 is not None else None,
            "durations": [d.to_dict() for d in self.durations],
            "percentages": [p.to_dict() for p in self.percentages],
            "needs_confirmation": self.needs_confirmation,
            "ambiguities": self.ambiguities,
        }


def _overlaps(span: tuple[int, int], claimed: list[tuple[int, int]]) -> bool:
    s, e = span
    return any(not (e <= cs or s >= ce) for cs, ce in claimed)


def parse_quantities(
    text: str,
    *,
    is_tunisian_context: Optional[bool] = None,
    allow_bare_area_int: bool = False,
) -> QuantityParseResult:
    """Parse all domain quantities from text with non-overlapping spans and exact Decimal math."""
    raw = text or ""
    norm = normalize_digits(raw)
    result = QuantityParseResult()
    claimed: list[tuple[int, int]] = []

    tn_ctx = bool(_TN_CONTEXT_RE.search(norm)) if is_tunisian_context is None else bool(is_tunisian_context)

    # 0. Claim explicitly negated price/budget spans FIRST so "moch terrain b 500 DT/m²" or "pas à 500 DT/m²"
    #    is NEVER extracted as a positive max_price_m2_dt or total_budget_dt filter!
    _neg_qty_re = re.compile(
        r"(?:\b(?:moch|mouch|pas|non|not|sans|men\s+ghir)\b|موش|مش|ليس)\s+[^,.;!?؟\n]{0,35}?"
        r"\d(?:[\d\s\u00a0.,]*\d)?\s*(?:dt|tnd|dinars?|m[²2]|melyoun|malyoun|millions?|دينار|مليون)(?:\s*/\s*m[²2])?",
        flags=re.I,
    )
    for m_neg in _neg_qty_re.finditer(norm):
        claimed.append(m_neg.span())

    def _add(item: QuantityMatch) -> None:
        claimed.append((item.start, item.end))
        result.items.append(item)
        if item.needs_confirmation:
            result.needs_confirmation = True
            result.ambiguities.append(
                {
                    "kind": item.kind,
                    "raw_text": item.raw_text,
                    "interpretation_mode": item.interpretation_mode,
                    "value": float(item.value),
                    "unit": item.unit,
                    "alternatives": item.alternatives,
                    "note": item.note,
                }
            )

    # 1. Durations (claimed first so "60 jours" is never misread as 60 DT)
    for m in _DURATION_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        val, _, _ = _parse_number_token(m.group(1))
        if val is None:
            continue
        unit_raw = m.group(2).lower()
        if any(k in unit_raw for k in ("jour", "day", "يوم", "أيام", "ايام")) or unit_raw == "j":
            u_norm = "days"
        elif any(k in unit_raw for k in ("mois", "month", "شهر", "أشهر", "اشهر")):
            u_norm = "months"
        elif any(k in unit_raw for k in ("semaine", "week")):
            u_norm = "weeks"
        else:
            u_norm = "years"
        qm = QuantityMatch(
            kind="duration",
            raw_text=raw[m.start():m.end()],
            start=m.start(),
            end=m.end(),
            value=val,
            unit=u_norm,
        )
        _add(qm)
        result.durations.append(qm)

    # 2. Percentages
    for m in _PERCENT_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        val, _, _ = _parse_number_token(m.group(1))
        if val is None:
            continue
        qm = QuantityMatch(
            kind="percentage",
            raw_text=raw[m.start():m.end()],
            start=m.start(),
            end=m.end(),
            value=val,
            unit="%",
        )
        _add(qm)
        result.percentages.append(qm)

    # 3. Unit price (DT/m²)
    for m in _UNIT_PRICE_EXPLICIT_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        val, _, _ = _parse_number_token(m.group(1))
        if val is None or val <= 0:
            continue
        qm = QuantityMatch(
            kind="unit_price_m2",
            raw_text=raw[m.start():m.end()],
            start=m.start(),
            end=m.end(),
            value=val,
            unit="DT/m²",
            millimes=int((val * Decimal(1000)).to_integral_value()),
        )
        _add(qm)
        if result.unit_price_m2_dt is None:
            result.unit_price_m2_dt = val

    # 4. Area (half-hectare, hectares, m²)
    for m in _HALF_HECTARE_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        val = Decimal("5000")
        qm = QuantityMatch(
            kind="area_m2",
            raw_text=raw[m.start():m.end()],
            start=m.start(),
            end=m.end(),
            value=val,
            unit="m²",
            note="half_hectare_exact",
        )
        _add(qm)
        if result.area_m2 is None:
            result.area_m2 = val

    for m in _HECTARE_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        val, _, _ = _parse_number_token(m.group(1))
        if val is None or val <= 0:
            continue
        area = (val * Decimal("10000")).normalize()
        qm = QuantityMatch(
            kind="area_m2",
            raw_text=raw[m.start():m.end()],
            start=m.start(),
            end=m.end(),
            value=area,
            unit="m²",
            note="hectares_to_m2",
        )
        _add(qm)
        if result.area_m2 is None:
            result.area_m2 = area

    for m in _SQUARE_FEET_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        val, _, _ = _parse_number_token(m.group(1))
        if val is None or val <= 0:
            continue
        area = (val * Decimal("0.09290304")).quantize(Decimal("1"))
        qm = QuantityMatch(
            kind="area_m2",
            raw_text=raw[m.start():m.end()],
            start=m.start(),
            end=m.end(),
            value=area,
            unit="m²",
            note="square_feet_to_m2 (1 ft² = 0.09290304 m²)",
        )
        _add(qm)
        if result.area_m2 is None:
            result.area_m2 = area

    for m in _AREA_M2_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        val, is_amb, alts = _parse_number_token(m.group(1))
        if val is None or val < Decimal("50"):
            continue
        qm = QuantityMatch(
            kind="area_m2",
            raw_text=raw[m.start():m.end()],
            start=m.start(),
            end=m.end(),
            value=val,
            unit="m²",
            interpretation_mode="ambiguous_separator" if is_amb else "exact",
            needs_confirmation=is_amb,
            alternatives=[{"value": float(a), "unit": "m²"} for a in alts] if is_amb else [],
        )
        _add(qm)
        if result.area_m2 is None:
            result.area_m2 = val

    # 5. Total budget (explicit dinar milliards -> explicit dinar millions -> millimes -> TN malyar/melyoun -> bare ambiguous -> k DT -> explicit DT)
    def _record_budget(
        m: re.Match[str],
        val_dt: Decimal,
        mode: str,
        needs_conf: bool = False,
        alts: Optional[list[dict[str, Any]]] = None,
        note: str = "",
    ) -> None:
        millimes = int((val_dt * Decimal(1000)).to_integral_value())
        qm = QuantityMatch(
            kind="total_budget",
            raw_text=raw[m.start():m.end()],
            start=m.start(),
            end=m.end(),
            value=val_dt,
            unit="DT",
            millimes=millimes,
            interpretation_mode=mode,
            needs_confirmation=needs_conf,
            alternatives=alts or [],
            note=note,
        )
        _add(qm)
        if result.total_budget_dt is None:
            result.total_budget_dt = val_dt
            result.total_budget_millimes = millimes

    for m in _EXPLICIT_MILLIARD_DINAR_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, _, _ = _parse_number_token(m.group(1))
        if num is not None and num > 0:
            _record_budget(m, num * Decimal("1000000000"), "explicit_dinar")

    for m in _EXPLICIT_MILLION_DINAR_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, _, _ = _parse_number_token(m.group(1))
        if num is not None and num > 0:
            _record_budget(m, num * Decimal("1000000"), "explicit_dinar")

    for m in _EXPLICIT_THOUSAND_DINAR_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, _, _ = _parse_number_token(m.group(1))
        if num is not None and num > 0:
            _record_budget(m, num * Decimal("1000"), "explicit_dinar")

    for m in _EXPLICIT_MILLIMES_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, _, _ = _parse_number_token(m.group(1))
        if num is not None and num > 0:
            _record_budget(m, num / Decimal("1000"), "millimes")

    for m in _TN_MALYAR_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, _, _ = _parse_number_token(m.group(1))
        if num is not None and num > 0:
            _record_budget(m, num * Decimal("1000000"), "tunisian_millimes", note="1 malyar = 1,000,000 DT")

    for m in _TN_MELYOUN_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, _, _ = _parse_number_token(m.group(1))
        if num is not None and num > 0:
            _record_budget(m, num * Decimal("1000"), "tunisian_millimes", note="1 melyoun = 1,000 DT")

    for m in _BARE_MILLIARD_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, _, _ = _parse_number_token(m.group(1))
        if num is None or num <= 0:
            continue
        tn_val = num * Decimal("1000000")
        fr_val = num * Decimal("1000000000")
        if tn_ctx:
            _record_budget(m, tn_val, "tunisian_millimes", note="bare milliard in Tunisian context = 1,000,000 DT")
        else:
            _record_budget(
                m,
                tn_val,
                "ambiguous_unit",
                needs_conf=True,
                alts=[
                    {"value": float(tn_val), "unit": "DT", "label": "Tunisian millimes (1 milliard millimes = 1,000,000 DT)"},
                    {"value": float(fr_val), "unit": "DT", "label": "Dinars (1 milliard DT = 1,000,000,000 DT)"},
                ],
                note="Bare 'milliard' without currency unit; confirm millimes vs dinars.",
            )

    for m in _BARE_MILLION_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, _, _ = _parse_number_token(m.group(1))
        if num is None or num <= 0:
            continue
        tn_val = num * Decimal("1000")
        fr_val = num * Decimal("1000000")
        if tn_ctx:
            _record_budget(m, tn_val, "tunisian_millimes", note="bare million in Tunisian context = 1,000 DT")
        else:
            _record_budget(
                m,
                tn_val,
                "ambiguous_unit",
                needs_conf=True,
                alts=[
                    {"value": float(tn_val), "unit": "DT", "label": "Tunisian millimes (1 million millimes = 1,000 DT)"},
                    {"value": float(fr_val), "unit": "DT", "label": "Dinars (1 million DT = 1,000,000 DT)"},
                ],
                note="Bare 'million' without currency unit; confirm millimes vs dinars.",
            )

    for m in _K_DT_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, _, _ = _parse_number_token(m.group(1))
        if num is not None and num > 0:
            _record_budget(m, num * Decimal("1000"), "explicit_k_dt")

    # Contextual unit price cap ("moins de 40 DT", "a9al men 50") BEFORE generic DT budget
    # ONLY if NOT preceded by "budget" / "ميزانية"
    has_budget_word = bool(re.search(r"\b(?:budget|mizaniya|flous)\b|ميزاني", norm, flags=re.I))
    if not has_budget_word and result.unit_price_m2_dt is None:
        for m in _UNIT_PRICE_CAP_RE.finditer(norm):
            if _overlaps(m.span(), claimed):
                continue
            val, _, _ = _parse_number_token(m.group(1))
            if val is not None and Decimal("5") <= val <= Decimal("1000"):
                qm = QuantityMatch(
                    kind="unit_price_m2",
                    raw_text=raw[m.start():m.end()],
                    start=m.start(),
                    end=m.end(),
                    value=val,
                    unit="DT/m²",
                    millimes=int((val * Decimal(1000)).to_integral_value()),
                    note="contextual_price_cap",
                )
                _add(qm)
                result.unit_price_m2_dt = val
                break

    for m in _EXPLICIT_DT_RE.finditer(norm):
        if _overlaps(m.span(), claimed):
            continue
        num, is_amb, alts = _parse_number_token(m.group(1))
        if num is None or num <= 0:
            continue
        _record_budget(
            m,
            num,
            "ambiguous_separator" if is_amb else "explicit_dinar",
            needs_conf=is_amb,
            alts=[{"value": float(a), "unit": "DT"} for a in alts] if is_amb else [],
            note="Ambiguous grouping/decimal separator; confirm exact DT amount." if is_amb else "",
        )

    # Optional bare integer area fallback (only when caller confirms lot context & no area found yet)
    if allow_bare_area_int and result.area_m2 is None:
        for m in re.finditer(r"(?<![A-Za-z0-9])(\d{3,6})(?![A-Za-z0-9])", norm):
            if _overlaps(m.span(), claimed):
                continue
            val = Decimal(m.group(1))
            if Decimal("200") <= val <= Decimal("500000"):
                qm = QuantityMatch(
                    kind="area_m2",
                    raw_text=raw[m.start():m.end()],
                    start=m.start(),
                    end=m.end(),
                    value=val,
                    unit="m²",
                    note="bare_integer_lot_context",
                )
                _add(qm)
                result.area_m2 = val
                break

    return result
