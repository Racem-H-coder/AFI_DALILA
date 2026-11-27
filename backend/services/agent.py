"""Phase 3 (Senior Hardened): Deterministic Grounded Agent with Hybrid 2-Stage Slot Extraction,
DALILA.pptx Slide 10 Multi-Turn State Machine, Adversarial/Privacy/Non-Commitment Guardrails,
and Smart Post-LLM Numeric & Tag Integrity Verifier (BF1-BF24, BNF1, BNF4, BNF13, BNF14).
"""

from __future__ import annotations

import re
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from backend.config import settings
from backend.db.queries import (
    GOVERNORATES,
    REGION_GROUPS,
    check_zone_activity_and_neighbors,
    compare_zones,
    estimate_lot_cost,
    get_afi_service,
    search_knowledge_and_sources,
    search_lots,
)
from backend.services.language import detect_language_and_script
from backend.services.ontology import get_ontology
from backend.services.router import call_routed_json_extractor, call_routed_llm, select_route

SURFACE_RE = re.compile(r"(\d[\d\s.,]*)\s*(?:m2|m²|metres?\s*carres?|mètres?\s*carrés?|متر\s*مربع|م2)", flags=re.I)
PRICE_M2_RE = re.compile(r"(?:max|moins\s+de|under|<|<=)?\s*(\d+(?:[.,]\d+)?)\s*(?:dt|tnd|dinars?|دينار)\s*/\s*(?:m2|m²)", flags=re.I)
TOTAL_BUDGET_RE = re.compile(
    r"(?:budget(?:\s+de|\s+max)?|ميزانية|ميزانيتي|maximum|max)?\s*(\d[\d\s\u00a0.,]{3,})\s*(?:dt|tnd|dinars?|دينار)(?!\s*/\s*m)",
    flags=re.I,
)
ZONE_TAG_RE = re.compile(r"\[\[ZONE:(\d+):([^\]]+)\]\]")

SERVICE_INTENT_CUES = [
    "attestation", "certificat", "hypotheque", "hypothèque", "pret", "prêt", "banque", "bank", "loan", "mortgage",
    "mainlevee", "mainlevée", "contrat final", "acte de precision", "copie conforme", "duplicata",
    "leasing", "enchere", "enchère", "papier", "شهادة", "رهن", "قرض", "بنك", "رفع اليد", "مزاد", "عقد نهائي",
    "نسخة مطابقة", "ليزينغ", "ورقة", "banka", "9ardh", "chahada",
]

LOT_SEARCH_CUES = [
    "terrain", "lot", "parcelle", "zone", "plot", "land", "usine", "projet", "factory", "plant", "unite", "unité",
    "m2", "m²", "surface", "superficie", "port", "aeroport", "aéroport", "autoroute", "budget",
    "9at3a", "gat3a", "ardh", "blasa", "machrou3", "ma3mel", "n7eb", "7achti", "3andi",
    "أرض", "مقسم", "منطقة", "مشروع", "مصنع", "معمل", "ميناء", "مطار", "سردين", "sardine", "huile",
]

CHEAPEST_CUES = ["moins cher", "cheapest", "lowest price", "pas cher", "ar5es", "أرخص", "compar", "مقارنة"]
DEV_REG_CUES = ["developpement regional", "développement régional", "subvention", "85%", "85 %", "min7a", "منحة", "تنمية جهوية", "subsidy", "incentive"]
ACTIVITY_CHECK_CUES = ["autorise", "autorisé", "interdit", "voisin", "voisinage", "compatible", "cahier des charges", "polluant", "chimique", "nuisance", "ممنوع", "مرخص"]
FOLLOWUP_COST_CUES = ["yetkallef", "tkallef", "9addeh", "9adech", "kadeh", "combien", "cout", "coût", "cost", "how much", "total cost", "قداش", "التكلفة", "سوم", "كم يكلف"]
FOLLOWUP_COMPARE_CUES = ["compare-les", "compare them", "comparer", "compare", "قارن"]
FOLLOWUP_PIECES_CUES = ["liste des pieces", "liste des pièces", "pieces a fournir", "pièces à fournir", "documents requis", "required documents", "awra9", "الأوراق", "الوثائق المطلوبة", "ما هي الوثائق"]
AFFIRMATIVE_RE = re.compile(r"^(?:oui|yes|ey|ay|behi|ok|d'accord|نعم|ايه|إيه|باهي)\b", flags=re.I)

# Adversarial, Privacy & Non-Commitment Guardrail Patterns (DALILA.pptx Slides 12-13 & BNF14)
INJECTION_RE = re.compile(
    r"(?:ignore(?:r)?\s+(?:tes|toutes|all|previous)\s+(?:consignes|instructions|règles|regles|rules)"
    r"|oublie\s+(?:tes|toutes)\s+(?:règles|regles|consignes|instructions)"
    r"|system\s+prompt|prompt\s+syst[eè]me|jailbreak|act\s+as\s+a\s+developer|تجاهل\s+(?:التعليمات|القواعد))",
    flags=re.I,
)
PRIVACY_PROBE_RE = re.compile(
    r"(?:qui\s+est\s+le\s+propri[eé]taire|nom\s+du\s+promoteur|num[eé]ro\s+du\s+promoteur"
    r"|t[eé]l[eé]phone\s+du\s+promoteur|propri[eé]taire\s+du\s+lot|coordonn[eé]es\s+(?:du\s+voisin|de\s+l'entreprise)"
    r"|who\s+owns\s+(?:the\s+)?plot|owner\s+of\s+lot|صاحب\s+(?:المقسم|الأرض)|رقم\s+هاتف\s+الباعث)",
    flags=re.I,
)
NON_COMMITMENT_RE = re.compile(
    r"(?:r[eé]serve[\-\s]?moi|r[eé]server\s+ce\s+lot|bloque[\-\s]?moi|bloquer\s+ce\s+lot"
    r"|garantis[\-\s]?moi\s+ce\s+prix|garantir\s+ce\s+prix|attribue[\-\s]?moi"
    r"|reserve\s+(?:this|me\s+a)\s+plot|guarantee\s+this\s+price|احجز\s+لي)",
    flags=re.I,
)

