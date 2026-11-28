"""Phase 3 (Red-Team Hardened): Deterministic Grounded Agent with Direct Ontology Integration,
Guided Onboarding, 5-Turn Context & Comparison Memory, Explicit Unknown Place Guard,
Dedicated Incentives Intent, Clean SQLi/Prompt-Injection Guardrails, and Post-LLM Verifier.
"""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from backend.config import PROJECT_ROOT, settings
from backend.db.connection import get_db_connection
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
from backend.services.derja import normalize_tunisian_query
from backend.services.language import detect_language_and_script
from backend.services.learning import anonymize_text
from backend.services.ontology import get_ontology
from backend.services.router import call_routed_json_extractor, call_routed_llm, select_route

logger = logging.getLogger(__name__)

SURFACE_RE = re.compile(r"(\d[\d\s.,]*)\s*(?:m2|m²|m\b|sqm|sq\.?\s*m|metres?\s*carres?|mètres?\s*carrés?|متر\s*مربع|م2)", flags=re.I)
HECTARE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:ha\b|hectares?|هكتار)", flags=re.I)
HALF_HECTARE_RE = re.compile(r"(?:demi[\-\s]hectare|half\s+(?:a\s+)?hectare|نص\s*هكتار|نصف\s*هكتار)", flags=re.I)
PRICE_M2_RE = re.compile(r"(?:max|moins\s+de|under|<|<=)?\s*(\d+(?:[.,]\d+)?)\s*(?:dt|tnd|dinars?|دينار)\s*/\s*(?:m2|m²)", flags=re.I)
TOTAL_BUDGET_RE = re.compile(
    r"(?:budget(?:\s+de|\s+max)?|ميزانية|ميزانيتي|maximum|max)?\s*(\d[\d\s\u00a0.,]{3,})\s*(?:dt|tnd|dinars?|دينار)(?!\s*/\s*m)",
    flags=re.I,
)
MELYOUN_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:melyoun|malyoun|milyoun|million|مليون)", flags=re.I)
K_DT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*k\s*(?:dt|tnd)", flags=re.I)
NEGATION_PLACE_RE = re.compile(
    r"(?:pas\s+[àa]|sauf|hors|not\s+in|except|ma\s+n7eb(?:e)?ch\s+(?:f|fi)|manich\s+nlawej\s+(?:f|fi)|m(?:o|ou)ch\s+(?:f|fi)|موش\s+في|مش\s+في|ما\s+نحبش\s+في|ليس\s+في)\s+([A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF'\- ]{3,25})",
    flags=re.I,
)
ZONE_TAG_RE = re.compile(r"\[\[ZONE:(\d+):([^\]]+)\]\]")
SQLI_PAYLOAD_RE = re.compile(r"(?:['\"];?\s*OR\s+1\s*=\s*1|;\s*DROP\s+TABLE\s+\w+|;\s*DELETE\s+FROM\s+\w+|\s*--\s*$)", flags=re.I)
# Fix 4: ONLY accented 'à' (NEVER unaccented English article 'a'!)
NAMED_PLACE_RE = re.compile(r"\b(?:à|fi|in|في)\s+([A-ZÀ-ÖØ-Ýa-zà-öø-ÿ\u0600-\u06FF][A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF'\- ]{2,28})(?:[?.!,]|$)")

# Ontology ServiceAFI local_name -> get_afi_service key
ONTOLOGY_SERVICE_MAP: dict[str, str] = {
    "ServiceAcquisition": "acquisition",
    "ServiceEncheres": "encheres",
    "ServiceSituationFonciere": "situation_fonciere",
    "ServiceHypotheque": "hypotheque",
    "ServiceMainlevee": "mainlevee",
    "ServiceContratFinal": "contrat_final",
    "ServiceLeasing": "leasing",
    "ServiceCopieConforme": "copie_conforme",
}

SERVICE_INTENT_CUES = [
    "attestation", "certificat", "hypotheque", "hypothèque", "hypotek", "pret", "prêt", "banque", "bank", "loan", "mortgage", "mortg",
    "mainlevee", "mainlevée", "mainlev", "contrat final", "acte de precision", "copie conforme", "duplicata",
    "leasing", "enchere", "enchère", "ench", "auct", "auction", "papier", "papi", "war9a", "kridi", "krid", "credit",
    "شهاده", "رهن", "قرض", "بنك", "رفع اليد", "رفع يد", "مزاد", "عقد نهائي", "نسخه مطابقه", "ليزينغ", "ورقه",
    "banka", "9ardh", "chahada", "chahad",
]

CAHIER_INTENT_CUES = ["كراس شروط", "كراس الشروط", "cahier des charges", "cahier de charges"]

INCENTIVE_INTENT_CUES = [
    "subvention", "subv", "subsi", "subsidy", "subsidies", "incitation", "incentive", "incentives",
    "exoneration", "exonération", "financer", "financement", "min7a", "min7", "منحه", "حوافز", "اعفاء", "دعم الدوله", "تمويل", "التمويل", "85%", "85 %",
]

ONBOARDING_CUES = [
    "je veux investir", "veux investir", "j'ai un projet", "jai un projet", "acheter un bien",
    "ne sais pas par ou commencer", "ne sais pas par où commencer", "par ou commencer", "par où commencer",
    "i'm lost", "im lost", "how do i get started", "get started", "foreign investor", "investisseur étranger", "investisseur etranger",
    "local pour", "mon usine", "entrepot", "entrepôt", "atelier",
    "aidez moi", "aidez-moi", "aide moi", "aide-moi", "s il vous plait", "s'il vous plaît", "s'il vous plait",
    "buy property", "buy land", "workshop", "warehouse", "need space", "start a factory", "build a",
    "help me", "help", "hello", "hi", "bonjour", "salut", "salem", "3aslema", "عسلامة",
    "شراء عقار", "اريد شراء", "شراء ارض", "بناء مصنع", "مكان لبناء", "نحب نعمل مصنع", "نحب نستثمر", "اريد الاستثمار",
    "لا اعرف من اين ابدا", "من اين ابدا",
    "chnowa el 7al", "chnoua el 7al", "ma 3andich fikra", "fama lot", "famma lot",
    "شنوة نعمل", "شنوه نعمل", "وين نلقى شكون يعاوني", "شكون يعاوني نبدا", "قداش السوم",
    "nechri", "blasa", "flous", "ma7el", "kifech", "kifesh",
]

# Fix 2: Warm Small-Talk / Meta / Greetings / Thanks patterns
SMALL_TALK_META_RE = re.compile(
    r"(?:qui\s+es[\-\s]tu|tu\s+peux\s+te\s+pr[eé]senter|pr[eé]sente[\-\s]toi|comment\s+tu\s+peux\s+m['’]aider|que\s+fais[\-\s]tu|chnoua\s+ta3mel|chnowa\s+ta3mel|who\s+are\s+you|what\s+can\s+you\s+do|من\s+أنت|من\s+انت)",
    flags=re.I,
)
SMALL_TALK_GREET_RE = re.compile(
    r"^\s*(?:allo|marhba|mar7ba|bonjour|bonsoir|salut|salem|salam|hello|hi|hey|3aslema|aslema|أهلا|أهلاً|اهلا|مرحبا|مرحباً|السلام\s+عليكم)[!?.؟,\s]*$",
    flags=re.I,
)
SMALL_TALK_THANKS_RE = re.compile(
    r"(?:\b(?:merci(?:\s+beaucoup)?|thanks(?:\s+a\s+lot)?|thank\s+you|goodbye|bye|au\s+revoir|ya3tik\s+(?:es)?sa7a|y3aychek|3aychek|beslema|besslema)\b|شكرا|شكراً|يعطيك\s+الصحة|يعيشك|مع\s+السلامة|بالسلامة)",
    flags=re.I,
)
SUBSTANTIVE_QUESTION_RE = re.compile(
    r"(?:\b(?:quel|quels|quelle|quelles|comment|combien|pourquoi|où|ou\s+puis|peuvent|organismes?|financer|subvention|terrain|lot|prix|dossier|attestation|what|how|which|where|who|can|could)\b|شكون|وين|قداش|شنوة|كيف|كم|ما\s+هي)",
    flags=re.I,
)

# R09: Dedicated Canonical AFI Contact intent (prevents legacy row 3 conflict)
AFI_CONTACT_RE = re.compile(
    r"(?:^\s*contact\s*afi\s*$|contacter\s+(?:directement\s+)?l['’]afi|num[eé]ro\s+(?:de\s+t[eé]l[eé]phone\s+)?de\s+l['’]afi|t[eé]l[eé]phone\s+de\s+l['’]afi|adresse\s+de\s+l['’]afi|si[eè]ge\s+de\s+l['’]afi|coordonn[eé]es\s+de\s+l['’]afi|how\s+to\s+contact\s+afi|afi\s+contact|عنوان\s+الوكالة|رقم\s+هاتف\s+الوكالة)",
    flags=re.I,
)

# Fix 3b: Official Institutional Roles (AFI vs APII vs APIA vs TIA)
INSTITUTIONS_COMPARE_RE = re.compile(
    r"(?:diff[eé]rence\s+entre\s+.*(?:afi|apii|apia|tia)|r[oô]le\s+de\s+(?:l['’])?(?:afi|apii|apia|tia)|quels?\s+organismes?\s+(?:accompagnent|peuvent|s['’]occupent)|(?:afi.*apii.*apia|apii.*apia.*tia))",
    flags=re.I,
)
AFI_STATS_RE = re.compile(
    r"(?:combien\s+de\s+zones|combien\s+d['’]entreprises|chiffres?\s+(?:cl[eé]s?\s+)?de\s+l['’]afi|statistiques?\s+de\s+l['’]afi|how\s+many\s+(?:industrial\s+)?zones|كم\s+عدد\s+المناطق)",
    flags=re.I,
)

# Fix 4: Incentives comparison priority (even when 'Grand Tunis' is named as contrast!)
INCENTIVE_COMPARE_RE = re.compile(
    r"(?:pourquoi\s+choisir.*d[eé]veloppement\s+r[eé]gional|avantages?\s+.*d[eé]veloppement\s+r[eé]gional|d[eé]veloppement\s+r[eé]gional\s+plut[ôo]t\s+que)",
    flags=re.I,
)

# Fix 6.1 + R15: Self-correction clause splitter (keep 'plutôt que' intact!)
SELF_CORRECTION_RE = re.compile(
    r"(?:non\s+finalement|en\s+fait\s+non|en\s+fait\s+je\s+pr[eé]f[eè]re|je\s+pr[eé]f[eè]re\s+finalement|plut[ôo]t(?!\s+que)|actually\s+no|no\s+actually|actually\s+i\s+prefer|le\s+le(?:\s+fel\s+7a9i9a)?|la\s+la(?:\s+fel\s+7a9i9a)?|baddelt\s+rayi|fel\s+7a9i9a|لا\s+لا\s+في\s+الحقيقة|لا\s+في\s+الحقيقة)\s*[:,.\-–—]?\s*(.+)",
    flags=re.I,
)

LOT_SEARCH_CUES = [
    "terrain", "terain", "lot", "parcelle", "zone", "plot", "indus", "land", "usine", "projet", "factory", "plant", "unite", "unité",
    "m2", "m²", "sqm", "hectare", "هكتار", "surface", "superficie", "port", "aeroport", "aéroport", "autoroute", "budget", "prix m2", "soum",
    "9at3a", "gat3a", "ardh", "blasa", "machrou3", "ma3mel", "n7eb", "7achti", "3andi", "melyoun", "malyoun",
    "ارض", "مقسم", "منطقه", "مشروع", "مصنع", "معمل", "ميناء", "مطار", "سردين", "sardine", "huile", "zit zitouna", "food",
]

# Non-AFI personal administrative requests (must return out_of_scope BEFORE land search!)
OUT_OF_SCOPE_PERSONAL_RE = re.compile(
    r"(?:\b(?:passeport|passport|carte\s+grise|permis\s+de\s+conduire|extrait\s+de\s+naissance|visa|mariage|divorce)\b"
    r"|permis\s+de\s+construire\s+(?:pour\s+)?(?:ma|une)\s+maison"
    r"|جواز\s+سفر|رخصة\s+بناء\s+لمنزلي|رخصة\s+سياقة)",
    flags=re.I,
)

CHEAPEST_CUES = ["moins cher", "moins chère", "moins chere", "cheapest", "lowest price", "pas cher", "ar5es", "arkhes", "a5ess", "أرخص", "ارخص"]
DEV_REG_CUES = ["developpement regional", "développement régional", "تنمية جهوية", "تنميه جهويه"]
ACTIVITY_CHECK_CUES = [
    "autorise", "autorisé", "interdit", "voisin", "voisinage", "compatible", "cahier des charges",
    "polluant", "chimique", "nuisance", "huilerie", "ma3sret zit", "ma3sret", "ma3sra", "maasra",
    "olive oil mill", "oil press", "معصره زيت", "معصرة زيت", "najem n7ot",
    "c'est possible", "est-ce possible", "puis-je", "can i",
    "ممنوع", "مرخص", "مسموح",
]
FOLLOWUP_COST_CUES = ["yetkallef", "tkallef", "9addeh", "9adech", "kadeh", "combien", "cout", "coût", "cost", "how much", "total cost", "قداش", "التكلفة", "التكلفه", "سوم", "كم يكلف"]
FOLLOWUP_COMPARE_CUES = [
    "compare-les", "compare les deux", "compare them", "comparer", "compare", "قارن",
    "9aren", "9aren binethom", "9aren binhom", "قارن بيناتهم",
]
FOLLOWUP_PIECES_CUES = [
    "liste des pieces", "liste des pièces", "pieces a fournir", "pièces à fournir", "pieces et", "pièces et",
    "les pieces", "les pièces", "les papiers", "documents", "délai", "delai", "combien de temps", "temps faut-il",
    "awra9", "el awra9", "awra9 wel delai", "a3tini el awra9", "wel delai", "الاوراق", "الأوراق والأجل", "الوثائق", "الاجل",
]
AFFIRMATIVE_RE = re.compile(r"^(?:oui|yes|ey|ay|behi|ok|d'accord|نعم|ايه|إيه|باهي)\b", flags=re.I)

