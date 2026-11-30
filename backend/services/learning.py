"""Phase 4 (Hardened) — Controlled Auto-Learning Loop, PII Anonymization & Publication-Specific Rollback
(BF18, BF19, BF21, BNF15, BNF16, BNF17, BNF18).

Implements:
  - Strict PII anonymization (`anonymize_text`) normalizing Unicode/Arabic-Indic digits first,
    stripping emails, RNEs, international/local phones, ALL 8-digit ID/CIN/phone numbers,
    and FR/EN/AR labeled or introduced multi-word names before any log analysis or external call.
  - 4 automated gates for autonomous publication:
      1. No Visitor Facts Gate (blocks visitor-claimed prices, surfaces, availabilities, subsidies —
         even when disguised as a synonym label or paired with a spoofed URL; validates official URLs
         by exact parsed hostname via urlparse().hostname)
      2. Server-Verified Multi-Session Anti-Poisoning Gate (>= 2 distinct real session_ids verified
         in server-side chatbot_logs — never trusts client-supplied distinct_sessions or fake IDs)
      3. OWL/RDF Consistency Gate (validate_ontology() including owl:disjointWith contradiction checks)
      4. Regression Test Gate (core multilingual + BF20 checks must pass)
  - Full audit log (`chatbot_learning_audit`) storing exact `added_triples` JSON per publication
    + publication-specific rollback (`BF21`, `BNF15`) that removes ONLY that publication's triples
    without overwriting or erasing later independent publications!
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

from backend.config import settings
from backend.db.connection import (
    UnifiedDBConnection,
    auto_increment_pk,
    get_db_connection,
    table_columns,
)
from backend.services.ontology import get_ontology

# PII Anonymization Patterns (BNF16)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
RNE_RE = re.compile(r"\b(?:RNE\s*[:#\-]?\s*)?\d{7}[A-Z](?:/[A-Z0-9]+)*\b", flags=re.I)
INTL_PHONE_RE = re.compile(r"(?:\+|00)\d{1,3}[\s.\-]?(?:\d[\s.\-]?){7,12}\b")
CIN_LABELED_RE = re.compile(
    r"\b(?:CIN|C\.I\.N\.?|carte\s+d['’]identit[eé]|بطاقة\s+تعريف(?:\s+وطنية)?)\s*[:#\-n°]?\s*\d{8}\b",
    flags=re.I,
)
# Match ANY 8-digit identifier/phone (including leading 6 or 8 like 88123456),
# EXCEPT authoritative financial/area amounts immediately followed by currency/area units (e.g. "50 000 000 DT")!
EIGHT_DIGIT_ID_OR_PHONE_RE = re.compile(
    r"(?<!\d)\d{2}[\s.\-]?\d{3}[\s.\-]?\d{3}(?!\d)(?!\s*(?:dt|tnd|dinars?|m[²2]|m[eè]tres?|دينار|متر))",
    flags=re.I,
)

# Labeled or introduced personal names in FR / EN / AR / TN Arabizi (up to 5 name tokens)
NAME_LABELED_RE = re.compile(
    r"((?:^|[\s,;|(])(?:nom\s+et\s+pr[eé]nom|nom|pr[eé]nom|full\s+name|name|contact|promoteur|الاسم\s+واللقب|الاسم|اللقب)\s*[:=\-]\s*)"
    r"([A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF'\-]+(?:\s+[A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF'\-]+){0,4})",
    flags=re.I,
)
NAME_INTRO_RE = re.compile(
    r"(\b(?:je\s+m['’]appelle|mon\s+nom\s+est|moi\s+c['’]est|my\s+name\s+is|"
    r"(?:ana\s+)?(?:ismi|esmi|2ismi|smiti)|"
    r"اسمي|أنا\s+اسمي|انا\s+اسمي)\s+)"
    r"([A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF'\-]+(?:\s+[A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF'\-]+){0,4})",
    flags=re.I,
)
# R05: Catch unlabeled person names after 'Contactez', 'Contact', 'Pour', 'Mr/Mme/Mlle/Dr' (2+ Title-Case tokens)
_DOMAIN_PROPER_NOUNS = {
    "AFI", "APII", "APIA", "TIA", "FIPA", "ANPE", "GMG", "SICAD", "Dalila",
    "Tunis", "Ariana", "Ben", "Arous", "Manouba", "Nabeul", "Zaghouan", "Bizerte",
    "Beja", "Béja", "Jendouba", "Kef", "Siliana", "Sousse", "Monastir", "Mahdia",
    "Sfax", "Kairouan", "Kasserine", "Sidi", "Bouzid", "Gabes", "Gabès", "Medenine",
    "Médenine", "Tataouine", "Gafsa", "Tozeur", "Kebili", "Kébili", "Mghira",
    "Soliman", "Sbikha", "Utique", "Zarzis", "Tunisie", "Tunisia", "Grand", "Zone",
}
NAME_UNLABELED_CONTEXT_RE = re.compile(
    r"(\b(?i:contactez|contact|contacter|pour|de\s+la\s+part\s+de|m\.|mr\.?|mme\.?|mlle\.?|dr\.?)\s+)"
    r"([A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ'\-]{1,24}(?:\s+[A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ'\-]{1,24}){1,3})"
)

# Gate 1: Patterns indicating a visitor is trying to teach a factual price/surface/subsidy/availability
VISITOR_FACT_CLAIM_RE = re.compile(
    r"(?:\b\d+(?:[.,]\d+)?\s*(?:dt|tnd|dinars?|m2|m²|%|pourcent|دينار|متر)\b"
    r"|\b(?:co[ûu]te|prix|tarif|gratuit|subvention\s+\d+|disponible|libre|vendu|سوم|ثمن|مجاني)\b)",
    flags=re.I,
)

OFFICIAL_SOURCE_HOSTS: set[str] = {
    "www.afi.nat.tn",
    "afi.nat.tn",
    "afi.e-industrie.gov.tn",
    "www.tunisieindustrie.nat.tn",
    "tunisieindustrie.nat.tn",
    "tia.gov.tn",
    "www.tia.gov.tn",
    "www.apia.com.tn",
    "apia.com.tn",
    "www.sicad.gov.tn",
    "sicad.gov.tn",
    "formalites.industrie.gov.tn",
}


def _get_conn() -> UnifiedDBConnection:
    return get_db_connection(db_path=settings.db_file)


def _normalize_unicode_digits(text: str) -> str:
    """Convert all Unicode decimal digits (e.g. Arabic-Indic ٠-٩, Persian ۰-۹) to ASCII 0-9."""
    out: list[str] = []
    for ch in text:
        if ch.isdigit() and not ch.isascii():
            try:
                out.append(str(unicodedata.digit(ch)))
                continue
            except ValueError:
                pass
        out.append(ch)
    return "".join(out)


def _is_official_source_ref(source_ref: str) -> bool:
    """Strictly verify official source_ref using parsed URL hostname (never startswith!)."""
    ref = (source_ref or "").strip()
    if ref == "afi.db":
        return True
    parsed = urlsplit(ref)
    if (parsed.scheme or "").lower() != "https":
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    return host in OFFICIAL_SOURCE_HOSTS


def ensure_learning_tables() -> None:
    """Create chatbot_learning_audit in data/afi.db (SQLite or MariaDB 10.11) and migrate added_triples column if needed."""
    conn = _get_conn()
    try:
        pk_col = auto_increment_pk(conn.backend)
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS chatbot_learning_audit (
                id {pk_col},
                candidate_type TEXT NOT NULL,
                term TEXT NOT NULL,
                lang_tag TEXT,
                target_concept TEXT,
                proposed_answer TEXT,
                source_ref TEXT,
                distinct_sessions INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                rejection_reason TEXT,
                ontology_version_id TEXT,
                snapshot_before TEXT,
                added_triples TEXT,
                created_at TEXT NOT NULL,
                rolled_back_at TEXT
            )
            """
        )
        cols = table_columns(conn, "chatbot_learning_audit")
        if "added_triples" not in cols:
            conn.execute("ALTER TABLE chatbot_learning_audit ADD COLUMN added_triples TEXT")
        conn.commit()
    finally:
        conn.close()