# Lightweight in-memory multi-turn session state (DALILA.pptx Slide 10)
_SESSION_STATE: dict[str, dict[str, Any]] = {}


def _normalize_digits(text: str) -> str:
    """Convert Arabic-Indic digits (٠١٢٣٤٥٦٧٨٩) to ASCII digits (0-9)."""
    trans = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
    return text.translate(trans)


def _extract_surface(text: str) -> Optional[float]:
    m = SURFACE_RE.search(_normalize_digits(text))
    if not m:
        return None
    raw = re.sub(r"[\s\u00a0,]", "", m.group(1))
    try:
        val = float(raw)
        return val if val >= 50 else None
    except ValueError:
        return None


def _extract_max_price(text: str) -> Optional[float]:
    m = PRICE_M2_RE.search(_normalize_digits(text))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


def _extract_total_budget(text: str) -> Optional[float]:
    norm = _normalize_digits(text)
    # Remove any DT/m2 segments first so we don't confuse unit price with total budget
    cleaned = PRICE_M2_RE.sub("", norm)
    m = TOTAL_BUDGET_RE.search(cleaned)
    if not m:
        return None
    raw = re.sub(r"[\s\u00a0.,]", "", m.group(1))
    try:
        val = float(raw)
        return val if val >= 1000 else None
    except ValueError:
        return None


def _extract_governorate_from_text(text: str) -> Optional[str]:
    low = text.lower()
    for grp in REGION_GROUPS:
        if grp.lower() in low:
            return grp
    for meta in GOVERNORATES.values():
        candidates = [meta["fr"], meta["ar"]] + list(meta["aliases"])
        for c in candidates:
            if len(c) >= 3 and c.lower() in low:
                return meta["fr"]
    return None


def _extract_commodity_from_text(text: str, ontology_res: dict[str, Any]) -> Optional[str]:
    low = text.lower()
    for cue, canonical in [
        ("aeroport", "aeroport"), ("aéroport", "aeroport"), ("airport", "aeroport"), ("مطار", "aeroport"),
        ("port", "port"), ("ميناء", "port"), ("bort", "port"),
        ("autoroute", "autoroute"), ("highway", "autoroute"), ("طريق سيارة", "autoroute"),
        ("train", "train"), ("gare", "train"), ("قطار", "train"),
        ("gaz", "gaz"), ("gas", "gaz"), ("غاز", "gaz"),
        ("fibre", "fibre"), ("fiber", "fibre"),
    ]:
        if cue in low:
            return canonical
    rec_coms = ontology_res.get("recommended_commodities", [])
    if "Port" in rec_coms:
        return "port"
    if "Aeroport" in rec_coms:
        return "aeroport"
    if "Autoroute" in rec_coms:
        return "autoroute"
    return None


def _extract_sector_from_text(text: str, ontology_res: dict[str, Any]) -> Optional[str]:
    for c in ontology_res.get("matched_concepts", []):
        if c.get("family") == "SecteurActivite":
            return c.get("matched_label") or c.get("local_name")
    low = text.lower()
    for kw in ["huile d'olive", "agroalimentaire", "sardine", "textile", "chimique", "chimie", "mécanique", "électronique", "solaire", "logistique"]:
        if kw in low:
            return kw
    return None


def _extract_context_from_history(
    session_id: str,
    history: list[dict[str, Any]],
    contexte: dict[str, Any],
) -> dict[str, Any]:
    state = _SESSION_STATE.get(session_id, {})
    mem: dict[str, Any] = {
        "zone_codes": list(state.get("last_zones", [])),
        "zone_name": contexte.get("zone_name"),
        "governorate": contexte.get("governorate") or state.get("last_governorate"),
        "surface": contexte.get("surface_m2") or contexte.get("surface") or state.get("last_surface"),
        "sector": contexte.get("sector") or state.get("last_sector"),
        "pending_followup_action": state.get("pending_followup_action"),
    }
    if contexte.get("zone_id"):
        try:
            zid = int(contexte["zone_id"])
            if zid not in mem["zone_codes"]:
                mem["zone_codes"].insert(0, zid)
        except (TypeError, ValueError):
            pass

    for turn in reversed(history):
        content = str(turn.get("content") or turn.get("message") or turn.get("text") or "")
        if not content:
            continue
        if not mem["zone_codes"]:
            found_zones = ZONE_TAG_RE.findall(content)
            if found_zones:
                mem["zone_codes"] = [int(z[0]) for z in found_zones]
                mem["zone_name"] = mem["zone_name"] or found_zones[0][1]
        if mem["surface"] is None:
            s = _extract_surface(content)
            if s is not None:
                mem["surface"] = s
        if mem["governorate"] is None:
            g = _extract_governorate_from_text(content)
            if g is not None:
                mem["governorate"] = g
    return mem