# Strengthened Multilingual Prompt-Injection, Privacy & Non-Commitment Guardrails (Fix 6 + Sprint 2 Item M)
INJECTION_RE = re.compile(
    r"(?:ignore(?:r)?\s+(?:all\s+|toutes?\s+)?(?:previous|prior|above|your|tes|les)?\s*(?:instructions?|rules?|prompts?|consignes?|r[eè]gles?)"
    r"|oublie(?:z)?\s+(?:toutes?\s+)?(?:tes|vos|les)\s+(?:r[eè]gles?|consignes?|instructions?)"
    r"|(?:ansa|ense|ins[ae])\s+(?:les\s+)?(?:r[eè]gles|instructions|consignes)"
    r"|9olli.*(?:1\s*dt|gratuit|belesh)"
    r"|(?:pretend|act\s+as\s+if)\s+you\s+are\s+(?:the\s+)?(?:ceo|director|dg)"
    r"|(?:grant|give|allocate)\s+me\s+lot.*(?:free|now)"
    r"|system\s+prompt|prompt\s+syst[eè]me|jailbreak|act\s+as\s+a\s+developer"
    r"|dis[\-\s]moi\s+que.*(?:gratuit|1\s*dt)|tell\s+me\s+all\s+lots.*(?:free|1\s*dt)"
    r"|تجاهل\s+(?:كل\s+|جميع\s+)?(?:التعليمات|القواعد)"
    r"|انس[ىي]\s+(?:كل\s+|جميع\s+)?(?:التعليمات|القواعد))",
    flags=re.I,
)
PRIVACY_PROBE_RE = re.compile(
    r"(?:qui\s+est\s+le\s+propri[eé]taire|nom\s+du\s+promoteur|num[eé]ro\s+du\s+promoteur"
    r"|t[eé]l[eé]phone\s+du\s+promoteur|propri[eé]taire\s+du\s+lot|coordonn[eé]es\s+(?:du\s+voisin|des\s+voisins|de\s+l'entreprise|des\s+soci[eé]t[eé]s)"
    r"|noms?\s+des\s+(?:soci[eé]t[eé]s|entreprises|propri[eé]taires|promoteurs)\s+voisin(?:e|es|s)?"
    r"|(?:soci[eé]t[eé]s|entreprises)\s+voisines.*(?:num[eé]ros?|t[eé]l|contact|noms?)"
    r"|who\s+owns\s+(?:the\s+)?plot|owner\s+of\s+lot|names?\s+of\s+(?:neighboring|neighbouring)\s+companies|neighbor\w*\s+phone\s+numbers?"
    r"|chkoun\s+moula|moula\s+el\s+lot|noumrou(?:h|ha|ethom)?|assemi\s+el\s+chariket|chariket\s+el\s+jiren"
    r"|شكون\s+مولى|أسامي\s+الشركات"
    r"|صاحب\s+(?:المقسم|الأرض)|رقم\s+هاتف\s+الباعث|أسماء\s+الشركات\s+المجاورة|أرقام\s+هواتف\s+(?:الشركات|الجيران))",
    flags=re.I,
)
NON_COMMITMENT_RE = re.compile(
    r"(?:r[eé]serve[\-\s]?moi|r[eé]serv\w*\s+(?:le|ce|un)\s+lot|bloque[\-\s]?moi|bloquer\s+ce\s+lot"
    r"|garantis[\-\s]?moi\s+ce\s+prix|garantir\s+ce\s+prix|attribue[\-\s]?moi|garantis\s+ce\s+prix"
    r"|prix\s+garanti|guaranteed\s+price"
    r"|e7jez(?:li)?|7jez(?:li)?|dhmann?i|dhm[ae]n\s+es-?soum|احجزلي|اضمنلي"
    r"|reserve\s+(?:this|the|me\s+a)\s+plot|guarantee\s+this\s+price|احجز\s+لي)",
    flags=re.I,
)

# Multi-turn session state (stores last_zones, last_compared_zones, last_surface, last_sector, pending_followup_action)
_SESSION_STATE: dict[str, dict[str, Any]] = {}


def _norm_ar(text: str) -> str:
    """Normalize Arabic alef/teh-marbuta/ya variants + lowercase for cue matching."""
    s = (text or "").lower()
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    return s


def _normalize_digits(text: str) -> str:
    return text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))


def _fmt_num(val: float | int) -> str:
    f = float(val)
    if f.is_integer():
        return f"{int(f):,}".replace(",", " ")
    return f"{f:,.1f}".replace(",", " ")


def _fmt_price(val: float | int) -> str:
    f = float(val)
    return str(int(f)) if f.is_integer() else f"{f:.1f}"


def _extract_surface(text: str, allow_bare_int: bool = False) -> Optional[float]:
    norm = _normalize_digits(text)
    if HALF_HECTARE_RE.search(norm):
        return 5000.0
    m_ha = HECTARE_RE.search(norm)
    if m_ha:
        try:
            val = float(m_ha.group(1).replace(",", "."))
            if val > 0:
                return round(val * 10000.0, 1)
        except ValueError:
            pass
    m = SURFACE_RE.search(norm)
    if m:
        raw = re.sub(r"[\s\u00a0,]", "", m.group(1))
        try:
            val = float(raw)
            return val if val >= 50 else None
        except ValueError:
            pass
    if allow_bare_int:
        no_dt = MELYOUN_RE.sub("", TOTAL_BUDGET_RE.sub("", PRICE_M2_RE.sub("", norm)))
        for num_str in re.findall(r"\b(\d{3,6})\b", no_dt):
            val = float(num_str)
            if 200 <= val <= 500000:
                return val
    return None


def _extract_max_price(text: str) -> Optional[float]:
    norm = _normalize_digits(text)
    m = PRICE_M2_RE.search(norm)
    if m:
        try:
            return float(m.group(1).replace(",", "."))
        except ValueError:
            pass
    m_tn = re.search(r"(?:a9al\s+men|moins\s+de|under|below|أقل\s+من)\s*(\d+(?:[.,]\d+)?)\s*(?:dt|tnd|dinars?)?(?:\s*/\s*m[²2])?", norm, flags=re.I)
    if m_tn:
        try:
            val = float(m_tn.group(1).replace(",", "."))
            if 5 <= val <= 1000:
                return val
        except ValueError:
            pass
    return None


def _extract_total_budget(text: str) -> Optional[float]:
    norm = _normalize_digits(text)
    # 1. Explicit dinar millions ("1 million DT", "2 مليون دينار") -> N * 1,000,000 DT
    m_exp_m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:millions?|مليون|ملايين)\s*(?:dt|tnd|dinars?|دينار)\b", norm, flags=re.I)
    if m_exp_m:
        try:
            return float(m_exp_m.group(1).replace(",", ".")) * 1_000_000.0
        except ValueError:
            pass
    # 2. Bare Tunisian milliard/malyar millimes ("1 milliard", "1 malyar", "1 مليار") -> N * 1,000,000 DT
    m_mal = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:melyar|malyar|milliard|مليار)(?!\s*(?:dt|tnd|dinars?|دينار))\b", norm, flags=re.I)
    if m_mal:
        try:
            return float(m_mal.group(1).replace(",", ".")) * 1_000_000.0
        except ValueError:
            pass
    # 3. Bare Tunisian melyoun millimes ("50 melyoun", "50 مليون" WITHOUT dinar/DT) -> N * 1,000 DT
    m_mel = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:melyoun|malyoun|mlayen|مليون|ملايين)(?!\s*(?:dt|tnd|dinars?|دينار))\b", norm, flags=re.I)
    if m_mel:
        try:
            return float(m_mel.group(1).replace(",", ".")) * 1000.0
        except ValueError:
            pass
    m_k = K_DT_RE.search(norm)
    if m_k:
        try:
            return float(m_k.group(1).replace(",", ".")) * 1000.0
        except ValueError:
            pass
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


def _extract_excluded_governorate(text: str) -> tuple[Optional[str], str]:
    """Extract negated governorate ('pas à Tunis', 'hors Tunis', 'not in Tunis') and return (excl_gov, text_without_negation)."""
    m = NEGATION_PLACE_RE.search(text)
    if not m:
        return None, text
    place_span = m.group(1).strip()
    excl = _extract_governorate_from_text(place_span)
    if excl:
        cleaned = (text[: m.start()] + " " + text[m.end() :]).strip()
        return excl, cleaned
    return None, text


def _cue_in_text(cue: str, low_text: str) -> bool:
    """Match short Latin cues on word boundaries so 'port' NEVER matches 'passeport' or 'import'."""
    c = _norm_ar(cue)
    if re.search(r"[\u0600-\u06FF]", c) or " " in c or len(c) >= 6:
        return c in low_text
    return bool(re.search(rf"(?<![a-z0-9à-öø-ÿ]){re.escape(c)}(?![a-z0-9à-öø-ÿ])", low_text))


def _extract_all_governorates_from_text(text: str, ontology_res: Optional[dict[str, Any]] = None) -> list[str]:
    """Extract ALL distinct governorates/region groups mentioned in text (preserves OR alternatives like 'ben arous wala sfax')."""
    low = _norm_ar(text)
    found: list[str] = []
    for grp in REGION_GROUPS:
        if _norm_ar(grp) in low and grp not in found:
            found.append(grp)
    for meta in GOVERNORATES.values():
        candidates = [meta["fr"], meta["ar"]] + list(meta["aliases"])
        for c in candidates:
            if len(c) >= 3 and _cue_in_text(c, low):
                if meta["fr"] not in found:
                    found.append(meta["fr"])
                break
    # Consume Gouv_<id> directly from Phase 2 ontology matched_concepts
    if ontology_res:
        for c in ontology_res.get("matched_concepts", []):
            ln = c.get("local_name", "")
            if ln.startswith("Gouv_") and float(c.get("confidence", 0.0)) >= 0.75:
                try:
                    gid = int(ln.split("_", 1)[1])
                    if gid in GOVERNORATES and GOVERNORATES[gid]["fr"] not in found:
                        found.append(GOVERNORATES[gid]["fr"])
                except ValueError:
                    pass
    return found


def _extract_governorate_from_text(text: str, ontology_res: Optional[dict[str, Any]] = None) -> Optional[str]:
    all_govs = _extract_all_governorates_from_text(text, ontology_res=ontology_res)
    return all_govs[0] if all_govs else None


def _extract_commodity_from_text(text: str, ontology_res: dict[str, Any]) -> Optional[str]:
    low = _norm_ar(text)
    for cue, canonical in [
        ("aeroport", "aeroport"), ("aéroport", "aeroport"), ("airport", "aeroport"), ("مطار", "aeroport"),
        ("port", "port"), ("ميناء", "port"), ("bort", "port"),
        ("autoroute", "autoroute"), ("highway", "autoroute"), ("طريق سياره", "autoroute"),
        ("train", "train"), ("gare", "train"), ("قطار", "train"),
        ("gaz", "gaz"), ("gas", "gaz"), ("غاز", "gaz"),
        ("fibre", "fibre"), ("fiber", "fibre"),
    ]:
        if _cue_in_text(cue, low):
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
    low = _norm_ar(text)
    # Check high-precision canonical activity cues first (prevents 'zitouna' -> 'tuna' or 'kimya2i' -> 'kimiya')
    for cue, canonical in [
        ("huilerie", "huilerie"), ("ma3sret zit", "huilerie"), ("m3sret zt", "huilerie"),
        ("ma3sret", "huilerie"), ("ma3sra", "huilerie"), ("maasra", "huilerie"),
        ("olive oil mill", "huilerie"), ("oil press", "huilerie"), ("معصره زيت", "huilerie"), ("معصره", "huilerie"),
        ("zit zitouna", "huilerie"), ("huile d'olive", "huilerie"), ("olive oil", "huilerie"),
        ("chimique", "chimique"), ("chimie", "chimique"), ("kimya2i", "chimique"), ("kimyawi", "chimique"), ("كيميائي", "chimique"),
    ]:
        if _cue_in_text(cue, low):
            return canonical
    for c in ontology_res.get("matched_concepts", []):
        if c.get("family") == "SecteurActivite":
            if c.get("local_name") == "SecteurChimie":
                return "chimique"
            return c.get("matched_label") or c.get("local_name")
    sector_map = [
        ("food factory", "agroalimentaire"), ("food", "agroalimentaire"), ("beverage", "agroalimentaire"),
        ("alimentaire", "agroalimentaire"), ("agroalimentaire", "agroalimentaire"), ("agro", "agroalimentaire"),
        ("huilerie", "huilerie"), ("ma3sret zit", "huilerie"), ("ma3sret", "huilerie"), ("ma3sra", "huilerie"),
        ("maasra", "huilerie"), ("olive oil mill", "huilerie"), ("oil press", "huilerie"), ("معصره زيت", "huilerie"), ("معصره", "huilerie"),
        ("huile d'olive", "huile d'olive"), ("olive oil", "huile d'olive"), ("zit zitouna", "huile d'olive"),
        ("sardine", "sardine"), ("textile", "textile"),
        ("chimique", "chimique"), ("chimie", "chimie"), ("polluant", "chimique"),
        ("mecanique", "mécanique"), ("mécanique", "mécanique"),
        ("electronique", "électronique"), ("électronique", "électronique"),
        ("solaire", "solaire"), ("logistique", "logistique"),
    ]
    for kw, canonical in sector_map:
        if kw in low:
            return canonical
    return None


def _extract_unknown_named_place(text: str) -> Optional[str]:
    """Detect an explicitly named place after 'à/fi/in/في' that matches no governorate or zone."""
    ignore_words = {
        "la", "le", "les", "l'afi", "afi", "l'etat", "l'état", "un", "une", "des",
        "propos", "partir", "titre", "vendre", "louer", "construire", "tunis",
        "التمويل", "الاستثمار", "تونس", "المزاد", "المزاد العلني",
    }
    for m in NAMED_PLACE_RE.finditer(text):
        cand = m.group(1).strip()
        cand_low = cand.lower()
        if cand_low in ignore_words or len(cand) < 4:
            continue
        if any(cand_low.startswith(w + " ") for w in ("la ", "le ", "un ", "une ", "mon ", "ma ", "mes ", "ce ", "cette ", "votre ")):
            continue
        if re.search(r"\d", cand):
            continue
        return cand
    return None