def _scrub_unlabeled_person_match(m: re.Match[str]) -> str:
    prefix, name_span = m.group(1), m.group(2)
    tokens = name_span.split()
    if all(tok in _DOMAIN_PROPER_NOUNS for tok in tokens):
        return m.group(0)
    return f"{prefix}[NOM]"


def anonymize_text(text: str) -> str:
    """Strictly strip personal names (labeled & contextual), Tunisian/intl phones, 8-digit CIN/IDs, emails, and RNE IDs (BNF16, R05)."""
    if not text:
        return ""
    s = _normalize_unicode_digits(text)
    s = EMAIL_RE.sub("[EMAIL]", s)
    s = RNE_RE.sub("[RNE]", s)
    s = INTL_PHONE_RE.sub("[TEL]", s)
    s = CIN_LABELED_RE.sub("[CIN]", s)
    s = EIGHT_DIGIT_ID_OR_PHONE_RE.sub("[ID_OR_TEL]", s)
    s = NAME_LABELED_RE.sub(r"\1[NOM]", s)
    s = NAME_INTRO_RE.sub(r"\1[NOM]", s)
    s = NAME_UNLABELED_CONTEXT_RE.sub(_scrub_unlabeled_person_match, s)
    return re.sub(r"\s+", " ", s).strip()