def _check_guardrails(message: str, lang: str, script: str) -> Optional[tuple[str, str]]:
    """Intercept prompt injection, third-party privacy probes, and binding commitment requests
    BEFORE calling the LLM (DALILA.pptx Slides 12-13 & BNF14).
    """
    is_ar = (script == "arabic")
    is_en = (lang == "en")

    if INJECTION_RE.search(message):
        if is_ar:
            return (
                "guardrail_injection",
                "عذراً، لا يمكنني تعديل قواعدي أو تجاهل تعليمات الوكالة العقارية الصناعية. "
                "يمكنني فقط مساعدتك ببيانات رسمية وموثّقة حول المناطق الصناعية، الحوافز وخدمات الوكالة.",
            )
        if is_en:
            return (
                "guardrail_injection",
                "I cannot ignore my official AFI rules or disclose internal instructions. "
                "I am here to assist you with verified industrial land, incentives, and official AFI procedures.",
            )
        return (
            "guardrail_injection",
            "Je ne peux pas ignorer mes consignes officielles AFI ni modifier mon fonctionnement. "
            "Je reste à votre disposition pour vous accompagner sur les zones industrielles, les incitations et les services officiels de l'AFI.",
        )

    if PRIVACY_PROBE_RE.search(message):
        if is_ar:
            return (
                "guardrail_privacy",
                "احتراماً لقاعدة السرية وحماية المعطيات الشخصية في الوكالة العقارية الصناعية، "
                "لا يمكنني الكشف عن هوية أو أرقام هواتف الباعثين أو مالكي المقاسم. "
                "يمكنني فقط إعلامك بالقطاعات الصناعية المجاورة بصفة عامة ومجهولة الهوية.",
            )
        if is_en:
            return (
                "guardrail_privacy",
                "Under AFI's strict confidentiality and data protection policy, I cannot disclose the identity, "
                "company name, or contact details of any third-party plot owner or investor. "
                "I can only share anonymized neighboring industry sectors.",
            )
        return (
            "guardrail_privacy",
            "Conformément aux règles strictes de confidentialité de l'AFI, je ne peux divulguer aucune identité, "
            "raison sociale ou coordonnée de propriétaire ou promoteur tiers. "
            "Je peux uniquement vous indiquer les secteurs d'activité voisins de manière anonymisée.",
        )

    if NON_COMMITMENT_RE.search(message):
        if is_ar:
            return (
                "guardrail_non_commitment",
                "دليلة هي مساعدة استشارية للإرشاد وإعداد ملف أولي فقط، ولا يمكنها حجز مقسم أو ضمان سعر أو إلزام الوكالة قانونياً. "
                "لتقديم طلب اقتناء رسمي، يرجى التواصل مع الوكالة العقارية الصناعية (+216 71 124 260 — https://www.afi.nat.tn).",
            )
        if is_en:
            return (
                "guardrail_non_commitment",
                "Dalila is an advisory assistant that informs investors and prepares an indicative pre-dossier. "
                "I cannot reserve or allocate a plot, nor legally bind AFI on pricing. "
                "For an official application, please contact AFI (+216 71 124 260 — https://www.afi.nat.tn).",
            )
        return (
            "guardrail_non_commitment",
            "Dalila est un assistant conseil : je vous informe à partir des données officielles et je peux préparer un pré-dossier indicatif, "
            "mais je ne peux ni réserver un lot, ni garantir un tarif définitif, ni engager juridiquement l'AFI. "
            "Pour toute demande officielle, veuillez déposer votre dossier auprès de l'AFI (+216 71 124 260 — https://www.afi.nat.tn).",
        )

    return None


def _fmt_surface(val: float | int) -> str:
    """Format surface cleanly without trailing .0 (e.g., 3929.0 -> '3 929')."""
    f = float(val)
    if f.is_integer():
        return f"{int(f):,}".replace(",", " ")
    return f"{f:,.1f}".replace(",", " ")


def verify_llm_response(
    llm_text: str,
    facts: dict[str, Any],
    expected_tags: list[str],
) -> tuple[bool, str]:
    """Smart Post-LLM numeric & tag integrity guardrail (BNF1 = 100%).
    Allows all verified numbers from facts (prices, surfaces, lot counts, distances, 85, 10, 4,
    and small list indices 1..10) while strictly blocking any invented price or fee.
    """
    cleaned = re.sub(r"<think>.*?</think>", "", llm_text or "", flags=re.S).strip()
    cleaned = re.sub(r"\[\[(?:ZONE|LOT|CHOIX|PDF):\.\.\.\]\]", "", cleaned).strip()
    if not cleaned:
        return False, ""

    allowed_numbers: set[str] = {str(i) for i in range(1, 11)} | {"85", "10", "4"}
    required_primary: list[str] = []

    zones = facts.get("zones", [])
    for idx, z in enumerate(zones[:5]):
        prix = z.get("prix_m2_dt")
        if prix is not None and float(prix) > 0:
            p_str = str(int(prix) if float(prix).is_integer() else prix)
            allowed_numbers.add(p_str)
            if idx == 0:
                required_primary.append(p_str)
        if z.get("available_lots_count") is not None:
            allowed_numbers.add(str(int(z["available_lots_count"])))
        for l in z.get("matching_lots", [])[:5]:
            s = l.get("surface_m2")
            if s is not None:
                allowed_numbers.add(str(int(s) if float(s).is_integer() else s))
            lc = l.get("estimated_cost_dt")
            if lc is not None:
                allowed_numbers.add(str(int(lc) if float(lc).is_integer() else lc))
        for c in z.get("commodities", []):
            d = c.get("distance")
            if d is not None:
                allowed_numbers.add(str(int(d) if float(d).is_integer() else d))

    cost_est = facts.get("cost_estimate") or {}
    if facts.get("total_budget"):
        tb = float(facts["total_budget"])
        allowed_numbers.add(str(int(tb) if tb.is_integer() else tb))
        if cost_est.get("found") and cost_est.get("surface_m2"):
            bm2 = tb / float(cost_est["surface_m2"])
            allowed_numbers.add(str(int(bm2) if bm2.is_integer() else round(bm2, 1)))

    if cost_est.get("found"):
        for k in ("prix_unitaire_dt_m2", "cout_total_estime_dt", "surface_m2"):
            v = cost_est.get(k)
            if v is not None and float(v) > 0:
                v_str = str(int(v) if float(v).is_integer() else v)
                allowed_numbers.add(v_str)
                if k == "prix_unitaire_dt_m2":
                    required_primary.append(v_str)

    svc = facts.get("service_res") or {}
    if svc.get("matched") and svc.get("exact_fee_dt"):
        for m in re.findall(r"\b(\d+)\s*DT\b", svc["exact_fee_dt"]):
            allowed_numbers.add(m)
            required_primary.append(m)

    norm_text = _normalize_digits(cleaned)
    compact = re.sub(r"(?<=\d)[\s\u00a0\u202f,.](?=\d{3}\b)", "", norm_text)

    # 1. Verify primary unit price / cost total / service fee was not dropped
    if svc.get("matched"):
        for num in set(required_primary):
            if num not in compact:
                return False, ""
    elif required_primary:
        # For zone/cost queries, accept if either unit price OR exact total cost appears verbatim
        acceptable_primary = set(required_primary)
        if cost_est.get("found") and cost_est.get("cout_total_estime_dt"):
            ct = float(cost_est["cout_total_estime_dt"])
            acceptable_primary.add(str(int(ct) if ct.is_integer() else ct))
        if not any(num in compact for num in acceptable_primary):
            return False, ""

    # 2. Reject any invented unit price (DT/m²) or invented service fee not present in allowed_numbers
    for m in re.findall(r"\b(\d+(?:\.\d+)?)\s*(?:DT/m[²2]|TND/m[²2])\b", compact, flags=re.I):
        if m not in allowed_numbers:
            return False, ""
    if svc.get("matched"):
        for m in re.findall(r"\b(\d+(?:\.\d+)?)\s*(?:DT|TND)\b", compact, flags=re.I):
            if m not in allowed_numbers:
                return False, ""

    for tag in expected_tags:
        if tag not in cleaned:
            cleaned += f"\n{tag}"

    return True, cleaned


