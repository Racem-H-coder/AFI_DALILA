"""Phase 4 — Controlled Auto-Learning Loop, PII Anonymization & Audit/Rollback
(BF18, BF19, BF21, BNF15, BNF16, BNF17, BNF18).

Implements:
  - Strict PII anonymization (`anonymize_text`) stripping names, Tunisian phone numbers,
    8-digit CIN numbers, emails, and RNE identifiers before any log analysis or learning.
  - 4 automated gates for autonomous publication (no human approval needed to publish):
      1. No Visitor Facts Gate (blocks visitor-claimed prices, surfaces, availabilities, subsidies)
      2. Multi-Session Anti-Poisoning Gate (>= 2 distinct session_ids — BNF18)
      3. OWL/RDF Consistency Gate (validate_ontology() after tentative add)
      4. Regression Test Gate (core multilingual + BF20 checks must pass)
  - Full audit log (`chatbot_learning_audit`) + instant AFI agent rollback (`BF21`, `BNF15`).
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional

from backend.config import settings
from backend.services.ontology import get_ontology

# PII Anonymization Patterns (BNF16)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
RNE_RE = re.compile(r"\b(?:RNE\s*[:#\-]?\s*)?\d{7}[A-Z](?:/[A-Z0-9]+)*\b", flags=re.I)
TN_PHONE_INTL_RE = re.compile(r"(?:\+216|00216)[\s.\-]?\d{2}[\s.\-]?\d{3}[\s.\-]?\d{3}\b")
CIN_LABELED_RE = re.compile(r"\b(?:CIN|C\.I\.N\.?|carte\s+d['’]identit[eé]|بطاقة\s+تعريف(?:\s+وطنية)?)\s*[:#\-n°]?\s*\d{8}\b", flags=re.I)
EIGHT_DIGIT_ID_OR_PHONE_RE = re.compile(r"\b[01234579]\d[\s.\-]?\d{3}[\s.\-]?\d{3}\b")
NAME_INTRO_RE = re.compile(
    r"(\b(?:je\s+m['’]appelle|mon\s+nom\s+est|moi\s+c['’]est|my\s+name\s+is|اسمي|أنا\s+اسمي)\s+)([A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF]+(?:\s+[A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF]+){0,2})",
    flags=re.I,
)

# Gate 1: Patterns indicating a visitor is trying to teach a factual price/surface/subsidy/availability
VISITOR_FACT_CLAIM_RE = re.compile(
    r"(?:\b\d+(?:[.,]\d+)?\s*(?:dt|tnd|dinars?|m2|m²|%|pourcent|دينار|متر)\b"
    r"|\b(?:co[ûu]te|prix|tarif|gratuit|subvention\s+\d+|disponible|libre|vendu|سوم|ثمن|مجاني)\b)",
    flags=re.I,
)

OFFICIAL_SOURCE_PREFIXES = ("afi.db", "https://www.afi.nat.tn", "https://afi.e-industrie.gov.tn", "https://www.tunisieindustrie.nat.tn", "https://tia.gov.tn", "https://www.apia.com.tn", "https://www.sicad.gov.tn", "https://formalites.industrie.gov.tn")


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(settings.db_file))
    conn.row_factory = sqlite3.Row
    return conn


def ensure_learning_tables() -> None:
    """Create chatbot_learning_audit in data/afi.db if not already present."""
    conn = _get_conn()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chatbot_learning_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                created_at TEXT NOT NULL,
                rolled_back_at TEXT
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def anonymize_text(text: str) -> str:
    """Strictly strip personal names, Tunisian phones, 8-digit CIN, emails, and RNE IDs (BNF16)."""
    if not text:
        return ""
    s = EMAIL_RE.sub("[EMAIL]", text)
    s = RNE_RE.sub("[RNE]", s)
    s = TN_PHONE_INTL_RE.sub("[TEL]", s)
    s = CIN_LABELED_RE.sub("[CIN]", s)
    s = EIGHT_DIGIT_ID_OR_PHONE_RE.sub("[ID_OR_TEL]", s)
    s = NAME_INTRO_RE.sub(r"\1[NOM]", s)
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
) -> int:
    ensure_learning_tables()
    now = datetime.now(timezone.utc).isoformat()
    conn = _get_conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO chatbot_learning_audit (
                candidate_type, term, lang_tag, target_concept, proposed_answer,
                source_ref, distinct_sessions, status, rejection_reason,
                ontology_version_id, snapshot_before, created_at, rolled_back_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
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
        # Extract candidate dialect/unrecognized tokens (>= 5 chars, not already in ontology)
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
                },
            )
            if r["session_id"]:
                entry["session_ids"].add(r["session_id"])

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
                },
            )
            if r["session_id"]:
                entry["session_ids"].add(r["session_id"])

    out: list[dict[str, Any]] = []
    for item in token_groups.values():
        item["session_ids"] = list(item["session_ids"])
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
        source_ref = str(cand.get("source_ref") or "visitor_conversations")
        session_ids = list({str(s) for s in (cand.get("session_ids") or []) if str(s).strip()})
        distinct_sessions = int(cand.get("distinct_sessions") or len(session_ids))

        # GATE 1: No Visitor Facts Gate (rejects visitor-taught prices, surfaces, availabilities, subsidies)
        combined_text = f"{clean_term} {proposed_answer or ''}"
        is_official_backed = any(source_ref.startswith(p) for p in OFFICIAL_SOURCE_PREFIXES)
        if VISITOR_FACT_CLAIM_RE.search(combined_text) and not is_official_backed:
            reason = "gate1_no_visitor_facts: visitor cannot teach prices, surfaces, availability, or subsidies"
            aid = _insert_audit_row(ctype, clean_term, lang_tag, target_concept, proposed_answer, source_ref, distinct_sessions, "rejected", reason, None, None)
            rejected_cnt += 1
            results.append({"audit_id": aid, "term": clean_term, "status": "rejected", "reason": reason})
            continue

        # GATE 2: Multi-Session Anti-Poisoning Gate (>= 2 distinct sessions — BNF18)
        if distinct_sessions < 2:
            reason = f"gate2_anti_poisoning_bnf18: requires >= 2 distinct sessions (got {distinct_sessions})"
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
            ont.rollback_version(add_rec["snapshot_before"])
            reason = f"gate3_owl_inconsistency: {val.get('errors')}"
            aid = _insert_audit_row(ctype, clean_term, lang_tag, target_concept, proposed_answer, source_ref, distinct_sessions, "rejected", reason, add_rec["version_id"], add_rec["snapshot_before"])
            rejected_cnt += 1
            results.append({"audit_id": aid, "term": clean_term, "status": "rejected", "reason": reason})
            continue

        # GATE 4: Regression Test Gate
        reg_ok, reg_msg = _mini_regression_check(ont, added_term=clean_term, expected_concept=str(target_concept))
        if not reg_ok:
            ont.rollback_version(add_rec["snapshot_before"])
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
    """Immediately revert a published learning item (BF21, BNF15) so Dalila never uses it again."""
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
            if entry.get("snapshot_before"):
                try:
                    ont.rollback_version(entry["snapshot_before"])
                    reverted_via = f"snapshot:{entry['snapshot_before']}"
                except FileNotFoundError:
                    ont.remove_synonym(entry["target_concept"], entry["term"], entry["lang_tag"] or "tn-Latn", provenance=f"rollback_audit_{audit_id}")
                    reverted_via = "remove_synonym"
            else:
                ont.remove_synonym(entry["target_concept"], entry["term"], entry["lang_tag"] or "tn-Latn", provenance=f"rollback_audit_{audit_id}")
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