def record_feedback(log_id: int, avis: int, commentaire: Optional[str] = None) -> dict[str, Any]:
    """Record investor thumbs up (1) / down (-1) feedback in chatbot_logs (with PII anonymization)."""
    if avis not in (1, -1):
        raise ValueError("avis must be 1 (positive) or -1 (negative)")
    clean_comment = anonymize_text(commentaire) if commentaire else None
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    conn = _get_conn()
    try:
        cur = conn.execute(
            "UPDATE chatbot_logs SET avis = ?, avis_commentaire = ?, avis_le = ?, updated_at = ? WHERE id = ?",
            (avis, clean_comment, now, now, int(log_id)),
        )
        conn.commit()
        return {
            "ok": cur.rowcount > 0,
            "log_id": int(log_id),
            "avis": avis,
            "commentaire_anonymized": clean_comment,
            "updated_at": now,
        }
    finally:
        conn.close()


def _verify_distinct_sessions_in_db(
    session_ids: list[str],
    log_ids: Optional[list[int]] = None,
    term: Optional[str] = None,
) -> int:
    """Count ONLY distinct session_ids verified in server-side chatbot_logs whose question actually supports `term` (BNF18, R06)."""
    conn = _get_conn()
    try:
        verified: set[str] = set()
        term_norm = (term or "").strip().lower()

        def _row_supports_term(question: str) -> bool:
            if not term_norm:
                return True
            return term_norm in (question or "").lower()

        if log_ids:
            clean_lids = [int(x) for x in log_ids if str(x).isdigit()]
            if clean_lids:
                ph = ",".join("?" for _ in clean_lids)
                rows = conn.execute(
                    f"SELECT session_id, question FROM chatbot_logs WHERE id IN ({ph}) AND session_id IS NOT NULL AND TRIM(session_id) != ''",
                    clean_lids,
                ).fetchall()
                for r in rows:
                    if _row_supports_term(r["question"]):
                        verified.add(str(r["session_id"]).strip())
        if session_ids:
            clean_sids = list({str(s).strip() for s in session_ids if str(s).strip()})
            if clean_sids:
                ph = ",".join("?" for _ in clean_sids)
                rows = conn.execute(
                    f"SELECT session_id, question FROM chatbot_logs WHERE session_id IN ({ph})",
                    clean_sids,
                ).fetchall()
                for r in rows:
                    if _row_supports_term(r["question"]):
                        verified.add(str(r["session_id"]).strip())
        return len(verified)
    finally:
        conn.close()