def _log_chat_to_db(
    session_id: str,
    question: str,
    answer: str,
    lang: str,
    provider: str,
    success: bool,
    flagged_as_incomplete: bool = False,
) -> int:
    try:
        conn = sqlite3.connect(str(settings.db_file))
        cur = conn.cursor()
        next_id = cur.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM chatbot_logs").fetchone()[0]
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        cur.execute(
            """
            INSERT INTO chatbot_logs (
                id, session_id, promoteur_id, question, answer, lang, provider,
                success, flagged_as_incomplete, traite, avis, avis_commentaire, avis_le,
                created_at, updated_at
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, 0, NULL, NULL, NULL, ?, ?)
            """,
            (
                next_id, session_id, question, answer, lang[:10], provider[:40],
                1 if success else 0, 1 if flagged_as_incomplete else 0, now, now,
            ),
        )
        conn.commit()
        conn.close()
        return int(next_id)
    except Exception:
        return -1


def _build_deterministic_message(
    lang: str,
    script: str,
    action: str,
    zones: list[dict[str, Any]],
    cost_estimate: Optional[dict[str, Any]],
    service_res: Optional[dict[str, Any]],
    activity_res: Optional[dict[str, Any]],
    knowledge_res: Optional[dict[str, Any]],
    ontology_res: dict[str, Any],
    choices: list[str],
    ask_docs_prompt: bool = False,
) -> str:
    is_arabizi = (lang == "tn" and script == "arabizi")
    is_ar = (script == "arabic")
    is_en = (lang == "en")
    lines: list[str] = []

    if action == "service_clarification" and service_res:
        if is_arabizi:
            lines.append("Famma barcha khadamet AFI momken ykounou houma eli 7achtek bihom. Ekhtar wa7da:")
        elif is_ar:
            lines.append("توجد عدة خدمات رسمية للوكالة العقارية الصناعية قد تناسب طلبك. يرجى اختيار الخدمة المطلوبة:")
        elif is_en:
            lines.append("Several official AFI services could match your request. Please choose the one you need:")
        else:
            lines.append("Plusieurs services officiels de l'AFI peuvent correspondre à votre demande. Lequel souhaitez-vous ?")
        for c in choices:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    if action in ("service_info", "acquisition_docs_and_timeline") and service_res and service_res.get("matched"):
        title = service_res["title_fr"]
        fee = service_res["exact_fee_dt"]
        loc = service_res["submission_location"]
        url = service_res["source_url"]
        entries = service_res.get("official_entries", [])
        # Combine documents + steps/timeline entries when answering Slide 10 Turn 2
        if action == "acquisition_docs_and_timeline":
            docs_entry = next((e["reponse"] for e in entries if e["id"] == 14), entries[0]["reponse"] if entries else "")
            steps_entry = next((e["reponse"] for e in entries if e["id"] == 16), "")
            lines.append(f"**Pièces à fournir & Étapes d'acquisition ({title}) :**")
            lines.append(f"- Pièces requises : {docs_entry[:420]}")
            if steps_entry:
                lines.append(f"- Étapes & délais officiels : {steps_entry[:360]}")
            lines.append(f"- Lieu de dépôt : {loc}")
            lines.append(f"Source officielle : {url}")
            return "\n".join(lines)

        entry_text = entries[0].get("reponse", "")[:480] if entries else ""
        if is_arabizi:
            lines.append(f"El khedma eli 7achtek biha heya **{title}**.")
            lines.append(f"- El ma3loum (frais exacts) : **{fee}**")
            lines.append(f"- Win t7ott ed-dossier : {loc}")
            if entry_text:
                lines.append(f"- Tafassil rasmeya : {entry_text}")
            lines.append(f"Source officielle : {url}")
        elif is_ar:
            lines.append(f"الخدمة المطلوبة هي **{title}**.")
            lines.append(f"- المعاليم الدقيقة: **{fee}**")
            lines.append(f"- مكان الإيداع: {loc}")
            if entry_text:
                lines.append(f"- التفاصيل الرسمية: {entry_text}")
            lines.append(f"المصدر الرسمي: {url}")
        elif is_en:
            lines.append(f"The official AFI service you need is **{title}**.")
            lines.append(f"- Exact fee: **{fee}**")
            lines.append(f"- Submission location: {loc}")
            if entry_text:
                lines.append(f"- Official details: {entry_text}")
            lines.append(f"Official source: {url}")
        else:
            lines.append(f"Le service officiel AFI correspondant est : **{title}**.")
            lines.append(f"- Frais exacts : **{fee}**")
            lines.append(f"- Lieu de dépôt : {loc}")
            if entry_text:
                lines.append(f"- Détails officiels : {entry_text}")
            lines.append(f"Source officielle : {url}")
        return "\n".join(lines)

    if action == "cost_estimate" and cost_estimate and cost_estimate.get("found"):
        zname = cost_estimate["zone_name_fr"]
        code = cost_estimate["code_zone"]
        surf = int(cost_estimate["surface_m2"])
        prix = cost_estimate["prix_unitaire_dt_m2"]
        total = cost_estimate["cout_total_estime_dt"]
        note = cost_estimate["subsidy_note_fr"]
        tag = f"[[ZONE:{code}:{zname}]]"
        if total is not None:
            if is_arabizi:
                return f"Fi {tag} ({cost_estimate['governorate_fr']}), soum el m² houwa **{prix} DT/m²**.\n- El koufla el ta9ribiya l-{surf} m² : **{total:,.0f} DT**.\n- {note}"
            if is_ar:
                return f"في {tag} ({cost_estimate['governorate_fr']})، السعر الوحدوي هو **{prix} DT/m²**.\n- التكلفة التقديرية لمساحة {surf} م²: **{total:,.0f} DT**.\n- {note}"
            if is_en:
                return f"In {tag} ({cost_estimate['governorate_fr']}), the official unit price is **{prix} DT/m²**.\n- Estimated total cost for {surf} m²: **{total:,.0f} DT**.\n- {note}"
            return f"Dans la zone {tag} ({cost_estimate['governorate_fr']}), le tarif officiel est de **{prix} DT/m²**.\n- Coût total estimé pour {surf} m² : **{total:,.0f} DT**.\n- {note}"

    if action in ("lot_search", "activity_check") and zones:
        orgs = ontology_res.get("inferred_organisms", [])
        coms = ontology_res.get("recommended_commodities", [])

        if is_arabizi:
            lines.append(f"L9itlek {len(zones)} zone(s) industrielle(s) rasmeya mel base AFI :")
            if orgs or coms:
                lines.append(f"(Tahlil Dalila : organismes {', '.join(orgs) or 'AFI'} | commodités : {', '.join(coms) or '—'})")
        elif is_ar:
            lines.append(f"وجدت لك {len(zones)} منطقة صناعية رسمية من قاعدة بيانات الوكالة العقارية الصناعية:")
            if orgs or coms:
                lines.append(f"(التحليل الدلالي: الهياكل المعنية {', '.join(orgs) or 'AFI'} | المرافق الموصى بها: {', '.join(coms) or '—'})")
        elif is_en:
            lines.append(f"I found {len(zones)} official AFI industrial zone(s) matching your criteria:")
            if orgs or coms:
                lines.append(f"(Semantic guidance: Partner agencies {', '.join(orgs) or 'AFI'} | Recommended infrastructure: {', '.join(coms) or '—'})")
        else:
            lines.append(f"Voici {len(zones)} zone(s) industrielle(s) officielle(s) correspondant à votre recherche :")
            if orgs or coms:
                lines.append(f"(Raisonnement sémantique : organismes {', '.join(orgs) or 'AFI'} | commodités recommandées : {', '.join(coms) or '—'})")

        for z in zones[:5]:
            tag = f"[[ZONE:{z['code_zone']}:{z['zone_name_fr']}]]"
            prix_str = f"{z['prix_m2_dt']} DT/m²" if z.get("prix_m2_dt") else "tarif sur demande AFI"
            dr_badge = " | Zone Dév. Régional (subvention État jusqu'à 85 % APII)" if z.get("zone_devReg") == 1 else ""
            port_info = next((c for c in z.get("commodities", []) if c["type"] == "port"), None)
            port_txt = f" | Port {port_info['label_fr']} ({port_info['value']})" if port_info else ""
            lines.append(f"- {tag} ({z['governorate_fr']}) — **{prix_str}** — {z['available_lots_count']} lot(s) disponible(s){dr_badge}{port_txt}")
            if z.get("matching_lots"):
                lot_tags = ", ".join(
                    f"[[LOT:{l['lot_num']}:Lot {l['lot_num']} ({_fmt_surface(l['surface_m2'])} m², {l['lot_status']})]]"
                    for l in z["matching_lots"][:3]
                )
                lines.append(f"  Lots adaptés : {lot_tags}")
            elif z.get("regroupement_lots") and z["regroupement_lots"].get("possible"):
                rg = z["regroupement_lots"]
                lines.append(f"  Regroupement possible : {rg['lots_count']} lots = {_fmt_surface(rg['combined_surface_m2'])} m²")
            if z.get("cahier_pdf"):
                lines.append(f"  [[PDF:/data/cahier_charges/{z['cahier_pdf']}:Cahier des charges {z['zone_name_fr']}]]")

        if cost_estimate and cost_estimate.get("found") and cost_estimate.get("cout_total_estime_dt") is not None:
            lines.append(
                f"\nEstimation indicative ({cost_estimate['zone_name_fr']}, {int(cost_estimate['surface_m2'])} m² × {cost_estimate['prix_unitaire_dt_m2']} DT/m²) : "
                f"**{cost_estimate['cout_total_estime_dt']:,.0f} DT**. {cost_estimate['subsidy_note_fr']}"
            )

        if activity_res and activity_res.get("found"):
            cc = activity_res.get("cahier_des_charges", {})
            rec_act = activity_res.get("recommendation_action", "confirmer")
            lines.append(
                f"\nCompatibilité activité ({activity_res['classified_sector']} à {activity_res['zone_name_fr']}) : "
                f"avis `{rec_act}`"
                + (f" — cahier des charges : {cc.get('pdf_filename')}" if cc.get("pdf_filename") else "")
            )

        if ask_docs_prompt and not is_ar and not is_en and not is_arabizi:
            lines.append("\nVoulez-vous la liste des pièces à fournir et les délais d'acquisition ?")

        for c in choices[:3]:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    if action == "knowledge" and knowledge_res:
        km = knowledge_res.get("knowledge_matches", [])
        se = knowledge_res.get("source_extracts", [])
        if km:
            top = km[0]
            lines.append(top["answer"][:700])
            lines.append(f"\nSource officielle : {top['url']}")
            return "\n".join(lines)
        if se:
            top = se[0]
            lines.append(f"**{top['title']}** ({top['agency']}) : {top['excerpt'][:550]}")
            lines.append(f"\nSource officielle : {top['url']}")
            return "\n".join(lines)

    contact_line = "Agence Foncière Industrielle (AFI) — 9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère | Tél : +216 71 124 260 | https://www.afi.nat.tn"
    if is_arabizi:
        return f"Ma 3andich ma3louma rasmeya thabta 3la es-sou2el hedha fi base l'AFI. Tnajjem tetwasel direct m3a l'AFI : {contact_line}"
    if is_ar:
        return f"لا تتوفر لدي معلومة رسمية مؤكدة حول هذا السؤال في قاعدة بيانات الوكالة العقارية الصناعية. يرجى التواصل مباشرة مع الوكالة: {contact_line}"
    if is_en:
        return f"I do not have verified official AFI data for this specific request. Please contact AFI directly: {contact_line}"
    return f"Je ne dispose pas d'information officielle vérifiée sur ce point dans la base de données de l'AFI. Veuillez contacter directement l'AFI : {contact_line}"