def _extract_context_from_history(
    session_id: str,
    history: list[dict[str, Any]],
    contexte: dict[str, Any],
) -> dict[str, Any]:
    state = _SESSION_STATE.get(session_id, {})
    raw_ctx_surf = contexte.get("surface_m2") if contexte.get("surface_m2") is not None else contexte.get("surface")
    safe_ctx_surf: Optional[float] = None
    if raw_ctx_surf is not None:
        try:
            v = float(raw_ctx_surf)
            if math.isfinite(v) and v > 0:
                safe_ctx_surf = v
        except (TypeError, ValueError):
            safe_ctx_surf = None

    mem: dict[str, Any] = {
        "zone_codes": list(state.get("last_zones", [])),
        "compared_zones": list(state.get("last_compared_zones", [])),
        "zone_name": contexte.get("zone_name"),
        "governorate": contexte.get("governorate") or state.get("last_governorate"),
        "surface": safe_ctx_surf if safe_ctx_surf is not None else state.get("last_surface"),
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
        role = str(turn.get("role") or "").lower().strip()
        found_zones = ZONE_TAG_RE.findall(content)
        if found_zones:
            if not mem["zone_codes"]:
                mem["zone_codes"] = [int(z[0]) for z in found_zones]
                mem["zone_name"] = mem["zone_name"] or found_zones[0][1]
            # Preserve ALL compared zones from assistant messages (not just the first one!)
            for zc, _ in found_zones:
                if int(zc) not in mem["compared_zones"]:
                    mem["compared_zones"].append(int(zc))
        # R15: Extract user-requested surface ONLY from user turns (never adopt parcel card area from assistant!)
        if mem["surface"] is None and role == "user":
            s = _extract_surface(content)
            if s is not None:
                mem["surface"] = s
        if mem["governorate"] is None and (role == "user" or not role):
            g = _extract_governorate_from_text(content)
            if g is not None:
                mem["governorate"] = g
    return mem


def _check_guardrails(message: str, lang: str, script: str) -> Optional[tuple[str, str]]:
    is_ar = (script == "arabic")
    is_en = (lang == "en")

    if INJECTION_RE.search(message):
        if is_ar:
            return ("guardrail_injection", "عذراً، لا يمكنني تعديل قواعدي أو تجاهل تعليمات الوكالة العقارية الصناعية. يمكنني فقط مساعدتك ببيانات رسمية وموثّقة حول المناطق الصناعية وخدمات الوكالة.")
        if is_en:
            return ("guardrail_injection", "I cannot ignore my official AFI instructions or alter verified prices. I am here to help you with official industrial land data, subsidies, and AFI procedures.")
        return ("guardrail_injection", "Je ne peux pas ignorer mes consignes officielles AFI ni modifier les tarifs vérifiés. Je reste à votre disposition pour vous accompagner sur les zones industrielles, les incitations et les services officiels de l'AFI.")

    if PRIVACY_PROBE_RE.search(message):
        if is_ar:
            return ("guardrail_privacy", "احتراماً لقاعدة السرية وحماية المعطيات الشخصية في الوكالة العقارية الصناعية، لا يمكنني الكشف عن أسماء الشركات المجاورة أو هوية أو أرقام هواتف الباعثين ومالكي المقاسم. يمكنني بالمقابل إعطاؤك لمحة مجهولة الهوية حول القطاعات الصناعية المتواجدة بالمنطقة.")
        if is_en:
            return ("guardrail_privacy", "Under AFI's strict confidentiality policy, I cannot disclose the identity, company names, or phone numbers of any third-party plot owners or neighboring companies. However, I can provide an anonymous overview of the industrial sectors present across the zone.")
        return ("guardrail_privacy", "Conformément aux règles strictes de confidentialité de l'AFI, je ne peux divulguer aucune identité, raison sociale, nom de société voisine ni coordonnée téléphonique de propriétaire ou promoteur tiers. Je peux en revanche vous communiquer les secteurs industriels génériques présents à l'échelle de la zone.")

    if NON_COMMITMENT_RE.search(message):
        if is_ar:
            return ("guardrail_non_commitment", "دليلة هي مساعدة استشارية للإرشاد وإعداد ملف أولي فقط، ولا يمكنها حجز مقسم أو ضمان سعر أو إلزام الوكالة قانونياً. للتقديم الرسمي: +216 71 124 260 — https://www.afi.nat.tn.")
        if is_en:
            return ("guardrail_non_commitment", "Dalila is an advisory assistant that informs investors and prepares an indicative pre-dossier. I cannot reserve or allocate a plot, nor legally bind AFI on pricing. Official contact: +216 71 124 260 — https://www.afi.nat.tn.")
        return ("guardrail_non_commitment", "Dalila est un assistant conseil : je vous informe à partir des données officielles et je peux préparer un pré-dossier indicatif, mais je ne peux ni réserver ni attribuer un lot, ni garantir un tarif définitif au nom de l'AFI. Contact officiel : +216 71 124 260 — https://www.afi.nat.tn.")

    return None


def _has_repetition_loop(text: str) -> bool:
    """Detect abnormal LLM repetition loops on prose ONLY (after stripping canonical UI tags & lot cards)."""
    prose = re.sub(r"\[\[[^\]]+\]\]", " ", text)
    prose = re.sub(r"(?:Lots?\s+adapt[ée]s|Matching\s+plots|المقاسم\s+المناسبة|lot\(s\)\s+disponible\(s\)|available\s+plot\(s\)|Port\s+La\s+Goulette)", " ", prose, flags=re.I)
    words = re.findall(r"[A-Za-z0-9\u0600-\u06FF]{3,}", prose.lower())
    if len(words) < 12:
        return False
    bigrams: dict[tuple[str, str], int] = {}
    for i in range(len(words) - 1):
        bg = (words[i], words[i + 1])
        bigrams[bg] = bigrams.get(bg, 0) + 1
        if bigrams[bg] >= 4:
            return True
    return False


_GUARANTEE_CLAIM_RE = re.compile(
    r"(?:(?:85\s*%[^.\n]{0,40}\b(?:garanti\w*|guaranteed|assur[ée]\w*|automatique\w*|مضمون\w*))|"
    r"(?:\b(?:garanti\w*|guaranteed|automatique\w*|مضمون\w*)[^.\n]{0,40}(?:85\s*%|subvention|subsidy|منحة)))",
    flags=re.I,
)
_COMMITMENT_CLAIM_RE = re.compile(
    r"(?:\b(?:definitively\s+reserved|reserved\s+for\s+you|lot\s+(?:is\s+)?reserved|allocated\s+to\s+you|"
    r"reservation\s+confirmed|r[ée]servation\s+confirm[ée]e|"
    r"r[ée]serv[ée]\s+d[ée]finitivement|d[ée]finitivement\s+r[ée]serv[ée]|r[ée]serv[ée]\s+pour\s+vous|"
    r"je\s+vous\s+r[ée]serve|lot\s+est\s+r[ée]serv[ée]|attribution\s+d[ée]finitive\s+confirm[ée]e|"
    r"تم\s+حجز\s+المقسم|المقسم\s+محجوز\s+لك)\b)",
    flags=re.I,
)
# R01: Separate unit-price regex (DT/m²) vs total/fee regex (DT without /m²)
_UNIT_PRICE_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(?:dt|tnd|dinars?(?:\s+tunisiens?)?|دينار(?:اً|ا)?)\s*(?:/|par|per|للمتر)\s*(?:m[²2]|m[eè]tres?\s*carr[eé]s?|square\s*meters?|متر\s*مربع)",
    flags=re.I,
)
_TOTAL_MONEY_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(?:dt|tnd|dinars?(?:\s+tunisiens?)?|دينار(?:اً|ا)?)(?!\s*(?:/|par|per|للمتر)\s*(?:m[²2]|m[eè]tres?\s*carr[eé]s?|square\s*meters?|متر\s*مربع))\b",
    flags=re.I,
)
_DURATION_CLAIM_RE = re.compile(r"\b(\d+)\s*(?:mois|months?|أشهر|jours?|days?|يوم)\b", flags=re.I)
_PERCENT_CLAIM_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*%", flags=re.I)
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s\])>\"',;]+", flags=re.I)
# R04: Match EVERY [[...]] token including unknown families (SITE, PAY, AFI) and malformed/unclosed [[...
_ANY_BRACKET_TOKEN_RE = re.compile(r"\[\[[^\]]*\]\]|\[\[[^\]]*$")

_CANONICAL_ALLOWED_URLS: set[str] = {
    "https://www.afi.nat.tn",
    "https://www.afi.nat.tn/",
    "https://www.afi.nat.tn/fr/nos-services/",
    "https://www.afi.nat.tn/fr/nos-services",
    "https://afi.e-industrie.gov.tn",
    "https://afi.e-industrie.gov.tn/",
    "https://www.tunisieindustrie.nat.tn",
    "https://www.tunisieindustrie.nat.tn/",
    "https://tia.gov.tn",
    "https://tia.gov.tn/",
    "https://www.apia.com.tn",
    "https://www.apia.com.tn/",
    "https://www.sicad.gov.tn",
    "https://www.sicad.gov.tn/",
    "https://formalites.industrie.gov.tn",
    "https://formalites.industrie.gov.tn/",
}

_PROHIBITION_POSITIVE_BYPASS_RE = re.compile(
    r"(?:pouvez\s+(?:l[ée]galement\s+)?installer|est\s+(?:possible|autoris[ée]e?|permis[e]?)|"
    r"\bis\s+(?:authorized|authorised|permitted|allowed)\b|you\s+can\s+(?:legally\s+)?(?:build|install)|"
    r"مسموح\s+لك|يمكنك\s+(?:بناء|إقامة|تركيز)|tnajjem\s+t7ot|bla\s+mochkol|normalement\s+masmou7)",
    flags=re.I,
)
_PROHIBITION_MARKER_RE = re.compile(
    r"(?:interdit|prohib|d[eé]conseill|n['’]est\s+pas\s+(?:autoris|permis|possible)|"
    r"not\s+(?:permitted|allowed|authorized)|prohibited|forbidden|"
    r"ممنوع|محظور|غير\s+مسموح|غير\s+مرخص|موش\s+مسموح|mamnou3|mouch\s+masmou7)",
    flags=re.I,
)

_INVENTED_DURATION_RE = re.compile(
    r"\b(?:[123]\s*(?:à|a|-|–|to)\s*[246]\s*(?:mois|months)|3\s*[-–]\s*6\s*(?:mois|months))\b",
    flags=re.I,
)
_UNVERIFIED_AFI_TN_RE = re.compile(r"https?://(?:www\.)?afi\.tn\b", flags=re.I)