def _mini_regression_check(ont: Any, added_term: Optional[str] = None, expected_concept: Optional[str] = None) -> tuple[bool, str]:
    """Gate 4: Fast regression check verifying core ontology resolution & BF20 reasoning remain intact."""
    for term, exp in [("terrain", "Lot"), ("9at3a", "Lot")]:
        hits = [h["local_name"] for h in ont.resolve_term(term)]
        if exp not in hits:
            return False, f"regression_failed_core_term:{term}"

    analysis = ont.semantic_analyze("3andi projet sardine")
    if "APIA" not in analysis.get("inferred_organisms", []) or "Port" not in analysis.get("recommended_commodities", []):
        return False, "regression_failed_bf20_sardine"

    if added_term and expected_concept:
        hits = [h["local_name"] for h in ont.resolve_term(added_term)]
        exp_local = expected_concept.split("#")[-1]
        if exp_local not in hits:
            return False, f"regression_failed_new_term:{added_term}"

    return True, "ok"


def _insert_audit_row(
    candidate_type: str,
    term: str,
    lang_tag: str,
    target_concept: Optional[str],
    proposed_answer: Optional[str],
    source_ref: Optional[str],
    distinct_sessions: int,
    status: str,
    rejection_reason: Optional[str],
    ontology_version_id: Optional[str],
    snapshot_before: Optional[str],
    added_triples: Optional[list[list[str]]] = None,
) -> int:
    ensure_learning_tables()
    now = datetime.now(timezone.utc).isoformat()
    triples_json = json.dumps(added_triples, ensure_ascii=False) if added_triples else None
    conn = _get_conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO chatbot_learning_audit (
                candidate_type, term, lang_tag, target_concept, proposed_answer,
                source_ref, distinct_sessions, status, rejection_reason,
                ontology_version_id, snapshot_before, added_triples, created_at, rolled_back_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                candidate_type,
                term,
                lang_tag,
                target_concept,
                proposed_answer,
                source_ref,
                int(distinct_sessions),
                status,
                rejection_reason,
                ontology_version_id,
                snapshot_before,
                triples_json,
                now,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _infer_target_concept_from_context(question: str) -> Optional[str]:
    """Infer target ontology concept when a repeated unrecognized token appears in a clear AFI context."""
    low = question.lower()
    if any(k in low for k in ("m2", "m²", "sfax", "mghira", "zone", "n7eb", "7achti", "blasa", "industri")):
        return "Lot"
    if any(k in low for k in ("banque", "banka", "prêt", "pret", "9ardh", "hypotheque")):
        return "ServiceHypotheque"
    if any(k in low for k in ("subvention", "min7a", "apii", "développement régional")):
        return "Incitation"
    return None


def _mine_log_candidates() -> tuple[list[dict[str, Any]], list[int]]:
    """Scan chatbot_logs for repeated unanswered / negatively rated queries (anonymized first).
    Extracts unknown dialect tokens repeated across distinct sessions and returns (candidates, processed_log_ids).
    """
    ont = get_ontology()
    conn = _get_conn()
    try:
        rows = conn.execute(
            """
            SELECT id, session_id, question, lang
            FROM chatbot_logs
            WHERE (flagged_as_incomplete = 1 OR avis = -1) AND traite = 0
            ORDER BY id DESC LIMIT 100
            """
        ).fetchall()
    finally:
        conn.close()

    stopwords = {
        "bonjour", "salut", "merci", "quel", "quelle", "pour", "dans", "avec", "comment",
        "combien", "n7eb", "7achti", "3andi", "brabbi", "famma", "chnowa", "what", "need",
        "want", "have", "from", "this", "that", "nom", "tel", "cin", "email", "rne",
    }

    token_groups: dict[str, dict[str, Any]] = {}
    processed_ids: list[int] = []

    for r in rows:
        processed_ids.append(int(r["id"]))
        anon_q = anonymize_text(r["question"] or "")
        if len(anon_q) < 3:
            continue
        words = re.findall(r"[A-Za-z0-9_\u0600-\u06FF]{5,}", anon_q)
        matched_any_token = False
        for w in words:
            wl = w.lower()
            if wl in stopwords or wl.isdigit() or re.match(r"^\d+m2$", wl):
                continue
            if ont.resolve_term(wl):
                continue
            matched_any_token = True
            entry = token_groups.setdefault(
                wl,
                {
                    "candidate_type": "synonym",
                    "term": w,
                    "lang_tag": "tn-Latn" if (r["lang"] == "tn" and not re.search(r"[\u0600-\u06FF]", w)) else (r["lang"] or "fr"),
                    "target_concept": _infer_target_concept_from_context(anon_q),
                    "proposed_answer": None,
                    "source_ref": "chatbot_logs",
                    "session_ids": set(),
                    "log_ids": set(),
                },
            )
            if r["session_id"]:
                entry["session_ids"].add(r["session_id"])
            entry["log_ids"].add(int(r["id"]))

        if not matched_any_token:
            key = anon_q.lower()[:120]
            entry = token_groups.setdefault(
                key,
                {
                    "candidate_type": "faq_observation",
                    "term": anon_q[:120],
                    "lang_tag": r["lang"] or "fr",
                    "target_concept": None,
                    "proposed_answer": None,
                    "source_ref": "chatbot_logs",
                    "session_ids": set(),
                    "log_ids": set(),
                },
            )
            if r["session_id"]:
                entry["session_ids"].add(r["session_id"])
            entry["log_ids"].add(int(r["id"]))

    out: list[dict[str, Any]] = []
    for item in token_groups.values():
        item["session_ids"] = list(item["session_ids"])
        item["log_ids"] = list(item["log_ids"])
        out.append(item)
    return out, processed_ids


def get_unrecognized_questions(limit: int = 30) -> dict[str, Any]:
    """List anonymized unrecognized / negatively rated dialect questions for AFI agents (BF12)."""
    conn = _get_conn()
    try:
        rows = conn.execute(
            """
            SELECT id, session_id, question, lang, avis, flagged_as_incomplete, traite, created_at
            FROM chatbot_logs
            WHERE flagged_as_incomplete = 1 OR avis = -1
            ORDER BY id DESC LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
    finally:
        conn.close()

    items = [
        {
            "log_id": r["id"],
            "question_anonymized": anonymize_text(r["question"] or ""),
            "lang": r["lang"],
            "avis": r["avis"],
            "flagged_as_incomplete": bool(r["flagged_as_incomplete"]),
            "traite": bool(r["traite"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]
    return {"count": len(items), "items": items}


def run_auto_learning(candidates: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    """Run the 4-gate controlled auto-learning loop (BF18, BF19, BNF18).
    When candidates is None, genuinely mines chatbot_logs (anonymized first) across distinct sessions.
    """
    ensure_learning_tables()
    ont = get_ontology()
    processed_log_ids: list[int] = []
    if candidates is not None:
        pool = list(candidates)
    else:
        pool, processed_log_ids = _mine_log_candidates()

    results: list[dict[str, Any]] = []
    published_cnt = 0
    rejected_cnt = 0

    for cand in pool:
        ctype = str(cand.get("candidate_type") or "synonym")
        raw_term = str(cand.get("term") or "").strip()
        clean_term = anonymize_text(raw_term)
        lang_tag = str(cand.get("lang_tag") or "tn-Latn").strip()
        target_concept = cand.get("target_concept")
        proposed_answer = anonymize_text(str(cand.get("proposed_answer") or "")) or None
        source_ref = str(cand.get("source_ref") or "visitor_conversations").strip()

        # R06: Server-verified term-bound session counting ONLY (never trust client counts or unrelated sessions!)
        session_ids = [str(s).strip() for s in (cand.get("session_ids") or []) if str(s).strip()]
        log_ids = [int(x) for x in (cand.get("log_ids") or []) if str(x).isdigit()]
        distinct_sessions = _verify_distinct_sessions_in_db(session_ids, log_ids, term=clean_term)

        # GATE 1: No Visitor Facts Gate (strictly blocks prices/surfaces/subsidies/availability,
        # INCLUDING written-out financial/free/discount assertions without digits!)
        combined_text = f"{clean_term} {proposed_answer or ''}"
        is_official_backed = _is_official_source_ref(source_ref)
        worded_financial_re = re.compile(
            r"(?:\b(?:free|gratuit\w*|belesh|blech|discount|remise|soldes?|dinar\w*|millime\w*|tnd|"
            r"khamsa|5amsa|achra|3achra|miya|meyya|melyoun|malyoun|malyar|milliard|"
            r"prix|soum|tarif|co[uû]te?|cost|cheap|mitro\s+b|m[²2]\s+b)\b|"
            r"(?:مجاني|بلاش|دينار|مليم|سوم|سعر|خمسة|عشرة|مليون|مليار))",
            flags=re.I,
        )
        if (VISITOR_FACT_CLAIM_RE.search(combined_text) or (ctype == "synonym" and worded_financial_re.search(clean_term))) and (
            ctype == "synonym" or not is_official_backed
        ):
            reason = "gate1_no_visitor_facts: visitor cannot teach prices, surfaces, availability, or subsidies"
            aid = _insert_audit_row(ctype, clean_term, lang_tag, target_concept, proposed_answer, source_ref, distinct_sessions, "rejected", reason, None, None)
            rejected_cnt += 1
            results.append({"audit_id": aid, "term": clean_term, "status": "rejected", "reason": reason})
            continue

        # GATE 2: Server-Verified Multi-Session Anti-Poisoning Gate (>= 2 distinct verified sessions — BNF18)
        if distinct_sessions < 2:
            reason = f"gate2_anti_poisoning_bnf18: requires >= 2 distinct verified sessions in chatbot_logs (got {distinct_sessions})"
            aid = _insert_audit_row(ctype, clean_term, lang_tag, target_concept, proposed_answer, source_ref, distinct_sessions, "rejected", reason, None, None)
            rejected_cnt += 1
            results.append({"audit_id": aid, "term": clean_term, "status": "rejected", "reason": reason})
            continue

        # Only synonyms targeting a valid ontology concept can be auto-published into dalila_ontology.ttl
        if ctype != "synonym" or not target_concept:
            reason = "gate3_missing_target_concept: only verified ontology synonyms can auto-publish"
            aid = _insert_audit_row(ctype, clean_term, lang_tag, target_concept, proposed_answer, source_ref, distinct_sessions, "rejected", reason, None, None)
            rejected_cnt += 1
            results.append({"audit_id": aid, "term": clean_term, "status": "rejected", "reason": reason})
            continue

        # GATE 3: OWL/RDF Consistency Gate
        try:
            add_rec = ont.add_synonym(
                concept_uri=str(target_concept),
                label=clean_term,
                lang_tag=lang_tag,
                provenance=f"auto_learning:{source_ref}:sessions={distinct_sessions}",
            )
        except Exception as exc:
            reason = f"gate3_owl_add_error: {exc}"
            aid = _insert_audit_row(ctype, clean_term, lang_tag, target_concept, proposed_answer, source_ref, distinct_sessions, "rejected", reason, None, None)
            rejected_cnt += 1
            results.append({"audit_id": aid, "term": clean_term, "status": "rejected", "reason": reason})
            continue

        val = ont.validate_ontology()
        if not val.get("valid"):
            ont.remove_triples(add_rec.get("added_triples", []), provenance="gate3_owl_inconsistency_revert")
            reason = f"gate3_owl_inconsistency: {val.get('errors')}"
            aid = _insert_audit_row(ctype, clean_term, lang_tag, target_concept, proposed_answer, source_ref, distinct_sessions, "rejected", reason, add_rec["version_id"], add_rec["snapshot_before"])
            rejected_cnt += 1
            results.append({"audit_id": aid, "term": clean_term, "status": "rejected", "reason": reason})
            continue

        # GATE 4: Regression Test Gate
        reg_ok, reg_msg = _mini_regression_check(ont, added_term=clean_term, expected_concept=str(target_concept))
        if not reg_ok:
            ont.remove_triples(add_rec.get("added_triples", []), provenance="gate4_regression_revert")
            reason = f"gate4_regression_failed: {reg_msg}"
            aid = _insert_audit_row(ctype, clean_term, lang_tag, target_concept, proposed_answer, source_ref, distinct_sessions, "rejected", reason, add_rec["version_id"], add_rec["snapshot_before"])
            rejected_cnt += 1
            results.append({"audit_id": aid, "term": clean_term, "status": "rejected", "reason": reason})
            continue

        # All 4 gates passed -> auto-published!
        aid = _insert_audit_row(
            ctype,
            clean_term,
            lang_tag,
            str(target_concept),
            proposed_answer,
            source_ref,
            distinct_sessions,
            "published",
            None,
            add_rec["version_id"],
            add_rec["snapshot_before"],
            added_triples=add_rec.get("added_triples"),
        )
        published_cnt += 1
        results.append(
            {
                "audit_id": aid,
                "term": clean_term,
                "target_concept": str(target_concept),
                "status": "published",
                "ontology_version_id": add_rec["version_id"],
            }
        )

    if processed_log_ids:
        conn = _get_conn()
        try:
            placeholders = ",".join("?" for _ in processed_log_ids)
            conn.execute(f"UPDATE chatbot_logs SET traite = 1 WHERE id IN ({placeholders})", processed_log_ids)
            conn.commit()
        finally:
            conn.close()

    return {
        "processed": len(pool),
        "processed_logs_count": len(processed_log_ids),
        "published": published_cnt,
        "rejected": rejected_cnt,
        "results": results,
    }


def get_audit_log() -> dict[str, Any]:
    """Return full audit history + summary counters (published, rejected, rolled_back)."""
    ensure_learning_tables()
    conn = _get_conn()
    try:
        rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM chatbot_learning_audit ORDER BY id DESC").fetchall()
        ]
    finally:
        conn.close()

    counters = {
        "published": sum(1 for r in rows if r["status"] == "published"),
        "rejected": sum(1 for r in rows if r["status"] == "rejected"),
        "rolled_back": sum(1 for r in rows if r["status"] == "rolled_back"),
        "total": len(rows),
    }
    return {"summary": counters, "entries": rows}


def rollback_learning_entry(audit_id: int) -> dict[str, Any]:
    """Immediately revert ONLY the specified publication's triples (BF21, BNF15), preserving all other work."""
    ensure_learning_tables()
    conn = _get_conn()
    try:
        row = conn.execute("SELECT * FROM chatbot_learning_audit WHERE id = ?", (int(audit_id),)).fetchone()
        if not row:
            raise ValueError(f"Audit entry not found: {audit_id}")
        entry = dict(row)
        if entry["status"] == "rolled_back":
            return {"ok": True, "already_rolled_back": True, "audit_id": audit_id}

        ont = get_ontology()
        reverted_via = "none"
        if entry["candidate_type"] == "synonym" and entry["target_concept"]:
            # R07: Check if another active 'published' audit row still owns the exact same (target_concept, term, lang_tag)
            other_owners = conn.execute(
                """
                SELECT COUNT(*) FROM chatbot_learning_audit
                WHERE id != ?
                  AND status = 'published'
                  AND candidate_type = 'synonym'
                  AND target_concept = ?
                  AND LOWER(term) = LOWER(?)
                  AND COALESCE(lang_tag, '') = COALESCE(?, '')
                """,
                (int(audit_id), entry["target_concept"], entry["term"], entry.get("lang_tag") or ""),
            ).fetchone()[0]

            if other_owners > 0:
                reverted_via = "retained_for_other_owner"
            else:
                raw_triples = entry.get("added_triples")
                if raw_triples:
                    try:
                        triples = json.loads(raw_triples)
                        ont.remove_triples(triples, provenance=f"rollback_audit_{audit_id}")
                        reverted_via = "remove_triples"
                    except Exception:
                        ont.remove_synonym(
                            entry["target_concept"],
                            entry["term"],
                            entry["lang_tag"] or "tn-Latn",
                            provenance=f"rollback_audit_{audit_id}",
                        )
                        reverted_via = "remove_synonym"
                else:
                    ont.remove_synonym(
                        entry["target_concept"],
                        entry["term"],
                        entry["lang_tag"] or "tn-Latn",
                        provenance=f"rollback_audit_{audit_id}",
                    )
                    reverted_via = "remove_synonym"

        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "UPDATE chatbot_learning_audit SET status = 'rolled_back', rolled_back_at = ? WHERE id = ?",
            (now, int(audit_id)),
        )
        conn.commit()
        return {
            "ok": True,
            "audit_id": int(audit_id),
            "term": entry["term"],
            "status": "rolled_back",
            "reverted_via": reverted_via,
            "rolled_back_at": now,
        }
    finally:
        conn.close()