def _rewrite_with_router(
    user_message: str,
    base_reply: str,
    lang: str,
    script: str,
    facts: dict[str, Any],
    required_tags: list[str],
) -> tuple[str, str, str, str]:
    route = select_route(lang)
    if settings.llm_provider.lower() != "ollama":
        return base_reply, "deterministic", route.model, route.routing_reason

    lang_instruction = {
        ("tn", "arabizi"): (
            "Respond ONLY in natural Tunisian Derja written in Arabizi (Latin letters + digits 3, 7, 9, French code-switching). "
            "Address the investor in 2nd person (t7eb, l9itlek, 3andek), never echo n7eb in 1st person."
        ),
        ("tn", "arabic"): (
            "Respond ONLY in natural Tunisian Derja written in Arabic script (الدارجة التونسية). "
            "Address the investor in 2nd person (تحب، لقيتلك، عندك), never echo نحب in 1st person."
        ),
        ("ar", "arabic"): "Respond ONLY in clear Standard Arabic (العربية الفصحى).",
        ("fr", "latin"): "Respond ONLY in clear, professional French.",
        ("en", "latin"): "Respond ONLY in clear, professional English.",
    }.get((lang, script), "Respond in the exact same language and script as the user.")

    system_prompt = (
        "You are Dalila, the official AI Investor Advisor of Tunisia's Agence Foncière Industrielle (AFI). "
        f"{lang_instruction} "
        "STRICT RULES:\n"
        "1. Use ONLY the verified facts provided below. NEVER invent or change any number, price, surface, fee, zone name, or URL.\n"
        "2. Keep ALL interactive tags like [[ZONE:...]], [[LOT:...]], [[CHOIX:...]], [[PDF:...]] EXACTLY intact.\n"
        "3. Be concise, warm, and actionable (max 180 words)."
    )
    user_prompt = (
        f"Visitor question: {user_message}\n\n"
        f"Verified AFI facts (keep all numbers & [[...]] tags intact):\n{base_reply}"
    )

    ok_call, content, route = call_routed_llm(lang=lang, system_prompt=system_prompt, user_prompt=user_prompt)
    if not ok_call:
        return base_reply, "deterministic_fallback", route.model, route.routing_reason

    ok_verify, verified = verify_llm_response(content, facts=facts, expected_tags=required_tags)
    if not ok_verify:
        return base_reply, "deterministic_guardrail_fallback", route.model, f"{route.routing_reason}|guardrail_fallback"

    return verified, f"{route.protocol}:{route.model}", route.model, route.routing_reason