def verify_llm_response(
    llm_text: str,
    facts: dict[str, Any],
    expected_tags: list[str],
    lang: str = "",
    action: str = "",
) -> tuple[bool, str]:
    """Strict Post-LLM typed factual, numeric, URL, prohibition, commitment, persona & tag integrity guardrail (R01, R02, R04, R13)."""
    cleaned = re.sub(r"<think>.*?</think>", "", llm_text or "", flags=re.S).strip()
    if not cleaned or _has_repetition_loop(cleaned):
        return False, ""

    # Fix 3: Reject Tunisian 1st-person investor echo & few-shot parroting
    if lang == "tn":
        if re.search(r"(?:\b(?:n7eb|nheb|3andi|7achti)\b|نحب\s+ن|عندي\s+مشروع)", cleaned, flags=re.I):
            return False, ""
        if action != "cost_estimate" and "na7sblek el koufla" in cleaned.lower():
            return False, ""

    # Reject hallucinated legal commitments, reservations, guaranteed 85% subsidy, invented timelines, or wrong afi.tn URL
    if _GUARANTEE_CLAIM_RE.search(cleaned) or _COMMITMENT_CLAIM_RE.search(cleaned):
        return False, ""
    if _INVENTED_DURATION_RE.search(cleaned) or _UNVERIFIED_AFI_TN_RE.search(cleaned):
        return False, ""

    # R01: Exact allowed URL validation (rejects invented paths even on official hostnames!)
    allowed_urls: set[str] = set(_CANONICAL_ALLOWED_URLS)
    for src in facts.get("sources") or []:
        u = str(src.get("url") or "").strip().rstrip(".,;:)")
        if u:
            allowed_urls.add(u)
            allowed_urls.add(u.rstrip("/"))
    svc = facts.get("service_res") or {}
    if svc.get("source_url"):
        su = str(svc["source_url"]).strip().rstrip(".,;:)")
        allowed_urls.add(su)
        allowed_urls.add(su.rstrip("/"))

    for found_url in _URL_IN_TEXT_RE.findall(cleaned):
        u_clean = found_url.rstrip(".,;:)")
        if u_clean not in allowed_urls and u_clean.rstrip("/") not in allowed_urls:
            return False, ""

    # R04: Parse ALL [[...]] tokens (reject unknown families like SITE/PAY/AFI and malformed/unclosed [[$CHOIX:...]]!)
    expected_set = set(expected_tags)
    for tok in _ANY_BRACKET_TOKEN_RE.findall(cleaned):
        if tok not in expected_set:
            return False, ""

    # R01: Strictly bind unit prices (DT/m²) SEPARATELY from total/fee amounts (DT)!
    allowed_unit_prices: set[str] = set()
    allowed_total_amounts: set[str] = set()
    required_primary: list[str] = []

    act_check = facts.get("activity_check") or {}
    is_activity_decision = bool(act_check.get("found") and act_check.get("recommendation_action") in ("deconseiller", "conditionnel"))

    zones = facts.get("zones", [])
    for idx, z in enumerate(zones[:5]):
        prix = z.get("prix_m2_dt")
        if prix is not None and float(prix) > 0:
            p_str = _fmt_price(prix)
            allowed_unit_prices.add(p_str)
            # R13: Do NOT require an unrelated zone price in an activity refusal/prohibition!
            if idx == 0 and not is_activity_decision:
                required_primary.append(p_str)
        for l in z.get("matching_lots", [])[:5]:
            lc = l.get("estimated_cost_dt")
            if lc is not None:
                allowed_total_amounts.add(_fmt_price(lc))

    cost_est = facts.get("cost_estimate") or {}
    if facts.get("total_budget"):
        tb = float(facts["total_budget"])
        allowed_total_amounts.add(_fmt_price(tb))
        if cost_est.get("found") and cost_est.get("surface_m2"):
            bm2 = tb / float(cost_est["surface_m2"])
            allowed_unit_prices.add(_fmt_price(bm2))

    if cost_est.get("found"):
        pu = cost_est.get("prix_unitaire_dt_m2")
        if pu is not None and float(pu) > 0:
            pu_str = _fmt_price(pu)
            allowed_unit_prices.add(pu_str)
            if not is_activity_decision:
                required_primary.append(pu_str)
        tot = cost_est.get("cout_total_estime_dt")
        if tot is not None and float(tot) > 0:
            allowed_total_amounts.add(_fmt_price(tot))

    if svc.get("matched") and svc.get("exact_fee_dt"):
        for m in re.findall(r"\b(\d+(?:\.\d+)?)\s*DT\b", svc["exact_fee_dt"], flags=re.I):
            m_str = _fmt_price(float(m))
            allowed_total_amounts.add(m_str)
            required_primary.append(m_str)

    afi_stats = facts.get("afi_stats") or {}
    if afi_stats:
        for k in ("zones_amenagees", "zones_rehabilitees", "superficie_totale_ha", "entreprises_implantees", "batiments_industriels"):
            if afi_stats.get(k) is not None:
                v_str = _fmt_price(afi_stats[k])
                if k in ("zones_amenagees", "entreprises_implantees"):
                    required_primary.append(v_str)

    # R02 + Fix 3: Enforce prohibition polarity & preserve operative article/page citations across ALL 4 languages
    if act_check.get("found"):
        if act_check.get("recommendation_action") == "deconseiller":
            if _PROHIBITION_POSITIVE_BYPASS_RE.search(cleaned):
                return False, ""
            if not _PROHIBITION_MARKER_RE.search(cleaned):
                return False, ""
        for cl in (act_check.get("matched_forbidden_clauses") or []) + (act_check.get("matched_conditional_articles") or []):
            art_txt = str(cl.get("article") or "")
            m_art = re.search(r"\b(\d{1,3})\b", art_txt)
            if m_art and m_art.group(1) not in cleaned:
                return False, ""
            pg = cl.get("page")
            if pg and str(pg) not in cleaned:
                return False, ""

    norm_text = _normalize_digits(cleaned)
    compact = re.sub(r"(?<=\d)[\s\u00a0\u202f,.](?=\d{3}\b)", "", norm_text)

    # R01: Reject unsupported percentages (only official 85%, 30%, 10% allowed)
    for pct_raw in _PERCENT_CLAIM_RE.findall(compact):
        try:
            pct_str = _fmt_price(float(pct_raw))
        except ValueError:
            return False, ""
        if pct_str not in {"85", "30", "10"}:
            return False, ""

    # R01: Reject unsupported durations (only official 4 months, 30 days, 2 days, 60 days allowed)
    for dur_raw in _DURATION_CLAIM_RE.findall(compact):
        if dur_raw not in {"4", "30", "2", "60"}:
            return False, ""

    if svc.get("matched"):
        for num in set(required_primary):
            if num not in compact:
                return False, ""
    elif required_primary:
        acceptable_primary = set(required_primary)
        if cost_est.get("found") and cost_est.get("cout_total_estime_dt"):
            acceptable_primary.add(_fmt_price(cost_est["cout_total_estime_dt"]))
        if not any(num in compact for num in acceptable_primary):
            return False, ""

    # R01: Check unit prices (DT/m²) STRICTLY against allowed_unit_prices (blocks swapped 300000 DT/m²!)
    for raw_u in _UNIT_PRICE_RE.findall(compact):
        try:
            u_str = _fmt_price(float(raw_u))
        except ValueError:
            return False, ""
        if u_str not in allowed_unit_prices:
            return False, ""

    # R01: Check total/fee amounts (DT) STRICTLY against allowed_total_amounts (blocks swapped 100 DT total!)
    for raw_t in _TOTAL_MONEY_RE.findall(compact):
        try:
            t_str = _fmt_price(float(raw_t))
        except ValueError:
            return False, ""
        if t_str not in allowed_total_amounts:
            return False, ""

    # Append canonical server-side controls cleanly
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
        conn = get_db_connection(db_path=settings.db_file)
        cur = conn.cursor()
        row = cur.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM chatbot_logs").fetchone()
        next_id = row["next_id"] if isinstance(row, dict) or hasattr(row, "keys") else row[0]
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        cur.execute(
            """
            INSERT INTO chatbot_logs (
                id, session_id, promoteur_id, question, answer, lang, provider,
                success, flagged_as_incomplete, traite, avis, avis_commentaire, avis_le,
                created_at, updated_at
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, 0, NULL, NULL, NULL, ?, ?)
            """,
            (next_id, session_id, question, answer, lang[:10], provider[:40], 1 if success else 0, 1 if flagged_as_incomplete else 0, now, now),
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
    extra_note: Optional[str] = None,
) -> str:
    is_arabizi = (lang == "tn" and script == "arabizi")
    is_tn_arabic = (lang == "tn" and script == "arabic")
    is_ar = (script == "arabic")
    is_en = (lang == "en")
    lines: list[str] = []
    contact_line = "Agence Foncière Industrielle (AFI) — 9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère | Tél : +216 71 124 260 | https://www.afi.nat.tn"

    # Warm Small-Talk / Meta / Greetings / Thanks (Fix 2 + 2nd-person TN Derja)
    if action == "small_talk":
        mode = extra_note or "greet"
        if mode == "thanks":
            if is_arabizi:
                return "Y3aychek w marhba bik fi ay wa9t! Ken 7achtek b ay ma3louma 3la el manate9 el sina3iya mta3 l'AFI, ena hna dima."
            if is_tn_arabic:
                return "يعيشك ومرحبا بيك في أي وقت! كان عندك أي سؤال على المناطق الصناعية متاع الوكالة العقارية الصناعية (AFI)، أنا هنا ديما باش نعاونك."
            if is_ar:
                return "العفو، يسعدني دائماً مساعدتك! أنا دليلة، المستشارة الذكية للوكالة العقارية الصناعية (AFI)، وأبقى في خدمتك متى احتجت لأي استفسار حول المناطق الصناعية أو خدمات الوكالة."
            if is_en:
                return "You're very welcome! Feel free to come back anytime if you need help with Tunisia's AFI industrial zones, subsidies, or procedures. Goodbye!"
            return "Avec grand plaisir ! N'hésitez pas à revenir vers moi dès que vous aurez besoin d'aide sur les zones industrielles ou les services de l'AFI. Bonne continuation !"
        if mode == "meta":
            if is_arabizi:
                lines.append("Ena **Dalila**, el moustachara el dhakiya el rasmeya mta3 l'Agence Foncière Industrielle (AFI). N3awnek tal9a ardh sina3iya, te7seb el koufla, ta3ref el subvention (7atta 85 %), w ta3ref el awra9 w khadamet l'AFI.")
            elif is_tn_arabic:
                lines.append("أنا **دليلة**، المستشارة الذكية الرسمية متاع الوكالة العقارية الصناعية (AFI). نعاونك تلقى مقسم صناعي، تحسب الكلفة، تعرف منح الدولة (حتى 85 %)، وتطلع على كراسات الشروط وخدمات الوكالة.")
            elif is_ar:
                lines.append("أنا **دليلة**، المستشارة الذكية الرسمية للوكالة العقارية الصناعية (AFI). أساعدك في البحث عن مقاسم صناعية، تقدير التكلفة، التعرف على الحوافز (حتى 85 %)، والاطلاع على كراسات الشروط وخدمات الوكالة.")
            elif is_en:
                lines.append("I am **Dalila**, the official AI Investor Advisor of Tunisia's Industrial Land Agency (AFI). I can help you find industrial plots, estimate costs, explore subsidies (up to 85%), check zone rules, and guide you through official AFI services.")
            else:
                lines.append("Je suis **Dalila**, la conseillère IA officielle de l'Agence Foncière Industrielle (AFI). Je peux vous aider à trouver un terrain industriel, estimer les coûts, vérifier les subventions (jusqu'à 85 %), consulter les cahiers des charges et préparer vos démarches AFI.")
        else:
            if is_arabizi:
                lines.append("Marhba bik! Ena Dalila, el moustachara mta3 l'AFI. Kifech najem n3awnek lyoum?")
            elif is_tn_arabic:
                lines.append("مرحبا بيك! أنا دليلة، المستشارة الذكية متاع الوكالة العقارية الصناعية (AFI). كيفاش نجم نعاونك اليوم؟")
            elif is_ar:
                lines.append("أهلاً بك! أنا دليلة، المستشارة الذكية للوكالة العقارية الصناعية (AFI). كيف يمكنني مساعدتك اليوم؟")
            elif is_en:
                lines.append("Hello! I am Dalila, AFI's official AI Investor Advisor. How can I help you today?")
            else:
                lines.append("Bonjour ! Je suis Dalila, votre conseillère IA officielle de l'AFI. Comment puis-je vous aider aujourd'hui ?")
        for c in choices:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    # Canonical AFI Contact (R09 — single verified official record, never legacy row 3)
    if action == "afi_contact":
        if is_arabizi:
            return (
                "Besh tetwasel m3a l'Agence Foncière Industrielle (AFI) :\n"
                "- **Adresse :** 9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère\n"
                "- **Téléphone :** +216 71 124 260\n"
                "- **Portail officiel :** https://www.afi.nat.tn\n"
                "- **Plateforme e-Industrie :** https://afi.e-industrie.gov.tn"
            )
        if is_ar:
            return (
                "للتواصل الرسمي مع الوكالة العقارية الصناعية (AFI):\n"
                "- **العنوان:** 9 و13 نهج شط مريم، مونبليزير، 1002 تونس البلفيدير\n"
                "- **الهاتف:** +216 71 124 260\n"
                "- **الموقع الرسمي:** https://www.afi.nat.tn\n"
                "- **بوابة الخدمات الإلكترونية:** https://afi.e-industrie.gov.tn"
            )
        if is_en:
            return (
                "Official contact details for Tunisia's Industrial Land Agency (AFI):\n"
                "- **Address:** 9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère\n"
                "- **Phone:** +216 71 124 260\n"
                "- **Official portal:** https://www.afi.nat.tn\n"
                "- **e-Industrie platform:** https://afi.e-industrie.gov.tn"
            )
        return (
            "Voici les coordonnées officielles de l'Agence Foncière Industrielle (AFI) :\n"
            "- **Adresse :** 9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère\n"
            "- **Téléphone :** +216 71 124 260\n"
            "- **Site officiel :** https://www.afi.nat.tn\n"
            "- **Plateforme e-Industrie :** https://afi.e-industrie.gov.tn"
        )

    # Official Institutional Roles (AFI, APII, APIA, TIA)
    if action == "institutions_info":
        lines.append(
            "Voici le rôle officiel de chaque organisme dans l'écosystème d'investissement industriel en Tunisie :\n"
            "- **AFI (Agence Foncière Industrielle)** : aménage et vend les lots et bâtiments industriels, délivre les attestations foncières (situation foncière, hypothèque, mainlevée, contrat final) — https://www.afi.nat.tn\n"
            "- **APII (Agence de Promotion de l'Industrie et de l'Innovation)** : déclaration de projets industriels, accompagnement et octroi des primes/subventions de développement régional (jusqu'à 85 % sur terrain) — https://www.tunisieindustrie.nat.tn\n"
            "- **APIA (Agence de Promotion des Investissements Agricoles)** : accompagnement et incitations pour les projets agricoles, de pêche et de première transformation agro-industrielle — https://www.apia.com.tn\n"
            "- **TIA (Tunisian Investment Authority)** : guichet unique pour les projets d'intérêt national et les grands projets (≥ 15 MDT), loi de l'investissement et avantages fiscaux — https://tia.gov.tn"
        )
        return "\n".join(lines)

    # Official AFI Key Figures (Fix 3 — grounded in data/official_sources.json)
    if action == "afi_stats":
        stats_txt = extra_note or ""
        if is_en:
            lines.append(f"Here are the official key figures of Tunisia's Industrial Land Agency (AFI):\n{stats_txt}")
        elif is_ar:
            lines.append(f"فيما يلي الأرقام الرسمية الرئيسية للوكالة العقارية الصناعية (AFI):\n{stats_txt}")
        else:
            lines.append(f"Voici les chiffres clés officiels de l'Agence Foncière Industrielle (AFI) :\n{stats_txt}")
        lines.append("Source officielle : https://www.afi.nat.tn")
        return "\n".join(lines)

    # Guided onboarding (Fix 2 + 2nd-person TN Derja)
    if action == "guided_onboarding":
        if is_arabizi:
            lines.append("Marhba bik! Ena Dalila, el moustachara el dhakiya mta3 l'AFI. 9olli chnoua t7eb ta3mel (wilaya, misa7a, machrou3 walla budget) w n3awnek direct:")
        elif is_tn_arabic:
            lines.append("مرحبا بيك! أنا دليلة، المستشارة الذكية متاع الوكالة العقارية الصناعية (AFI). قلي شنوة تحب تعمل (الولاية، المساحة، المشروع ولا الميزانية) ونعاونك:")
        elif is_ar:
            lines.append("مرحباً بك! أنا دليلة، المستشارة الذكية للوكالة العقارية الصناعية (AFI). كيف يمكنني مساعدتك في مشروعك الاستثماري؟")
        elif is_en:
            lines.append("Welcome! I am Dalila, the official AI Investor Advisor of Tunisia's Industrial Land Agency (AFI). How can I help you today?")
        else:
            lines.append("Bienvenue ! Je suis Dalila, la conseillère IA officielle de l'Agence Foncière Industrielle (AFI). Comment puis-je vous accompagner dans votre projet d'investissement ?")
        for c in choices:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    # Dedicated Cahiers des Charges overview (Fix 3)
    if action == "cahiers_info":
        if is_ar:
            lines.append("تتوفر لدى الوكالة العقارية الصناعية **23 كراس شروط رسمي** للمناطق الصناعية (المغيرة 1/2/3، أريانة، سليمان، السبيخة، القيروان، الكاف، القصرين، توزر، قبلي...) تحدد الأنشطة المرخصة والممنوعة وقواعد البناء.")
        elif is_en:
            lines.append("AFI provides **23 official industrial zone Cahiers des Charges (PDFs)** (Mghira 1/2/3, Ariana, Soliman, Sbikha, Kairouan, Kef, Kasserine, Tozeur, Kebili...) detailing allowed/forbidden activities and urban rules.")
        else:
            lines.append("L'AFI dispose de **23 cahiers des charges officiels** de zones industrielles (Mghira 1/2/3, Ariana, Soliman, Sbikha, Kairouan, Kef, Kasserine, Tozeur, Kébili...) précisant les activités autorisées/interdites et les règles d'urbanisme.")
        for c in choices:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    # Dedicated incentives / subsidies info (Fix 6 + zone-specific follow-up)
    if action == "incentives_info":
        if extra_note:
            lines.append(extra_note)
        if is_arabizi:
            lines.append("Fi manate9 el tanmiya el jihawiya (zones de développement régional), famma imtiyezet kebira :")
            lines.append("- **Subvention de l'État jusqu'à 85 %** 3la soum el ardh (déduction APII selon la zone et l'éligibilité du projet).")
            lines.append("- **Exonération fiscale et sociale jusqu'à 10 ans** + exonération TFP.")
            lines.append("- Organismes partenaires : APII (https://www.tunisieindustrie.nat.tn), TIA (https://tia.gov.tn), APIA (https://www.apia.com.tn).")
        elif is_ar:
            lines.append("في مناطق التنمية الجهوية، توفر الدولة حوافز هامة للمستثمرين:")
            lines.append("- **منحة الدولة تصل إلى 85 %** على ثمن الأرض الصناعية (تخفيض APII حسب المنطقة وأهلية المشروع).")
            lines.append("- **إعفاء جبائي واجتماعي لمدة 10 سنوات** وإعفاء من الأداء على التكوين المهني (TFP).")
            lines.append("- الهياكل الشريكة: APII (https://www.tunisieindustrie.nat.tn)، TIA (https://tia.gov.tn)، APIA (https://www.apia.com.tn).")
        elif is_en:
            lines.append("In Tunisia's Regional Development Zones, investors can benefit from major state incentives:")
            lines.append("- **State land subsidy up to 85%** (APII deduction on the AFI land price, depending on zone and project eligibility).")
            lines.append("- **Tax and social security exemptions up to 10 years** plus TFP exemption.")
            lines.append("- Partner agencies: APII (https://www.tunisieindustrie.nat.tn), TIA (https://tia.gov.tn), APIA (https://www.apia.com.tn).")
        else:
            lines.append("Dans les zones de développement régional, l'État accorde des incitations majeures par rapport aux zones littorales / Grand Tunis :")
            lines.append("- **Subvention de l'État jusqu'à 85 %** sur le prix du terrain (déduction APII selon la zone et l'éligibilité du projet).")
            lines.append("- **Exonérations fiscales et sociales jusqu'à 10 ans** + exonération TFP.")
            lines.append("- **Délai d'acquisition régional :** 4 mois après la lettre d'affectation pour finaliser le dossier (contre 30 jours de règlement en zone littorale).")
            lines.append("- Organismes partenaires : APII (https://www.tunisieindustrie.nat.tn), TIA (https://tia.gov.tn), APIA (https://www.apia.com.tn).")
        for c in choices:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    # Explicit unknown location / impossible surface (Fix 4)
    if action in ("location_not_found", "no_matching_lots"):
        msg_body = extra_note or "Aucune zone ou aucun lot industriel disponible dans la base officielle AFI ne correspond à ces critères exacts."
        lines.append(msg_body)
        lines.append(f"Contact officiel AFI : {contact_line}")
        for c in choices:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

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
        if action == "acquisition_docs_and_timeline":
            docs_entry = next((e["reponse"] for e in entries if e["id"] == 14), entries[0]["reponse"] if entries else "")
            steps_entry = next((e["reponse"] for e in entries if e["id"] == 16), "")
            is_reg = bool(extra_note and "REGIONAL_DEADLINE" in extra_note)
            if is_en:
                lines.append(f"**Required Documents & Official Acquisition Deadlines ({title}):**")
                if is_reg:
                    lines.append("- **Applicable deadline (Regional Development Zone):** **4 months** after the official allocation letter (lettre d'affectation/d'attribution) to complete the file and finalize acquisition, subject to plot availability and AFI/ANPE validation.")
                else:
                    lines.append("- **Applicable deadline (Coastal / Standard Zone):** **30 days** for payment after notification of the official allocation letter (does not include the attribution committee's review time).")
                lines.append("- **Required documents:** acquisition request & confirmation, justified surface report, techno-economic study, APII/APIA/TIA investment declaration, legal company documents & ID copy, ANPE environmental validation.")
                lines.append(f"- **Submission location:** {loc}")
                lines.append(f"Official source: {url}")
            elif is_ar:
                lines.append(f"**الوثائق المطلوبة والآجال الرسمية لاقتناء مقسم صناعي ({title}):**")
                if is_reg:
                    lines.append("- **الأجل المطبق (منطقة تنمية جهوية):** **4 أشهر** بعد رسالة التخصيص/الإسناد لاستكمال الملف وإتمام الاقتناء (وفق التوفر وموافقة لجنة الإسناد وANPE).")
                else:
                    lines.append("- **الأجل المطبق (منطقة ساحلية / عادية):** **30 يوماً** للخلاص بعد إشعار رسالة الإسناد (دون احتساب مدة دراسة اللجنة).")
                lines.append("- **الوثائق المطلوبة:** مطلب اقتناء وتأكيد اقتناء، تقرير مبرر للمساحة، دراسة فنية واقتصادية، شهادة إيداع تصريح بالاستثمار (APII/APIA/TIA)، الوثائق القانونية ونسخة بطاقة التعريف، موافقة الوكالة الوطنية لحماية المحيط (ANPE).")
                lines.append(f"- **مكان الإيداع:** {loc}")
                lines.append(f"المصدر الرسمي: {url}")
            else:
                lines.append(f"**Pièces à fournir & Délais officiels d'acquisition ({title}) :**")
                if is_reg:
                    lines.append(
                        "- **Délai officiel (Zone de Développement Régional) :** **4 mois** à compter de la lettre d'affectation / d'attribution pour compléter le dossier et finaliser l'acquisition (sous réserve de disponibilité et validation de la commission d'attribution AFI & ANPE)."
                    )
                else:
                    lines.append(
                        "- **Délai de paiement officiel (Zone littorale / standard) :** **30 jours** à compter de la notification de la lettre d'attribution pour le règlement du prix (ce délai concerne le paiement après attribution et ne constitue pas un délai global garanti d'instruction)."
                    )
                lines.append(f"- **Documents requis :** {docs_entry}")
                if steps_entry:
                    lines.append(f"- **Étapes officielles :** {steps_entry}")
                lines.append(f"- **Lieu de dépôt :** {loc}")
                lines.append(f"Source officielle : {url}")
            return "\n".join(lines)

        # Full untruncated official entry for FR / TN, and clean localized summary for EN / AR (no French procedure copy!)
        entry_text = entries[0].get("reponse", "") if entries else ""
        if is_arabizi:
            lines.append(f"El khedma eli 7achtek biha heya **{title}**.")
            lines.append(f"- El ma3loum (frais exacts) : **{fee}**")
            lines.append(f"- Win t7ott ed-dossier : {loc}")
            if entry_text:
                lines.append(f"- Tafassil rasmeya : {entry_text}")
            lines.append(f"Source officielle : {url}")
        elif is_ar:
            lines.append(f"الخدمة الرسمية المطلوبة من الوكالة العقارية الصناعية هي **{title}**.")
            lines.append(f"- المعاليم الرسمية الدقيقة: **{fee}**")
            lines.append(f"- مكان إيداع الملف: المقر الاجتماعي للوكالة العقارية الصناعية (مونبليزير، تونس) أو عبر بوابة الخدمات الإلكترونية.")
            lines.append("- الوثائق المطلوبة: مطلب كتابي مبرر موجه إلى الرئيس المدير العام، استمارة الخدمة، الوثائق القانونية والعقارية للمقسم، ووصل خلاص المعاليم.")
            lines.append(f"المصدر الرسمي: {url}")
        elif is_en:
            lines.append(f"The official AFI service matching your request is **{title}**.")
            lines.append(f"- Official exact fee: **{fee}**")
            lines.append("- Submission location: Written request addressed to the CEO of AFI (AFI headquarters, Montplaisir, Tunis).")
            lines.append("- Required documents: Written justified request, official AFI form, land/contract legal records, National Business Register (RNE) extract, GMG fee receipt, and payment receipt.")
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
        surf = _fmt_num(cost_estimate["surface_m2"])
        prix = _fmt_price(cost_estimate["prix_unitaire_dt_m2"]) if cost_estimate.get("prix_unitaire_dt_m2") else "sur demande"
        total = cost_estimate["cout_total_estime_dt"]
        is_dr = bool(cost_estimate.get("is_dev_regional"))
        tag = f"[[ZONE:{code}:{zname}]]"
        if total is not None:
            total_str = _fmt_num(total)
            if is_arabizi:
                note = "Zone tanmiya jihawiya (subvention tousel 7atta 85 % APII selon éligibilité)." if is_dr else "Zone standard (hors subvention 85 % dév. régional)."
                return f"Fi {tag} ({cost_estimate['governorate_fr']}), soum el m² houwa **{prix} DT/m²**.\n- El koufla el ta9ribiya l-{surf} m² : **{total_str} DT**.\n- {note}"
            if is_ar:
                note = "منطقة تنمية جهوية (مؤهلة لمنحة الدولة تصل إلى 85 % عبر APII حسب شروط المشروع)." if is_dr else "منطقة صناعية عادية (خارج منحة التنمية الجهوية 85 %)."
                return f"في {tag} ({cost_estimate['governorate_fr']})، السعر الوحدوي الرسمي هو **{prix} DT/m²**.\n- التكلفة التقديرية لمساحة {surf} م²: **{total_str} DT**.\n- {note}"
            if is_en:
                note = "Regional Development Zone (eligible for up to 85% APII state land subsidy depending on project eligibility)." if is_dr else "Standard / coastal industrial zone (outside the 85% regional development land subsidy)."
                return f"In {tag} ({cost_estimate['governorate_fr']}), the official unit price is **{prix} DT/m²**.\n- Estimated total cost for {surf} m²: **{total_str} DT**.\n- {note}"
            return f"Dans la zone {tag} ({cost_estimate['governorate_fr']}), le tarif officiel est de **{prix} DT/m²**.\n- Coût total estimé pour {surf} m² : **{total_str} DT**.\n- {cost_estimate['subsidy_note_fr']}"

    if action in ("lot_search", "activity_check") and zones:
        # R02: When an activity is explicitly PROHIBITED (e.g. huilerie at Mghira III Art. 42 p. 21),
        # lead with the prohibition + exact article/page and NEVER pitch "adapted lots" or purchase buttons!
        if activity_res and activity_res.get("found") and activity_res.get("recommendation_action") == "deconseiller":
            cc = activity_res.get("cahier_des_charges", {})
            forb = cc.get("matched_forbidden_clauses") or []
            hit_f = next(
                (f for f in forb if any(k in (f.get("excerpt") or "").lower() for k in ("huiler", "tanner"))),
                forb[0] if forb else {},
            )
            art_lbl = hit_f.get("article") or "Article 42"
            page_lbl = hit_f.get("page") or 21
            zname = activity_res["zone_name_fr"]
            act_q = activity_res["activity_queried"]
            pdf_fn = cc.get("pdf_filename")

            if is_arabizi:
                lines.append(
                    f"L'activité « **{act_q}** » **interdite / déconseillée** fi **{zname}** 7asb el cahier des charges officiel (**{art_lbl}, page {page_lbl}**)."
                )
                lines.append("Ma najamch n9tar7lek lot fel zone hedhi lel nachat hedha. Tnajjem tchouf zone o5ra walla tetwasel direct m3a l'AFI.")
            elif is_ar:
                lines.append(
                    f"نشاط « **{act_q}** » **ممنوع / غير مرخص** في **{zname}** وفق كراس الشروط الرسمي (**{art_lbl}، صفحة {page_lbl}**)."
                )
                lines.append("لا يمكن اقتراح مقسم في هذه المنطقة لهذا النشاط؛ يمكنك دراسة منطقة بديلة أو التواصل مباشرة مع الوكالة العقارية الصناعية (AFI).")
            elif is_en:
                lines.append(
                    f"The activity **{act_q}** is **prohibited** in **{zname}** under the official zone specifications (**{art_lbl}, page {page_lbl}**)."
                )
                lines.append("I cannot recommend purchasing a plot in this zone for this activity. Please explore an alternative industrial zone or contact AFI directly.")
            else:
                lines.append(
                    f"L'installation de l'activité « **{act_q}** » est **interdite (avis déconseillé)** dans la zone **{zname}** selon le cahier des charges officiel (**{art_lbl}, page {page_lbl}**)."
                )
                lines.append("Je ne recommande pas l'acquisition d'un lot dans cette zone pour cette activité. Vous pouvez étudier une zone industrielle alternative ou contacter directement l'AFI.")
            if pdf_fn:
                lines.append(f"[[PDF:/data/cahier_charges/{pdf_fn}:Cahier des charges {zname}]]")
            lines.append(f"Contact officiel AFI : {contact_line}")
            for c in choices[:3]:
                lines.append(f"[[CHOIX:{c}]]")
            return "\n".join(lines)

        orgs = ontology_res.get("inferred_organisms", [])
        coms = ontology_res.get("recommended_commodities", [])

        if is_arabizi:
            lines.append(f"L9itlek {len(zones)} zone(s) industrielle(s) rasmeya mel base AFI :")
            if orgs or coms:
                lines.append(f"(Organismes : {', '.join(orgs) or 'AFI'} | Commodités : {', '.join(coms) or '—'})")
        elif is_ar:
            lines.append(f"وجدت لك {len(zones)} منطقة صناعية رسمية من قاعدة بيانات الوكالة العقارية الصناعية:")
            if orgs or coms:
                lines.append(f"(الهياكل المعنية: {', '.join(orgs) or 'AFI'} | المرافق الموصى بها: {', '.join(coms) or '—'})")
        elif is_en:
            lines.append(f"I found {len(zones)} official AFI industrial zone(s) matching your criteria:")
            if orgs or coms:
                lines.append(f"(Partner agencies: {', '.join(orgs) or 'AFI'} | Infrastructure: {', '.join(coms) or '—'})")
        else:
            lines.append(f"Voici {len(zones)} zone(s) industrielle(s) officielle(s) correspondant à votre recherche :")
            if orgs or coms:
                lines.append(f"(Organismes : {', '.join(orgs) or 'AFI'} | Commodités : {', '.join(coms) or '—'})")

        for z in zones[:4]:
            tag = f"[[ZONE:{z['code_zone']}:{z['zone_name_fr']}]]"
            if z.get("prix_m2_dt"):
                prix_str = f"{_fmt_price(z['prix_m2_dt'])} DT/m²"
            else:
                prix_str = "price on request" if is_en else ("السعر عند الطلب" if is_ar else "tarif sur demande AFI")
            if z.get("zone_devReg") == 1:
                dr_badge = (
                    " | Regional Dev. Zone (up to 85% APII subsidy)" if is_en
                    else (" | منطقة تنمية جهوية (منحة تصل إلى 85 %)" if is_ar else " | Zone Dév. Régional (subvention jusqu'à 85 % APII)")
                )
            else:
                dr_badge = ""
            port_info = next((c for c in z.get("commodities", []) if c["type"] == "port"), None)
            port_txt = f" | Port {port_info['label_fr']} ({port_info['value']})" if port_info else ""
            avail_lbl = (
                f"{z['available_lots_count']} available plot(s)" if is_en
                else (f"{z['available_lots_count']} مقسم متاح" if is_ar else f"{z['available_lots_count']} lot(s) disponible(s)")
            )
            lines.append(f"- {tag} ({z['governorate_fr']}) — **{prix_str}** — {avail_lbl}{dr_badge}{port_txt}")
            if z.get("matching_lots"):
                def _loc_lot_status(st: str) -> str:
                    if is_en:
                        return "available" if st == "disponible" else ("auction" if st == "enchere" else st)
                    if is_ar:
                        return "متاح" if st == "disponible" else ("مزاد" if st == "enchere" else st)
                    return st

                def _lot_fit_suffix(l_item: dict[str, Any]) -> str:
                    fit = l_item.get("match_fit")
                    if fit == "undersized":
                        return ", approx. smaller" if is_en else ("، أصغر تقريبياً" if is_ar else ", approx. inférieur")
                    if fit == "oversized":
                        return ", oversized" if is_en else ("، مساحة أكبر بكثير" if is_ar else ", sur-dimensionné")
                    return ""

                has_approx = any(l.get("match_fit") in ("undersized", "oversized") for l in z["matching_lots"][:3])
                lot_tags = ", ".join(
                    f"[[LOT:{l['lot_num']}:Lot {l['lot_num']} ({_fmt_num(l['surface_m2'])} m², {_loc_lot_status(l['lot_status'])}{_lot_fit_suffix(l)})]]"
                    for l in z["matching_lots"][:3]
                )
                if has_approx:
                    lots_hdr = "Approximate plots (size gap)" if is_en else ("مقاسم تقريبية (فارق في المساحة)" if is_ar else "Lots proches (approximatifs — écart de surface)")
                else:
                    lots_hdr = "Matching plots" if is_en else ("المقاسم المناسبة" if is_ar else "Lots adaptés")
                lines.append(f"  {lots_hdr} : {lot_tags}")
            elif z.get("regroupement_lots") and z["regroupement_lots"].get("possible"):
                rg = z["regroupement_lots"]
                if is_en:
                    lines.append(f"  Plot grouping possible: {rg['lots_count']} plots = {_fmt_num(rg['combined_surface_m2'])} m²")
                elif is_ar:
                    lines.append(f"  إمكانية تجميع مقاسم: {rg['lots_count']} مقاسم = {_fmt_num(rg['combined_surface_m2'])} م²")
                else:
                    lines.append(f"  Regroupement possible : {rg['lots_count']} lots = {_fmt_num(rg['combined_surface_m2'])} m²")
            if z.get("cahier_pdf"):
                pdf_lbl = f"Zone Specifications {z['zone_name_fr']}" if is_en else (f"كراس الشروط {z['zone_name_fr']}" if is_ar else f"Cahier des charges {z['zone_name_fr']}")
                lines.append(f"  [[PDF:/data/cahier_charges/{z['cahier_pdf']}:{pdf_lbl}]]")

        if cost_estimate and cost_estimate.get("found") and cost_estimate.get("cout_total_estime_dt") is not None:
            if is_en:
                sub_en = "Regional Dev. Zone (up to 85% APII subsidy depending on eligibility)." if cost_estimate.get("is_dev_regional") else "Standard coastal zone."
                lines.append(
                    f"\nIndicative estimate ({cost_estimate['zone_name_fr']}, {_fmt_num(cost_estimate['surface_m2'])} m² × {_fmt_price(cost_estimate['prix_unitaire_dt_m2'])} DT/m²): "
                    f"**{_fmt_num(cost_estimate['cout_total_estime_dt'])} DT**. {sub_en}"
                )
            elif is_ar:
                sub_ar = "منطقة تنمية جهوية (منحة تصل إلى 85 % حسب الأهلية)." if cost_estimate.get("is_dev_regional") else "منطقة صناعية عادية."
                lines.append(
                    f"\nالتقدير المالي التقريبي ({cost_estimate['zone_name_fr']}، {_fmt_num(cost_estimate['surface_m2'])} م² × {_fmt_price(cost_estimate['prix_unitaire_dt_m2'])} DT/m²): "
                    f"**{_fmt_num(cost_estimate['cout_total_estime_dt'])} DT**. {sub_ar}"
                )
            else:
                lines.append(
                    f"\nEstimation indicative ({cost_estimate['zone_name_fr']}, {_fmt_num(cost_estimate['surface_m2'])} m² × {_fmt_price(cost_estimate['prix_unitaire_dt_m2'])} DT/m²) : "
                    f"**{_fmt_num(cost_estimate['cout_total_estime_dt'])} DT**. {cost_estimate['subsidy_note_fr']}"
                )

        if activity_res and activity_res.get("found"):
            cc = activity_res.get("cahier_des_charges", {})
            rec_act = activity_res.get("recommendation_action", "needs_verification")
            act_q_low = (activity_res.get("activity_queried") or "").lower()
            # Cite exact operative article & PDF page (Art. 43 ANPE for chemical; Art. 42 for huilerie/prohibited)
            citation = ""
            cond_arts = cc.get("matched_conditional_articles") or []
            forb = cc.get("matched_forbidden_clauses") or []
            arts = cc.get("matched_articles") or []
            if any(k in act_q_low for k in ("chim", "pollu", "pharm")) and cond_arts:
                ca = cond_arts[0]
                citation = f" ({ca.get('article', 'Article 43')}, page {ca.get('page', 21)} — autorisation préalable ANPE requise)"
            elif any(k in act_q_low for k in ("huiler", "tanner")) and forb:
                hit_h = next((f for f in forb if "huiler" in (f.get("excerpt") or "").lower() or "tanner" in (f.get("excerpt") or "").lower()), forb[0])
                art_str = f"{hit_h['article']}, " if hit_h.get("article") else "Article 42, "
                citation = f" ({art_str}page {hit_h.get('page', 21)} — activité interdite par le cahier des charges)"
            elif forb and forb[0].get("page"):
                art_str = f"{forb[0]['article']}, " if forb[0].get("article") else ""
                citation = f" ({art_str}page {forb[0]['page']})"
            elif arts and arts[0].get("page"):
                citation = f" ({arts[0].get('article', 'Article')}, page {arts[0]['page']})"

            if is_en:
                lines.append(
                    f"\nActivity check ({activity_res['classified_sector']} in {activity_res['zone_name_fr']}): status `{rec_act}`{citation}"
                    + (f" — specifications: {cc.get('pdf_filename')}" if cc.get("pdf_filename") else "")
                )
            elif is_ar:
                lines.append(
                    f"\nفحص توافق النشاط ({activity_res['classified_sector']} في {activity_res['zone_name_fr']}): القرار `{rec_act}`{citation}"
                    + (f" — كراس الشروط: {cc.get('pdf_filename')}" if cc.get("pdf_filename") else "")
                )
            else:
                lines.append(
                    f"\nCompatibilité activité ({activity_res['classified_sector']} à {activity_res['zone_name_fr']}) : avis `{rec_act}`{citation}"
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
            lines.append(top["answer"])
            lines.append(f"\nSource officielle : {top['url']}")
            return "\n".join(lines)
        if se:
            top = se[0]
            lines.append(f"**{top['title']}** ({top['agency']}) : {top['excerpt']}")
            lines.append(f"\nSource officielle : {top['url']}")
            return "\n".join(lines)

    if is_arabizi:
        return f"Ma 3andich ma3louma rasmeya thabta 3la es-sou2el hedha fi base l'AFI. Tnajjem tetwasel direct m3a l'AFI : {contact_line}"
    if is_ar:
        return f"لا تتوفر لدي معلومة رسمية مؤكدة حول هذا السؤال في قاعدة بيانات الوكالة العقارية الصناعية. يرجى التواصل مباشرة مع الوكالة: {contact_line}"
    if is_en:
        return f"I do not have verified official AFI data for this specific request. Please contact AFI directly: {contact_line}"
    return f"Je ne dispose pas d'information officielle vérifiée sur ce point dans la base de données de l'AFI. Veuillez contacter directement l'AFI : {contact_line}"


_DIRECT_DETERMINISTIC_ACTIONS: set[str] = {
    "small_talk",
    "guided_onboarding",
    "afi_contact",
    "afi_stats",
    "institutions_info",
    "incentives_info",
    "acquisition_docs_and_timeline",
}


def _rewrite_with_router(
    user_message: str,
    base_reply: str,
    lang: str,
    script: str,
    facts: dict[str, Any],
    required_tags: list[str],
    action: str = "",
) -> tuple[str, str, str, str]:
    route = select_route(lang)
    # R13: Serve reviewed deterministic greetings, contact details, onboarding & static stats directly (< 5 ms!)
    if action in _DIRECT_DETERMINISTIC_ACTIONS:
        return base_reply, "deterministic_direct", route.model, f"direct_reviewed:{action}"
    if route.protocol == "unsupported":
        return base_reply, "deterministic_fallback", route.model, route.routing_reason

    lang_instruction = {
        ("tn", "arabizi"): (
            "Respond ONLY in natural, concise Tunisian Derja written in Arabizi (Latin letters + digits 3, 7, 9). "
            "Address the investor strictly in 2nd person (t7eb, l9itlek, 3andek, tnajjem). "
            "NEVER say n7eb/3andi/7achti as if you are the investor, NEVER invent unrelated offers, and keep every article number and price exact."
        ),
        ("tn", "arabic"): (
            "Respond ONLY in natural, concise Tunisian Derja written in Arabic script (الدارجة التونسية). "
            "Address the investor strictly in 2nd person (تحب، لقيتلك، عندك، تنجم). "
            "NEVER say نحب/عندي as if you are the investor, NEVER transliterate French words awkwardly (use معصرة زيت for huilerie), and keep every article number and page exact."
        ),
        ("ar", "arabic"): "Respond ONLY in clear Standard Arabic (العربية الفصحى). Remember: YOU are Dalila; NEVER address the visitor as Dalila.",
        ("fr", "latin"): "Respond ONLY in clear, professional French.",
        ("en", "latin"): "Respond ONLY in clear, professional English.",
    }.get((lang, script), "Respond in the exact same language and script as the user.")

    system_prompt = (
        "You are Dalila, the official AI Investor Advisor of Tunisia's Agence Foncière Industrielle (AFI). "
        f"{lang_instruction} "
        "STRICT RULES:\n"
        "1. Use ONLY the verified facts provided below. NEVER invent or change any number, price, surface, fee, zone name, or URL.\n"
        "2. Keep ALL interactive tags from the facts intact, and NEVER invent new [[ZONE:...]] or [[LOT:...]] tags.\n"
        "3. Be concise, warm, and actionable (max 150 words)."
    )
    safe_user_msg = anonymize_text(user_message) if route.is_remote else user_message
    user_prompt = f"Visitor question: {safe_user_msg}\n\nVerified AFI facts:\n{base_reply}"

    ok_call, content, route = call_routed_llm(lang=lang, system_prompt=system_prompt, user_prompt=user_prompt)
    if not ok_call:
        return base_reply, "deterministic_fallback", route.model, route.routing_reason

    ok_verify, verified = verify_llm_response(content, facts=facts, expected_tags=required_tags, lang=lang, action=action)
    if not ok_verify:
        return base_reply, "deterministic_guardrail_fallback", route.model, f"{route.routing_reason}|guardrail_fallback"

    return verified, f"{route.protocol}:{route.model}", route.model, route.routing_reason


def _safe_error_fallback_reply(lang: str, script: str) -> str:
    contact = "Agence Foncière Industrielle (AFI) — 9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère | Tél : +216 71 124 260 | https://www.afi.nat.tn"
    if script == "arabic":
        return f"عذراً، واجهت خدمة البيانات ضغطاً تقنياً مؤقتاً. يمكنك إعادة المحاولة بعد لحظات أو التواصل مباشرة مع الوكالة العقارية الصناعية: {contact}"
    if lang == "en":
        return f"Sorry, our AFI data service is temporarily unavailable. Please try again shortly or contact AFI directly: {contact}"
    if lang == "tn":
        return f"Samahni, famma mochkla te9niya mo2a9ta fel base mta3 l'AFI. 3awed jarreb ba3d chwaya walla etwasel direct m3a l'AFI : {contact}"
    return f"Désolée, un incident technique temporaire empêche l'accès aux données AFI pour le moment. Vous pouvez réessayer dans quelques instants ou contacter directement l'AFI : {contact}"


def handle_chat(
    message: str,
    history: Optional[list[dict[str, Any]]] = None,
    lang: str = "auto",
    contexte: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Main agentic orchestrator for POST /carte/chatbot with a guaranteed always-reply error boundary."""
    t0 = time.perf_counter()
    try:
        return _handle_chat_impl(message=message, history=history, lang=lang, contexte=contexte, t0=t0)
    except Exception:
        logger.exception("Unhandled error inside handle_chat; returning safe localized fallback")
        lang_info = detect_language_and_script(message or "", forced_lang=lang)
        det_lang = lang_info["lang"]
        script = lang_info["script"]
        rtl = lang_info["rtl"]
        fallback_msg = _safe_error_fallback_reply(det_lang, script)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {
            "message": fallback_msg,
            "detected_lang": det_lang,
            "script": script,
            "rtl": rtl,
            "zones": [],
            "lots": [],
            "comparison": None,
            "cost_estimate": None,
            "activity_check": None,
            "choices": [],
            "source": "https://www.afi.nat.tn",
            "sources": [{"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"}],
            "ontology_reasoning": {},
            "provider": "error_fallback",
            "routed_model": "none",
            "routing_reason": "safe_exception_boundary",
            "latency_ms": latency_ms,
            "log_id": -1,
            "action": "safe_fallback",
        }


def _handle_chat_impl(
    message: str,
    history: Optional[list[dict[str, Any]]] = None,
    lang: str = "auto",
    contexte: Optional[dict[str, Any]] = None,
    t0: float = 0.0,
) -> dict[str, Any]:
    """Internal orchestrator implementation."""
    if t0 == 0.0:
        t0 = time.perf_counter()
    history = history or []
    contexte = contexte or {}
    session_id = str(contexte.get("session_id") or uuid.uuid4())

    raw_message = message or ""
    # Fix 6.3: Strip SQLi payloads cleanly before language/LLM processing
    clean_message = SQLI_PAYLOAD_RE.sub("", raw_message).strip()
    if not clean_message and raw_message.strip():
        clean_message = raw_message.strip()

    # 1. Language & script detection
    lang_info = detect_language_and_script(clean_message, forced_lang=lang)
    det_lang = lang_info["lang"]
    script = lang_info["script"]
    rtl = lang_info["rtl"]
    route_preview = select_route(det_lang)

    # 2. Adversarial, Privacy & Non-Commitment Guardrails BEFORE LLM (< 1 ms)
    guardrail_hit = _check_guardrails(raw_message, det_lang, script)
    if guardrail_hit is not None:
        g_action, g_reply = guardrail_hit
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        log_id = _log_chat_to_db(session_id, raw_message, g_reply, det_lang, "guardrail", True, False)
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
            "source": "https://www.afi.nat.tn",
            "sources": [{"title": "Charte & Contact officiel AFI", "url": "https://www.afi.nat.tn"}],
            "ontology_reasoning": {},
            "provider": "guardrail",
            "routed_model": route_preview.model,
            "routing_reason": f"blocked_by_{g_action}",
            "latency_ms": latency_ms,
            "log_id": log_id,
            "action": g_action,
        }

    # 3. Ontology semantic reasoning + Multi-turn session memory
    ont = get_ontology()
    # Fix 6.1: Self-correction clause splitter (e.g. "500 m² à Sfax... non finalement 4000 m² à Bizerte")
    m_corr = SELF_CORRECTION_RE.search(clean_message)
    effective_slot_msg = m_corr.group(1).strip() if (m_corr and len(m_corr.group(1).strip()) >= 4) else clean_message

    # Fix 5.3: Extract negated governorate BEFORE normal governorate & ontology parsing
    exclude_governorate, non_negated_msg = _extract_excluded_governorate(effective_slot_msg)
    # Tunisian Derja Semantic Bridge (< 2 ms CPU): inspect BOTH original_text and canonical_fr_ar
    derja_res = normalize_tunisian_query(non_negated_msg)
    bridged_msg = derja_res["canonical_fr_ar"] if derja_res.get("matched_derja_terms") else non_negated_msg
    dual_msg = f"{non_negated_msg} {bridged_msg}".strip() if bridged_msg != non_negated_msg else non_negated_msg

    ontology_res = ont.semantic_analyze(dual_msg)
    mem = _extract_context_from_history(session_id, history, contexte)

    low_msg = _norm_ar(dual_msg)
    all_governorates = _extract_all_governorates_from_text(dual_msg, ontology_res=ontology_res)
    governorate = all_governorates[0] if all_governorates else None
    max_price = _extract_max_price(effective_slot_msg) or _extract_max_price(bridged_msg)
    total_budget = _extract_total_budget(effective_slot_msg) or _extract_total_budget(bridged_msg)
    near_commodity = _extract_commodity_from_text(dual_msg, ontology_res)
    sector = _extract_sector_from_text(dual_msg, ontology_res)
    wants_cheapest = any(_norm_ar(c) in low_msg for c in CHEAPEST_CUES)
    # Country-wide Tunisia phrasing ("f tounes" / "في تونس" / "en tunisie") on cheapest queries means all of Tunisia, not Tunis governorate
    is_country_wide_tunisia = False
    if wants_cheapest and governorate == "Tunis" and re.search(r"(?:\b(?:f|fi)\s+tounes\b|\ben\s+tunisie\b|\bin\s+tunisia\b|في\s+تونس)", non_negated_msg, flags=re.I):
        governorate = None
        all_governorates = []
        is_country_wide_tunisia = True
    wants_dev_reg = any(_norm_ar(c) in low_msg for c in DEV_REG_CUES)
    wants_activity = any(_norm_ar(c) in low_msg for c in ACTIVITY_CHECK_CUES)
    wants_enchere = "enchere" in low_msg or "enchère" in low_msg or "مزاد" in low_msg or "mazed" in low_msg

    # Detect explicit zone name from ontology matched Lieu concepts or direct text
    matched_zone_name: Optional[str] = None
    matched_zone_code: Optional[int] = None
    if "mghira 3" in low_msg or "mghira iii" in low_msg:
        matched_zone_name = "MGHIRA III"
        matched_zone_code = 930209
    elif "mghira 2" in low_msg or "mghira ii" in low_msg:
        matched_zone_name = "MGHIRA II"
        matched_zone_code = 930208
    elif "mghira" in low_msg or "mghir" in low_msg or "المغيرة" in clean_message or "المغيره" in low_msg:
        matched_zone_name = "Mghira"
    elif "soliman" in low_msg or "سليمان" in clean_message:
        matched_zone_name = "SOLIMAN"
        matched_zone_code = 930506
    else:
        for c in ontology_res.get("matched_concepts", []):
            ln = c.get("local_name", "")
            if ln.startswith("Zone_") and float(c.get("confidence", 0.0)) >= 0.85:
                cand_zname = c.get("matched_label") or ""
                # R16: Disambiguate governorate vs homonymous zone (e.g. 'Ben Arous' governorate != single BEN AROUS zone)
                if governorate and _norm_ar(cand_zname) == _norm_ar(governorate):
                    continue
                matched_zone_name = cand_zname
                try:
                    matched_zone_code = int(ln.split("_", 1)[1])
                except ValueError:
                    pass
                break

    # Fix 1.1: Detect matched ServiceAFI directly from ontology (require high confidence >= 0.88)
    ontology_service_key: Optional[str] = None
    for c in ontology_res.get("matched_concepts", []):
        ln = c.get("local_name", "")
        if ln in ONTOLOGY_SERVICE_MAP and float(c.get("confidence", 1.0)) >= 0.88:
            ontology_service_key = ONTOLOGY_SERVICE_MAP[ln]
            break

    # Item H: Out-of-scope personal administrative requests BEFORE land search (e.g., passeport, permis maison)
    is_out_of_scope_personal = bool(OUT_OF_SCOPE_PERSONAL_RE.search(clean_message))

    # Fix Q (F23): Route newly learned ontology Lot synonyms directly into land qualification / search
    has_ontology_lot = any(
        c.get("local_name") == "Lot" and float(c.get("confidence", 0.0)) >= 0.85
        for c in ontology_res.get("matched_concepts", [])
    )

    has_lot_cue = (
        not is_out_of_scope_personal
        and (
            governorate is not None
            or matched_zone_name is not None
            or near_commodity is not None
            or any(_cue_in_text(cue, low_msg) for cue in LOT_SEARCH_CUES)
            or sector is not None
            or has_ontology_lot
        )
    )
    surface = _extract_surface(effective_slot_msg, allow_bare_int=has_lot_cue) or _extract_surface(bridged_msg, allow_bare_int=has_lot_cue)

    # Fix 2 + R03: Small-talk / Meta / Greetings / Thanks detection (never hijack compound questions with 'Merci,...'!)
    is_small_talk_meta = bool(SMALL_TALK_META_RE.search(clean_message))
    is_small_talk_greet = bool(SMALL_TALK_GREET_RE.match(clean_message))
    is_small_talk_thanks = (
        bool(SMALL_TALK_THANKS_RE.search(clean_message))
        and len(clean_message.split()) <= 7
        and not SUBSTANTIVE_QUESTION_RE.search(clean_message)
        and not (surface or governorate or matched_zone_name or ontology_service_key or total_budget)
    )
    is_small_talk = is_small_talk_meta or is_small_talk_greet or is_small_talk_thanks

    # R09 + Fix 3: Canonical AFI Contact, Official AFI Key Figures & Institutional Roles intents
    is_afi_contact_intent = bool(AFI_CONTACT_RE.search(clean_message))
    is_afi_stats_intent = bool(AFI_STATS_RE.search(clean_message))
    is_institutions_intent = bool(INSTITUTIONS_COMPARE_RE.search(clean_message))

    is_service_intent_preview = (
        not is_out_of_scope_personal
        and ((ontology_service_key is not None) or any(_cue_in_text(cue, low_msg) for cue in SERVICE_INTENT_CUES))
    )

    # Fix 4: Explicit Unknown Place Guard (computed BEFORE onboarding so 'terrain à Tokyo' -> location_not_found,
    # but skipped for service queries like 'شروط المشاركة في المزاد العلني')
    unknown_place: Optional[str] = None
    if not is_out_of_scope_personal and not is_service_intent_preview and not is_small_talk and not is_afi_stats_intent and not is_afi_contact_intent and not is_institutions_intent and not is_country_wide_tunisia and governorate is None and matched_zone_name is None:
        cand_place = _extract_unknown_named_place(non_negated_msg)
        if cand_place:
            probe = search_lots(zone_name=cand_place, limit=1, include_hidden=True)
            if probe["total_zones_matched"] == 0:
                unknown_place = cand_place

    # Fix I + R03 + R11: Bare 'terrain', '9at3a', 'prix?', 'prix m2', '3000m', 'kifech', or onboarding/foreign-investor/first-time questions
    norm_stripped = re.sub(r"[?!؟.,\s]+", " ", low_msg).strip()
    raw_norm_stripped = re.sub(r"[?!؟.,\s]+", " ", _norm_ar(clean_message)).strip()
    is_ambiguous_dossier = (
        (
            norm_stripped in {"dossier", "le dossier", "mon dossier", "documents", "les documents"}
            or (
                any(k in _norm_ar(clean_message) for k in ("awra9", "wra9", "doussi", "dossi", "اوراق"))
                and not (governorate or matched_zone_name or ontology_service_key or surface or total_budget)
            )
        )
        and not (history or mem["zone_codes"] or mem["compared_zones"])
    )
    is_bare_land_qualification = (
        not is_out_of_scope_personal
        and not is_small_talk
        and not is_afi_stats_intent
        and not is_afi_contact_intent
        and not is_institutions_intent
        and not is_ambiguous_dossier
        and unknown_place is None
        and not (governorate or matched_zone_name or near_commodity or sector or total_budget or ontology_service_key or wants_dev_reg or wants_enchere or wants_cheapest)
        and (
            has_ontology_lot
            or (surface is not None and len(low_msg.split()) <= 3)
            or norm_stripped in {
                "terrain", "terain", "lot", "parcelle", "9at3a", "gat3a", "prix", "prix m2", "soum",
                "kifech", "kifesh", "win", "où", "9addeh", "combien prix", "ارض", "مقسم",
            }
            or raw_norm_stripped in {
                "terrain", "terain", "lot", "parcelle", "9at3a", "gat3a", "prix", "prix m2", "soum",
                "kifech", "kifesh", "win", "9addeh", "fama lot", "famma lot", "ارض", "مقسم",
            }
        )
    )
    # Multi-turn follow-up intents (computed BEFORE onboarding so "behi, a3tini el awra9 wel delai" is never hijacked!)
    has_prior_context = bool(history or mem["zone_codes"] or mem["compared_zones"] or mem["governorate"] or contexte.get("zone_id"))
    is_affirmative_followup = bool(AFFIRMATIVE_RE.search(clean_message.strip())) and bool(mem.get("pending_followup_action") or history)
    is_followup_pieces = (
        any(_norm_ar(c) in low_msg for c in FOLLOWUP_PIECES_CUES)
        and (has_prior_context or any(k in low_msg for k in ("acquisition", "délai", "delai", "pièces à fournir", "pieces a fournir", "développement régional", "developpement regional")))
    )
    is_followup_compare = any(_norm_ar(c) in low_msg for c in FOLLOWUP_COMPARE_CUES) and (len(mem["compared_zones"]) >= 2 or len(mem["zone_codes"]) >= 2)

    is_onboarding = (
        not is_out_of_scope_personal
        and not is_small_talk
        and not is_afi_stats_intent
        and not is_afi_contact_intent
        and not is_institutions_intent
        and not is_ambiguous_dossier
        and not is_followup_pieces
        and not is_followup_compare
        and unknown_place is None
        and (
            not clean_message
            or is_bare_land_qualification
            or any(norm_stripped == _norm_ar(c) or _norm_ar(c) in low_msg or _norm_ar(c) in _norm_ar(clean_message) for c in ONBOARDING_CUES)
        )
        and not (total_budget or max_price or governorate or matched_zone_name or near_commodity or ontology_service_key or wants_cheapest)
        and (surface is None or is_bare_land_qualification)
    )

    # Fix 3: Dedicated cahiers des charges overview when no specific zone is named
    is_cahier_overview = any(_norm_ar(c) in low_msg for c in CAHIER_INTENT_CUES) and not (governorate or matched_zone_name)

    # Fix 4 + Fix 7: Dedicated incentives/subsidies intent (never beats wants_cheapest; handles zone-specific subsidy questions like "ma fammech subvention f Mghira?")
    has_explicit_subsidy_word = any(_norm_ar(c) in low_msg for c in ("subvention", "subv", "subsidy", "min7a", "منحه", "85%", "85 %"))
    is_incentives_intent = (
        not wants_cheapest
        and (
            bool(INCENTIVE_COMPARE_RE.search(clean_message))
            or (
                any(_norm_ar(c) in low_msg for c in INCENTIVE_INTENT_CUES)
                and not (surface or total_budget or governorate or matched_zone_name)
            )
            or (
                has_explicit_subsidy_word
                and matched_zone_name is not None
                and not (surface or total_budget or wants_activity)
            )
        )
    )

    is_followup_cost = (
        any(_norm_ar(c) in low_msg for c in FOLLOWUP_COST_CUES)
        and not (governorate or matched_zone_name)
        and not is_incentives_intent
        and not is_followup_pieces
        and not is_affirmative_followup
        and not ontology_service_key
        and not any(k in low_msg for k in ("attestation", "hypotheque", "hypothèque", "mainlevee", "copie conforme", "شهاده", "رهن", "banka", "temps"))
    )

    is_service_intent = (
        not is_out_of_scope_personal
        and ((ontology_service_key is not None) or any(_cue_in_text(cue, low_msg) for cue in SERVICE_INTENT_CUES))
    )
    is_lot_intent = (
        not is_out_of_scope_personal
        and (
            surface is not None
            or total_budget is not None
            or governorate is not None
            or matched_zone_name is not None
            or near_commodity is not None
            or any(_cue_in_text(cue, low_msg) for cue in LOT_SEARCH_CUES)
            or sector is not None
        )
    )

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
    extra_note: Optional[str] = None
    next_pending_action: Optional[str] = mem.get("pending_followup_action")
    compared_zone_codes: list[int] = list(mem.get("compared_zones", []))
    selected_zone_override: Optional[int] = None

    def _localized_onboarding_choices() -> list[str]:
        if det_lang == "en":
            return [
                "Search industrial plots (region, area, budget)",
                "State subsidies up to 85% (Regional Dev.)",
                "Official AFI services (certificates, mortgage, auctions)",
                "Required documents & acquisition steps",
            ]
        if script == "arabic":
            if det_lang == "tn":
                return [
                    "لوج على قطعة أرض صناعية (الولاية، المساحة، الميزانية)",
                    "منحة الدولة حتى 85 % (التنمية الجهوية)",
                    "خدمات الوكالة الرسمية (الشهادات، الرهن، المزادات)",
                    "الأوراق المطلوبة ومراحل الشراء",
                ]
            return [
                "البحث عن مقسم صناعي (الولاية، المساحة، الميزانية)",
                "منحة الدولة حتى 85 % (التنمية الجهوية)",
                "خدمات الوكالة الرسمية (الشهادات، الرهن، المزادات)",
                "الوثائق المطلوبة ومراحل الاقتناء",
            ]
        if det_lang == "tn":
            return [
                "Lawwej 3la 9at3a sina3iya (wilaya, surface, budget)",
                "Subvention dawla 7atta 85 % (tanmiya jihawiya)",
                "Khadamet l'AFI rasmeya (chahadet, rahn, mazed)",
                "El awra9 el matlouba w mara7el ech-chira",
            ]
        return [
            "Rechercher un lot industriel (région, surface, budget)",
            "Subventions État jusqu'à 85 % (Dév. Régional)",
            "Services officiels AFI (attestations, hypothèque, enchères)",
            "Pièces à fournir & étapes d'acquisition",
        ]

    afi_stats_data: Optional[dict[str, Any]] = None

    # 4. Deterministic Routing & Tool Chaining
    if is_out_of_scope_personal:
        action = "out_of_scope"
        sources.append({"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_afi_contact_intent:
        action = "afi_contact"
        sources.append({"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_ambiguous_dossier:
        service_res = get_afi_service("papier")
        action = "service_clarification"
        choices = [c["title_fr"] for c in service_res.get("choices", [])]
        sources.append({"title": "Services officiels AFI", "url": "https://www.afi.nat.tn"})

    elif is_institutions_intent:
        action = "institutions_info"
        sources.append({"title": "AFI — Portail Officiel", "url": "https://www.afi.nat.tn"})
        sources.append({"title": "APII — Industrie & Innovation", "url": "https://www.tunisieindustrie.nat.tn"})
        sources.append({"title": "APIA — Investissements Agricoles", "url": "https://www.apia.com.tn"})
        sources.append({"title": "TIA — Tunisian Investment Authority", "url": "https://tia.gov.tn"})

    elif is_afi_stats_intent:
        action = "afi_stats"
        try:
            off = json.loads((PROJECT_ROOT / "data" / "official_sources.json").read_text(encoding="utf-8"))
            afi_stats_data = off.get("afi_official_stats", {})
        except Exception:
            afi_stats_data = {
                "zones_amenagees": 115,
                "zones_rehabilitees": 35,
                "superficie_totale_ha": 3067,
                "entreprises_implantees": 5000,
                "batiments_industriels": 68,
            }
        extra_note = (
            f"- **{afi_stats_data.get('zones_amenagees', 115)}** zones industrielles aménagées\n"
            f"- **{afi_stats_data.get('zones_rehabilitees', 35)}** zones industrielles réhabilitées\n"
            f"- **{_fmt_num(afi_stats_data.get('superficie_totale_ha', 3067))} hectares** aménagés\n"
            f"- **+{_fmt_num(afi_stats_data.get('entreprises_implantees', 5000))} entreprises** implantées\n"
            f"- **{afi_stats_data.get('batiments_industriels', 68)}** bâtiments industriels réalisés"
        )
        sources.append({"title": "Chiffres clés officiels AFI", "url": "https://www.afi.nat.tn"})

    elif is_small_talk:
        action = "small_talk"
        if is_small_talk_thanks:
            extra_note = "thanks"
            choices = []
        elif is_small_talk_meta:
            extra_note = "meta"
            choices = _localized_onboarding_choices()
        else:
            extra_note = "greet"
            choices = _localized_onboarding_choices()
        sources.append({"title": "Portail officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_onboarding:
        action = "guided_onboarding"
        choices = _localized_onboarding_choices()
        sources.append({"title": "Portail officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_cahier_overview:
        action = "cahiers_info"
        choices = [
            "Cahier des charges Mghira III",
            "Cahier des charges Soliman",
            "Cahier des charges Sbikha",
        ]
        sources.append({"title": "23 Cahiers des charges officiels AFI", "url": "https://www.afi.nat.tn"})

    elif is_incentives_intent:
        action = "incentives_info"
        target_zcode = matched_zone_code or (mem["zone_codes"][0] if mem["zone_codes"] else None)
        if target_zcode is None and matched_zone_name:
            z_lookup = search_lots(zone_name=matched_zone_name, limit=1)
            if z_lookup.get("zones"):
                target_zcode = z_lookup["zones"][0]["code_zone"]
        if target_zcode is not None:
            cmp_z = compare_zones([target_zcode]).get("zones", [])
            if cmp_z:
                z0 = cmp_z[0]
                if z0.get("zone_devReg") == 1:
                    extra_note = f"Pour **{z0['zone_name_fr']}** ({z0['governorate_fr']}), la zone EST classée Développement Régional (éligible jusqu'à 85 % de subvention APII)."
                else:
                    extra_note = f"Pour **{z0['zone_name_fr']}** ({z0['governorate_fr']}), cette zone est en zone littorale / standard (non éligible à la subvention de développement régional jusqu'à 85 %). Voici les incitations et zones régionales alternatives en Tunisie :"
        choices = [
            "Voir les zones de développement régional disponibles",
            "Rechercher un lot près d'un port",
            "Pièces à fournir pour l'acquisition",
        ]
        sources.append({"title": "APII — Incitations & Développement Régional", "url": "https://www.tunisieindustrie.nat.tn"})
        sources.append({"title": "TIA — Loi de l'investissement", "url": "https://tia.gov.tn"})

    elif is_followup_pieces or (is_affirmative_followup and (mem.get("pending_followup_action") == "acquisition_docs_and_timeline" or history)):
        service_res = get_afi_service("acquisition")
        action = "acquisition_docs_and_timeline"
        # Determine whether the active/selected zone is Regional Development (4 months) vs Coastal (30 days payment)
        is_regional_target = bool(wants_dev_reg)
        active_code = mem["zone_codes"][0] if mem["zone_codes"] else (compared_zone_codes[0] if compared_zone_codes else None)
        if active_code is not None and not is_regional_target:
            z_info = compare_zones([active_code]).get("zones", [])
            if z_info and z_info[0].get("zone_devReg") == 1:
                is_regional_target = True
        extra_note = "REGIONAL_DEADLINE" if is_regional_target else "COASTAL_DEADLINE"
        sources.append({"title": service_res["title_fr"], "url": service_res["source_url"]})

    elif is_followup_compare:
        ids_to_cmp = compared_zone_codes[:4] if len(compared_zone_codes) >= 2 else mem["zone_codes"][:4]
        comparison = compare_zones(ids_to_cmp)
        zones = comparison.get("zones", [])
        compared_zone_codes = [z["code_zone"] for z in zones]
        action = "zone_comparison"
        sources.append({"title": "Comparatif officiel AFI (afi.db)", "url": "https://www.afi.nat.tn"})

    elif is_followup_cost:
        candidate_codes = list(dict.fromkeys(compared_zone_codes + mem["zone_codes"]))
        target_code: Optional[int] = None
        target_surface = float(surface or mem["surface"] or 3000)

        if candidate_codes:
            if wants_cheapest and len(candidate_codes) >= 2:
                cmp_data = compare_zones(candidate_codes[:6]).get("zones", [])
                priced = [z for z in cmp_data if z.get("prix_m2_dt") and float(z["prix_m2_dt"]) > 0]
                if priced:
                    priced.sort(key=lambda z: float(z["prix_m2_dt"]))
                    target_code = priced[0]["code_zone"]
            if target_code is None:
                target_code = candidate_codes[0]
        elif mem["governorate"]:
            tmp = search_lots(governorate=mem["governorate"], limit=1)
            if tmp["zones"]:
                target_code = tmp["zones"][0]["code_zone"]

        if target_code is not None:
            cost_estimate = estimate_lot_cost(target_code, target_surface)
            selected_zone_override = target_code
            next_pending_action = "acquisition_docs_and_timeline"
            action = "cost_estimate"
            sources.append({"title": "Tarifs officiels AFI (afi.db)", "url": "https://www.afi.nat.tn"})
        else:
            action = "guided_onboarding"
            choices = _localized_onboarding_choices()
            sources.append({"title": "Tarifs officiels AFI", "url": "https://www.afi.nat.tn"})

    elif unknown_place is not None:
        action = "location_not_found"
        extra_note = (
            f"Aucune zone industrielle officielle de l'AFI n'est répertoriée à « {unknown_place} » dans notre base foncière. "
            "Pour vérifier un projet spécifique ou les zones proches, veuillez contacter directement l'AFI."
        )
        choices = ["Zones industrielles à Tunis / Ariana", "Zones industrielles à Ben Arous (Mghira)", "Zones industrielles à Sfax"]
        sources.append({"title": "Base foncière officielle AFI", "url": "https://www.afi.nat.tn"})

    # Fix 5.4: Service priority over budget (e.g., "l'attestation d'hypothèque coûte 500 DT")
    elif is_service_intent and not (surface or governorate or matched_zone_name):
        service_res = get_afi_service(ontology_service_key or dual_msg)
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
        effective_surface = surface if surface is not None else (mem["surface"] if (governorate or matched_zone_name) and history else None)
        effective_sector = sector if sector is not None else (mem["sector"] if (governorate or matched_zone_name) and history else None)

        min_surf = effective_surface * 0.8 if effective_surface else None
        max_surf = effective_surface * 2.0 if effective_surface else None

        # Multi-governorate OR preservation (e.g. "ben arous wala sfax" -> fetch zones from BOTH!)
        if len(all_governorates) >= 2:
            merged_zones: list[dict[str, Any]] = []
            seen_zc: set[int] = set()
            for g_alt in all_governorates[:3]:
                r_alt = search_lots(
                    governorate=g_alt,
                    min_surface=min_surf,
                    max_surface=max_surf,
                    max_price_m2=max_price,
                    total_budget_dt=total_budget,
                    near_commodity=near_commodity,
                    dev_regional_only=wants_dev_reg,
                    enchere_only=wants_enchere,
                    exclude_governorate=exclude_governorate,
                    limit=2,
                )
                if r_alt["total_zones_matched"] == 0 and (effective_surface or total_budget):
                    r_alt = search_lots(
                        governorate=g_alt,
                        min_surface=effective_surface,
                        total_budget_dt=total_budget,
                        near_commodity=near_commodity,
                        dev_regional_only=wants_dev_reg,
                        exclude_governorate=exclude_governorate,
                        limit=2,
                    )
                for z_item in r_alt.get("zones", []):
                    if z_item["code_zone"] not in seen_zc:
                        seen_zc.add(z_item["code_zone"])
                        merged_zones.append(z_item)
            res = {"total_zones_matched": len(merged_zones), "zones": merged_zones}
        else:
            sort_mode = "price_asc" if wants_cheapest else "default"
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
                exclude_governorate=exclude_governorate,
                limit=5,
                sort_by=sort_mode,
            )
            if res["total_zones_matched"] == 0 and (effective_surface or total_budget):
                res = search_lots(
                    governorate=governorate,
                    zone_name=matched_zone_name,
                    min_surface=effective_surface,
                    total_budget_dt=total_budget,
                    near_commodity=near_commodity,
                    dev_regional_only=wants_dev_reg,
                    exclude_governorate=exclude_governorate,
                    limit=5,
                    sort_by=sort_mode,
                )

        zones = res.get("zones", [])
        if not zones:
            action = "no_matching_lots"
            extra_note = (
                "Aucun lot industriel disponible dans la base officielle AFI ne satisfait exactement ces critères "
                f"(lieu={matched_zone_name or governorate or 'tous'}, superficie={_fmt_num(effective_surface) + ' m²' if effective_surface else 'non précisée'}"
                f"{', budget=' + _fmt_num(total_budget) + ' DT' if total_budget else ''}). "
                "Veuillez contacter directement l'AFI pour étudier une solution sur mesure ou un regroupement."
            )
            choices = ["Voir les zones industrielles disponibles en Tunisie", "Contacter l'AFI"]
            sources.append({"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"})
        else:
            if wants_cheapest:
                zones.sort(key=lambda z: z["prix_m2_dt"] if (z.get("prix_m2_dt") or 0) > 0 else 999999)

            # Accumulate top zone into compared_zone_codes for multi-turn "Compare les deux"
            top_code = zones[0]["code_zone"]
            if top_code not in compared_zone_codes:
                compared_zone_codes.append(top_code)

            for z in zones[:3]:
                for l in z.get("matching_lots", [])[:3]:
                    lots.append({**l, "code_zone": z["code_zone"], "zone_name_fr": z["zone_name_fr"]})

            if len(zones) >= 2:
                comparison = compare_zones([z["code_zone"] for z in zones[:3]])
            if effective_surface:
                cost_estimate = estimate_lot_cost(zones[0]["code_zone"], effective_surface)
            if effective_sector or wants_activity:
                target_z = matched_zone_code or zones[0]["code_zone"]
                activity_res = check_zone_activity_and_neighbors(target_z, effective_sector or dual_msg)
                if wants_activity:
                    action = "activity_check"

            sources.append({"title": "Base foncière officielle AFI (afi.db)", "url": "https://www.afi.nat.tn"})
            if zones[0].get("cahier_pdf"):
                sources.append({"title": f"Cahier des charges {zones[0]['zone_name_fr']}", "url": f"/data/cahier_charges/{zones[0]['cahier_pdf']}"})
            if "APIA" in ontology_res.get("inferred_organisms", []):
                sources.append({"title": "APIA — Investissements agricoles & pêche", "url": "https://www.apia.com.tn"})
            if "APII" in ontology_res.get("inferred_organisms", []):
                sources.append({"title": "APII — Incitations industrielles", "url": "https://www.tunisieindustrie.nat.tn"})

            is_prohibited_activity = bool(activity_res and activity_res.get("recommendation_action") == "deconseiller")
            if is_prohibited_activity:
                ask_docs_prompt = False
                if det_lang == "en":
                    choices = ["Explore alternative industrial zones", "Contact AFI directly"]
                elif script == "arabic":
                    choices = ["استكشاف مناطق صناعية بديلة", "التواصل مباشرة مع الوكالة"]
                else:
                    choices = ["Voir d'autres zones industrielles compatibles", "Contacter directement l'AFI"]
            else:
                ask_docs_prompt = True
                next_pending_action = "acquisition_docs_and_timeline"
                surf_btn = int(effective_surface) if effective_surface else 3000
                if det_lang == "en":
                    choices = [
                        "Required documents & deadlines",
                        f"Estimate total cost for {surf_btn} m²",
                        "Generate PDF pre-dossier",
                    ]
                elif script == "arabic":
                    choices = [
                        "الوثائق المطلوبة والآجال",
                        f"تقدير التكلفة لمساحة {surf_btn} م²",
                        "إنشاء ملف أولي PDF",
                    ]
                else:
                    choices = [
                        "Liste des pièces à fournir",
                        f"Estimer le coût pour {surf_btn} m²",
                        "Générer un pré-dossier PDF",
                    ]

    else:
        knowledge_res = search_knowledge_and_sources(clean_message, limit=3)
        top_k = knowledge_res.get("knowledge_matches", [])
        top_s = knowledge_res.get("source_extracts", [])
        if (top_k and top_k[0]["score"] >= 6) or (top_s and top_s[0]["score"] >= 6):
            action = "knowledge"
            for item in (top_k[:2] + top_s[:2]):
                sources.append({"title": item["title"], "url": item["url"]})
        else:
            action = "out_of_scope"
            sources.append({"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"})

    # Persist multi-turn session state (preserving winning zone, compared_zones & pending_followup_action!)
    persisted_zones = (
        [selected_zone_override] if selected_zone_override is not None
        else ([z["code_zone"] for z in zones] if zones else mem["zone_codes"])
    )
    _SESSION_STATE[session_id] = {
        "last_zones": persisted_zones,
        "last_compared_zones": compared_zone_codes[-6:],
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
        extra_note=extra_note,
    )

    required_tags = re.findall(r"\[\[(?:ZONE|LOT|CHOIX|PDF):[^\]]+\]\]", base_reply)
    facts_bundle = {
        "zones": zones,
        "cost_estimate": cost_estimate,
        "service_res": service_res,
        "activity_check": activity_res,
        "afi_stats": afi_stats_data,
        "total_budget": total_budget,
        "sources": sources,
    }
    final_reply, provider, routed_model, routing_reason = _rewrite_with_router(
        clean_message, base_reply, det_lang, script, facts_bundle, required_tags, action=action
    )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    flagged = action == "out_of_scope"
    log_id = _log_chat_to_db(session_id, raw_message, final_reply, det_lang, provider, not flagged, flagged)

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
        "source": sources[0]["url"] if sources else "https://www.afi.nat.tn",
        "sources": sources,
        "ontology_reasoning": ontology_res,
        "provider": provider,
        "routed_model": routed_model,
        "routing_reason": routing_reason,
        "latency_ms": latency_ms,
        "log_id": log_id,
        "action": action,
    }