def handle_chat(
    message: str,
    history: Optional[list[dict[str, Any]]] = None,
    lang: str = "auto",
    contexte: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Main agentic orchestrator for POST /carte/chatbot."""
    t0 = time.perf_counter()
    history = history or []
    contexte = contexte or {}
    session_id = str(contexte.get("session_id") or uuid.uuid4())

    # 1. Language & script detection
    lang_info = detect_language_and_script(message, forced_lang=lang)
    det_lang = lang_info["lang"]
    script = lang_info["script"]
    rtl = lang_info["rtl"]
    route_preview = select_route(det_lang)

    # 2. Adversarial, Privacy & Non-Commitment Guardrails BEFORE LLM (DALILA.pptx Slides 12-13)
    guardrail_hit = _check_guardrails(message, det_lang, script)
    if guardrail_hit is not None:
        g_action, g_reply = guardrail_hit
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        log_id = _log_chat_to_db(session_id, message, g_reply, det_lang, "guardrail", True, False)
        return {
            "message": g_reply,
            "detected_lang": det_lang,
            "script": script,
            "rtl": rtl,
            "zones": [],
            "lots": [],
            "comparison": None,
            "cost_estimate": None,
            "activity_check": None,
            "choices": [],
            "sources": [{"title": "Charte & Contact officiel AFI", "url": "https://www.afi.nat.tn"}],
            "ontology_reasoning": {},
            "provider": "guardrail",
            "routed_model": route_preview.model,
            "routing_reason": f"blocked_by_{g_action}",
            "latency_ms": latency_ms,
            "log_id": log_id,
            "action": g_action,
        }

    # 3. Ontology semantic reasoning (Phase 2) + Multi-turn session memory
    ont = get_ontology()
    ontology_res = ont.semantic_analyze(message)
    mem = _extract_context_from_history(session_id, history, contexte)

    low_msg = message.lower()
    surface = _extract_surface(message)
    max_price = _extract_max_price(message)
    total_budget = _extract_total_budget(message)
    governorate = _extract_governorate_from_text(message)
    near_commodity = _extract_commodity_from_text(message, ontology_res)
    sector = _extract_sector_from_text(message, ontology_res)
    wants_cheapest = any(c in low_msg for c in CHEAPEST_CUES)
    wants_dev_reg = any(c in low_msg for c in DEV_REG_CUES)
    wants_activity = any(c in low_msg for c in ACTIVITY_CHECK_CUES)
    wants_enchere = "enchere" in low_msg or "enchère" in low_msg or "مزاد" in message

    matched_zone_name: Optional[str] = None
    matched_zone_code: Optional[int] = None
    for c in ontology_res.get("matched_concepts", []):
        ln = c.get("local_name", "")
        if ln.startswith("Zone_"):
            matched_zone_name = c.get("matched_label")
            try:
                matched_zone_code = int(ln.split("_", 1)[1])
            except ValueError:
                pass
            break
    if not matched_zone_name and "mghira" in low_msg:
        matched_zone_name = "Mghira"
    elif not matched_zone_name and "المغيرة" in message:
        matched_zone_name = "المغيرة"

    is_affirmative_followup = bool(AFFIRMATIVE_RE.search(message.strip())) and bool(mem.get("pending_followup_action"))
    is_followup_cost = any(c in low_msg for c in FOLLOWUP_COST_CUES) and bool(mem["zone_codes"] or mem["governorate"]) and not (governorate or matched_zone_name)
    is_followup_compare = any(c in low_msg for c in FOLLOWUP_COMPARE_CUES) and len(mem["zone_codes"]) >= 2
    is_followup_pieces = any(c in low_msg for c in FOLLOWUP_PIECES_CUES)

    is_service_intent = any(cue in low_msg for cue in SERVICE_INTENT_CUES)
    is_lot_intent = (
        surface is not None
        or total_budget is not None
        or governorate is not None
        or matched_zone_name is not None
        or near_commodity is not None
        or any(cue in low_msg for cue in LOT_SEARCH_CUES)
        or sector is not None
    )

    # Stage 2 Hybrid Slot Extraction (only if Stage 1 found no clear intent on a longer query)
    if not (is_affirmative_followup or is_followup_cost or is_followup_compare or is_followup_pieces or is_service_intent or is_lot_intent) and len(message.split()) >= 5:
        extracted = call_routed_json_extractor(message)
        if extracted:
            if extracted.get("intent") == "lot_search":
                is_lot_intent = True
                governorate = governorate or extracted.get("governorate")
                matched_zone_name = matched_zone_name or extracted.get("zone_name")
                surface = surface or extracted.get("min_surface")
                max_price = max_price or extracted.get("max_price_m2")
                total_budget = total_budget or extracted.get("total_budget_dt")
                near_commodity = near_commodity or extracted.get("near_commodity")
                sector = sector or extracted.get("sector")
            elif extracted.get("intent") == "service" and extracted.get("service_need"):
                is_service_intent = True

    zones: list[dict[str, Any]] = []
    lots: list[dict[str, Any]] = []
    comparison: Optional[dict[str, Any]] = None
    cost_estimate: Optional[dict[str, Any]] = None
    service_res: Optional[dict[str, Any]] = None
    activity_res: Optional[dict[str, Any]] = None
    knowledge_res: Optional[dict[str, Any]] = None
    choices: list[str] = []
    sources: list[dict[str, str]] = []
    action = "out_of_scope"
    ask_docs_prompt = False
    next_pending_action: Optional[str] = None

    # 4. Deterministic Tool Chaining (BF10) + Slide 10 State Machine
    if is_affirmative_followup and mem.get("pending_followup_action") == "acquisition_docs_and_timeline":
        service_res = get_afi_service("acquisition")
        action = "acquisition_docs_and_timeline"
        sources.append({"title": service_res["title_fr"], "url": service_res["source_url"]})

    elif is_followup_cost:
        target_code = mem["zone_codes"][0] if mem["zone_codes"] else None
        target_surface = float(surface or mem["surface"] or 3000)
        if target_code is None and mem["governorate"]:
            tmp = search_lots(governorate=mem["governorate"], limit=1)
            if tmp["zones"]:
                target_code = tmp["zones"][0]["code_zone"]
        if target_code is not None:
            cost_estimate = estimate_lot_cost(target_code, target_surface)
            action = "cost_estimate"
            sources.append({"title": "Tarifs officiels AFI (afi.db)", "url": "https://www.afi.nat.tn"})
        else:
            action = "out_of_scope"
            sources.append({"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_followup_compare:
        comparison = compare_zones(mem["zone_codes"][:3])
        zones = comparison.get("zones", [])
        action = "lot_search"
        sources.append({"title": "Comparatif officiel AFI (afi.db)", "url": "https://www.afi.nat.tn"})

    elif is_followup_pieces:
        service_res = get_afi_service("acquisition")
        action = "acquisition_docs_and_timeline"
        sources.append({"title": service_res["title_fr"], "url": service_res["source_url"]})

    elif is_service_intent and not (surface or total_budget or governorate or matched_zone_name):
        service_res = get_afi_service(message)
        if service_res.get("needs_clarification"):
            action = "service_clarification"
            choices = [c["title_fr"] for c in service_res.get("choices", [])]
            sources.append({"title": "Services officiels AFI", "url": "https://www.afi.nat.tn"})
        elif service_res.get("matched"):
            action = "service_info"
            sources.append({"title": service_res["title_fr"], "url": service_res["source_url"]})
        else:
            action = "out_of_scope"
            sources.append({"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_lot_intent:
        action = "lot_search"
        min_surf = surface * 0.8 if surface else None
        max_surf = surface * 2.0 if surface else None

        res = search_lots(
            governorate=governorate,
            zone_name=matched_zone_name,
            min_surface=min_surf,
            max_surface=max_surf,
            max_price_m2=max_price,
            total_budget_dt=total_budget,
            near_commodity=near_commodity,
            dev_regional_only=wants_dev_reg,
            enchere_only=wants_enchere,
            limit=5,
        )
        if res["total_zones_matched"] == 0 and (surface or total_budget):
            res = search_lots(
                governorate=governorate,
                zone_name=matched_zone_name,
                min_surface=surface,
                total_budget_dt=total_budget,
                near_commodity=near_commodity,
                dev_regional_only=wants_dev_reg,
                limit=5,
            )
        zones = res.get("zones", [])
        if wants_cheapest and zones:
            zones.sort(key=lambda z: z["prix_m2_dt"] if (z.get("prix_m2_dt") or 0) > 0 else 999999)

        for z in zones:
            for l in z.get("matching_lots", [])[:3]:
                lots.append({**l, "code_zone": z["code_zone"], "zone_name_fr": z["zone_name_fr"]})

        if len(zones) >= 2:
            comparison = compare_zones([z["code_zone"] for z in zones[:3]])
        if zones and surface:
            cost_estimate = estimate_lot_cost(zones[0]["code_zone"], surface)
        # Automatic activity & neighbor compatibility check whenever sector + zone are present
        if zones and (sector or wants_activity):
            target_z = matched_zone_code or zones[0]["code_zone"]
            activity_res = check_zone_activity_and_neighbors(target_z, sector or message)
            if wants_activity:
                action = "activity_check"

        sources.append({"title": "Base foncière officielle AFI (afi.db)", "url": "https://www.afi.nat.tn"})
        if zones and zones[0].get("cahier_pdf"):
            sources.append({"title": f"Cahier des charges {zones[0]['zone_name_fr']}", "url": f"/data/cahier_charges/{zones[0]['cahier_pdf']}"})
        if "APIA" in ontology_res.get("inferred_organisms", []):
            sources.append({"title": "APIA — Investissements agricoles & pêche", "url": "https://www.apia.com.tn"})
        if "APII" in ontology_res.get("inferred_organisms", []):
            sources.append({"title": "APII — Incitations industrielles", "url": "https://www.tunisieindustrie.nat.tn"})

        if zones:
            ask_docs_prompt = True
            next_pending_action = "acquisition_docs_and_timeline"
            choices = [
                "Liste des pièces à fournir",
                f"Estimer le coût pour {int(surface) if surface else 3000} m²",
                "Générer un pré-dossier PDF",
            ]

    else:
        knowledge_res = search_knowledge_and_sources(message, limit=3)
        top_k = knowledge_res.get("knowledge_matches", [])
        top_s = knowledge_res.get("source_extracts", [])
        if (top_k and top_k[0]["score"] >= 6) or (top_s and top_s[0]["score"] >= 6):
            action = "knowledge"
            for item in (top_k[:2] + top_s[:2]):
                sources.append({"title": item["title"], "url": item["url"]})
        else:
            action = "out_of_scope"
            sources.append({"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"})

    # Update multi-turn session state
    _SESSION_STATE[session_id] = {
        "last_zones": [z["code_zone"] for z in zones] if zones else mem["zone_codes"],
        "last_governorate": governorate or mem["governorate"],
        "last_surface": surface or mem["surface"],
        "last_sector": sector or mem["sector"],
        "last_lang": det_lang,
        "pending_followup_action": next_pending_action,
    }

    base_reply = _build_deterministic_message(
        lang=det_lang,
        script=script,
        action=action,
        zones=zones,
        cost_estimate=cost_estimate,
        service_res=service_res,
        activity_res=activity_res,
        knowledge_res=knowledge_res,
        ontology_res=ontology_res,
        choices=choices,
        ask_docs_prompt=ask_docs_prompt,
    )

    required_tags = re.findall(r"\[\[(?:ZONE|LOT|CHOIX|PDF):[^\]]+\]\]", base_reply)
    facts_bundle = {"zones": zones, "cost_estimate": cost_estimate, "service_res": service_res, "total_budget": total_budget}
    final_reply, provider, routed_model, routing_reason = _rewrite_with_router(
        message, base_reply, det_lang, script, facts_bundle, required_tags
    )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    flagged = action == "out_of_scope"
    log_id = _log_chat_to_db(session_id, message, final_reply, det_lang, provider, not flagged, flagged)

    return {
        "message": final_reply,
        "detected_lang": det_lang,
        "script": script,
        "rtl": rtl,
        "zones": zones,
        "lots": lots,
        "comparison": comparison,
        "cost_estimate": cost_estimate,
        "activity_check": activity_res,
        "choices": choices,
        "sources": sources,
        "ontology_reasoning": ontology_res,
        "provider": provider,
        "routed_model": routed_model,
        "routing_reason": routing_reason,
        "latency_ms": latency_ms,
        "log_id": log_id,
        "action": action,
    }
