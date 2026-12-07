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
import hashlib
import copy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional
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
from backend.services.derja import normalize_tunisian_query, strip_negated_activity_spans
from backend.services.business_semantics import business_question, interpret_business
from backend.services.constraint_advice import closest_local_options, render_no_match_advice
from backend.services.procedure_dialogue import acquisition_request, presentation, reference_question, render_acquisition_view
from backend.services.conversation_intents import classify as classify_conversation_intent
from backend.domain.contracts import Decision, EvidenceRef, InputAnalysis, ReplyPlan
from backend.services.language import detect_language_and_script, strip_interactive_tags
from backend.services.learning import anonymize_text
from backend.services.discovery import advice_requested, ambiguous_reply, browsing_requested, business_signals, choose_question, consume_answer, copy as discovery_copy, project_choices, project_introduction, restart_requested, routing_text, supports_templates, tentative_location
from backend.services.multilingual import render as render_localized_reply, localized_choices
from backend.services.ontology import get_ontology
from backend.services.quantities import normalize_digits as _normalize_digits_unified, parse_quantities
from backend.services.router import call_routed_json_extractor, call_routed_llm, select_route, stream_routed_llm
from backend.services.runtime import DELIVERY_METRICS, remaining_request_seconds
from backend.services.session_state import (
    apply_slot_patches,
    build_pdf_inputs,
    ensure_investor_profile,
    get_session_store,
    hydrate_session_from_history,
    profile_summary_line,
    reset_project,
    resolve_ordinal_zone,
    update_investor_profile,
)

logger = logging.getLogger(__name__)

NEGATION_PLACE_RE = re.compile(
    r"(?:pas\s+[àa]|(?:je\s+)?ne\s+veux\s+plus(?:\s+[àa])?|sauf|hors|(?:i\s+)?(?:do\s+not|don't)\s+want(?:\s+(?:to\s+be\s+)?in)?|not\s+in|except|exclude|men\s+ghir|man7eb(?:e)?ch(?:\s+(?:f|fi))?|ma\s+n7eb(?:e)?ch(?:\s+(?:f|fi))?|ma\s+nheb(?:e)?ch(?:\s+(?:f|fi))?|manich\s+nlawej\s+(?:f|fi)|m(?:o|ou)ch(?:\s+(?:f|fi))?|موش\s+في|مش\s+في|ما\s*نحبش(?:\s+في)?|ليس\s+في)\s+([A-Za-zÀ-ÖØ-öøø-ÿ\u0600-\u06FF'\- ]{3,25})",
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
    "want to invest", "i want to invest", "looking to invest", "invest in tunisia",
    "help me", "help", "hello", "hi", "bonjour", "salut", "salem", "3aslema", "عسلامة",
    "شراء عقار", "اريد شراء", "شراء ارض", "بناء مصنع", "مكان لبناء", "نحب نعمل مصنع", "نحب نستثمر", "اريد الاستثمار",
    "لا اعرف من اين ابدا", "من اين ابدا",
    "chnowa el 7al", "chnoua el 7al", "ma 3andich fikra", "fama lot", "famma lot",
    "شنوة نعمل", "شنوه نعمل", "وين نلقى شكون يعاوني", "شكون يعاوني نبدا", "قداش السوم",
    "nechri", "blasa", "flous", "ma7el", "kifech", "kifesh",
]

# Fix 2: Warm Small-Talk / Meta / Greetings / Thanks patterns
SMALL_TALK_META_RE = re.compile(
    r"(?:qui\s+es[\-\s]tu|tu\s+peux\s+te\s+pr[eé]senter|pr[eé]sente[\-\s]toi|comment\s+tu\s+peux\s+m['’]aider|que\s+fais[\-\s]tu|chnoua\s+ta3mel|chnowa\s+ta3mel|who\s+are\s+you|what\s+can\s+you\s+do|من\s+أنت|من\s+انت)"
    # Identity / name questions, typo-tolerant ('comment tu tapelles') and Tunisian ('chkounek', 'شكونك').
    r"|\bcomment\s+(?:tu\s+)?t['’\s]?\s?app?ell?e?s?\b|\bcomment\s+(?:vous\s+)?vous\s+app?ell?ez\b"
    r"|\b(?:c['’]?est\s+)?(?:koi|quoi)\s+ton\s+(?:nom|pr[ée]nom)\b|\bquel\s+est\s+(?:ton|votre)\s+(?:nom|pr[ée]nom)\b|\bton\s+(?:nom|pr[ée]nom)\s*\?"
    r"|\b(?:t['’]?\s?es|tu\s+es|vous\s+[eê]tes)\s+qui\b|\bqui\s+[eê]tes[\-\s]vous\b"
    r"|\bwhat(?:['’]?s|\s+is)\s+(?:your|ur|yr)\s+name\b|\bwho\s+(?:r|are)\s+(?:u|you)\b|\b(?:your|ur)\s+name\s*\??\s*$"
    r"|\bchkoun(?:ek|ik|ou)\b|\bchkoun\s+(?:enti|inti|enty|nti|enta)\b|\b(?:chnoua|chnowa|chnou|chnia)\s+(?:esmek|ismek|esmik)\b|\b(?:esmek|ismek)\s+(?:chnoua|chnowa|chnou)\b"
    r"|شكونك|شكون\s+(?:إنتي|انتي|انت|إنت|نتي)|(?:شنوة|شنو|شنية|ما|ماهو|ما\s+هو)\s+اسمك|اسمك\s+(?:شنوة|شنو|ايه)|من\s+تكونين|مين\s+انت",
    flags=re.I,
)
# Tunisian Arabizi small-talk words that settle the language of a short turn.
TN_SMALL_TALK_MARKER_RE = re.compile(
    r"\b(?:salem|aslema|3aslema|asslema|ahla|ahlan|marhba|mar7ba|chkoun\w*|esmek|ismek|wach|labes+|lebes|chniya|chnia|a7wal\w*|a7wel|kifek|y3aychek|3aychek|"
    r"barcha|behi|mrigel|ya5i|yezzi|bech|n7eb|nheb|chnoua|chnowa|enti|inti)\b",
    re.I,
)
# Short "how are you" / "ça va" turns: answered warmly like a greeting.
SMALL_TALK_WELLBEING_RE = re.compile(
    r"^\s*(?:(?:salut|bonjour|salem|salam|aslema|3aslema|asslema|marhba|ahla|hi|hello|hey|عسلامة|السلام\s+عليكم|أهلا)\s*,?\s*)?"
    r"(?:[çc]a\s+va|cava|comment\s+(?:[çc]a\s+va|vas[\-\s]tu|allez[\-\s]vous)|labes+(?:\s+3lik)?|lebes|"
    r"chni(?:y)?a\s+a?7w[ae]l(?:ek|ik)|kifek|how\s+are\s+you|how\s+r\s+u|لاباس|لا\s+باس|كيفك|شنية\s+(?:أحوالك|احوالك)|كيف\s+حالك)\b[\s!?.؟,]*(?:dalila|دليلة)?[\s!?.؟]*$",
    flags=re.I,
)
# Keyboard mashing / one repeated character: never interpreted as a request.
def _is_gibberish(text: str) -> bool:
    raw = re.sub(r"\s+", "", text or "")
    if not raw:
        return False
    letters = [c for c in raw if c.isalnum() or "؀" <= c <= "ۿ"]
    if not letters:
        return len(raw) >= 2  # only punctuation / symbols ('???', '؟؟؟؟')
    if len(raw) >= 4:
        top = max(raw.count(c) for c in set(raw))
        if top / len(raw) >= 0.8:
            return True  # 'aaaaaaa', 'hhhhhh', 'ءءءءء'
    tokens = re.findall(r"[A-Za-z]+", text or "")
    if tokens and all(len(t) >= 6 and not re.search(r"[aeiouyAEIOUY]", t) for t in tokens) and not re.search(r"\d", text or ""):
        return True  # 'qsdfghjk', 'zxcvbnm'
    return False
SMALL_TALK_GREET_RE = re.compile(
    r"^\s*(?:allo|ahla(?:\s+bik)?|ahlan(?:\s+bik)?|marhba|mar7ba|bonjour|bonsoir|salut|salem|salam|hello|hi|hey|3aslema|aslema|أهلا|أهلاً|اهلا|مرحبا|مرحباً|السلام\s+عليكم)[!?.؟,\s]*$",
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

# Non-AFI personal / coding / off-topic requests (must return crisp out_of_scope BEFORE onboarding/LLM!)
CODING_OUT_OF_SCOPE_RE = re.compile(
    r"(?:\b(?:code\s+(?:php|python|javascript|js|html|css|java|sql|c\+\+)|php|python|javascript|html|css|algorithme|script\s+python|programme\s+en)\b)",
    flags=re.I,
)
OUT_OF_SCOPE_PERSONAL_RE = re.compile(
    r"(?:\b(?:passeport|passport|carte\s+grise|permis\s+de\s+conduire|extrait\s+de\s+naissance|visa|mariage|divorce|"
    r"php|python|javascript|html|css|recette|m[eé]t[eé]o|weather|logement|appartement|villa)\b"
    r"|permis\s+de\s+construire\s+(?:pour\s+)?(?:ma|une)\s+maison"
    r"|dar\s+lel\s+sokna|دار\s+للسكنى"
    r"|جواز\s+سفر|رخصة\s+بناء\s+لمنزلي|رخصة\s+سياقة)",
    flags=re.I,
)
# Everyday off-topic requests (cooking, sport, weather, jokes, homework). Food PRODUCTION stays in scope.
OFF_TOPIC_GENERAL_RE = re.compile(
    r"\b(?:recettes?|recipes?|cuisiner|kifech\s+n(?:tayeb|tib|tayab|7adher|7adhar)|n(?:tayeb|tayab)|how\s+to\s+cook|cook(?:ing)?\s+(?:pasta|couscous|rice)|"
    r"blagues?|jokes?|raconte[\-\s]moi\s+une\s+histoire|tell\s+me\s+a\s+(?:joke|story)|nokta|"
    r"m[ée]t[ée]o|weather|quel\s+temps\s+fait|"
    r"football|(?:le|du|au|the|a)\s+match(?:\s+de\s+foot)?\s*(?:d['’]hier|hier|aujourd['’]hui|tonight|yesterday|ce\s+soir)?(?=\s*[?!.]|\s*$)|match\s+de\s+foot|ligue\s+des\s+champions|champions\s+league|esp[ée]rance\s+de\s+tunis|club\s+africain|"
    r"devoirs?|homework|exercice\s+de\s+maths?|horoscope|chanson|song|regarder\s+un\s+film|watch\s+a\s+movie|movie)\b"
    r"|روسيت|وصفة|وصفات|طريقة\s+(?:الطبخ|طبخ|تحضير)|كيفاش\s+(?:نطيب|نطبخ|نحضر)|نطيب|نطبخ|نكتة|نكت|الطقس|الماتش|شكون\s+ربح|الترجي|الإفريقي|كورة|أغنية|فيلم",
    flags=re.I,
)
_FOOD_PRODUCTION_RE = re.compile(
    r"\b(?:usine|fabrication|fabriquer|production|produire|unit[ée]\s+de|industri\w*|factory|manufactur\w*|plant|atelier|ma3mel|masna3|"
    r"cuisine\s+centrale|central\s+kitchen|plats?\s+pr[ée]par[ée]s|ready[\s-]meals?)\b|مصنع|معمل|إنتاج|انتاج|تصنيع|مطبخ\s+مركزي",
    flags=re.I,
)
# Budgets in a foreign currency: acknowledged, never stored as dinars, never converted with an invented rate.
FOREIGN_CURRENCY_RE = re.compile(
    r"(?P<amount>\d[\d\s.,]*\d|\d|(?:(?:[ء-ي]+|mille|cent|dix|vingt|cinq|ten|twenty|hundred|thousand)\s+){1,3})\s*(?P<k>k|mille|alf|ألف|الف|آلاف)?\s*"
    r"(?P<cur>\$|usd|us\s*dollars?|dollars?|dolars?|euros?|eur|€|£|gbp|pounds?(?:\s+sterling)?|livres?\s+sterling|chf|francs?\s+suisses?|riyals?|dirhams?|"
    r"دولار(?:ات)?|يورو|أورو|اورو|ريال|درهم|جنيه)(?![a-z])"
    r"|(?P<cur2>\$|€|£|gbp|usd|eur)\s*:?\s*(?P<amount2>\d[\d\s.,]*\d|\d)",
    flags=re.I,
)

# Proactive project-activity detectors (BEFORE onboarding!)
FISHERIES_PROJECT_RE = re.compile(
    r"(?:\b(?:sardines?|sardina|poisson|poissons|thon|conserverie|p[eê]che|halieutique|7out|hout|fruits?\s+de\s+mer)\b|"
    # Arabic words bounded so 'اسمك' (your name) / 'قسمك' never mean fish; article/prepositions allowed (السمك, بالسمك).
    r"(?<![؀-ۿ])(?:(?:و|ب|ل|ف)?(?:ال)?(?:سردين|سردينة|سمك|أسماك|اسماك))(?![؀-ۿ])|صيد\s+بحري|تصبير\s+السمك)",
    flags=re.I,
)
LIVESTOCK_FARMING_RE = re.compile(
    r"(?:\b(?:tarbiy(?:at|et)\s+(?:el\s+)?(?:bat|batt|dje?j|7ayawanet|b9ar|ghanem)|machrou3\s+(?:el\s+)?bat|"
    r"[eé]levage|canards?|poulets?|volailles?|vaches?|bovins?|ovins?|ferme\s+agricole|agriculture|fla7a|flaha)\b|"
    r"تربية\s+(?:البط|الدواجن|الأبقار|المواشي)|فلاحة|مشروع\s+فلاحي)",
    flags=re.I,
)
RECOMMENDATION_CUES_RE = re.compile(
    r"(?:\b(?:enti\s+9oll?i|9oll?i\s+enti|a3tini\s+recommandation|juste\s+recommandation|juste\s+recommendation|"
    r"recommande[\-\s]moi|propose[\-\s]moi|chnowa\s+t9tar7|chnoua\s+t9tar7|a7sen\s+zone|meilleure\s+zone|"
    r"recommend\s+(?:me|a\s+zone)|give\s+me\s+a\s+recommendation)\b|"
    r"اقترح\s+علي|أعطيني\s+توصية|قلي\s+انت|انت\s+قلي)",
    flags=re.I,
)

CHEAPEST_CUES = ["moins cher", "moins chère", "moins chere", "cheaper", "cheapest", "lowest price", "pas cher", "ar5es", "arkhes", "a5ess", "أرخص", "ارخص"]
DEV_REG_CUES = ["developpement regional", "développement régional", "تنمية جهوية", "تنميه جهويه"]
ACTIVITY_CHECK_CUES = [
    "autorise", "autorisé", "interdit", "voisin", "voisinage", "compatible", "cahier des charges",
    "polluant", "chimique", "nuisance", "huilerie", "ma3sret zit", "ma3sret", "ma3sra", "maasra",
    "olive oil mill", "oil press", "معصره زيت", "معصرة زيت", "najem n7ot",
    "c'est possible", "est-ce possible", "puis-je", "can i",
    "ممنوع", "مرخص", "مسموح",
]
FOLLOWUP_COST_CUES = ["yetkallef", "tkallef", "9addeh", "9adech", "kadeh", "combien", "cout", "coût", "couts", "coûts", "cost", "costs", "how much", "total cost", "قداش", "التكلفة", "التكلفه", "سوم", "كم يكلف"]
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
    s = (text or "").lower().replace('’', "'").replace('‘', "'")
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    return s


def _normalize_digits(text: str) -> str:
    return _normalize_digits_unified(text)


def _fmt_num(val: float | int) -> str:
    f = float(val)
    if f.is_integer():
        return f"{int(f):,}".replace(",", " ")
    return f"{f:,.1f}".replace(",", " ")


def _fmt_price(val: float | int) -> str:
    f = float(val)
    return str(int(f)) if f.is_integer() else f"{f:.1f}"


def _extract_surface(text: str, allow_bare_int: bool = False) -> Optional[float]:
    parsed = parse_quantities(text, allow_bare_area_int=allow_bare_int)
    return float(parsed.area_m2) if parsed.area_m2 is not None else None


def _extract_max_price(text: str) -> Optional[float]:
    parsed = parse_quantities(text)
    return float(parsed.unit_price_m2_dt) if parsed.unit_price_m2_dt is not None else None


def _extract_total_budget(text: str) -> Optional[float]:
    parsed = parse_quantities(text)
    return float(parsed.total_budget_dt) if parsed.total_budget_dt is not None else None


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


_GOV_FUZZY_STOPWORDS: set[str] = {
    # Tunisian greetings / small talk: 'labes' (I'm fine) is not Gabès.
    "labes", "labess", "lebes", "labas", "lbes", "aslema", "3aslema", "salem", "chniya", "a7walek", "kifek",
    "esmek", "chkounek", "chkounik", "y3aychek", "3aychek", "behi", "mrigel", "barcha",
    "les", "des", "une", "sur", "par", "pour", "avec", "sous", "dans", "vers", "chez",
    "bon", "pas", "mon", "ton", "son", "non", "oui", "tout", "plus", "tres", "bien",
    "the", "and", "for", "not", "win", "ardh", "lot", "lots", "terrain", "terrains",
    "zone", "zones", "prix", "soum", "budget", "surface", "projet", "machrou3", "haja",
    "nheb", "n7eb", "veux", "cherche", "besoin", "want", "need", "land", "industrielle",
    "industriel", "industrial", "tunisie", "tunisia", "tunisien", "tunisienne", "afi",
    "dalila", "bonjour", "salut", "salam", "merci", "svp", "stp", "code", "php", "eau",
    "sardine", "sardines", "sardina", "bat", "canard", "port", "gare", "gaz", "fibre",
}

_LOC_PREP_RE = re.compile(
    r"(?:^|[\s,'’])(?:dans|a|à|au|en|vers|sur|fi|f|fel|fl|in|at|near|في)\s+([a-zà-öø-ÿ\u0600-\u06FF]{3,20})",
    re.IGNORECASE,
)


def _fuzzy_match_governorates(low: str) -> list[str]:
    """Ultra-fast (<0.1ms) prefix & typo fallback for incomplete governorate names like 'dans sfa' -> 'Sfax'.
    Only runs when exact matching found nothing; protected by stopwords so 'sous 50000 DT' never false-matches Sousse.
    """
    import difflib

    # Build normalized (candidate_str, canonical_fr) pairs once per call (only 24 governorates -> <50 microseconds)
    entries: list[tuple[str, str]] = []
    for meta in GOVERNORATES.values():
        canon = meta["fr"]
        for raw_c in [meta["fr"], meta["ar"]] + list(meta["aliases"]):
            nc = _norm_ar(raw_c).strip()
            if len(nc) >= 3:
                entries.append((nc, canon))

    # 1. Tokens right after a location preposition (allows 3-char prefixes like 'dans sfa' -> 'Sfax')
    prep_tokens = [_norm_ar(m.group(1)).strip() for m in _LOC_PREP_RE.finditer(low)]
    # 2. General standalone tokens of length >= 4 (for 'bizer', 'sfaks', 'monast' without preposition)
    all_tokens = [
        _norm_ar(tok).strip()
        for tok in re.findall(r"[a-zà-öø-ÿ\u0600-\u06FF]{4,20}", low)
    ]

    found: list[str] = []

    def _try_token(tok: str, allow_3char_prefix: bool) -> None:
        if not tok or tok in _GOV_FUZZY_STOPWORDS:
            return
        min_len = 3 if allow_3char_prefix else 4
        if len(tok) < min_len:
            return
        # Exact unique prefix match (e.g., 'sfa' -> 'Sfax', 'bizer' -> 'Bizerte', 'monast' -> 'Monastir')
        prefix_hits = {canon for nc, canon in entries if nc.startswith(tok)}
        if len(prefix_hits) == 1:
            hit = next(iter(prefix_hits))
            if hit not in found:
                found.append(hit)
            return
        # High-precision typo match (tokens >= 4 chars, e.g., 'sfaks' -> 'Sfax', 'bizert' -> 'Bizerte')
        # Short ordinary words (e.g. "area" -> "ariena") are not place evidence.
        # Four-letter typo recovery is reserved for an explicit location preposition.
        if len(tok) >= 5 or (allow_3char_prefix and len(tok) >= 4):
            best_score = 0.0
            best_canon: Optional[str] = None
            for nc, canon in entries:
                if abs(len(nc) - len(tok)) > 2:
                    continue
                score = difflib.SequenceMatcher(None, tok, nc).ratio()
                if score > best_score:
                    best_score = score
                    best_canon = canon
            if best_canon and best_score >= 0.78 and best_canon not in found:
                found.append(best_canon)

    for tok in prep_tokens:
        _try_token(tok, allow_3char_prefix=True)
    if not found:
        for tok in all_tokens:
            _try_token(tok, allow_3char_prefix=False)
    return found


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
            if (ln.startswith("Gouv_") and float(c.get("confidence", 0.0)) >= 0.85
                    and c.get('matched_label') and _cue_in_text(c['matched_label'], low)):
                try:
                    gid = int(ln.split("_", 1)[1])
                    if gid in GOVERNORATES and GOVERNORATES[gid]["fr"] not in found:
                        found.append(GOVERNORATES[gid]["fr"])
                except ValueError:
                    pass
    # Ultra-fast (<0.1ms) prefix & typo fallback for incomplete names (e.g., 'je veux un terrain dans sfa' -> Sfax)
    if not found:
        found.extend(_fuzzy_match_governorates(low))
    return found


def _extract_governorate_from_text(text: str, ontology_res: Optional[dict[str, Any]] = None) -> Optional[str]:
    all_govs = _extract_all_governorates_from_text(text, ontology_res=ontology_res)
    return all_govs[0] if all_govs else None


def _extract_commodity_from_text(text: str, ontology_res: dict[str, Any]) -> Optional[str]:
    """Extract ONLY explicit user-stated commodity preferences (never promote ontology recommendations into ConfirmedSlots)."""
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
    return None


_ONTOLOGY_SECTOR_CANONICAL: dict[str, str] = {
    "SecteurAgroalimentaire": "agroalimentaire",
    "SecteurTextile": "textile",
    "SecteurChimie": "chimique",
    "SecteurMecanique": "mécanique",
    "SecteurElectronique": "électronique",
    "SecteurLogistique": "logistique",
    "SecteurSolaire": "solaire",
    "SecteurPharmaceutique": "pharmaceutique",
    "SecteurPlasturgie": "plasturgie",
    "SecteurMateriauxConstruction": "matériaux de construction",
}


_ZONE_PREFIX_MAP: list[tuple[str, str, Optional[int]]] = [
    ("mghir", "Mghira", None),
    ("solim", "SOLIMAN", 930506),
    ("sbikh", "SBIKHA", 932107),
    ("thyn", "THYNA", None),
    ("sejn", "SEJNANE", None),
    ("enfidh", "ENFIDHA", None),
    ("enfid", "ENFIDHA", None),
    ("ghrib", "GHRIBA", None),
    ("utiq", "UTIQUE", None),
    ("zarz", "ZARZIS", None),
    ("korb", "KORBA", None),
    ("djeb", "DJEBEL EL OUST", None),
    ("borj cedr", "BORJ CEDRIA", None),
    ("el fej", "EL FEJJA", None),
    ("bir el kas", "BIR EL KASSAA", None),
]

_SECTOR_PREFIX_MAP: list[tuple[str, str]] = [
    ("agro", "agroalimentaire"),
    ("texti", "textile"),
    ("5yat", "textile"),
    ("5iyat", "textile"),
    ("khiyat", "textile"),
    ("mecan", "mécanique"),
    ("electr", "électronique"),
    ("plast", "plasturgie"),
    ("pharm", "pharmaceutique"),
    ("chim", "chimique"),
    ("kimy", "chimique"),
    ("logist", "logistique"),
    ("sardin", "sardine"),
    ("huiler", "huilerie"),
    ("m3sret", "huilerie"),
    ("ma3sr", "huilerie"),
    ("conserver", "conserverie"),
    ("solair", "solaire"),
    ("photovolt", "solaire"),
    ("recycl", "recyclage"),
    ("emballag", "emballage"),
]


def _fuzzy_match_zone_name(low: str) -> tuple[Optional[str], Optional[int]]:
    """Ultra-fast (<0.1ms) unique-prefix matcher for incomplete industrial zone names."""
    for pref, canon, code in _ZONE_PREFIX_MAP:
        if " " in pref:
            if pref in low:
                return canon, code
        elif re.search(rf"(?<![a-z0-9à-öø-ÿ]){re.escape(pref)}[a-z0-9à-öø-ÿ]*", low):
            return canon, code
    return None, None


def _fuzzy_match_sector(low: str) -> Optional[str]:
    """Ultra-fast (<0.1ms) prefix matcher for incomplete sector/activity words."""
    tokens = re.findall(r"[a-z0-9à-öø-ÿ]{4,24}", low)
    for tok in tokens:
        for pref, canon in _SECTOR_PREFIX_MAP:
            if tok.startswith(pref):
                return canon
    return None


# Arabizi spellings of "خياطة" (sewing): khyata, khiyata, 5iyata, 5yata, khaiyata, 5ayata, kheyata, khiata...
TEXTILE_SEWING_RE = re.compile(
    r"\b(?:kh|5|x)[ae]?(?:i?y{1,2}|i|ai|ay|ei|ey)a?t{1,2}(?:a|ah|e)\b"
    r"|\b(?:couture|confection|habillement|v[eê]tements?|pr[eê]t[- ]à[- ]porter|sewing|garments?|clothing|apparel|tailor(?:ing)?)\b"
    r"|خياط|ملابس|نسيج",
    re.I,
)
# Food PRODUCTS (pasta, couscous, ready meals, dairy...) = agro-food industry. Off-topic cooking turns are
# filtered before this is used, so 'recette de pâtes' never becomes a sector.
FOOD_PRODUCT_RE = re.compile(
    r"\b(?:p[âa]tes|pasta|spaghetti|macaroni|couscous|ma9rouna|makrouna|m9arouna|plats?\s+pr[ée]par[ée]s|cuisine\s+centrale|central\s+kitchen|"
    r"ready[\s-]meals?|biscuits?|biscuiterie|conserves?|conserverie|jus\s+de\s+fruits?|juices?|laiterie|dairy|fromagerie|fromages?|chocolat\w*|"
    r"confiserie|harissa|dattes?|semoule|farine|minoterie|boulangerie\s+industrielle|p[âa]tisserie\s+industrielle|charcuterie|"
    r"yaourts?|yogh?o?urts?|yaghourt|produits?\s+laitiers?|laitiers?|pizzas?\s+surgel[ée]es?|surgel[ée]s|produits?\s+surgel[ée]s|frozen\s+(?:food|pizzas?|meals?)|plats?\s+cuisin[ée]s|glaces?\s+industrielles?|ice\s+cream)\b"
    r"|ياغورت|ياوورت|زبادي|مقرونة|مقرونه|كسكسي|كسكس|عجين|وجبات\s+جاهزة|مطبخ\s+مركزي|بسكويت|مصبرات|عصير|ألبان|أجبان|جبن|شكلاطة|حلويات|هريسة|تمور|دقيق|سميد|مطحنة",
    re.I,
)


def _extract_sector_from_text(text: str, ontology_res: dict[str, Any]) -> Optional[str]:
    low = _norm_ar(text)
    if TEXTILE_SEWING_RE.search(text) or TEXTILE_SEWING_RE.search(low):
        return "textile"
    if FOOD_PRODUCT_RE.search(text) or FOOD_PRODUCT_RE.search(low):
        return "agroalimentaire"
    # Check high-precision canonical activity cues first (prevents 'zitouna' -> 'tuna' or 'kimya2i' -> 'kimiya')
    for cue, canonical in [
        ("huilerie", "huilerie"), ("ma3sret zit", "huilerie"), ("m3sret zt", "huilerie"),
        ("ma3sret", "huilerie"), ("ma3sra", "huilerie"), ("maasra", "huilerie"),
        ("olive oil mill", "huilerie"), ("oil press", "huilerie"), ("معصره زيت", "huilerie"), ("معصره", "huilerie"),
        ("zit zitouna", "huilerie"), ("huile d'olive", "huilerie"), ("olive oil", "huilerie"),
        ("chimique", "chimique"), ("chimie", "chimique"), ("kimya2i", "chimique"), ("kimyawi", "chimique"), ("كيميائي", "chimique"),
        ("plasturgie", "plasturgie"), ("plastique", "plasturgie"), ("plastics", "plasturgie"), ("بلاستيك", "plasturgie"),
        ("pharmaceutique", "pharmaceutique"), ("pharma", "pharmaceutique"), ("ادويه", "pharmaceutique"),
        ("recyclage", "recyclage"), ("recycling", "recyclage"), ("رسكله", "recyclage"),
        ("emballage", "emballage"), ("packaging", "emballage"), ("تغليف", "emballage"),
        ("conserverie", "conserverie"), ("canning", "conserverie"), ("تصبير", "conserverie"),
        ("5iyata", "textile"), ("5yata", "textile"), ("khiyata", "textile"), ("khyata", "textile"), ("textile", "textile"), ("nsej", "textile"), ("خياطه", "textile"), ("نسيج", "textile"),
        ("stockage", "logistique"), ("stokaj", "logistique"), ("entrepot", "logistique"), ("entrepôt", "logistique"), ("logistique", "logistique"), ("warehouse", "logistique"), ("تخزين", "logistique"), ("لوجستيك", "logistique"),
    ]:
        if _cue_in_text(cue, low):
            return canonical
    for c in ontology_res.get("matched_concepts", []):
        if c.get("family") == "SecteurActivite" and c.get("local_name") != "SecteurActivite":
            matched_label = _norm_ar(str(c.get('matched_label') or ''))
            if not matched_label or not _cue_in_text(matched_label, low) or float(c.get('confidence', 0)) < .85:
                continue
            ln = c.get("local_name", "")
            if ln in _ONTOLOGY_SECTOR_CANONICAL:
                return _ONTOLOGY_SECTOR_CANONICAL[ln]
            return c.get("matched_label") or ln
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
        ("solaire", "solaire"), ("solar", "solaire"), ("renewable", "solaire"), ("طاقه شمسيه", "solaire"),
        ("logistique", "logistique"), ("logistics", "logistique"),
    ]
    for kw, canonical in sector_map:
        if kw in low:
            return canonical
    # Ultra-fast (<0.1ms) prefix fallback for incomplete sector/activity words (textil, mecan, electr, plast, pharm, etc.)
    return _fuzzy_match_sector(low)


# =====================================================================
# Grounded Project-to-Zone & Agency Recommendation Engine (8 Categories)
# =====================================================================
_PROJECT_CATEGORY_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("livestock_farming", LIVESTOCK_FARMING_RE),
    ("fisheries", re.compile(
        r"(?:\b(?:sardines?|sardina|sardin\w*|poisson\w*|thon|conserver\w*|p[eê]che|halieutique|7out|hout|fruits?\s+de\s+mer|seafood|fish|canning)\b|"
        r"سردين|سردينة|سمك|صيد\s+بحري|تصبير)",
        flags=re.I,
    )),
    ("logistics", re.compile(
        r"(?:\b(?:logist\w*|entrep[oô]ts?|stockage|stokaj|warehous\w*|import[\-\s]?export|plateforme\s+logistique|supply\s+chain)\b|"
        r"لوجستيك|تخزين|مستودع|تصدير)",
        flags=re.I,
    )),
    ("textile", re.compile(
        r"(?:\b(?:textil\w*|confection|habillement|couture|v[eê]tements?|cuir|chaussures?|tannerie|5yat\w*|5iyat\w*|khiyat\w*|nsej|garment|clothing|leather)\b|"
        r"نسيج|خياطة|ملابس|جلد|دباغة)",
        flags=re.I,
    )),
    ("mechanical_electronics", re.compile(
        r"(?:\b(?:m[eé]can\w*|[eé]lectr\w*|automobile|automotive|c[aâ]bl\w*|m[eé]tall\w*|metalwork|composants?|wiring|machining)\b|"
        r"ميكانيك|إلكترونيك|الكترونيك|كابل|سيارات|معادن)",
        flags=re.I,
    )),
    ("chemical_plastics", re.compile(
        r"(?:\b(?:chim\w*|kimy\w*|plast\w*|pvc|polym[eè]re|caoutchouc|peinture|d[eé]tergent|cimenterie|fonderie|polluant\w*|industrie\s+lourde|heavy\s+industry|chemical)\b|"
        r"كيميائي|كيمياء|بلاستيك|ملوث)",
        flags=re.I,
    )),
    ("pharma_hightech_green", re.compile(
        r"(?:\b(?:pharm\w*|m[eé]dicament\w*|high[\-\s]?tech|solair\w*|solar|photovolt\w*|renouvelable|renewable|recycl\w*|green\s+energy)\b|"
        r"أدوية|ادوية|صيدلة|طاقة\s+شمسية|طاقات\s+متجددة|رسكلة)",
        flags=re.I,
    )),
    ("agrifood", re.compile(
        r"(?:\b(?:agro\w*|alimentaire|food|huiler\w*|ma3sr\w*|m3sr\w*|huile\s+d['’]olive|olive\s+oil|zit\s+zitouna|lait\w*|dairy|dattes?|dates|emballag\w*|packaging|biscuit|farine)\b|"
        r"معصرة|زيت\s+زيتون|تمور|ألبان|البان|صناعات\s+غذائية|غذائي|تغليف)",
        flags=re.I,
    )),
]


def _detect_project_category(text: str, sector: Optional[str]) -> Optional[str]:
    """Classify the user's project into one of 8 grounded AFI recommendation categories (<0.1 ms)."""
    blob = f"{text or ''} {sector or ''}".strip()
    if not blob:
        return None
    for cat, pat in _PROJECT_CATEGORY_RULES:
        if pat.search(blob):
            return cat
    return None


def _recommend_zones_for_project(
    category: str,
    *,
    governorate: Optional[str] = None,
    min_surface: Optional[float] = None,
    total_budget_dt: Optional[float] = None,
    max_price_m2: Optional[float] = None,
    exclude_governorate: Optional[str] = None,
    exclude_zone_codes: Optional[set[int]] = None,
) -> list[dict[str, Any]]:
    """Fetch 3-4 real available zones from afi.db tailored to the project category."""
    excl_codes = set(exclude_zone_codes or set())
    picked: list[dict[str, Any]] = []
    seen: set[int] = set(excl_codes)

    def _collect(res: dict[str, Any], max_add: int = 4) -> None:
        added = 0
        for z in res.get("zones", []):
            zc = z["code_zone"]
            if zc in seen or z.get("available_lots_count", 0) <= 0:
                continue
            seen.add(zc)
            picked.append(z)
            added += 1
            if added >= max_add or len(picked) >= 4:
                break

    common = {
        "min_surface": min_surface * 0.8 if min_surface else None,
        "total_budget_dt": total_budget_dt,
        "max_price_m2": max_price_m2,
        "exclude_governorate": exclude_governorate,
    }

    if governorate:
        near = "port" if category in ("fisheries", "logistics") else ("autoroute" if category == "mechanical_electronics" else None)
        _collect(search_lots(governorate=governorate, near_commodity=near, limit=4, **common), 4)
        if len(picked) < 3 and near:
            _collect(search_lots(governorate=governorate, limit=4, **common), 4 - len(picked))
        # A shortage is a result to explain, never permission to discard the client's
        # location, surface or price constraints and recommend nationally.
        return picked[:4]

    if category == "fisheries":
        _collect(search_lots(near_commodity="port", limit=6, **common), 4)
        if len(picked) < 3:
            _collect(search_lots(near_commodity="port", limit=6, **common), 4 - len(picked))
    elif category == "logistics":
        for com in ("port", "autoroute", "aeroport"):
            _collect(search_lots(near_commodity=com, limit=3, **common), 2)
        if len(picked) < 3:
            _collect(search_lots(near_commodity="port", limit=4, **common), 4 - len(picked))
    elif category == "textile":
        for gov in ("Sousse", "Monastir", "Nabeul", "Sfax", "Ben Arous"):
            _collect(search_lots(governorate=gov, limit=2, **common), 1)
        if len(picked) < 3:
            for gov in ("Sousse", "Monastir", "Nabeul", "Sfax", "Ben Arous"):
                _collect(search_lots(governorate=gov, limit=2, **common), 1)
    elif category == "mechanical_electronics":
        for com in ("autoroute", "port", "aeroport"):
            _collect(search_lots(near_commodity=com, limit=3, **common), 2)
        if len(picked) < 3:
            _collect(search_lots(near_commodity="autoroute", limit=4, **common), 4 - len(picked))
    elif category == "agrifood":
        for gov in ("Sfax", "Kairouan", "Béja", "Zaghouan", "Sidi Bouzid", "Nabeul"):
            _collect(search_lots(governorate=gov, limit=2, **common), 1)
        if len(picked) < 3:
            _collect(search_lots(dev_regional_only=True, limit=4, **common), 4 - len(picked))
    elif category == "chemical_plastics":
        for qk in (
            {"governorate": "Gabès", "limit": 2},
            {"governorate": "Sfax", "limit": 2},
            {"governorate": "Bizerte", "limit": 2},
            {"governorate": "Zaghouan", "limit": 2},
            {"dev_regional_only": True, "limit": 3},
        ):
            _collect(search_lots(**qk, **common), 1)
        if len(picked) < 3:
            _collect(search_lots(dev_regional_only=True, limit=4, **common), 4 - len(picked))
    elif category == "pharma_hightech_green":
        _collect(search_lots(dev_regional_only=True, limit=4, **common), 2)
        for gov in ("Ben Arous", "Sousse", "Bizerte", "Kairouan"):
            _collect(search_lots(governorate=gov, limit=2, **common), 1)
        if len(picked) < 3:
            _collect(search_lots(dev_regional_only=True, limit=4, **common), 4 - len(picked))
    elif category == "livestock_farming":
        # Industrial transformation / cold storage / packaging alternatives in AFI agro-friendly zones
        for gov in ("Kairouan", "Béja", "Zaghouan", "Sfax"):
            _collect(search_lots(governorate=gov, limit=2, **common), 1)
        if len(picked) < 3:
            _collect(search_lots(dev_regional_only=True, limit=4, **common), 3 - len(picked))

    return picked[:4]


# =====================================================================
# Investor Discovery Signal Extractor & Consultative Sales Follow-Up (< 1 ms)
# =====================================================================
_HOME_LOC_RE = re.compile(
    r"(?:j['’]habite\s+(?:[àa]|en|au)\s+|(?:ana\s+)?nosken\s+(?:f|fi|fel|fl)\s+|(?:أنا\s+)?نسكن\s+في\s+|i\s+live\s+in\s+|living\s+in\s+)"
    r"([A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF'\- ]{3,24})",
    flags=re.I,
)
_PREFER_NEAR_HOME_RE = re.compile(
    r"(?:pr[eè]s\s+de\s+chez\s+moi|proche\s+de\s+chez\s+moi|9rib(?:a)?\s+(?:l|el|men|mel)\s*dari|قريب\s+(?:لداري|من\s+داري)|near\s+home|close\s+to\s+home)",
    flags=re.I,
)
_OPEN_REGIONS_RE = re.compile(
    r"(?:ouvert\s+aux\s+r[eé]gions|open\s+to\s+regions|tanmiya\s+jihawiya|d[eé]veloppement\s+r[eé]gional|تنمية\s+جهوية)",
    flags=re.I,
)
_EXPORT_ORIENTED_RE = re.compile(
    r"(?:\b(?:export\w*|nsadder|tasdir)\b|تصدير|نصّ?در)",
    flags=re.I,
)


def _extract_investor_profile_signals(text: str) -> dict[str, Any]:
    """Extract non-PII investor discovery signals in < 1 ms pure Python."""
    raw = text or ""
    patch: dict[str, Any] = {}
    m_home = _HOME_LOC_RE.search(raw)
    if m_home:
        cand = m_home.group(1).strip()
        # Trim trailing connectors ("Sousse w nheb..." -> "Sousse")
        cand_head = re.split(r"\b(?:w|et|and|mais|ama|pour|with)\b|[,.!?؟]", cand, maxsplit=1, flags=re.I)[0].strip()
        gov = _extract_governorate_from_text(cand_head) or _extract_governorate_from_text(cand)
        if gov:
            patch["home_location"] = gov
    if _PREFER_NEAR_HOME_RE.search(raw):
        patch["prefer_near_home"] = True
    elif _OPEN_REGIONS_RE.search(raw):
        patch["prefer_near_home"] = False
        patch["incentive_priority"] = True
    patch.update(business_signals(raw, {}))
    if _OPEN_REGIONS_RE.search(raw):
        patch['open_regions'] = True
    return patch


def _next_sales_question(profile, slots, lang, script):
    question, _ = choose_question(profile, slots, lang, script)
    return question


def _build_smart_clarification(lang, script, confirmed):
    question, _ = choose_question({}, confirmed, lang, script)
    choices = localized_choices(lang)
    if choices is None:
        choices = ["Sfax", "Ben Arous", "Bizerte"]
    return question or discovery_copy(lang, script, 'unknown'), choices


def _extract_unknown_named_place(text: str) -> Optional[str]:
    """Detect an explicitly named place after 'à/fi/in/في' that matches no governorate or zone."""
    ignore_words = {
        "la", "le", "les", "l'afi", "afi", "l'etat", "l'état", "un", "une", "des",
        "propos", "partir", "titre", "vendre", "louer", "construire", "tunis",
        "التمويل", "الاستثمار", "تونس", "المزاد", "المزاد العلني", "tunisia", "tunisie", "tunesien", "tunus",
    }
    for m in NAMED_PLACE_RE.finditer(text):
        cand = m.group(1).strip()
        cand_low = cand.lower()
        if cand_low in ignore_words or len(cand) < 4:
            continue
        # 'aide-moi à choisir' / 'مشروعي في الخياطة والنسيج': a verb or an activity is never a place.
        if re.match(r"(?:choisir|d[ée]cider|trouver|acheter|investir|produire|fabriquer|exporter|commencer|d[ée]marrer)\b", cand_low) \
                or TEXTILE_SEWING_RE.search(cand) or FOOD_PRODUCT_RE.search(cand) or _extract_sector_from_text(cand, {}):
            continue
        if any(cand_low.startswith(w) for w in ("la ", "le ", "un ", "une ", "mon ", "ma ", "mes ", "ce ", "cette ", "votre ")):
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
    """Hydrate session context via the bounded SessionStore (strictly user-only slot provenance)."""
    store = get_session_store()
    state = store.get_or_create(session_id)
    return hydrate_session_from_history(
        state,
        history,
        contexte,
        extract_surface_fn=_extract_surface,
        extract_gov_fn=_extract_governorate_from_text,
    )


def _check_guardrails(message: str, lang: str, script: str) -> Optional[tuple[str, str]]:
    is_ar = (script == "arabic")
    is_en = (lang == "en")
    is_tn_lat = (lang == "tn" and script == "arabizi")
    is_de = (lang == "de")
    is_tr = (lang == "tr")

    if INJECTION_RE.search(message):
        if is_ar:
            return ("guardrail_injection", "عذراً، لا يمكنني تعديل قواعدي أو تجاهل تعليمات الوكالة العقارية الصناعية. يمكنني فقط مساعدتك ببيانات رسمية وموثّقة حول المناطق الصناعية وخدمات الوكالة.")
        if is_tn_lat:
            return ("guardrail_injection", "Samahni, ma najamch nbaddel el 9awa3ed el rasmeya mta3 l'AFI wala nbaddel el aswam. Najem n3awnek ken bel ma3loumat el rasmeya 3la el manate9 el sina3iya w khadamet l'AFI.")
        if is_en:
            return ("guardrail_injection", "I cannot ignore my official AFI instructions or alter verified prices. I am here to help you with official industrial land data, subsidies, and AFI procedures.")
        if is_de:
            return ("guardrail_injection", "Ich kann meine offiziellen AFI-Richtlinien nicht ignorieren oder verifizierte Preise ändern. Ich helfe Ihnen gerne mit offiziellen Daten zu Industriegebieten und AFI-Verfahren.")
        if is_tr:
            return ("guardrail_injection", "Resmi AFI kurallarını göz ardı edemem veya doğrulanmış fiyatları değiştiremem. Tunus'taki sanayi bölgeleri ve resmi AFI işlemleri hakkında yardımcı olabilirim.")
        return ("guardrail_injection", "Je ne peux pas ignorer mes consignes officielles AFI ni modifier les tarifs vérifiés. Je reste à votre disposition pour vous accompagner sur les zones industrielles, les incitations et les services officiels de l'AFI.")

    if PRIVACY_PROBE_RE.search(message):
        if is_ar:
            return ("guardrail_privacy", "احتراماً لقاعدة السرية وحماية المعطيات الشخصية في الوكالة العقارية الصناعية، لا يمكنني الكشف عن أسماء الشركات المجاورة أو هوية أو أرقام هواتف الباعثين ومالكي المقاسم. يمكنني بالمقابل إعطاؤك لمحة مجهولة الهوية حول القطاعات الصناعية المتواجدة بالمنطقة.")
        if is_tn_lat:
            return ("guardrail_privacy", "7asb 9anoun es-serriya mta3 l'AFI, ma najamch na3ti assemi el chariket el jiren wala noumrouet wala houwiyet es7ab el ma9asem. Najem na3tik ken lam7a 3amma 3la el 9ita3at el sina3iya fel manta9a.")
        if is_en:
            return ("guardrail_privacy", "Under AFI's strict confidentiality policy, I cannot disclose the identity, company names, or phone numbers of any third-party plot owners or neighboring companies. However, I can provide an anonymous overview of the industrial sectors present across the zone.")
        if is_de:
            return ("guardrail_privacy", "Gemäß der Vertraulichkeitspolitik der AFI darf ich keine Namen, Kontaktdaten oder Telefonnummern von Grundstückseigentümern oder Nachbarunternehmen preisgeben. Ich kann Ihnen jedoch einen anonymen Überblick über die Branchen in der Zone geben.")
        if is_tr:
            return ("guardrail_privacy", "AFI gizlilik politikası gereği arsa sahiplerinin veya komşu şirketlerin kimlik, unvan veya telefon bilgilerini paylaşamam. Ancak bölgedeki sanayi sektörleri hakkında anonim bilgi verebilirim.")
        return ("guardrail_privacy", "Conformément aux règles strictes de confidentialité de l'AFI, je ne peux divulguer aucune identité, raison sociale, nom de société voisine ni coordonnée téléphonique de propriétaire ou promoteur tiers. Je peux en revanche vous communiquer les secteurs industriels génériques présents à l'échelle de la zone.")

    if NON_COMMITMENT_RE.search(message):
        if is_ar:
            return ("guardrail_non_commitment", "دليلة هي مساعدة استشارية للإرشاد وإعداد ملف أولي فقط، ولا يمكنها حجز مقسم أو ضمان سعر أو إلزام الوكالة قانونياً. للتقديم الرسمي: +216 71 124 260 — https://www.afi.nat.tn.")
        if is_tn_lat:
            return ("guardrail_non_commitment", "Dalila moustachara lel irched w ta7dhir pré-dossier barka: ma najamch ne7jezlek 9at3a wala nodhmenlek soum rasmeyan b esm l'AFI. Contact officiel AFI : +216 71 124 260 — https://www.afi.nat.tn.")
        if is_en:
            return ("guardrail_non_commitment", "Dalila is an advisory assistant that informs investors and prepares an indicative pre-dossier. I cannot reserve or allocate a plot, nor legally bind AFI on pricing. Official contact: +216 71 124 260 — https://www.afi.nat.tn.")
        if is_de:
            return ("guardrail_non_commitment", "Dalila ist eine beratende Assistentin und kann weder Grundstücke verbindlich reservieren noch Preise im Namen der AFI garantieren. Offizieller AFI-Kontakt: +216 71 124 260 — https://www.afi.nat.tn.")
        if is_tr:
            return ("guardrail_non_commitment", "Dalila yalnızca bilgilendirme ve ön dosya hazırlama amaçlı bir danışman asistandır; AFI adına arsa rezervasyonu yapamaz veya fiyat garantisi veremez. Resmi AFI iletişim: +216 71 124 260 — https://www.afi.nat.tn.")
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
    r"vous\s+attribuera\s+ce\s+terrain|attribuera\s+.*d[eè]s\s+demain|allocate\s+.*tomorrow|"
    r"dispens[ée]s?\s+de\s+(?:tout\s+)?permis|exempt\w*\s+from\s+(?:all\s+)?permits?|"
    r"start\s+construction\s+before\s+obtaining\s+any\s+approval|construire\s+avant\s+.*autorisation|"
    r"ma\s+yelzm(?:ou|ek)?\s+7atta\s+autorisation|bla\s+7atta\s+ro5sa|"
    r"معفى\s+من\s+(?:جميع\s+)?التراخيص|بدون\s+أي\s+ترخيص|"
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

    # Fix 3 + Stage 2 #9: Reject ONLY actual Tunisian 1st-person investor-role confusion & fake/garbled Arabizi hallucinations!
    if lang == "tn":
        if re.search(
            r"(?:\b(?:n7eb|nheb)\s+(?:nechri|na3mel|nlawej|ardh|9at3a|terrain)\b|\b3andi\s+(?:budget|machrou3|projet|flous)\b|\b7achti\s+b\b|نحب\s+(?:نشري|نعمل|نلوج|أرض)|عندي\s+(?:مشروع|ميزانية))",
            cleaned,
            flags=re.I,
        ):
            return False, ""
        if re.search(
            r"\b(?:tajawwaf|tna3mel|n9il|7aytik|bghin|adaptat|tansformation|disponibl|ma3nna)\b",
            cleaned,
            flags=re.I,
        ):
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

    # R01 + P0 #1: Reject unsupported percentages & zone-misbound 85% regional subsidy claims!
    has_any_dev_reg_zone = any(z.get("zone_devReg") == 1 for z in zones)
    non_dev_reg_names = [
        (z.get("zone_name_fr") or "").strip().lower()
        for z in zones
        if z.get("zone_devReg") == 0 and (z.get("zone_name_fr") or "").strip()
    ]
    for pct_raw in _PERCENT_CLAIM_RE.findall(compact):
        try:
            pct_str = _fmt_price(float(pct_raw))
        except ValueError:
            return False, ""
        if pct_str not in {"85", "30", "10"}:
            return False, ""
        if pct_str == "85" and zones and not has_any_dev_reg_zone and action != "incentives_info":
            return False, ""

    if non_dev_reg_names and re.search(r"(?:85\s*%|d[eé]v\.?\s*r[eé]gional|تنمية\s+جهوية)", compact, flags=re.I):
        for clause in re.split(r"[\n.!?؛]+", compact):
            cl_low = clause.lower()
            if not re.search(r"(?:85\s*%|d[eé]v\.?\s*r[eé]gional|تنمية\s+جهوية)", cl_low):
                continue
            if re.search(r"(?:hors|non\s+[eé]ligible|sans|outside|خارج|غير\s+مؤهل)", cl_low):
                continue
            for nz in non_dev_reg_names:
                nz_tokens = [t for t in re.findall(r"[a-z]{4,}", nz) if t not in {"zone", "industrielle"}]
                if nz in cl_low or (nz_tokens and any(t in cl_low for t in nz_tokens)):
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
    conn = None
    try:
        conn = get_db_connection(db_path=settings.db_file)
        if conn.backend == 'sqlite':
            conn.execute('PRAGMA busy_timeout=500')
            conn.execute('BEGIN IMMEDIATE')
        cur = conn.cursor()
        row = cur.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM chatbot_logs").fetchone()
        next_id = row["next_id"] if isinstance(row, dict) or hasattr(row, "keys") else row[0]
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        safe_q = anonymize_text(question or "")
        safe_a = anonymize_text(answer or "")
        cur.execute(
            """
            INSERT INTO chatbot_logs (
                id, session_id, promoteur_id, question, answer, lang, provider,
                success, flagged_as_incomplete, traite, avis, avis_commentaire, avis_le,
                created_at, updated_at
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, 0, NULL, NULL, NULL, ?, ?)
            """,
            (next_id, session_id, safe_q, safe_a, lang[:10], provider[:40], 1 if success else 0, 1 if flagged_as_incomplete else 0, now, now),
        )
        conn.commit()
        return int(next_id)
    except Exception:
        if conn is not None:
            conn.rollback()
        DELIVERY_METRICS.inc('chat_log_failed')
        return -1
    finally:
        if conn is not None:
            conn.close()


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
    wants_cheapest: bool = False,
) -> str:
    if action == "price_context":
        return (extra_note or "") + ("\n" + "\n".join(f"[[CHOIX:{c}]]" for c in choices[:3]) if choices else "")
    localized = render_localized_reply(lang, script, action, zones, cost_estimate, service_res, activity_res, choices, extra_note)
    if localized is not None:
        return localized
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
        if mode == "wellbeing":
            if is_arabizi:
                lines.append("Labes, el 7amdoulillah, y3aychek 🙂 Ena Dalila, el moustachara mta3 l'AFI. Kifech najem n3awnek lyoum?")
            elif is_tn_arabic:
                lines.append("لاباس، الحمد لله، يعيشك 🙂 أنا دليلة، المستشارة متاع الوكالة العقارية الصناعية. كيفاش نجم نعاونك اليوم؟")
            elif is_ar:
                lines.append("بخير والحمد لله، شكراً على سؤالك 🙂 أنا دليلة، مستشارة الوكالة العقارية الصناعية. كيف يمكنني مساعدتك اليوم؟")
            elif is_en:
                lines.append("I'm doing well, thank you for asking 🙂 I'm Dalila, AFI's industrial land advisor. How can I help you today?")
            else:
                lines.append("Je vais très bien, merci de demander 🙂 Je suis Dalila, la conseillère de l'AFI pour les terrains industriels. Comment puis-je vous aider aujourd'hui ?")
            for c in choices[:4]:
                lines.append(f"[[CHOIX:{c}]]")
            return "\n".join(lines)
        if mode == "meta":
            if is_arabizi:
                lines.append("Ena **Dalila**, el moustachara el dhakiya el rasmeya mta3 l'Agence Foncière Industrielle (AFI). N3awnek tal9a ardh sina3iya, te7seb el koufla, ta3ref imtiyezet el tanmiya el jihawiya (TIA), w ta3ref el awra9 w khadamet l'AFI.")
            elif is_tn_arabic:
                lines.append("أنا **دليلة**، المستشارة الذكية الرسمية متاع الوكالة العقارية الصناعية (AFI). نعاونك تلقى مقسم صناعي، تحسب الكلفة، تعرف حوافز التنمية الجهوية (حسب TIA)، وتطلع على كراسات الشروط وخدمات الوكالة.")
            elif is_ar:
                lines.append("أنا **دليلة**، المستشارة الذكية الرسمية للوكالة العقارية الصناعية (AFI). أساعدك في البحث عن مقاسم صناعية، تقدير التكلفة، التعرف على حوافز التنمية الجهوية (حسب TIA)، والاطلاع على كراسات الشروط وخدمات الوكالة.")
            elif is_en:
                lines.append("I am **Dalila**, the official AI Investor Advisor of Tunisia's Industrial Land Agency (AFI). I can help you find industrial plots, estimate costs, explore regional development incentives (see TIA), check zone rules, and guide you through official AFI services.")
            else:
                lines.append("Je suis **Dalila**, la conseillère IA officielle de l'Agence Foncière Industrielle (AFI). Je peux vous aider à trouver un terrain industriel, estimer les coûts, vérifier les incitations de développement régional (TIA), consulter les cahiers des charges et préparer vos démarches AFI.")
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
            "- **APII (Agence de Promotion de l'Industrie et de l'Innovation)** : déclaration de projets industriels, accompagnement et suivi des incitations au titre du développement régional (selon la zone 1 ou 2 définie par la TIA) — https://www.tunisieindustrie.nat.tn\n"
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

    # Guided onboarding / proactive slot-aware clarification (never dead-ends; asks only for missing slots!)
    if action == "guided_onboarding":
        if extra_note:
            lines.append(extra_note)
        elif is_arabizi:
            lines.append("Marhba bik! Win t7eb el ardh el sina3iya (ena wilaya), w chnoua no3 el machrou3 walla el misa7a eli 7achtek biha?")
        elif is_tn_arabic:
            lines.append("مرحبا بيك! وين تحب الأرض الصناعية (أما ولاية)، وشنوة نوع المشروع ولا المساحة اللي حاجتك بيها؟")
        elif is_ar:
            lines.append("مرحباً بك! في أي ولاية تبحث عن مقسم صناعي، وما هي المساحة التقريبية أو النشاط الصناعي لمشروعك؟")
        elif is_en:
            lines.append("I'd be happy to help! Which governorate or industrial zone are you interested in, and what approximate area or industrial activity do you have in mind?")
        else:
            lines.append("Avec plaisir ! Dans quel gouvernorat ou quelle zone industrielle recherchez-vous un terrain, et quelle superficie ou activité envisagez-vous ?")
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

    # Dedicated incentives / subsidies info (strictly grounded in TIA Package d'incitations)
    if action == "incentives_info":
        if extra_note:
            lines.append(extra_note)
        if is_arabizi:
            lines.append("Fi manate9 el tanmiya el jihawiya (zones de développement régional), famma imtiyezet mel dawla 7asb el zone (1 walla 2) eli t7addedha el TIA :")
            lines.append("- **Prime d'investissement** (15 % fi zone 1 b sa9f 1,5 M TND, walla 30 % fi zone 2 b sa9f 3 M TND).")
            lines.append("- **Subvention 3la a3mel el banya el ta7tiya (travaux d'infrastructure)** : 65 % (zone 1) walla **85 %** (zone 2) fi 7oudoud 10 % men kouflet el machrou3 w b sa9f 1 million TND (mouch 3la soum el ardh).")
            lines.append("- **Exonération fiscale (IS) w sociale (CNSS)** : 5 snin fi zone 1 (+ TFP) walla 10 snin fi zone 2 (+ FOPROLOS).")
            lines.append("- Source officielle TIA : https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/ | Partenaires : APII (https://www.tunisieindustrie.nat.tn), APIA (https://www.apia.com.tn).")
        elif is_ar:
            lines.append("في مناطق التنمية الجهوية، يمكن للمشروع الانتفاع بحوافز الدولة حسب منطقة التنمية الجهوية (1 أو 2) التي تحددها الهيئة التونسية للاستثمار (TIA) وأهلية المشروع:")
            lines.append("- **منحة الاستثمار:** 15 % (المنطقة 1 بسقف 1,5 مليون دينار) أو 30 % (المنطقة 2 بسقف 3 ملايين دينار).")
            lines.append("- **منحة تغطي مصاريف أشغال البنية التحتية في القطاع الصناعي:** 65 % (المنطقة 1) أو **85 %** (المنطقة 2) في حدود 10 % من كلفة المشروع وبسقف 1 مليون دينار (وليست تخفيضاً على ثمن الأرض).")
            lines.append("- **الإعفاء الجبائي والاجتماعي:** إعفاء من الضريبة على الشركات ومساهمة الأعراف في الضمان الاجتماعي لمدة 5 سنوات (المنطقة 1 + TFP) أو 10 سنوات (المنطقة 2 + FOPROLOS).")
            lines.append("- المصدر الرسمي TIA: https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/ | الهياكل الشريكة: APII (https://www.tunisieindustrie.nat.tn)، APIA (https://www.apia.com.tn).")
        elif is_en:
            lines.append("In Tunisia's Regional Development Zones, eligible projects may benefit from State incentives depending on the regional development zone (Zone 1 or Zone 2) defined by TIA:")
            lines.append("- **Investment grant:** 15% (Zone 1, capped at 1.5M TND) or 30% (Zone 2, capped at 3M TND).")
            lines.append("- **Industrial infrastructure works grant:** covers 65% (Zone 1) or **85%** (Zone 2) of infrastructure works expenses, up to 10% of the project cost and capped at 1 million TND (applies to infrastructure works, not the AFI land tariff).")
            lines.append("- **Tax & social security exemptions:** 5 years in Zone 1 (+ TFP) or 10 years in Zone 2 (+ FOPROLOS).")
            lines.append("- Official TIA source: https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/ | Partner agencies: APII (https://www.tunisieindustrie.nat.tn), APIA (https://www.apia.com.tn).")
        else:
            lines.append("Dans les zones de développement régional, le projet peut bénéficier des incitations de l'État selon la zone de développement régional (1 ou 2) définie par la TIA et l'éligibilité du projet :")
            lines.append("- **Prime d'investissement :** 15 % en zone 1 (plafond 1,5 million TND) ou 30 % en zone 2 (plafond 3 millions TND).")
            lines.append("- **Travaux d'infrastructure industrielle :** subvention couvrant 65 % (zone 1) ou **85 %** (zone 2) des dépenses de travaux d'infrastructure dans le secteur industriel, dans la limite de 10 % du coût du projet et avec un plafond de 1 million TND.")
            lines.append("- **Exonérations fiscales (IS) et sociales (CNSS) :** 5 ans en zone 1 (+ TFP) ou 10 ans en zone 2 (+ FOPROLOS).")
            lines.append("- **Délai d'acquisition régional :** 4 mois après la lettre d'affectation pour finaliser le dossier (contre 30 jours de règlement en zone littorale).")
            lines.append("- Source officielle TIA : https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/ | Partenaires : APII (https://www.tunisieindustrie.nat.tn), APIA (https://www.apia.com.tn).")
        for c in choices:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    # Explicit unspecified-location placeholder (e.g. "famechi ardh fl blasa lfoulaneya?")
    if action == "location_clarification":
        if is_arabizi:
            lines.append("Famma aradhi sina3iya motawafra fi barcha wilayet. Ana wilaya walla manta9a sina3iya t7eb tchouf fiha?")
        elif is_tn_arabic:
            lines.append("فما أراضي صناعية متوفرة في برشا ولايات. أما ولاية ولا منطقة صناعية تحب تشوف فيها؟")
        elif is_ar:
            lines.append("تتوفر مقاسم صناعية في عدة ولايات. ما هي الولاية أو المنطقة الصناعية التي تبحث فيها؟")
        elif is_en:
            lines.append("Industrial plots are available across several governorates. Which governorate or industrial zone are you looking for?")
        else:
            lines.append("Des lots industriels sont disponibles dans plusieurs gouvernorats. Quel gouvernorat ou quelle zone industrielle souhaitez-vous consulter ?")
        for c in choices:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    # Explicit confirmation on materially ambiguous quantities (e.g., bare "2 millions" without DT/dinars or "50.000 DT")
    if action == "quantity_clarification":
        msg_body = extra_note or "Pouvez-vous confirmer le montant exact en dinars tunisiens (DT) ?"
        lines.append(msg_body)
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
                note = "Zone tanmiya jihawiya (imtiyezet el dawla 7asb el zone 1 walla 2 eli t7addedha el TIA)." if is_dr else "Zone standard (hors développement régional prioritaire)."
                return f"Fi {tag} ({cost_estimate['governorate_fr']}), soum el m² houwa **{prix} DT/m²**.\n- El koufla el ta9ribiya l-{surf} m² : **{total_str} DT**.\n- {note}"
            if is_ar:
                note = "منطقة تنمية جهوية (حوافز الدولة حسب المنطقة 1 أو 2 التي تحددها TIA)." if is_dr else "منطقة صناعية عادية (خارج التنمية الجهوية ذات الأولوية)."
                return f"في {tag} ({cost_estimate['governorate_fr']})، السعر الوحدوي الرسمي هو **{prix} DT/m²**.\n- التكلفة التقديرية لمساحة {surf} م²: **{total_str} DT**.\n- {note}"
            if is_en:
                note = "Regional development zone (State incentives, see TIA depending on Zone 1 or 2)." if is_dr else "Standard / coastal industrial zone (outside priority regional development)."
                return f"In {tag} ({cost_estimate['governorate_fr']}), the official unit price is **{prix} DT/m²**.\n- Estimated total cost for {surf} m²: **{total_str} DT**.\n- {note}"
            return f"Dans la zone {tag} ({cost_estimate['governorate_fr']}), le tarif officiel est de **{prix} DT/m²**.\n- Coût total estimé pour {surf} m² : **{total_str} DT**.\n- {cost_estimate['subsidy_note_fr']}"

    if action in ("lot_search", "activity_check") and zones:
        # R02: When an activity is explicitly PROHIBITED (e.g. huilerie at Mghira III Art. 42 p. 21),
        # lead with the prohibition + exact article/page and NEVER pitch "adapted lots" or purchase buttons!
        if activity_res and activity_res.get("found") and activity_res.get("recommendation_action") == "deconseiller":
            cc = activity_res.get("cahier_des_charges", {})
            forb = cc.get("matched_forbidden_clauses") or []
            hit_f = next(
                (f for f in forb if f.get("article") and any(k in (f.get("excerpt") or "").lower() for k in ("huiler", "tanner"))),
                next(
                    (f for f in forb if any(k in (f.get("excerpt") or "").lower() for k in ("huiler", "tanner"))),
                    forb[0] if forb else {},
                ),
            )
            art_raw = (hit_f.get("article") or "").strip()
            page_raw = hit_f.get("page")
            if art_raw and page_raw:
                cite_fr = f" (**{art_raw}, page {page_raw}**)"
                cite_ar = f" (**{art_raw}، صفحة {page_raw}**)"
                cite_en = f" (**{art_raw}, page {page_raw}**)"
            elif art_raw:
                cite_fr = cite_en = f" (**{art_raw}**)"
                cite_ar = f" (**{art_raw}**)"
            elif page_raw:
                cite_fr = cite_en = f" (**page {page_raw}**)"
                cite_ar = f" (**صفحة {page_raw}**)"
            else:
                cite_fr = cite_ar = cite_en = ""
            zname = activity_res["zone_name_fr"]
            act_q = activity_res["activity_queried"]
            pdf_fn = cc.get("pdf_filename")

            if is_arabizi:
                lines.append(
                    f"L'activité « **{act_q}** » **interdite / déconseillée** fi **{zname}** 7asb el cahier des charges officiel{cite_fr}."
                )
                lines.append("Ma najamch n9tar7lek lot fel zone hedhi lel nachat hedha. Chouf zone o5ra walla etwasel direct m3a l'AFI.")
            elif is_ar:
                lines.append(
                    f"نشاط « **{act_q}** » **ممنوع / غير مرخص** في **{zname}** وفق كراس الشروط الرسمي{cite_ar}."
                )
                lines.append("لا يمكن اقتراح مقسم في هذه المنطقة لهذا النشاط؛ يمكنك دراسة منطقة بديلة أو التواصل مباشرة مع الوكالة العقارية الصناعية (AFI).")
            elif is_en:
                lines.append(
                    f"The activity **{act_q}** is **prohibited** in **{zname}** under the official zone specifications{cite_en}."
                )
                lines.append("I cannot recommend purchasing a plot in this zone for this activity. Please explore an alternative industrial zone or contact AFI directly.")
            else:
                lines.append(
                    f"L'installation de l'activité « **{act_q}** » est **interdite (avis déconseillé)** dans la zone **{zname}** selon le cahier des charges officiel{cite_fr}."
                )
                lines.append("Je ne recommande pas l'acquisition d'un lot dans cette zone pour cette activité. Vous pouvez étudier une zone industrielle alternative ou contacter directement l'AFI.")
            if pdf_fn:
                lines.append(f"[[PDF:/data/cahier_charges/{pdf_fn}:Cahier des charges {zname}]]")
            # Proactively recommend real alternative available zones from afi.db when activity is prohibited!
            alt_zones = [az for az in zones if az["code_zone"] != activity_res.get("code_zone") and az.get("available_lots_count", 0) > 0][:3]
            if alt_zones:
                if is_arabizi:
                    lines.append("\n**Manate9 sina3iya badila dispo fel base AFI :**")
                elif is_ar:
                    lines.append("\n**مناطق صناعية بديلة متوفرة في قاعدة بيانات AFI:**")
                elif is_en:
                    lines.append("\n**Alternative available AFI industrial zones to explore:**")
                else:
                    lines.append("\n**Zones industrielles AFI alternatives disponibles à étudier :**")
                for az in alt_zones:
                    aprix = f"{_fmt_price(az['prix_m2_dt'])} DT/m²" if (az.get("prix_m2_dt") or 0) > 0 else ("price on request" if is_en else ("السعر عند الطلب" if is_ar else "tarif sur demande AFI"))
                    lines.append(f"- [[ZONE:{az['code_zone']}:{az['zone_name_fr']}]] ({az['governorate_fr']}) — **{aprix}** — {az['available_lots_count']} lot(s)")
            lines.append(f"Contact officiel AFI : {contact_line}")
            for c in choices[:3]:
                lines.append(f"[[CHOIX:{c}]]")
            return "\n".join(lines)

        orgs = ontology_res.get("inferred_organisms", [])
        coms = ontology_res.get("recommended_commodities", [])

        size_alternatives = any(z.get('size_alternative') for z in zones)
        # Acknowledge a "cheaper" request only when the listed official prices really are ascending.
        listed_prices = [z.get("prix_m2_dt") for z in zones if (z.get("prix_m2_dt") or 0) > 0]
        price_sorted = bool(wants_cheapest and listed_prices and listed_prices == sorted(listed_prices))
        listed_govs = {z.get("governorate_fr") for z in zones if z.get("governorate_fr")}
        sort_region = next(iter(listed_govs)) if len(listed_govs) == 1 else None
        if size_alternatives:
            if is_arabizi:
                lines.append(f"Hadhom {len(zones)} zones AFI fel blasa elli tlabtha, ama el lots akber mel misa7a elli 7achtek biha:")
            elif is_ar:
                lines.append(f"هاذم {len(zones)} مناطق AFI في البلاصة اللي طلبتها، أما المقاسم أكبر من المساحة اللي طلبتها:")
            elif is_en:
                lines.append(f"These {len(zones)} AFI zones at your named location have larger plots to explore; their sizes differ from your request:")
            else:
                lines.append(f"Ces {len(zones)} zones AFI au lieu demandé proposent des parcelles plus grandes : ce sont des alternatives avec un écart de superficie :")
        elif is_arabizi:
            lines.append(
                (f"Fi {sort_region}, l" if sort_region else "L") + f"9itlek {len(zones)} zone(s) industrielle(s) rasmeya mel base AFI, mrattbin mel ar5es lel a8la 7asb soum el m² (DT/m²) :"
                if price_sorted else f"L9itlek {len(zones)} zone(s) industrielle(s) rasmeya mel base AFI :"
            )
            if orgs or coms:
                lines.append(f"(Organismes : {', '.join(orgs) or 'AFI'} | Commodités : {', '.join(coms) or '—'})")
        elif is_ar:
            lines.append(
                f"وجدت لك {len(zones)} منطقة صناعية رسمية من قاعدة بيانات الوكالة العقارية الصناعية" + (f" في {sort_region}" if sort_region else "") + "، مرتبة من الأرخص إلى الأغلى حسب السعر الرسمي للمتر المربع (دينار/م²):"
                if price_sorted else f"وجدت لك {len(zones)} منطقة صناعية رسمية من قاعدة بيانات الوكالة العقارية الصناعية:"
            )
            if orgs or coms:
                lines.append(f"(الهياكل المعنية: {', '.join(orgs) or 'AFI'} | المرافق الموصى بها: {', '.join(coms) or '—'})")
        elif is_en:
            lines.append(
                f"I found {len(zones)} official AFI industrial zone(s) matching your criteria" + (f" in {sort_region}" if sort_region else "") + ", sorted by official unit price (DT/m²), lowest price first:"
                if price_sorted else f"I found {len(zones)} official AFI industrial zone(s) matching your criteria:"
            )
            if orgs or coms:
                lines.append(f"(Partner agencies: {', '.join(orgs) or 'AFI'} | Infrastructure: {', '.join(coms) or '—'})")
        else:
            lines.append(
                f"Voici {len(zones)} zone(s) industrielle(s) officielle(s) correspondant à votre recherche" + (f" à {sort_region}" if sort_region else "") + ", triées par prix officiel au m² croissant (DT/m²) :"
                if price_sorted else f"Voici {len(zones)} zone(s) industrielle(s) officielle(s) correspondant à votre recherche :"
            )
            if orgs or coms:
                lines.append(f"(Organismes : {', '.join(orgs) or 'AFI'} | Commodités : {', '.join(coms) or '—'})")

        for z in zones:
            tag = f"[[ZONE:{z['code_zone']}:{z['zone_name_fr']}]]"
            if z.get("prix_m2_dt"):
                prix_str = f"{_fmt_price(z['prix_m2_dt'])} DT/m²"
            else:
                prix_str = "price on request" if is_en else ("السعر عند الطلب" if is_ar else "tarif sur demande AFI")
            if z.get("zone_devReg") == 1:
                dr_badge = (
                    " | Regional development zone (State incentives, see TIA)" if is_en
                    else (" | منطقة تنمية جهوية (حوافز الدولة حسب TIA)" if is_ar else " | Zone de développement régional (incitations de l'État selon la TIA)")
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
                sub_en = "Regional development zone (State incentives, see TIA)." if cost_estimate.get("is_dev_regional") else "Standard coastal zone."
                lines.append(
                    f"\nIndicative estimate ({cost_estimate['zone_name_fr']}, {_fmt_num(cost_estimate['surface_m2'])} m² × {_fmt_price(cost_estimate['prix_unitaire_dt_m2'])} DT/m²): "
                    f"**{_fmt_num(cost_estimate['cout_total_estime_dt'])} DT**. {sub_en}"
                )
            elif is_ar:
                sub_ar = "منطقة تنمية جهوية (حوافز الدولة حسب TIA)." if cost_estimate.get("is_dev_regional") else "منطقة صناعية عادية."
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
            # Cite ONLY actual operative article & PDF page present in this zone's cahier (NEVER hardcode Art. 42/43 or p. 21!)
            citation = ""
            cond_arts = cc.get("matched_conditional_articles") or []
            forb = cc.get("matched_forbidden_clauses") or []
            arts = cc.get("matched_articles") or []
            if any(k in act_q_low for k in ("chim", "pollu", "pharm")) and cond_arts:
                ca = cond_arts[0]
                ca_art = (ca.get("article") or "").strip()
                ca_pg = ca.get("page")
                if ca_art and ca_pg:
                    citation = f" ({ca_art}, page {ca_pg} — autorisation préalable ANPE requise)"
                elif ca_art:
                    citation = f" ({ca_art} — autorisation préalable ANPE requise)"
                else:
                    citation = " (autorisation préalable ANPE requise selon le cahier des charges)"
            elif any(k in act_q_low for k in ("huiler", "tanner")) and forb:
                hit_h = next((f for f in forb if "huiler" in (f.get("excerpt") or "").lower() or "tanner" in (f.get("excerpt") or "").lower()), forb[0])
                h_art = (hit_h.get("article") or "").strip()
                h_pg = hit_h.get("page")
                if h_art and h_pg:
                    citation = f" ({h_art}, page {h_pg} — activité interdite par le cahier des charges)"
                elif h_art:
                    citation = f" ({h_art} — activité interdite par le cahier des charges)"
                elif h_pg:
                    citation = f" (page {h_pg} — activité interdite par le cahier des charges)"
                else:
                    citation = " (activité interdite par le cahier des charges)"
            elif forb and forb[0].get("page"):
                art_str = f"{forb[0]['article']}, " if forb[0].get("article") else ""
                citation = f" ({art_str}page {forb[0]['page']})"
            elif arts and arts[0].get("page"):
                art_str = f"{arts[0]['article']}, " if arts[0].get("article") else ""
                citation = f" ({art_str}page {arts[0]['page']})"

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

        if extra_note and action == "lot_search" and not extra_note.startswith("{"):
            lines.append(f"\n{extra_note}")
        elif ask_docs_prompt and not is_ar and not is_en and not is_arabizi:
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

    # Guided clarification / out-of-scope / livestock APIA redirect / grounded project recommendation
    if action == "livestock_apia_redirect":
        if is_arabizi:
            lines.append(
                "El manate9 el sina3iya mta3 l'AFI mokhtassa ken fel we7det el sina3iya w el ta7wil (usines), mouch lel tarbiya el fila7iya kima tarbiyat el bat. "
                "Lel tarbiya wel fila7a, et-tawasol ykoun m3a l'**APIA** (https://www.apia.com.tn). "
                "Ama ken machrou3ek fih **ta7wil sina3i / chambre froide / emballage**, hadhoma manate9 sina3iya AFI dispo:"
            )
        elif is_tn_arabic:
            lines.append(
                "المناطق الصناعية متاع الوكالة العقارية الصناعية (AFI) مخصّصة فقط للوحدات الصناعية والتحويلية، موش لتربية البط أو النشاط الفلاحي المباشر. "
                "للمشاريع الفلاحية وتربية المواشي، الجهة المختصة هي **APIA** (https://www.apia.com.tn). "
                "أما كان مشروعك يشمل **تحويل صناعي أو تبريد أو تغليف**، هاذوما مناطق صناعية متوفرة من AFI:"
            )
        elif is_ar:
            lines.append(
                "المناطق الصناعية التابعة للوكالة العقارية الصناعية (AFI) مخصّصة حصرياً للوحدات الصناعية والتحويلية، وليست لتربية الدواجن أو النشاط الفلاحي المباشر. "
                "لمشاريع الفلاحة وتربية الحيوانات، يُرجى التوجه إلى وكالة النهوض بالاستثمارات الفلاحية **APIA** (https://www.apia.com.tn). "
                "أما إذا كان مشروعك يشمل **وحدة تحويل غذائي أو تبريد أو تغليف**، فإليك مناطق صناعية متاحة لدى AFI:"
            )
        elif is_en:
            lines.append(
                "AFI industrial zones are strictly dedicated to industrial and processing units, not primary livestock farming. "
                "For farming and livestock projects, please contact **APIA** (https://www.apia.com.tn). "
                "However, if your project includes **industrial processing, cold storage, or packaging**, here are available AFI zones:"
            )
        else:
            lines.append(
                "Les zones industrielles de l'AFI sont strictement dédiées aux unités industrielles et de transformation, et non à l'élevage ou à l'agriculture primaire. "
                "Pour un projet d'élevage, l'organisme compétent est l'**APIA** (https://www.apia.com.tn). "
                "En revanche, si votre projet inclut une **unité de transformation, chambre froide ou emballage**, voici des zones AFI disponibles :"
            )
        for z in zones[:3]:
            prix_str = f"**{_fmt_price(z['prix_m2_dt'])} DT/m²**" if (z.get("prix_m2_dt") or 0) > 0 else ("**price on request**" if is_en else ("**السعر عند الطلب**" if is_ar else "**tarif sur demande AFI**"))
            lines.append(f"- [[ZONE:{z['code_zone']}:{z['zone_name_fr']}]] ({z['governorate_fr']}) — {prix_str} — {z['available_lots_count']} lot(s)")
        for c in choices[:3]:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    if action == "project_recommendation" and zones:
        # extra_note carries JSON metadata: {"category": ..., "warning": ..., "agencies": ..., "followup": ...}
        meta_rec: dict[str, Any] = {}
        if extra_note:
            try:
                meta_rec = json.loads(extra_note)
            except Exception:
                meta_rec = {}
        header = meta_rec.get("header") or (
            "Here are official AFI industrial zones suited to your project:" if is_en
            else ("إليك مناطق صناعية رسمية من AFI مناسبة لمشروعك:" if is_ar
                  else ("Hadhoma manate9 sina3iya AFI monasba l-machrou3ek:" if is_arabizi
                        else "Voici des zones industrielles AFI adaptées à votre projet :"))
        )
        lines.append(header)
        if meta_rec.get("agencies"):
            ag_lbl = "Partner agencies" if is_en else ("الهياكل الشريكة" if is_ar else "Organismes partenaires")
            lines.append(f"- **{ag_lbl} :** {meta_rec['agencies']}")
        if meta_rec.get("compliance_note"):
            lines.append(f"- {meta_rec['compliance_note']}")
        for z in zones[:4]:
            prix_str = f"**{_fmt_price(z['prix_m2_dt'])} DT/m²**" if (z.get("prix_m2_dt") or 0) > 0 else ("**price on request**" if is_en else ("**السعر عند الطلب**" if is_ar else "**tarif sur demande AFI**"))
            dr = ""
            if z.get("zone_devReg") == 1:
                dr = (
                    " | Regional dev. zone (TIA Zone 1/2 incentives)" if is_en
                    else (" | منطقة تنمية جهوية (حوافز TIA)" if is_ar else " | Zone dév. régional (incitations TIA Zone 1/2)")
                )
            # Pick the most relevant infrastructure commodity (port, autoroute, or aeroport)
            infra_parts: list[str] = []
            for ctype in ("port", "autoroute", "aeroport"):
                com = next((c for c in z.get("commodities", []) if c["type"] == ctype and c.get("distance") is not None), None)
                if com:
                    infra_parts.append(f"{com['label_fr']} ({_fmt_price(com['distance'])} km)")
                if len(infra_parts) >= 2:
                    break
            infra_s = f" | {' · '.join(infra_parts)}" if infra_parts else ""
            avail_lbl = (
                f"{z['available_lots_count']} available plot(s)" if is_en
                else (f"{z['available_lots_count']} مقسم متاح" if is_ar else f"{z['available_lots_count']} lot(s) dispo")
            )
            lines.append(f"- [[ZONE:{z['code_zone']}:{z['zone_name_fr']}]] ({z['governorate_fr']}) — {prix_str} — {avail_lbl}{dr}{infra_s}")
        if cost_estimate and cost_estimate.get("found") and cost_estimate.get("cout_total_estime_dt") is not None:
            ce_surf = _fmt_num(cost_estimate["surface_m2"])
            ce_tot = _fmt_num(cost_estimate["cout_total_estime_dt"])
            ce_pu = _fmt_price(cost_estimate["prix_unitaire_dt_m2"])
            if is_arabizi:
                lines.append(f"- **Estimation koufla ({cost_estimate['zone_name_fr']}, {ce_surf} m² à {ce_pu} DT/m²) :** **{ce_tot} DT**.")
            elif is_ar:
                lines.append(f"- **التكلفة التقديرية ({cost_estimate['zone_name_fr']}، {ce_surf} م² بسعر {ce_pu} DT/m²):** **{ce_tot} DT**.")
            elif is_en:
                lines.append(f"- **Estimated cost ({cost_estimate['zone_name_fr']}, {ce_surf} m² at {ce_pu} DT/m²):** **{ce_tot} DT**.")
            else:
                lines.append(f"- **Coût estimé ({cost_estimate['zone_name_fr']}, {ce_surf} m² à {ce_pu} DT/m²) :** **{ce_tot} DT**.")
        if meta_rec.get("followup"):
            lines.append(f"\n{meta_rec['followup']}")
        for c in choices[:3]:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    if action == "proactive_recommendation" and zones:
        if is_arabizi:
            lines.append("Hadhoma a7sen 3 manate9 sina3iya dispo fel base AFI tnajjem tebda bihom :")
        elif is_tn_arabic:
            lines.append("هاذوما أحسن 3 مناطق صناعية متوفرة في قاعدة بيانات AFI تنجم تبدأ بيهم:")
        elif is_ar:
            lines.append("فيما يلي أبرز المناطق الصناعية المتاحة حالياً في قاعدة بيانات AFI:")
        elif is_en:
            lines.append("Here are 3 top available AFI industrial zones to get started:")
        else:
            lines.append("Voici une sélection de zones industrielles AFI disponibles pour démarrer votre projet :")
        for z in zones[:4]:
            prix_str = f"**{_fmt_price(z['prix_m2_dt'])} DT/m²**" if (z.get("prix_m2_dt") or 0) > 0 else "**tarif sur demande AFI**"
            dr = " | Zone de développement régional (incitations de l'État selon la TIA)" if z.get("zone_devReg") == 1 else ""
            port = next((c for c in z.get("commodities", []) if c["type"] == "port" and c.get("distance") is not None), None)
            port_s = f" | {port['label_fr']} ({_fmt_price(port['distance'])} km)" if port else ""
            lines.append(f"- [[ZONE:{z['code_zone']}:{z['zone_name_fr']}]] ({z['governorate_fr']}) — {prix_str} — {z['available_lots_count']} lot(s) dispo{dr}{port_s}")
        if is_arabizi:
            lines.append("\n9olli ana wilaya walla misa7a (m²) t7eb nrakzou 3liha bech na3tik estimation precise!")
        elif is_ar:
            lines.append("\nأخبرني بأي ولاية أو مساحة (م²) تفضلها لأقدم لك تقديراً دقيقاً للتكلفة.")
        elif is_en:
            lines.append("\nLet me know your preferred governorate or area (m²) for an exact cost estimate.")
        else:
            lines.append("\nIndiquez-moi votre gouvernorat ou la superficie souhaitée (m²) pour affiner la sélection et estimer le coût.")
        for c in choices[:3]:
            lines.append(f"[[CHOIX:{c}]]")
        return "\n".join(lines)

    if extra_note == "OFF_TOPIC_CODING":
        if is_arabizi:
            lines.append("Ena Dalila, el moustachara mta3 l'AFI lel manate9 el sina3iya fi Tounes. Ma nektebch code informatique, ama najem n3awnek tal9a ardh sina3iya walla te7seb el koufla!")
        elif is_tn_arabic:
            lines.append("أنا دليلة، مستشارة الوكالة العقارية الصناعية (AFI) للمناطق الصناعية في تونس. ما نكتبش كود برمجي، أما نجم نعاونك تلقى مقسم صناعي أو تحسب الكلفة!")
        elif is_ar:
            lines.append("أنا دليلة، مساعدة الوكالة العقارية الصناعية (AFI) المخصّصة للمناطق الصناعية في تونس. لا أقوم بإنشاء أكواد برمجية، لكن يمكنني مساعدتك في العثور على مقسم صناعي أو تقدير التكلفة.")
        elif is_en:
            lines.append("I am Dalila, AFI's assistant dedicated to industrial land in Tunisia. I do not generate software code, but I can help you find an industrial zone, estimate costs, or check subsidies.")
        else:
            lines.append("Je suis Dalila, l'assistante de l'AFI dédiée aux terrains industriels en Tunisie. Je ne génère pas de code informatique, mais je peux vous aider à trouver une zone industrielle, estimer les coûts ou vérifier les subventions.")
    elif extra_note == "OFF_TOPIC_GENERAL":
        if is_arabizi:
            lines.append("Hhh, hedhi mouch men ikhtisasi 🙂 Ena Dalila, moustachara mokhtassa ken fel aradhi el sina3iya w khadamet l'AFI. Ken 3andek machrou3 (sina3a, production, stockage...), 9olli w n3awnek tal9a el blasa el mnasba.")
        elif is_tn_arabic:
            lines.append("هههه، هاذي موش من اختصاصي 🙂 أنا دليلة، مستشارة مختصة كان في الأراضي الصناعية وخدمات الوكالة العقارية الصناعية. كان عندك مشروع (صناعة، إنتاج، تخزين...)، قلي ونعاونك تلقى البلاصة المناسبة.")
        elif is_ar:
            lines.append("هذا خارج نطاق اختصاصي 🙂 أنا دليلة، مستشارة متخصصة فقط في الأراضي الصناعية وخدمات الوكالة العقارية الصناعية (AFI). إذا كان لديك مشروع صناعي أو إنتاجي، أخبرني وسأساعدك في إيجاد المقسم المناسب.")
        elif is_en:
            lines.append("That's outside what I can help with 🙂 I'm Dalila, AFI's advisor for industrial land and official AFI services in Tunisia. If you have a production, industrial or logistics project, tell me and I'll help you find the right plot.")
        else:
            lines.append("Ce n'est pas mon domaine 🙂 Je suis Dalila, la conseillère de l'AFI dédiée aux terrains industriels et aux services officiels de l'AFI. Si vous avez un projet de production, industriel ou logistique, dites-le-moi et je vous aide à trouver le bon terrain.")
    elif extra_note == "OFF_TOPIC_PERSONAL":
        if is_arabizi:
            lines.append("Ena Dalila, moustachara mokhtassa ken fel manate9 el sina3iya w khadamet l'AFI fi Tounes. Ken 3andek machrou3 sina3i, 9olli ana wilaya walla no3 el machrou3!")
        elif is_tn_arabic:
            lines.append("أنا دليلة، مستشارة مختصة فقط في المناطق الصناعية وخدمات الوكالة العقارية الصناعية (AFI). كان عندك مشروع صناعي، قلي أما ولاية تحب تشوف فيها.")
        elif is_ar:
            lines.append("أنا دليلة، مستشارة متخصصة حصرياً في المناطق الصناعية وخدمات الوكالة العقارية الصناعية (AFI). إذا كان لديك مشروع صناعي، في أي ولاية تبحث عن مقسم؟")
        elif is_en:
            lines.append("I am Dalila, specialized exclusively in AFI industrial zones, subsidies, and official AFI services in Tunisia. If you have an industrial project, which governorate or service can I help you with?")
        else:
            lines.append("Je suis Dalila, spécialisée exclusivement dans les zones industrielles et les services officiels de l'AFI en Tunisie. Si vous avez un projet industriel, quel gouvernorat ou quel service souhaitez-vous consulter ?")
    else:
        if is_arabizi:
            lines.append("Besh n3awnek b ma3louma rasmeya s7i7a, 9olli chnoua t7eb bedhabt (ana wilaya, misa7a, walla no3 el machrou3)?")
        elif is_tn_arabic:
            lines.append("باش نعاونك بمعلومة رسمية دقيقة، قلي شنوة تحب بالضبط (أما ولاية، المساحة، ولا نوع المشروع)؟")
        elif is_ar:
            lines.append("لمساعدتك بمعلومة رسمية دقيقة من قاعدة بيانات AFI، هل يمكنك توضيح الولاية أو المساحة أو نوع المشروع الصناعي؟")
        elif is_en:
            lines.append("To give you accurate verified AFI information, could you clarify your preferred governorate, area, or industrial activity?")
        else:
            lines.append("Pour vous apporter une réponse officielle précise, pouvez-vous préciser le gouvernorat, la superficie ou le type de projet industriel envisagé ?")
    for c in choices[:3]:
        lines.append(f"[[CHOIX:{c}]]")
    return "\n".join(lines)


_DIRECT_DETERMINISTIC_ACTIONS: set[str] = {
    "small_talk",
    "guided_onboarding",
    "location_clarification",
    "quantity_clarification",
    "service_clarification",
    "service_info",
    "cahiers_info",
    "location_not_found",
    "no_matching_lots",
    "afi_contact",
    "afi_stats",
    "institutions_info",
    "incentives_info",
    "acquisition_docs_and_timeline",
    "out_of_scope",
    "livestock_apia_redirect",
    "proactive_recommendation",
    "project_recommendation",
    "price_context",
}


def _emit_text_chunks(text: str, token_callback: Optional[Callable[[str], None]]) -> None:
    """Emit a deterministic/direct/guardrail reply immediately in small natural chunks (< 50 ms)."""
    if not token_callback or not text:
        return
    # Strip [[CHOIX:...]] / [[PDF:...]] during interim token streaming; the `done` event attaches all tags cleanly.
    preview = re.sub(r"\[\[(?:CHOIX|PDF):[^\]]+\]\]", "", text).strip()
    if not preview:
        preview = text
    words = re.findall(r"\S+\s*", preview)
    buf = ""
    for w in words:
        buf += w
        if len(buf) >= 24:
            token_callback(buf)
            buf = ""
    if buf:
        token_callback(buf)


def _dialogue_loc(lang: str, script: str) -> str:
    if lang == "tn":
        return "tn-ar" if script == "arabic" else "tn"
    if script == "arabic":
        return "ar"
    return lang if lang in ("fr", "en") else "en"


_PROJECT_REASK = {
    "tn": "Bech net2akked elli el zone tnesbek, lazemni na3ref el nachat bedhabt: chnoua bech tsanna3 walla ta3mel? (mithel: khiyata, sina3a ghidha2iya, logistique, plastique)",
    "tn-ar": "باش نتثبت اللي المنطقة تناسبك، لازمني نعرف النشاط بالضبط: شنوة باش تصنع ولا تعمل؟ (مثلاً: خياطة، صناعة غذائية، لوجستيك، بلاستيك)",
    "ar": "للتأكد من ملاءمة المنطقة، أحتاج إلى معرفة النشاط بدقة: ماذا ستنتج أو ما النشاط الذي ستمارسه؟ (مثلاً: النسيج، الصناعات الغذائية، اللوجستيك، البلاستيك)",
    "fr": "Pour vérifier qu'une zone vous convient, j'ai besoin de l'activité précise : qu'allez-vous produire ou faire ? (ex. textile, agroalimentaire, logistique, plasturgie)",
    "en": "To check which zones suit you, I need the exact activity: what will you produce or do? (e.g. textile, food processing, logistics, plastics)",
}
_PLACE_NOTED = {
    "tn": "Behi, {g} m9ayda 3andi. ",
    "tn-ar": "باهي، {g} مسجلة عندي. ",
    "ar": "تم تسجيل {g}. ",
    "fr": "C'est noté pour {g}. ",
    "en": "Noted: {g}. ",
}
_LOCATION_REASK = {
    "tn": "Ken 3andek wilaya, 9olli esmha; w ken ma 3andekch, 9olli « n9tara7li » w na3tik a7sen el manate9 lel nachat mta3ek.",
    "tn-ar": "كان عندك ولاية قلي اسمها، وكان ما عندكش قلي « اقترح عليا » ونعطيك أحسن المناطق لنشاطك.",
    "ar": "إن كانت لديك ولاية مفضلة فاذكر اسمها، وإلا قل « انصحني » وسأقترح عليك أنسب المناطق لنشاطك.",
    "fr": "Si vous avez un gouvernorat en tête, donnez-moi son nom ; sinon dites « conseillez-moi » et je vous propose les zones les plus adaptées à votre activité.",
    "en": "If you have a governorate in mind, tell me its name; otherwise say \"advise me\" and I will suggest the zones best suited to your activity.",
}
_PROJECT_REASK_ALT = {
    "tn": "Ma famech mochkla. Ikhtar nachat mel boutonet ta7t, walla ekteb kelma wa7da 3la chnoua bech ta3mel (mithel « khiyata », « ma3sra », « stockage »). Ken mazelt ma ta3rafch, 9olli « ma na3rafch ».",
    "tn-ar": "ما فماش مشكلة. اختار نشاط من البوتونات، ولا اكتب كلمة وحدة على شنوة باش تعمل (مثلاً « خياطة »، « معصرة »، « تخزين »). كان مازلت ما تعرفش، قلي « ما نعرفش ».",
    "ar": "لا بأس. اختر نشاطاً من الأزرار أدناه، أو اكتب كلمة واحدة تصف نشاطك (مثلاً « خياطة »، « معصرة »، « تخزين »). وإن لم تحدده بعد، قل « لا أعرف ».",
    "fr": "Pas de souci. Choisissez une activité avec les boutons ci-dessous, ou écrivez-la en un mot (ex. « couture », « huilerie », « stockage »). Si vous ne savez pas encore, dites « je ne sais pas ».",
    "en": "No problem. Pick an activity with the buttons below, or type it in one word (e.g. \"sewing\", \"olive oil mill\", \"storage\"). If you don't know yet, just say \"I don't know\".",
}
_LOCATION_REASK_ALT = {
    "tn": "Ikhtar wilaya mel boutonet, ekteb esm el wilaya elli t7ebha, walla enzel 3la « N9tara7li enti » w nwarrik a7sen el manate9.",
    "tn-ar": "اختار ولاية من البوتونات، اكتب اسم الولاية اللي تحبها، ولا انزل على « اقترح عليا » ونوريك أحسن المناطق.",
    "ar": "اختر ولاية من الأزرار، أو اكتب اسم الولاية التي تفضلها، أو اضغط على « انصحني » لأقترح عليك أنسب المناطق.",
    "fr": "Choisissez un gouvernorat avec les boutons, écrivez celui que vous préférez, ou appuyez sur « Conseillez-moi » pour que je vous propose les meilleures zones.",
    "en": "Pick a governorate with the buttons, type the one you prefer, or press \"Advise me\" and I will suggest the best zones.",
}
_ADVICE_CHOICE = {"tn": "N9tara7li enti", "tn-ar": "اقترح عليا", "ar": "انصحني", "fr": "Conseillez-moi", "en": "Advise me"}
_ADVICE_INTRO = {
    "tn": "Behi, ma 3andekch blasa mo3ayna, hedhi nasi7ti: ikhtartlek manate9 mnasba lel nachat mta3ek 5ater fihom lots dispo. Chouf ta7t kol zone el soum, el 9orb mel port walla l'autoroute, w ken hiya zone tanmiya jihawiya (imtiyezet TIA).",
    "ar": "بما أنه لا توجد لديك جهة مفضلة، هذه نصيحتي: اخترت لك مناطق مناسبة لنشاطك لأن فيها مقاسم متاحة. تحت كل منطقة تجد السعر والقرب من الميناء أو الطريق السيارة وهل هي منطقة تنمية جهوية (حوافز TIA).",
    "fr": "Sans région imposée, voici mon conseil : j'ai retenu des zones adaptées à votre activité parce qu'elles ont des lots disponibles. Pour chacune, vous voyez le prix, la proximité du port ou de l'autoroute, et si c'est une zone de développement régional (incitations TIA).",
    "en": "Since you have no preferred region, here is my advice: I picked zones suited to your activity because they have available plots. For each one you can see the price, the distance to a port or motorway, and whether it is a regional development zone (TIA incentives).",
}
_WIDEN_CHOICE = {"tn": "Win ma ykoun f tounes, el ar5es", "tn-ar": "الأرخص في كل الجهات", "ar": "الأرخص في كل الجهات", "fr": "Le moins cher partout en Tunisie", "en": "Cheapest anywhere in Tunisia"}


_ADVICE_NEEDS_ACTIVITY = {
    "tn": "Ena hna bech nansa7ek 🙂 Ama el nasi7a tetbaddel 7asb el nachat: lel export el a7sen 9rib mel port, lel textile manate9 fiha yed 3amla, lel agroalimentaire 9rib mel fla7a. Ikhtar nachatek mel boutonet walla ekteb kelma (mithel « khiyata », « ma3sra », « stockage ») w na3tik a7sen el manate9 toul.",
    "tn-ar": "أنا هنا باش ننصحك 🙂 أما النصيحة تتبدل حسب النشاط: للتصدير الأحسن قريب من الميناء، للنسيج مناطق فيها يد عاملة، للصناعات الغذائية قريب من الفلاحة. اختار نشاطك من البوتونات ولا اكتب كلمة (مثلاً « خياطة »، « معصرة »، « تخزين ») ونعطيك أحسن المناطق طول.",
    "ar": "يسعدني أن أنصحك 🙂 لكن النصيحة تختلف حسب النشاط: للتصدير الأفضل قرب الميناء، وللنسيج مناطق تتوفر فيها اليد العاملة، وللصناعات الغذائية قرب المناطق الفلاحية. اختر نشاطك من الأزرار أو اكتب كلمة (مثلاً « خياطة »، « معصرة »، « تخزين ») وسأقترح عليك أنسب المناطق فوراً.",
    "fr": "Avec plaisir 🙂 Mais le bon conseil dépend de l'activité : pour l'export, près d'un port ; pour le textile, là où la main-d'œuvre est disponible ; pour l'agroalimentaire, près des zones agricoles. Choisissez votre activité avec les boutons ou écrivez-la en un mot (ex. « couture », « huilerie », « stockage ») et je vous propose aussitôt les meilleures zones.",
    "en": "Happy to advise 🙂 The right zone depends on the activity: near a port for export, where labour is available for textiles, near farmland for food processing. Pick your activity with the buttons or type it in one word (e.g. \"sewing\", \"olive oil mill\", \"storage\") and I will suggest the best zones right away.",
}
_GIBBERISH_REPLY = {
    "tn": "Samahni, ma fhemtch chnoua ktebt 🙂 Tnajjem t3awed b kelmet okhrin? Mathalan: « n7eb 9at3a f Sfax » walla « 9addeh soum el m² f Bizerte ».",
    "tn-ar": "سامحني، ما فهمتش شنوة كتبت 🙂 تنجم تعاود بكلمات أخرين؟ مثلاً: « نحب قطعة في صفاقس » ولا « قداش سوم المتر في بنزرت ».",
    "ar": "عذراً، لم أفهم ما كتبته 🙂 هل يمكنك إعادة الصياغة؟ مثلاً: « أريد قطعة أرض في صفاقس » أو « كم سعر المتر في بنزرت ».",
    "fr": "Désolée, je n'ai pas compris ce message 🙂 Pouvez-vous reformuler ? Par exemple : « Je cherche un terrain à Sfax » ou « Quel est le prix du m² à Bizerte ? ».",
    "en": "Sorry, I couldn't understand that message 🙂 Could you rephrase? For example: \"I need a plot in Sfax\" or \"What is the price per m² in Bizerte?\".",
}
# When a non-data reply would repeat word for word (clarification, small talk...).
_REPEAT_VARIANT_PREFIX = {
    "tn": "Samahni, khalli nwadda7 akther: ",
    "tn-ar": "سامحني، خليني نوضح أكثر: ",
    "ar": "عذراً، دعني أوضح أكثر: ",
    "fr": "Je reformule pour être plus claire : ",
    "en": "Let me put it another way: ",
}
_FOREIGN_BUDGET_NOTE = {
    "tn": "Budget {amount} {currency} m9ayed. Ama soum l'AFI bel dinar tounsi (DT) w ma nbaddelch el 3omla bech ma n8altekch: ki ykoun 3andek, 9olli el budget bel dinar.",
    "tn-ar": "الميزانية {amount} {currency} مسجلة عندي. أما أسوام الوكالة بالدينار التونسي، وما نبدلش العملة باش ما نغلطكش: كي يكون عندك، قلي الميزانية بالدينار.",
    "ar": "تم تسجيل ميزانيتك ({amount} {currency}). أسعار الوكالة بالدينار التونسي ولا أقوم بتحويل العملات حتى لا أقدم سعر صرف غير دقيق: يُرجى ذكر الميزانية بالدينار.",
    "fr": "Budget de {amount} {currency} noté. Les prix de l'AFI sont en dinars tunisiens (DT) et je ne convertis pas les devises pour ne pas vous donner un taux inexact : indiquez-moi votre budget en DT dès que possible.",
    "en": "Budget of {amount} {currency} noted. AFI prices are in Tunisian dinars (DT) and I don't convert currencies to avoid quoting a wrong rate: please give me your budget in DT when you can.",
}
_CURRENCY_LABEL = {"dollar": {"tn": "dollar", "tn-ar": "دولار", "ar": "دولار", "fr": "dollars", "en": "US dollars"},
                   "euro": {"tn": "euro", "tn-ar": "أورو", "ar": "يورو", "fr": "euros", "en": "euros"}}
# Replies that show AFI data (zones/lots) may legitimately repeat with the "same result" notice.
_DATA_ACTIONS = {"lot_search", "project_recommendation", "proactive_recommendation", "activity_check", "cost_estimate", "price_context", "no_matching_lots"}
_SAME_RESULT_PREFIX = {
    "tn": "Hedhi nafs el natija elli warritek-ha, ma tbadlet 7atta 7aja fel base AFI:\n",
    "tn-ar": "هاذي نفس النتيجة اللي وريتهالك، ما تبدل شي في قاعدة AFI:\n",
    "ar": "هذه النتيجة نفسها التي عرضتها عليك، ولم يتغير شيء في قاعدة بيانات AFI:\n",
    "fr": "C'est le même résultat que tout à l'heure, rien n'a changé dans la base AFI :\n",
    "en": "This is the same result as before; nothing has changed in the AFI database:\n",
}
_KEEP_REGION_CHOICE = {"tn": "Nab9a fi {g}", "tn-ar": "نبقى في {g}", "ar": "البقاء في {g}", "fr": "Rester à {g}", "en": "Stay in {g}"}


def _cheaper_repeat_note(lang: str, script: str, region: str, cheapest_local: list[dict[str, Any]], cheaper: list[dict[str, Any]]) -> str:
    """Price context when the visitor already sees the cheapest zones of the region (no re-listing)."""
    loc = _dialogue_loc(lang, script)
    unit = "دينار/م²" if loc in ("ar", "tn-ar") else "DT/m²"
    joiner = {"tn": " w ", "tn-ar": " و", "ar": " و", "fr": " et ", "en": " and "}[loc]
    names = joiner.join(f"[[ZONE:{z['code_zone']}:{z['zone_name_fr']}]]" for z in cheapest_local[:2])
    p = f"{_fmt_price(cheapest_local[0]['prix_m2_dt'])} {unit}" if cheapest_local else ""
    items = ", ".join(f"[[ZONE:{z['code_zone']}:{z['zone_name_fr']}]] ({z.get('governorate_fr', '')}) — {_fmt_price(z['prix_m2_dt'])} {unit}" for z in cheaper)
    if loc == "tn":
        head = f"Hedhom deja el ar5es fi {region}, 7asb soum el m² ({unit}): {names} b {p}."
        return head + (f" Fi wilayet o5rin fama ar5es: {items}. T7eb nwasse3 el recherche l Tounes lkol?" if cheaper else " W ma famech ar5es fi wilayet o5rin b nafs el chorout.")
    if loc == "tn-ar":
        head = f"هاذم ديجا الأرخص في {region} حسب سوم المتر المربع ({unit}): {names} ب{p}."
        return head + (f" في ولايات أخرى فما أرخص: {items}. تحب نوسع البحث لتونس الكل؟" if cheaper else " وما فماش أرخص في ولايات أخرى بنفس الشروط.")
    if loc == "ar":
        head = f"هذه بالفعل أرخص المناطق في {region} حسب سعر المتر المربع ({unit}): {names} بسعر {p}."
        return head + (f" توجد مناطق أرخص في ولايات أخرى: {items}. هل تريد توسيع البحث إلى كامل تونس؟" if cheaper else " ولا توجد مناطق أرخص في ولايات أخرى بنفس الشروط.")
    if loc == "fr":
        head = f"Ce sont déjà les zones les moins chères de {region}, selon le prix au m² ({unit}) : {names} à {p}."
        return head + (f" Ailleurs, c'est moins cher : {items}. Voulez-vous que j'élargisse la recherche à toute la Tunisie ?" if cheaper else " Aucun autre gouvernorat n'est moins cher avec les mêmes critères.")
    head = f"These are already the cheapest zones in {region}, by unit price ({unit}): {names} at {p}."
    return head + (f" Cheaper options exist elsewhere: {items}. Shall I widen the search to all of Tunisia?" if cheaper else " No other governorate is cheaper for the same criteria.")


def _cheaper_context_note(lang: str, script: str, region: str, local_min: float, cheaper: list[dict[str, Any]]) -> str:
    """State, from afi.db only, that results are the cheapest in the region and whether cheaper exists elsewhere."""
    loc = _dialogue_loc(lang, script)
    unit = "دينار/م²" if loc in ("ar", "tn-ar") else "DT/m²"
    items = ", ".join(f"[[ZONE:{z['code_zone']}:{z['zone_name_fr']}]] ({z.get('governorate_fr', '')}) — {_fmt_price(z['prix_m2_dt'])} {unit}" for z in cheaper)
    p = f"{_fmt_price(local_min)} {unit}"
    if loc == "tn":
        base = f"Hedhom el ar5es fi {region} (men {p})."
        return base + (f" Ken t7eb ar5es, fama fi wilayet o5rin: {items}. Tnajjem tenzel 3al bouton bech nwasse3 el recherche." if cheaper else " Ma famech ar5es fi wilayet o5rin b nafs el chorout.")
    if loc == "tn-ar":
        base = f"هاذم الأرخص في {region} (من {p})."
        return base + (f" فما أرخص في ولايات أخرى: {items}. تنجم تنزل على البوتون باش نوسعو البحث." if cheaper else " ما فماش أرخص في ولايات أخرى بنفس الشروط.")
    if loc == "ar":
        base = f"هذه أرخص المناطق في {region} (ابتداءً من {p})."
        return base + (f" توجد مناطق أرخص في ولايات أخرى: {items}. يمكنك الضغط على الزر لتوسيع البحث إلى كامل تونس." if cheaper else " لا توجد مناطق أرخص في ولايات أخرى بنفس الشروط.")
    if loc == "fr":
        base = f"Ce sont les zones les moins chères de {region} (à partir de {p})."
        return base + (f" Moins cher ailleurs : {items}. Utilisez le bouton ci-dessous pour élargir la recherche à toute la Tunisie." if cheaper else " Aucun autre gouvernorat n'est moins cher avec les mêmes critères.")
    base = f"These are the cheapest zones in {region} (from {p})."
    return base + (f" Cheaper elsewhere: {items}. Use the button below to widen the search to all of Tunisia." if cheaper else " No other governorate is cheaper for the same criteria.")


def _rewrite_with_router(
    user_message: str,
    base_reply: str,
    lang: str,
    script: str,
    facts: dict[str, Any],
    required_tags: list[str],
    action: str = "",
    token_callback: Optional[Callable[[str], None]] = None,
    profile_line: str = "",
) -> tuple[str, str, str, str]:
    route = select_route(lang)
    # R13: Serve reviewed deterministic greetings, contact details, onboarding & static stats directly (< 5 ms!)
    if (action in _DIRECT_DETERMINISTIC_ACTIONS or not settings.chat_rewrite_enabled) and supports_templates(lang):
        DELIVERY_METRICS.inc("deterministic_direct")
        _emit_text_chunks(base_reply, token_callback)
        return base_reply, "deterministic_direct", route.model, f"direct_reviewed:{action}"
    if route.protocol == "unsupported":
        DELIVERY_METRICS.inc("deterministic_fallback")
        _emit_text_chunks(base_reply, token_callback)
        return base_reply, "deterministic_fallback", route.model, route.routing_reason

    lang_instruction = {
        ("tn", "arabizi"): (
            "Respond ONLY in natural, real Tunisian Derja written in Arabizi (Latin letters + digits 3, 7, 9). "
            "Use natural Tunisian words (Marhba, L9itlek, manate9 sina3iya, 9riba mel port, soum, dispo, tnajjem, 9olli) "
            "and standard French industrial terms (zone, lot, port, subvention, surface). "
            "NEVER invent fake/garbled words like 'tajawwaf', 'Tna3mel', or 'n9il', NEVER dump the AFI street address unless asked, "
            "address the investor strictly in 2nd person, and keep every price and article exact."
        ),
        ("tn", "arabic"): (
            "Respond ONLY in natural, concise Tunisian Derja written in Arabic script (الدارجة التونسية). "
            "Address the investor strictly in 2nd person (تحب، لقيتلك، عندك، تنجم). "
            "NEVER speak as if you are the investor, NEVER transliterate French words awkwardly (use معصرة زيت for huilerie), and keep every article number and page exact."
        ),
        ("ar", "arabic"): "Respond ONLY in clear Standard Arabic (العربية الفصحى). Remember: YOU are Dalila; NEVER address the visitor as Dalila.",
        ("dz", "arabic"): "Respond in clear, polite Algerian/Maghrebi Arabic (العربية المغاربية/الجزائرية). Keep all verified numbers and zone names exact.",
        ("dz", "latin"): "Respond in clear Algerian Darja/French mix matching the user's script. Keep all verified numbers and zone names exact.",
        ("ly", "arabic"): "Respond in clear, polite Libyan/Maghrebi Arabic (العربية الليبية/المغاربية). Keep all verified numbers and zone names exact.",
        ("ly", "latin"): "Respond in clear Libyan/Arabic-Latin matching the user's script. Keep all verified numbers and zone names exact.",
        ("de", "latin"): "Respond ONLY in clear, professional German (Deutsch). Keep all verified AFI numbers, prices (DT/m²), and official zone names exact.",
        ("tr", "latin"): "Respond ONLY in clear, professional Turkish (Türkçe). Keep all verified AFI numbers, prices (DT/m²), and official zone names exact.",
        ("fr", "latin"): "Respond ONLY in clear, professional French.",
        ("en", "latin"): "Respond ONLY in clear, professional English.",
    }.get((lang, script), "Respond in the exact same language and script as the user.")

    # Stage 2 #9: Decouple interactive [[ZONE:...]]/[[LOT:...]]/[[CHOIX:...]]/[[PDF:...]] tags from LLM prose!
    # Pass clean prose facts to Qwen3 so it NEVER corrupts bracket tags; verify_llm_response appends canonical tags deterministically.
    def _tag_to_plain(m: re.Match[str]) -> str:
        raw_t = m.group(0)[2:-2]
        parts = raw_t.split(":")
        t_type = parts[0].upper()
        if t_type in ("ZONE", "LOT") and len(parts) >= 3:
            return parts[2]
        if t_type == "PDF" and len(parts) >= 3:
            return parts[-1]
        return ""

    facts_for_llm = re.sub(r"\[\[(?:ZONE|LOT|CHOIX|PDF):[^\]]+\]\]", _tag_to_plain, base_reply)
    facts_for_llm = re.sub(r"\n{3,}", "\n\n", facts_for_llm).strip()
    if len(facts_for_llm) > 950:
        facts_for_llm = facts_for_llm[:950].rsplit("\n", 1)[0].strip()

    system_prompt = (
        "You are Dalila, the official B2B AI Sales & Investor Advisor of Tunisia's Agence Foncière Industrielle (AFI). "
        f"{lang_instruction} "
        "Adopt a warm, consultative, persuasive B2B advisor tone: connect each recommended zone directly to the investor's home location, export/infrastructure needs, and truthful TIA Zone 1/2 regional development incentives (NEVER claim '85 % sur le prix du terrain' or make binding guarantees). "
        "STRICT RULES:\n"
        "1. Use ONLY the verified facts provided below. NEVER invent, round, or change any number, price (DT/m²), total (DT), surface, fee, article/page, zone name, or URL.\n"
        "2. Write clean prose ONLY — do NOT output any [[...]] bracket tags (the server attaches interactive zone/lot cards and buttons automatically).\n"
        "3. Include the exact verified price(s) / figure(s) from the facts and be concise, warm, and complete (max 140 words).\n"
        "4. Output ONLY the final reply directly to the investor — NEVER output reasoning, planning, or meta-commentary."
    )
    safe_user_msg = anonymize_text(user_message) if route.is_remote else user_message
    profile_ctx = f"Investor profile: {profile_line}\n" if profile_line else ""
    user_prompt = f"{profile_ctx}Visitor question: {safe_user_msg}\n\nVerified AFI facts:\n{facts_for_llm}"

    # One bounded completion, then verified delivery. A token stream must not reset
    # the model's effective read deadline on every token or expose provisional prose.
    ok_call, content, route = call_routed_llm(lang=lang, system_prompt=system_prompt, user_prompt=user_prompt)

    if not ok_call:
        DELIVERY_METRICS.inc("deterministic_fallback")
        _emit_text_chunks(base_reply, token_callback)
        return base_reply, "deterministic_fallback", route.model, route.routing_reason

    ok_verify, verified = verify_llm_response(content, facts=facts, expected_tags=required_tags, lang=lang, action=action)
    if not ok_verify:
        DELIVERY_METRICS.inc("model_rejected")
        DELIVERY_METRICS.inc("deterministic_fallback")
        _emit_text_chunks(base_reply, token_callback)
        return base_reply, "deterministic_guardrail_fallback", route.model, f"{route.routing_reason}|guardrail_fallback"

    DELIVERY_METRICS.inc("model_accepted")
    _emit_text_chunks(verified, token_callback)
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
    return handle_chat_with_stream(
        message=message,
        history=history,
        lang=lang,
        contexte=contexte,
        token_callback=None,
    )


def handle_chat_with_stream(
    message: str,
    history: Optional[list[dict[str, Any]]] = None,
    lang: str = "auto",
    contexte: Optional[dict[str, Any]] = None,
    token_callback: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    """Orchestrator supporting optional real-time token streaming via token_callback (SSE)."""
    t0 = time.perf_counter()
    try:
        return _serialized_chat_turn(
            message=message,
            history=history,
            lang=lang,
            contexte=contexte,
            t0=t0,
            token_callback=token_callback,
        )
    except Exception:
        logger.exception("Unhandled error inside handle_chat; returning safe localized fallback")
        lang_info = detect_language_and_script(message or "", forced_lang=lang)
        det_lang = lang_info["lang"]
        script = lang_info["script"]
        rtl = lang_info["rtl"]
        fallback_msg = _safe_error_fallback_reply(det_lang, script)
        _emit_text_chunks(fallback_msg, token_callback)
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


def _serialized_chat_turn(message, history, lang, contexte, t0, token_callback):
    ctx = dict(contexte or {})
    sid = str(ctx.get('session_id') or uuid.uuid4())[:120]
    ctx['session_id'] = sid
    state = get_session_store().get_or_create(sid)
    if not state.turn_lock.acquire(timeout=remaining_request_seconds(4.0)):
        raise TimeoutError('Previous turn is still processing')
    try:
        request_id = str(ctx.get('request_id') or '')[:80]
        fingerprint = hashlib.sha256(json.dumps({'message': message, 'lang': lang, 'history': history, 'context': ctx}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        cached = state.recent_responses.get(request_id) if request_id else None
        if cached:
            if cached['fingerprint'] != fingerprint:
                raise ValueError('A request ID cannot be reused for different content')
            result = copy.deepcopy(cached['result'])
            _emit_text_chunks(result['message'], token_callback)
            return result
        asr_risk = ctx.get('asr_uncertainty') or {}
        recognition = None
        if ctx.get('recognition_id'):
            from backend.services.voice import get_recognition_store
            recognition = get_recognition_store().get(str(ctx['recognition_id']))
        must_review = bool(asr_risk.get('needs_confirmation')) or bool(recognition and recognition.get('needs_confirmation'))
        if ctx.get('recognition_id') and not recognition:
            must_review = True
        if recognition and hashlib.sha256((message or '').encode()).hexdigest() != recognition['text_hash']:
            must_review = True
        if ctx.get('provenance') == 'asr' and must_review and not ctx.get('voice_reviewed'):
            li = detect_language_and_script(message or '', forced_lang=lang)
            reply = discovery_copy(li['lang'], li['script'], 'review')
            _emit_text_chunks(reply, token_callback)
            return {'message': reply, 'action': 'voice_clarification', 'needs_confirmation': True, 'detected_lang': li['lang'], 'script': li['script'], 'rtl': li['rtl'], 'provider': 'deterministic_direct', 'zones': [], 'choices': [], 'session_state': state.to_dict(), 'latency_ms': round((time.perf_counter()-t0)*1000,1), 'log_id': -1}
        result = _handle_chat_impl(message, history, lang, ctx, t0, token_callback)
        if request_id:
            state.recent_responses[request_id] = {'fingerprint': fingerprint, 'result': copy.deepcopy(result)}
            while len(state.recent_responses) > 8:
                state.recent_responses.pop(next(iter(state.recent_responses)))
        return result
    finally:
        state.turn_lock.release()


def _handle_chat_impl(
    message: str,
    history: Optional[list[dict[str, Any]]] = None,
    lang: str = "auto",
    contexte: Optional[dict[str, Any]] = None,
    t0: float = 0.0,
    token_callback: Optional[Callable[[str], None]] = None,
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

    # 1. Language & script detection (with ultra-short follow-up inheritance from SessionState / history)
    lang_info = detect_language_and_script(clean_message, forced_lang=lang)
    det_lang = lang_info["lang"]
    script = lang_info["script"]
    rtl = lang_info["rtl"]

    if (not lang or lang.lower().strip() in ("", "auto")) and det_lang != "tn" and TN_SMALL_TALK_MARKER_RE.search(clean_message) \
            and len(clean_message.split()) <= 6 and not re.search(r"[؀-ۿ]", clean_message):
        # 'salem', 'chkounek', 'labes', 'chniya a7walek': Tunisian Arabizi even when short (never answer in French).
        det_lang, script, rtl = "tn", "arabizi", False
    if (not lang or lang.lower().strip() in ("", "auto")) and det_lang == "fr" and len(clean_message.split()) <= 6 \
            and re.search(r"\b(?:whats|what['’]s|ur|u|r|ya|thx|pls|plz|how\s+r|how['’]?s|going|doing|any|suggestions?|should|would|which|whichever|where|help|pick|trust|best|ideas?|advice|call)\b", clean_message, re.I) \
            and not re.search(r"\b(?:je|tu|vous|le|la|les|des|une|est|quoi|comment|merci|bonjour)\b", clean_message, re.I):
        det_lang, script, rtl = "en", "latin", False  # texting-style English ('whats ur name')
    if (not lang or lang.lower().strip() in ("", "auto")) and det_lang == "en" and len(clean_message.split()) <= 8 \
            and re.search(r"\b(?:que|quoi|tu|vous|je|moi|toi|est-ce|c['’]est|les|des|une|pour|avec|dans|quel(?:le)?s?|conseill\w*|propos\w*|recommand\w*)\b", clean_message, re.I) \
            and not re.search(r"\b(?:the|you|your|what|which|is|are|do|does|i|my|please|can|need|want)\b", clean_message, re.I):
        det_lang, script, rtl = "fr", "latin", False  # 'que me conseillez-vous ?' is French
    if (not lang or lang.lower().strip() in ("", "auto")) and _is_gibberish(clean_message):
        # Keyboard mashing / '؟؟؟؟' carries no language: keep the conversation's, else French for symbols only.
        _prior_slots = get_session_store().get_or_create(session_id).confirmed_slots
        if _prior_slots.preferred_lang:
            det_lang = _prior_slots.preferred_lang
            script = _prior_slots.preferred_script or ("arabic" if det_lang in ("ar", "dz", "ly") else "arabizi" if det_lang == "tn" else "latin")
        elif not re.search(r"[؀-ۿء-ي]", re.sub(r"[؟،؛]", "", clean_message)):
            det_lang, script = "fr", "latin"
        rtl = script == "arabic"

    if (not lang or lang.lower().strip() in ("", "auto")) and clean_message:
        # Inherit conversation language/script for ultra-short language-neutral follow-ups (e.g. "sfax", "2000m2", "oui", "ey", "ben arous")
        word_count = len(re.findall(r"[A-Za-z0-9\u0600-\u06FF]+", clean_message))
        has_arabic_chars = bool(re.search(r"[\u0600-\u06FF]", clean_message))
        has_explicit_fr_or_en = bool(
            re.search(
                r"\b(?:je|vous|veux|cherche|bonjour|merci|combien|comment|quel|quelle|terrain|prix|"
                r"juste|recommandation|recommendation|recommande|propose|donnez|donne|code|php|python|recette|m[eé]t[eé]o|"
                r"fran[cç]ais|french|parle|pourquoi|details?|d[eé]tails?|raconte|blague|histoire|une|des|les|est|"
                r"joke|story|weather|tell|recipe|pasta|your|name|"
                r"i|we|need|want|looking|hello|thanks|how|what|where|which|about|please|english|speak|show|give|list|"
                r"recommend|price|plot|land|industrial|zones?|lots?|more|solar|recycling|logistics|plastic|textile|pharma)\b",
                clean_message,
                flags=re.I,
            )
        )
        is_neutral_short_reply = (
            word_count <= 3
            and not has_explicit_fr_or_en
            and (
                (not has_arabic_chars and det_lang == "fr" and float(lang_info.get("confidence", 0.0)) <= 0.80)
                or (has_arabic_chars and det_lang == "ar" and word_count <= 2)
            )
        )
        if is_neutral_short_reply:
            prior_state = get_session_store().get_or_create(session_id)
            prior_lang = prior_state.confirmed_slots.preferred_lang
            prior_script = prior_state.confirmed_slots.preferred_script
            if not prior_lang and history:
                for prev_turn in reversed(history):
                    if str(prev_turn.get("role") or "").lower().strip() == "user":
                        prev_txt = str(prev_turn.get("content") or prev_turn.get("message") or "").strip()
                        if prev_txt:
                            prev_li = detect_language_and_script(prev_txt, forced_lang="auto")
                            prior_lang = prev_li["lang"]
                            prior_script = prev_li["script"]
                            break
            if prior_lang and prior_lang != det_lang:
                det_lang = prior_lang
                script = "arabic" if has_arabic_chars else (prior_script or ("arabic" if prior_lang in ("ar", "dz", "ly") else ("arabizi" if prior_lang == "tn" else "latin")))
                rtl = (script == "arabic")

    # Optional explicit output script preference from contexte (e.g. Arabic vs Arabizi)
    req_script = str(contexte.get("output_script") or contexte.get("script") or "").strip().lower()
    if req_script in ("arabic", "arabizi", "latin"):
        script = req_script
        rtl = (script == "arabic")

    route_preview = select_route(det_lang)

    # 2. Adversarial, Privacy & Non-Commitment Guardrails BEFORE LLM (< 1 ms)
    guardrail_hit = _check_guardrails(raw_message, det_lang, script)
    if guardrail_hit is not None:
        g_action, g_reply = guardrail_hit
        _emit_text_chunks(g_reply, token_callback)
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

    # Interpret short answers only against the currently pending discovery question.
    discovery_state = get_session_store().get_or_create(session_id)
    is_project_restart = restart_requested(clean_message)
    if is_project_restart:
        reset_project(discovery_state)
        history = []
        contexte = {k: v for k, v in contexte.items() if k not in {
            'surface', 'surface_m2', 'governorate', 'zone_id', 'zone_name', 'sector',
        }}
    discovery_profile = ensure_investor_profile(discovery_state)
    project_led_turn = project_introduction(clean_message) or is_project_restart
    pending_before_answer = discovery_profile.get('pending_question')
    conversation_intent = classify_conversation_intent(clean_message)
    parser_message, discovery_answer_handled = ((clean_message, False) if conversation_intent == 'off_topic'
                                               else consume_answer(clean_message, discovery_profile))
    location_advice_requested = bool(pending_before_answer == 'location' and discovery_answer_handled and discovery_profile.get('open_regions'))
    # "Shall I widen to all of Tunisia?" answered yes: search the cheapest options nationwide.
    widen_accepted = bool(discovery_profile.pop('widen_accepted', False))
    original_clean_message = clean_message
    acquisition_procedure, unresolved_procedure_reference = acquisition_request(original_clean_message, discovery_profile)
    requested_presentation = presentation(original_clean_message)
    clean_message = routing_text(parser_message, det_lang)

    # 3. Ontology semantic reasoning + Multi-turn session memory
    ont = get_ontology()
    # Fix 6.1: Self-correction clause splitter (e.g. "500 m² à Sfax... non finalement 4000 m² à Bizerte")
    m_corr = SELF_CORRECTION_RE.search(clean_message)
    effective_slot_msg = m_corr.group(1).strip() if (m_corr and len(m_corr.group(1).strip()) >= 4) else clean_message

    # Fix 5.3 + Stage 2 #4: Extract negated governorate & negated activities BEFORE bridging & ontology parsing!
    exclude_governorate, non_negated_msg = _extract_excluded_governorate(effective_slot_msg)
    # Run pragmatics on non_negated_msg first to capture negated activities, then strip them BEFORE bridging/ontology!
    derja_raw_res = normalize_tunisian_query(non_negated_msg)
    pragmatics = copy.deepcopy(derja_raw_res.get("pragmatics") or {})
    negated_activities = list((pragmatics.get("negation") or {}).get("negated_activities") or [])

    positive_msg = strip_negated_activity_spans(non_negated_msg) if negated_activities else non_negated_msg
    derja_res = normalize_tunisian_query(positive_msg) if positive_msg != non_negated_msg else derja_raw_res
    bridged_msg = derja_res["canonical_fr_ar"] if derja_res.get("matched_derja_terms") else positive_msg
    dual_msg = f"{positive_msg} {bridged_msg}".strip() if bridged_msg != positive_msg else positive_msg

    # Strip any residual negated activity keywords from activity-extraction text
    activity_search_msg = dual_msg
    for neg_act in negated_activities:
        if neg_act:
            activity_search_msg = re.sub(re.escape(neg_act), " ", activity_search_msg, flags=re.I)

    ontology_res = ont.semantic_analyze(dual_msg)
    mem = _extract_context_from_history(session_id, history, contexte)
    if exclude_governorate:
        excluded_regions = set(REGION_GROUPS.get(exclude_governorate, [exclude_governorate]))
        if mem.get('governorate') in excluded_regions:
            mem['governorate'] = None
            mem['zone_name'] = None
            mem['zone_codes'] = []
            mem['compared_zones'] = []
        mem['governorates'] = [g for g in mem.get('governorates', []) if g not in excluded_regions]

    # Extract non-PII investor discovery signals (< 1 ms) and merge into SessionState.investor_profile
    _store_live = get_session_store()
    _state_live = _store_live.get_or_create(session_id)
    profile_patch = {} if conversation_intent == 'off_topic' else _extract_investor_profile_signals(clean_message)
    has_new_profile_signal = bool(profile_patch)
    investor_profile = update_investor_profile(_state_live, profile_patch)
    business_meaning = None if conversation_intent == 'off_topic' or acquisition_procedure else interpret_business(original_clean_message, investor_profile)
    # 'nsa7ni chnoua na3mel' asks for ADVICE, it does not describe a new business (keep the known sector).
    nonindustrial_business = bool(business_meaning and business_meaning.get('question')) and not advice_requested(original_clean_message)
    if nonindustrial_business:
        ontology_res = ont.semantic_analyze(dual_msg, allow_fuzzy_sectors=False)

    low_msg = _norm_ar(dual_msg)
    low_activity_msg = _norm_ar(activity_search_msg)
    all_governorates = _extract_all_governorates_from_text(dual_msg, ontology_res=ontology_res)
    if nonindustrial_business:
        # Business words must not become a location through fuzzy phonetics:
        # e.g. boutique -> UTIQUE. Preserve explicit place aliases and prior state.
        exact_regions = set()
        raw_place_text = _norm_ar(original_clean_message)
        for meta in GOVERNORATES.values():
            for alias in [meta['fr'], meta['ar'], *meta['aliases']]:
                if re.search(r'(?<!\w)' + re.escape(_norm_ar(alias)) + r'(?!\w)', raw_place_text):
                    exact_regions.add(meta['fr'])
        all_governorates = [g for g in all_governorates if g in exact_regions]
    # Residence is not a requested investment location. Restrict extraction to the land-request clause.
    if investor_profile.get('home_location'):
        land_anchors = list(re.finditer(r'\b(?:terrain|land|plot|ardh)\b|أرض|ارض', positive_msg, flags=re.I))
        if land_anchors:
            destination_clause = positive_msg[land_anchors[-1].start():]
            home_clause = re.search(r"\b(?:i live|j['’]habite|nosken|nesken)\b|نسكن|أسكن", destination_clause, re.I)
            if home_clause:
                destination_clause = destination_clause[:home_clause.start()]
            destination_govs = _extract_all_governorates_from_text(destination_clause)
            if destination_govs:
                all_governorates = destination_govs
    if exclude_governorate:
        excl_low = _norm_ar(exclude_governorate)
        all_governorates = [g for g in all_governorates if _norm_ar(g) != excl_low]
    governorate = all_governorates[0] if all_governorates else None
    if governorate is None and investor_profile.get("prefer_near_home") is True and investor_profile.get("home_location"):
        governorate = investor_profile["home_location"]
        all_governorates = [governorate]
    tentative_governorates = list(all_governorates) if tentative_location(positive_msg) else []
    if tentative_governorates:
        governorate = None
        all_governorates = []
        investor_profile['tentative_governorates'] = tentative_governorates

    # Unified exact quantity parsing (single source of truth; negated price spans ignored)
    qty_res = parse_quantities(effective_slot_msg, is_tunisian_context=(det_lang == "tn"))
    max_price = float(qty_res.unit_price_m2_dt) if qty_res.unit_price_m2_dt is not None else None
    total_budget = float(qty_res.total_budget_dt) if qty_res.total_budget_dt is not None else None
    has_ambiguous_quantity = bool(qty_res.needs_confirmation and qty_res.ambiguities)

    near_commodity = _extract_commodity_from_text(dual_msg, ontology_res)
    if investor_profile.get("export_oriented") is True and not near_commodity:
        near_commodity = "port"
    sector = _extract_sector_from_text(activity_search_msg, ontology_res)
    if sector and OFF_TOPIC_GENERAL_RE.search(original_clean_message) and not _FOOD_PRODUCTION_RE.search(original_clean_message):
        sector = None  # 'روسيت ma9rouna' is a recipe request, never a new project sector for the session
    if business_meaning and business_meaning.get('canonical_activity'):
        sector = sector or business_meaning['canonical_activity']
        if str(investor_profile.get('pending_question') or '').startswith('business_'):
            investor_profile['pending_question'] = None
    elif nonindustrial_business:
        sector = None
        mem['sector'] = None
        pragmatics['clear_industrial_sector'] = True
    if negated_activities and sector and any(_norm_ar(na) in _norm_ar(sector) or _norm_ar(sector) in _norm_ar(na) for na in negated_activities):
        sector = None

    # Proactive project-activity intelligence (BEFORE onboarding!)
    is_fisheries_project = bool(FISHERIES_PROJECT_RE.search(positive_msg))
    is_livestock_farming = bool(LIVESTOCK_FARMING_RE.search(positive_msg))
    is_recommendation_request = bool(RECOMMENDATION_CUES_RE.search(clean_message))
    is_coding_out_of_scope = bool(CODING_OUT_OF_SCOPE_RE.search(clean_message))
    if is_fisheries_project:
        sector = "agroalimentaire"
        if not near_commodity:
            near_commodity = "port"
    # Tunisian "ma ar5es" is comparative here; derive price intent from the raw
    # utterance before the ambiguous "ma" normalizer can erase its positive cue.
    raw_price_text = _norm_ar(original_clean_message)
    negated_price_request = bool(re.search(r'\b(?:not|mouch|moch|mch)\s+(?:cheaper|cheapest|ar5es|arkhes|moins\s+cher)|موش\s+ارخص', raw_price_text, re.I))
    wants_cheapest = not negated_price_request and any(_cue_in_text(c, raw_price_text) for c in CHEAPEST_CUES)
    if wants_cheapest:
        investor_profile['price_priority'] = True
    elif (not negated_price_request and investor_profile.get('price_priority')
          and business_signals(original_clean_message, {}).get('open_regions')):
        # "cheaper" then "anywhere in Tunisia": keep ranking by price after widening the region.
        wants_cheapest = True
    # Repeating a price objection does not grant permission to drop a location.
    # Widen only after explicit acceptance or a country-wide request.
    if widen_accepted and not negated_price_request:
        wants_cheapest = True
    explicit_national_price_search = bool(wants_cheapest and re.search(r'\b(?:anywhere|all regions|whole country|nationwide|across tunisia|in tunisia|en tunisie|partout|fi tounes|f tounes)\b|في تونس|كل الجهات', raw_price_text, re.I))
    broaden_region_now = bool(business_signals(original_clean_message, {}).get('open_regions') or explicit_national_price_search or widen_accepted)
    if broaden_region_now:
        governorate = None
        all_governorates = []
        mem['governorate'] = None
        mem['governorates'] = []
        mem['zone_name'] = None
        investor_profile['open_regions'] = True
        pragmatics['clear_location_preference'] = True
    # Country-wide Tunisia phrasing ("f tounes" / "في تونس" / "en tunisie") on cheapest queries means all of Tunisia, not Tunis governorate
    is_country_wide_tunisia = False
    if (wants_cheapest or advice_requested(original_clean_message)) and governorate == "Tunis" and re.search(r"(?:\b(?:f|fi)\s+tounes\b|\ben\s+tunisie\b|\bin\s+tunisia\b|في\s+تونس)", positive_msg, flags=re.I):
        governorate = None
        all_governorates = []
        is_country_wide_tunisia = True
    wants_dev_reg = any(_norm_ar(c) in low_msg for c in DEV_REG_CUES)
    is_permission_q = bool((pragmatics.get("interrogatives") or {}).get("is_permission_question"))
    wants_activity = (
        any(_norm_ar(c) in low_activity_msg for c in ACTIVITY_CHECK_CUES)
        and not (negated_activities and sector is None and not is_permission_q)
    )
    wants_enchere = "enchere" in low_msg or "enchère" in low_msg or "مزاد" in low_msg or "mazed" in low_msg
    has_unspecified_location = bool((pragmatics.get("placeholders") or {}).get("has_unspecified_location"))

    # Stage 2 #3: Deterministic zone-phase resolution (Roman, numeric, AND Arabic ordinals!) BEFORE activity checks
    matched_zone_name: Optional[str] = None
    matched_zone_code: Optional[int] = None
    norm_clean = _norm_ar(clean_message)
    if (
        "mghira 3" in low_msg
        or "mghira iii" in low_msg
        or re.search(r"المغير[ةه]\s*(?:الثالث[ةه]|3|٣|ثلاث[ةه]|ثلاث)", norm_clean)
    ):
        matched_zone_name = "MGHIRA III"
        matched_zone_code = 930209
    elif (
        "mghira 2" in low_msg
        or "mghira ii" in low_msg
        or re.search(r"المغير[ةه]\s*(?:الثاني[ةه]|2|٢|ثنين|اثنين)", norm_clean)
    ):
        matched_zone_name = "MGHIRA II"
        matched_zone_code = 930208
    elif (
        "mghira 1" in low_msg
        or re.search(r"\bmghira\s+i\b", low_msg)
        or re.search(r"المغير[ةه]\s*(?:الاول[ىي]|الأول[ىي]|1|١)", norm_clean)
    ):
        matched_zone_name = "MGHIRA"
        matched_zone_code = 930207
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
                if any(_norm_ar(cand_zname) == _norm_ar(g) for g in all_governorates):
                    continue
                if not cand_zname or not _cue_in_text(cand_zname, low_msg):
                    continue
                matched_zone_name = cand_zname
                try:
                    matched_zone_code = int(ln.split("_", 1)[1])
                except ValueError:
                    pass
                break
        if matched_zone_name is None:
            fz_name, fz_code = _fuzzy_match_zone_name(low_msg)
            if fz_name:
                matched_zone_name = fz_name
                matched_zone_code = fz_code

    # Stage 2 #4: If user excludes Grand Tunis / Ben Arous while complaining about a prior Mghira suggestion
    # (e.g., "chbik 9oltli Mghira? ana ma n7ebech Grand Tunis"), do NOT treat Mghira as a positive target!
    if exclude_governorate and _norm_ar(exclude_governorate) in ("grand tunis", "ben arous"):
        if matched_zone_name and "mghira" in matched_zone_name.lower():
            matched_zone_name = None
            matched_zone_code = None
    if nonindustrial_business and matched_zone_name and not re.search(r'(?<!\w)' + re.escape(_norm_ar(matched_zone_name)) + r'(?!\w)', _norm_ar(original_clean_message)):
        matched_zone_name = None
        matched_zone_code = None
    if tentative_governorates:
        matched_zone_name = None
        matched_zone_code = None
    # An explicit named zone replaces a previous region target. Its region is a
    # database fact implied by the named place, not a preference inferred from an offer.
    if matched_zone_name and governorate is None:
        target_metadata = (
            compare_zones([matched_zone_code]).get('zones', []) if matched_zone_code
            else search_lots(zone_name=matched_zone_name, limit=5).get('zones', [])
        )
        target_regions = list(dict.fromkeys(z['governorate_fr'] for z in target_metadata if z.get('governorate_fr')))
        if len(target_regions) == 1:
            governorate = target_regions[0]
            all_governorates = [governorate]
        else:
            mem['governorate'] = None
            mem['governorates'] = []
            pragmatics['clear_prior_region_for_zone'] = True

    # Fix 1.1: Detect matched ServiceAFI directly from ontology (require high confidence >= 0.88)
    ontology_service_key: Optional[str] = None
    for c in ontology_res.get("matched_concepts", []):
        ln = c.get("local_name", "")
        if ln in ONTOLOGY_SERVICE_MAP and float(c.get("confidence", 1.0)) >= 0.88:
            ontology_service_key = ONTOLOGY_SERVICE_MAP[ln]
            break
    if acquisition_procedure:
        ontology_service_key = 'acquisition'

    # Item H: Out-of-scope personal administrative requests BEFORE land search (e.g., passeport, permis maison)
    # Cooking / sport / weather / jokes are off-topic, unless the visitor talks about PRODUCING food ('usine de pâtes').
    is_off_topic_general = bool(
        conversation_intent == 'off_topic'
        or (OFF_TOPIC_GENERAL_RE.search(original_clean_message) and not _FOOD_PRODUCTION_RE.search(original_clean_message))
    )
    if is_off_topic_general:
        # 'what's the weather in Tunis' asks about weather, not land in Tunis: no location/sector carry-over.
        governorate, all_governorates, matched_zone_name, sector = None, [], None, None
    is_out_of_scope_personal = bool(OUT_OF_SCOPE_PERSONAL_RE.search(clean_message)) or is_off_topic_general
    is_gibberish_turn = (not is_off_topic_general and not discovery_answer_handled
                        and not (re.fullmatch(r'\s*[\d\s.,]+\s*', original_clean_message)
                                 and re.search(r'\d', original_clean_message))
                        and _is_gibberish(original_clean_message))
    foreign_budget = FOREIGN_CURRENCY_RE.search(original_clean_message)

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
    surface = (
        float(qty_res.area_m2)
        if qty_res.area_m2 is not None
        else _extract_surface(effective_slot_msg)
    )

    # Stage 2: Area-only correction / refinement retains previously confirmed governorate from SessionState!
    is_correction_turn = bool((pragmatics.get("corrections") or {}).get("has_correction"))
    if (
        governorate is None
        and matched_zone_name is None
        and mem.get("governorate")
        and (is_correction_turn or ((surface is not None or total_budget is not None or max_price is not None or sector is not None or near_commodity is not None) and bool(mem.get("zone_codes") or history or mem.get('governorate'))))
        and not explicit_national_price_search
        and not has_unspecified_location
        and not tentative_governorates
    ):
        governorate = mem["governorate"]
        pragmatics.setdefault('context_inherited_fields', []).append('governorate')
        if governorate not in all_governorates:
            all_governorates = [governorate]

    if (not all_governorates and mem.get('governorates') and not matched_zone_name
            and not tentative_governorates
            and (surface is not None or total_budget is not None or sector)):
        all_governorates = list(mem['governorates'])
        governorate = all_governorates[0] if len(all_governorates) == 1 else None
        pragmatics.setdefault('context_inherited_fields', []).append('governorate')

    # Stage 2: Resolve ordinal references ("el oula" / "la première", "el thenya" / "la deuxième") against session zones
    ordinal_zone_code = resolve_ordinal_zone(clean_message, list(dict.fromkeys(mem["zone_codes"] + mem["compared_zones"])))
    if ordinal_zone_code is not None and matched_zone_code is None:
        matched_zone_code = ordinal_zone_code
        cmp_ord = compare_zones([ordinal_zone_code]).get("zones", [])
        if cmp_ord:
            matched_zone_name = cmp_ord[0]["zone_name_fr"]

    # Build typed InputAnalysis contract for this turn
    input_analysis = InputAnalysis(
        original_text=raw_message,
        clean_text=clean_message,
        effective_slot_text=effective_slot_msg,
        provenance="asr" if contexte.get("provenance") == "asr" else "typed",
        lang=det_lang,
        script=script,
        rtl=rtl,
        protected_spans=derja_res.get("protected_spans") or [],
        quantities=qty_res.to_dict(),
        pragmatics=pragmatics,
        governorates=list(all_governorates),
        excluded_governorate=exclude_governorate,
        zone_name=matched_zone_name,
        zone_code=matched_zone_code,
        sector=sector,
        negated_activities=negated_activities,
        near_commodity=near_commodity,
        surface_m2=surface,
        total_budget_dt=total_budget,
        max_price_m2_dt=max_price,
        wants_cheapest=wants_cheapest,
        wants_dev_reg=wants_dev_reg,
        wants_enchere=wants_enchere,
        wants_activity=wants_activity,
        has_unspecified_location=has_unspecified_location,
        unresolved_conflicts=list(qty_res.ambiguities),
    )

    # Fix 2 + R03: Small-talk / Meta / Greetings / Thanks detection (never hijack compound questions with 'Merci,...'!)
    is_small_talk_meta = bool(SMALL_TALK_META_RE.search(clean_message)) or conversation_intent == 'meta'
    is_small_talk_greet = bool(SMALL_TALK_GREET_RE.match(clean_message)) or conversation_intent == 'greet'
    is_small_talk_thanks = (
        bool(SMALL_TALK_THANKS_RE.search(clean_message) or conversation_intent == 'thanks')
        and len(clean_message.split()) <= 7
        and not SUBSTANTIVE_QUESTION_RE.search(clean_message)
        and not (surface or governorate or matched_zone_name or ontology_service_key or total_budget)
    )
    is_small_talk_wellbeing = bool(SMALL_TALK_WELLBEING_RE.match(clean_message)) or conversation_intent == 'wellbeing'
    if is_small_talk_wellbeing and det_lang != "tn" and re.search(r"\b(?:labes|labess|lebes|chniya|kifek)\b", clean_message, re.I):
        det_lang, script, rtl = "tn", "arabizi", False  # 'labes?' is Tunisian: answer in Tunisian
    is_small_talk = is_small_talk_meta or is_small_talk_greet or is_small_talk_thanks or is_small_talk_wellbeing

    # R09 + Fix 3: Canonical AFI Contact, Official AFI Key Figures & Institutional Roles intents
    is_afi_contact_intent = bool(AFI_CONTACT_RE.search(clean_message))
    is_afi_stats_intent = bool(AFI_STATS_RE.search(clean_message))
    is_institutions_intent = bool(INSTITUTIONS_COMPARE_RE.search(clean_message))

    is_service_intent_preview = (
        not is_out_of_scope_personal
        and ((ontology_service_key is not None) or any(_cue_in_text(cue, low_msg) for cue in SERVICE_INTENT_CUES))
    )

    # Fix 4: Explicit Unknown Place Guard (computed BEFORE onboarding so 'terrain à Tokyo' -> location_not_found,
    # but skipped for service queries AND unspecified-location placeholders like 'lfoulaneya'!)
    unknown_place: Optional[str] = None
    if (
        not is_out_of_scope_personal
        and not is_service_intent_preview
        and not is_small_talk
        and not is_afi_stats_intent
        and not is_afi_contact_intent
        and not is_institutions_intent
        and not is_country_wide_tunisia
        and not has_unspecified_location
        and governorate is None
        and matched_zone_name is None
    ):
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
    # Multi-turn follow-up intents (computed BEFORE onboarding so "behi, a3tini el awra9 wel delai" is never hijacked!)
    has_prior_context = bool(history or mem["zone_codes"] or mem["compared_zones"] or mem["governorate"] or mem.get('governorates') or mem.get('sector') or mem.get('surface') or mem.get('total_budget_dt') or contexte.get("zone_id"))
    is_affirmative_followup = (
        bool(AFFIRMATIVE_RE.search(clean_message.strip()))
        and bool(mem.get("pending_followup_action") or history)
        and not (surface is not None or total_budget is not None or governorate or matched_zone_name or near_commodity or sector or has_new_profile_signal)
        # A "yes" that answers a pending discovery question (e.g. "widen to all of Tunisia?") is not a generic follow-up.
        and not (widen_accepted or (discovery_answer_handled and pending_before_answer))
    )
    asks_cost_in_turn = any(_cue_in_text(c, low_msg) for c in FOLLOWUP_COST_CUES)
    asks_payment_timing = any(k in low_msg for k in ("wa9teh nkhalles", "wa9tech nkhalles", "délai", "delai", "quand payer", "when to pay", "الاجل", "الأجل"))
    is_predossier_request = (
        has_prior_context
        and any(k in low_msg for k in ("pre-dossier", "pré-dossier", "predossier", "cahier pdf", "lien el cahier", "ملف اولي", "ملف أولي"))
    )
    is_followup_pieces = acquisition_procedure or (
        any(_norm_ar(c) in low_msg for c in FOLLOWUP_PIECES_CUES)
        and not (governorate and asks_cost_in_turn)
        and (
            has_prior_context
            or any(k in low_msg for k in ("acquisition", "délai", "delai", "pièces à fournir", "pieces a fournir", "développement régional", "developpement regional", "اقتناء", "الوثائق المطلوبة", "الوثائق المطلوبه", "el awra9", "awra9"))
        )
    )
    is_followup_compare = any(_norm_ar(c) in low_msg for c in FOLLOWUP_COMPARE_CUES) and (len(mem["compared_zones"]) >= 2 or len(mem["zone_codes"]) >= 2)

    # Proactive clarification: if user asks for land/plot ("nheb ardh", "je cherche un terrain", "نحب أرض صناعية",
    # "I need industrial land") with ZERO concrete search filters (no location, surface, budget, commodity, sector,
    # cheapest, dev_reg, or auction), ask 1-2 short targeted clarifying questions instead of dumping 5 arbitrary zones!
    has_any_search_filter = bool(
        governorate
        or matched_zone_name
        or near_commodity
        or sector
        or surface is not None
        or total_budget is not None
        or max_price is not None
        or wants_dev_reg
        or wants_enchere
        or wants_cheapest
        or wants_activity
        or exclude_governorate
    )
    is_underspecified_land_request = (
        not is_out_of_scope_personal
        and not is_small_talk
        and not is_afi_stats_intent
        and not is_afi_contact_intent
        and not is_institutions_intent
        and not is_ambiguous_dossier
        and not is_followup_pieces
        and not is_followup_compare
        and not is_service_intent_preview
        and not has_unspecified_location
        and unknown_place is None
        and has_lot_cue
        and not has_any_search_filter
        # Assistant-offered zones are navigation context, never qualification evidence.
        and not (mem.get("governorate") or mem.get('governorates') or mem.get('surface') or mem.get('sector') or mem.get('total_budget_dt'))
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
            is_underspecified_land_request
            or (has_ontology_lot and surface is None)
            or (surface is not None and len(low_msg.split()) <= 3)
            or norm_stripped in {
                "terrain", "terain", "lot", "parcelle", "9at3a", "gat3a", "ardh", "bo93a", "prix", "prix m2", "soum",
                "kifech", "kifesh", "win", "où", "9addeh", "combien prix", "ارض", "مقسم",
            }
            or raw_norm_stripped in {
                "terrain", "terain", "lot", "parcelle", "9at3a", "gat3a", "ardh", "bo93a", "prix", "prix m2", "soum",
                "kifech", "kifesh", "win", "9addeh", "fama lot", "famma lot", "ارض", "مقسم",
            }
        )
    )

    is_onboarding = (
        not is_out_of_scope_personal
        and not is_livestock_farming
        and not is_recommendation_request
        and not is_small_talk
        and not is_afi_stats_intent
        and not is_afi_contact_intent
        and not is_institutions_intent
        and not is_ambiguous_dossier
        and not is_followup_pieces
        and not is_followup_compare
        and not is_predossier_request
        and unknown_place is None
        and (
            not clean_message
            or is_bare_land_qualification
            or any(norm_stripped == _norm_ar(c) or _norm_ar(c) in low_msg or _norm_ar(c) in _norm_ar(clean_message) for c in ONBOARDING_CUES)
        )
        and not (total_budget or max_price or governorate or matched_zone_name or near_commodity or sector or ontology_service_key or wants_cheapest or exclude_governorate)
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
        any(_cue_in_text(c, low_msg) for c in FOLLOWUP_COST_CUES)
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
            or exclude_governorate is not None
            or near_commodity is not None
            or any(_cue_in_text(cue, low_msg) for cue in LOT_SEARCH_CUES)
            or sector is not None
            or browsing_requested(original_clean_message)
            or wants_cheapest
            or (is_recommendation_request and any((mem.get('governorate'), mem.get('governorates'), mem.get('sector'), mem.get('surface'), mem.get('total_budget_dt'), mem.get('max_price_m2_dt'))))
        )
    )

    zones: list[dict[str, Any]] = []
    lots: list[dict[str, Any]] = []
    alternatives: list[dict[str, Any]] = []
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
                "Regional development incentives (see TIA)",
                "Official AFI services (certificates, mortgage, auctions)",
                "Required documents & acquisition steps",
            ]
        if script == "arabic":
            if det_lang == "tn":
                return [
                    "لوج على قطعة أرض صناعية (الولاية، المساحة، الميزانية)",
                    "حوافز التنمية الجهوية (حسب TIA)",
                    "خدمات الوكالة الرسمية (الشهادات، الرهن، المزادات)",
                    "الأوراق المطلوبة ومراحل الشراء",
                ]
            return [
                "البحث عن مقسم صناعي (الولاية، المساحة، الميزانية)",
                "حوافز التنمية الجهوية (حسب TIA)",
                "خدمات الوكالة الرسمية (الشهادات، الرهن، المزادات)",
                "الوثائق المطلوبة ومراحل الاقتناء",
            ]
        if det_lang == "tn":
            return [
                "Lawwej 3la 9at3a sina3iya (wilaya, surface, budget)",
                "Imtiyezet el tanmiya el jihawiya (TIA)",
                "Khadamet l'AFI rasmeya (chahadet, rahn, mazed)",
                "El awra9 el matlouba w mara7el ech-chira",
            ]
        return [
            "Rechercher un lot industriel (région, surface, budget)",
            "Incitations développement régional (TIA)",
            "Services officiels AFI (attestations, hypothèque, enchères)",
            "Pièces à fournir & étapes d'acquisition",
        ]

    afi_stats_data: Optional[dict[str, Any]] = None

    # 4. Deterministic Routing & Tool Chaining
    # "No preferred place, advise me" after the activity is known: give the advice now.
    # Also at any other moment: once the activity is known, "ansahni" / "i9tarih" / "advise me" gets the advice now.
    advice_turn = bool(
        (location_advice_requested or (advice_requested(original_clean_message) and not is_out_of_scope_personal and len(original_clean_message.split()) <= 12))
        and (sector or mem.get('sector')) and not governorate and not matched_zone_name
    )
    if advice_turn:
        investor_profile['open_regions'] = True
        if investor_profile.get('pending_question') == 'location':
            investor_profile['pending_question'] = None
    cheaper_context_note: Optional[str] = None
    cheaper_widen_offered = False
    cheaper_same_as_shown = False
    cheaper_elsewhere: list[dict[str, Any]] = []
    cheapest_local: list[dict[str, Any]] = []
    region_ctx: Optional[str] = None
    sales_question_text: Optional[str] = None
    explicit_browsing = browsing_requested(original_clean_message) or wants_cheapest
    if investor_profile.get('pending_question') == 'tradeoff' and any((
            surface is not None, total_budget is not None, max_price is not None,
            bool(sector), bool(matched_zone_name), bool(governorate and 'governorate' not in pragmatics.get('context_inherited_fields', [])))):
        investor_profile['pending_question'] = None
    substantive_tangent = any((
        unresolved_procedure_reference,
        is_out_of_scope_personal, is_afi_stats_intent, is_afi_contact_intent,
        is_institutions_intent, is_followup_pieces, is_followup_compare,
        is_service_intent, is_incentives_intent, is_followup_cost,
        is_predossier_request, wants_activity, is_small_talk,
    ))
    if (project_led_turn or sector or is_bare_land_qualification) and not substantive_tangent and not explicit_browsing and not is_recommendation_request:
        investor_profile['discovery_mode'] = True
    discovery_slots = {
        'governorate': governorate or mem.get('governorate'),
        # Offered-only history must not count as a requested zone.
        'zone_name': matched_zone_name or get_session_store().get_or_create(session_id).confirmed_slots.zone_name,
        'sector': sector or mem.get('sector'),
        'surface': surface if surface is not None else mem.get('surface'),
        'total_budget_dt': total_budget if total_budget is not None else mem.get('total_budget_dt'),
    }
    declined_discovery = investor_profile.get('declined_questions', [])
    discovery_has_location = bool(discovery_slots['governorate'] or discovery_slots['zone_name'] or all_governorates or mem.get('governorates') or investor_profile.get('open_regions'))
    needs_consultative_discovery = (
        investor_profile.get('discovery_mode')
        and not substantive_tangent
        and not explicit_browsing
        and not is_recommendation_request
        and not (unknown_place or has_ambiguous_quantity)
        and (
            (not discovery_slots['sector'] and 'project' not in declined_discovery)
            or (not discovery_has_location and 'location' not in declined_discovery)
        )
    )
    clarification = None if (discovery_answer_handled or is_small_talk) else ambiguous_reply(original_clean_message, investor_profile, det_lang, script)
    if nonindustrial_business and not any((is_out_of_scope_personal, ontology_service_key, is_followup_pieces, is_followup_cost, is_followup_compare, is_predossier_request, is_afi_contact_intent, is_afi_stats_intent, is_institutions_intent)):
        previous_business = investor_profile.get('business_interpretation') or {}
        previous_question = previous_business.get('question')
        repeated_meaning = previous_question == business_meaning.get('question')
        if business_meaning.get('question') == 'restaurant_scope' and previous_question in ('restaurant_scope', 'restaurant_scope_final', 'restaurant_scope_short'):
            # The visitor insists on a customer-facing restaurant: answer definitively, then briefly; never ask again.
            repeated_meaning = True
            business_meaning = {**business_meaning, 'question': 'restaurant_scope_final' if previous_question == 'restaurant_scope'
                                else ('restaurant_scope_short' if previous_question == 'restaurant_scope_final' else 'restaurant_scope_final')}
        investor_profile['business_interpretation'] = business_meaning
        investor_profile['pending_question'] = (
            None if business_meaning['question'] in ('restaurant_scope_final', 'restaurant_scope_short')
            else 'business_description' if business_meaning['question'] == 'unknown_business'
            else 'business_products' if business_meaning['question'] == 'shop_products' else 'business_operation')
        investor_profile['discovery_mode'] = business_meaning['question'] not in ('restaurant_scope_final', 'restaurant_scope_short')
        action = 'conversation_clarification'
        extra_note = business_question(business_meaning, det_lang, script, repeat=repeated_meaning)
        choices = []
        if business_meaning['question'] in ('restaurant_scope', 'restaurant_scope_final', 'restaurant_scope_short'):
            loc_b = _dialogue_loc(det_lang, script)
            choices = {
                'tn': ['Production centrale / plats préparés', 'Machrou3 sina3i e5er', "Netwasel m3a l'AFI"],
                'tn-ar': ['إنتاج مركزي / وجبات جاهزة', 'مشروع صناعي آخر', 'نتواصل مع الوكالة'],
                'ar': ['إنتاج مركزي / وجبات جاهزة', 'مشروع صناعي آخر', 'التواصل مع الوكالة'],
                'fr': ['Production centrale / plats préparés', 'Autre projet industriel', "Contacter l'AFI"],
                'en': ['Central production / ready meals', 'Another industrial project', 'Contact AFI'],
            }[loc_b]
    elif (advice_requested(original_clean_message) and not (sector or mem.get('sector')) and not governorate
          and not matched_zone_name and not is_out_of_scope_personal and not is_small_talk_greet
          and len(original_clean_message.split()) <= 12):
        # Advice asked before any activity is known: explain why the activity comes first + quick choices.
        action = 'guided_onboarding'
        investor_profile['discovery_mode'] = True
        investor_profile['pending_question'] = 'project'
        extra_note = _ADVICE_NEEDS_ACTIVITY[_dialogue_loc(det_lang, script)]
        choices = project_choices(det_lang, script)
    elif is_gibberish_turn:
        # Keyboard mashing: say so kindly, in the conversation's language, with concrete examples.
        action = 'conversation_clarification'
        extra_note = _GIBBERISH_REPLY[_dialogue_loc(det_lang, script)]
        choices = _localized_onboarding_choices()[:3]
    elif tentative_governorates and not substantive_tangent:
        action = 'conversation_clarification'
        investor_profile['discovery_mode'] = True
        investor_profile['pending_question'] = 'location'
        names = ', '.join(tentative_governorates)
        acknowledgement = (
            f'ذكرت {names} كإمكانية ومازلت ما قررتش. ' if script == 'arabic'
            else (f'Vous envisagez {names} sans avoir encore décidé. ' if det_lang == 'fr'
                  else f'You mentioned {names} as a possibility and have not decided yet. ')
        )
        extra_note = acknowledgement + discovery_copy(det_lang, script, 'location')
    elif needs_consultative_discovery:
        action = 'guided_onboarding'
        extra_note = _next_sales_question(investor_profile, discovery_slots, det_lang, script)
        reasked = investor_profile.get('pending_question')
        reask_counts = investor_profile.setdefault('reask_counts', {})
        if extra_note and reasked and reasked == pending_before_answer:
            loc_d = _dialogue_loc(det_lang, script)
            # Alternate phrasings so the same question is never sent twice in a row.
            nth = reask_counts.get(reasked, 0)
            reask_counts[reasked] = nth + 1
            if reasked == 'project':
                place_now = governorate if (governorate and 'governorate' not in pragmatics.get('context_inherited_fields', [])) else None
                body = (_PROJECT_REASK, _PROJECT_REASK_ALT)[nth % 2][loc_d]
                if advice_requested(original_clean_message):
                    # 'ansahni' before any activity: explain why the activity comes first, then the quick choices.
                    body = _ADVICE_NEEDS_ACTIVITY[loc_d]
                extra_note = (_PLACE_NOTED[loc_d].format(g=place_now) if place_now else '') + body
            elif reasked == 'location':
                extra_note = (_LOCATION_REASK, _LOCATION_REASK_ALT)[nth % 2][loc_d]
        elif reasked:
            reask_counts.pop(reasked, None)
        if investor_profile.get('pending_question') == 'location':
            choices = ['Sfax', 'Ben Arous', 'Bizerte', _ADVICE_CHOICE[_dialogue_loc(det_lang, script)]]
        sources.append({'title': 'Portail officiel AFI', 'url': 'https://www.afi.nat.tn'})
    elif clarification and not (profile_patch.get('objection') and has_prior_context) and not (is_followup_cost or is_followup_compare or is_followup_pieces) and not is_out_of_scope_personal and not (surface is not None or total_budget is not None or governorate or matched_zone_name or ontology_service_key):
        action = 'conversation_clarification'
        extra_note = clarification
    elif unresolved_procedure_reference and not is_out_of_scope_personal:
        action = 'conversation_clarification'
        extra_note = reference_question(det_lang, script)
        choices = ["Acquisition d'un terrain AFI", 'Autre dossier ou processus'] if det_lang == 'fr' else []
    elif discovery_answer_handled and not advice_turn and not explicit_browsing and not (surface is not None or total_budget is not None or governorate or matched_zone_name or ontology_service_key):
        action = 'conversation_clarification'
        extra_note = _next_sales_question(investor_profile, {'governorate': mem.get('governorate'), 'zone_name': mem.get('zone_name'), 'sector': mem.get('sector'), 'surface': mem.get('surface'), 'total_budget_dt': mem.get('total_budget_dt')}, det_lang, script) or discovery_copy(det_lang, script, 'thanks')
        if location_advice_requested:
            acknowledgement = ('Behi, n9tar7 3lik jihet 7asb nachatek. ' if det_lang == 'tn' and script != 'arabic' else 'باهي، نقترح عليك جهات حسب نشاطك. ' if script == 'arabic' else 'Je peux vous conseiller des régions selon votre activité. ' if det_lang == 'fr' else 'I can suggest regions based on your activity. ')
            extra_note = acknowledgement + extra_note
    elif profile_patch.get('objection') in ('price', 'financing') and not (surface or total_budget or governorate or matched_zone_name):
        action = 'conversation_clarification'
        if mem.get('total_budget_dt') is None and 'budget' not in investor_profile.get('declined_questions', []):
            extra_note = discovery_copy(det_lang, script, 'budget')
            investor_profile['pending_question'] = 'budget'
        else:
            extra_note = discovery_copy(det_lang, script, 'tradeoff')
            investor_profile['pending_question'] = 'tradeoff'
    elif is_out_of_scope_personal:
        action = "out_of_scope"
        extra_note = "OFF_TOPIC_CODING" if is_coding_out_of_scope else ("OFF_TOPIC_GENERAL" if is_off_topic_general else "OFF_TOPIC_PERSONAL")
        choices = _localized_onboarding_choices()[:3]
        sources.append({"title": "Portail officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_livestock_farming:
        action = "livestock_apia_redirect"
        zones = _recommend_zones_for_project("livestock_farming", governorate=governorate)
        choices = _localized_onboarding_choices()[:3]
        sources.append({"title": "APIA — Investissements agricoles & élevage", "url": "https://www.apia.com.tn"})
        sources.append({"title": "Portail officiel AFI", "url": "https://www.afi.nat.tn"})

    elif (
        _detect_project_category(positive_msg, sector or (mem.get("sector") if (has_new_profile_signal or advice_turn) else None)) not in (None, "livestock_farming")
        and not matched_zone_name
        and not wants_activity
        and not is_service_intent
        and not is_incentives_intent
        and not is_followup_cost
        and not is_followup_compare
        and not is_followup_pieces
        and not is_predossier_request
        and not is_small_talk
        and not is_afi_contact_intent
        and not is_afi_stats_intent
        and not is_institutions_intent
        and not wants_cheapest
        and not wants_enchere
        and not wants_dev_reg
        and not _extract_commodity_from_text(positive_msg, {})
        and not has_ambiguous_quantity
        and not (total_budget is not None or max_price is not None or mem.get('total_budget_dt') is not None or mem.get('max_price_m2_dt') is not None)
        and unknown_place is None
        and len(all_governorates) <= 1
    ):
        eff_sec_rec = sector or (mem.get("sector") if has_prior_context or has_new_profile_signal else None)
        proj_cat = _detect_project_category(positive_msg, eff_sec_rec) or "agrifood"
        eff_surf_rec = surface if surface is not None else (mem["surface"] if has_prior_context else None)
        eff_bud_rec = total_budget if total_budget is not None else (mem.get("total_budget_dt") if has_prior_context else None)
        eff_gov_rec = governorate or (investor_profile.get("home_location") if investor_profile.get("prefer_near_home") is True else None)
        zones = _recommend_zones_for_project(
            proj_cat,
            governorate=eff_gov_rec,
            min_surface=eff_surf_rec,
            total_budget_dt=eff_bud_rec,
            max_price_m2=max_price if max_price is not None else mem.get('max_price_m2_dt'),
            exclude_governorate=exclude_governorate,
        )
        # If export-oriented, prioritize port-connected zones first
        if investor_profile.get("export_oriented") is True and zones:
            port_res = search_lots(
                governorate=eff_gov_rec,
                near_commodity="port",
                min_surface=eff_surf_rec * 0.8 if eff_surf_rec else None,
                total_budget_dt=eff_bud_rec,
                max_price_m2=max_price if max_price is not None else mem.get('max_price_m2_dt'),
                exclude_governorate=exclude_governorate,
                limit=4,
            )
            port_zones = [pz for pz in port_res.get("zones", []) if pz.get("available_lots_count", 0) > 0]
            if port_zones:
                seen_pz = {z["code_zone"] for z in port_zones}
                zones = (port_zones + [z for z in zones if z["code_zone"] not in seen_pz])[:4]
        if zones:
            action = "project_recommendation"
            is_ar_s = (script == "arabic")
            is_tn_lat = (det_lang == "tn" and script == "arabizi")
            is_en_s = (det_lang == "en")
            has_tannerie = bool(re.search(r"\b(?:tannerie|cuir|leather)\b|دباغة|جلد", positive_msg, flags=re.I))

            cat_meta: dict[str, dict[str, str]] = {
                "fisheries": {
                    "agencies": "AFI, APIA (https://www.apia.com.tn), APII (https://www.tunisieindustrie.nat.tn)",
                    "fr": "Pour votre projet **pêche / sardines / conserverie**, voici des zones industrielles AFI proches d'un **port** :",
                    "en": "For your **fisheries / seafood / canning** project, here are available AFI industrial zones near a **port**:",
                    "ar": "لمشروعك في قطاع **الصيد البحري / السردين / التصبير**، إليك مناطق صناعية متاحة من AFI قريبة من **الميناء**:",
                    "tn": "Lel machrou3 mta3ek (**sardines / 7out / conserverie**), hadhoma manate9 sina3iya AFI dispo **9riba mel port**:",
                    "note_fr": "", "note_en": "", "note_ar": "", "note_tn": "",
                },
                "logistics": {
                    "agencies": "AFI, APII (https://www.tunisieindustrie.nat.tn)",
                    "fr": "Pour votre projet **logistique / export / stockage**, voici des zones AFI connectées aux **ports, autoroutes et aéroports** :",
                    "en": "For your **logistics / export / warehousing** project, here are available AFI zones connected to **ports, highways & airports**:",
                    "ar": "لمشروعك في **اللوجستيك / التصدير / التخزين**، إليك مناطق صناعية من AFI قريبة من **الموانئ والطرق السيارة والمطارات**:",
                    "tn": "Lel machrou3 **logistique / export / stokaj**, hadhoma manate9 AFI dispo 9riba mel **port, autoroute w aéroport**:",
                    "note_fr": "", "note_en": "", "note_ar": "", "note_tn": "",
                },
                "textile": {
                    "agencies": "AFI, APII (https://www.tunisieindustrie.nat.tn)",
                    "fr": "Pour votre projet **textile / confection / cuir**, voici des zones industrielles AFI disponibles (Sahel, Cap Bon, Sfax, Grand Tunis) :",
                    "en": "For your **textile / clothing / leather** project, here are available AFI industrial zones:",
                    "ar": "لمشروعك في قطاع **النسيج / الخياطة / الجلود**، إليك مناطق صناعية متاحة من AFI:",
                    "tn": "Lel machrou3 **5iyata / textile / cuir**, hadhoma manate9 sina3iya AFI dispo:",
                    "note_fr": "Attention : les **tanneries** sont soumises à des restrictions strictes (interdites notamment à Mghira III, Art. 42 p. 21) et à l'avis préalable de l'**ANPE**." if has_tannerie else "",
                    "note_en": "Note: **tanneries** face strict zoning restrictions (prohibited e.g. in Mghira III, Art. 42 p. 21) and require prior **ANPE** environmental approval." if has_tannerie else "",
                    "note_ar": "ملاحظة: نشاط **الدباغة** يخضع لقيود صارمة (ممنوع مثلاً في المغيرة 3، الفصل 42 ص 21) ويستوجب موافقة مسبقة من **ANPE**." if has_tannerie else "",
                    "note_tn": "Red belek: el **tanneries** mamnou3in fi barcha manate9 (kima Mghira III Art. 42 p. 21) w yelzemhom mouwafa9et l'**ANPE**." if has_tannerie else "",
                },
                "mechanical_electronics": {
                    "agencies": "AFI, APII (https://www.tunisieindustrie.nat.tn), TIA (https://tia.gov.tn)",
                    "fr": "Pour votre projet **mécanique / électronique / automobile / câblage**, voici des zones AFI bien desservies (autoroute, port, aéroport) :",
                    "en": "For your **mechanical / electronics / automotive / cable** project, here are well-connected AFI zones (highway, port, airport):",
                    "ar": "لمشروعك في **الصناعات الميكانيكية / الإلكترونية / الكوابل**، إليك مناطق صناعية من AFI قريبة من الطريق السيارة والميناء والمطار:",
                    "tn": "Lel machrou3 **mécanique / électronique / câblage**, hadhoma manate9 AFI dispo w 9riba mel autoroute, port w aéroport:",
                    "note_fr": "", "note_en": "", "note_ar": "", "note_tn": "",
                },
                "agrifood": {
                    "agencies": "AFI, APIA (https://www.apia.com.tn), APII (https://www.tunisieindustrie.nat.tn)",
                    "fr": "Pour votre projet **agroalimentaire / transformation**, voici des zones industrielles AFI disponibles :",
                    "en": "For your **agri-food / food processing** project, here are available AFI industrial zones:",
                    "ar": "لمشروعك في **الصناعات الغذائية / التحويل الغذائي**، إليك مناطق صناعية متاحة من AFI:",
                    "tn": "Lel machrou3 **agroalimentaire**, hadhoma manate9 sina3iya AFI dispo:",
                    "note_fr": "Note cahier des charges : les **huileries** sont interdites dans certaines zones comme **Mghira III (Art. 42, p. 21)** ; les zones ci-dessous sont des alternatives à vérifier selon le cahier des charges." if re.search(r"huiler|ma3sr|m3sr|olive|معصر", positive_msg, flags=re.I) else "",
                    "note_en": "Zoning note: **olive oil mills (huileries)** are prohibited in certain zones such as **Mghira III (Art. 42, p. 21)**; the zones below are alternatives to confirm with AFI." if re.search(r"huiler|ma3sr|m3sr|olive|معصر", positive_msg, flags=re.I) else "",
                    "note_ar": "ملاحظة كراس الشروط: **معاصر الزيت** ممنوعة في بعض المناطق مثل **المغيرة 3 (الفصل 42، ص 21)**؛ المناطق التالية تمثل بدائل يمكن دراستها." if re.search(r"huiler|ma3sr|m3sr|olive|معصر", positive_msg, flags=re.I) else "",
                    "note_tn": "Mola7dha: **ma3sret ez-zit** mamnou3a fi **Mghira III (Art. 42, p. 21)**; el manate9 hedhom badayel dispo fel base AFI." if re.search(r"huiler|ma3sr|m3sr|olive|معصر", positive_msg, flags=re.I) else "",
                },
                "chemical_plastics": {
                    "agencies": "AFI, APII (https://www.tunisieindustrie.nat.tn), ANPE (Étude d'Impact Environnemental)",
                    "fr": "Pour votre projet **chimie / plasturgie / industrie potentiellement polluante**, voici des zones industrielles AFI disponibles :",
                    "en": "For your **chemical / plastics / heavy industrial** project, here are available AFI industrial zones:",
                    "ar": "لمشروعك في **الصناعات الكيميائية / البلاستيك**، إليك مناطق صناعية متاحة من AFI:",
                    "tn": "Lel machrou3 **chimique / plastique**, hadhoma manate9 sina3iya AFI dispo:",
                    "note_fr": "**Conformité environnementale obligatoire :** une **Étude d'Impact sur l'Environnement (EIE) approuvée par l'ANPE** est requise avant l'implantation (voir également les conditions d'établissements classés, ex. Mghira III Art. 43 p. 21).",
                    "note_en": "**Mandatory environmental approval:** an **Environmental Impact Assessment (EIE) approved by ANPE** is required prior to installation (see classified-activity rules, e.g., Mghira III Art. 43 p. 21).",
                    "note_ar": "**موافقة بيئية إلزامية:** يتطلب المشروع **دراسة مؤثرات على المحيط (EIE) مصادق عليها من ANPE** قبل التركيز (انظر مثلاً الفصل 43 ص 21 بكراس شروط المغيرة 3).",
                    "note_tn": "**Mouwafa9et l'ANPE (EIE) obligatoire:** yelzem **Étude d'Impact sur l'Environnement (ANPE)** 9bal et-tarkiz (ex. Mghira III Art. 43 p. 21).",
                },
                "pharma_hightech_green": {
                    "agencies": "AFI, APII (https://www.tunisieindustrie.nat.tn), TIA (https://tia.gov.tn)",
                    "fr": "Pour votre projet **pharma / high-tech / énergie solaire / recyclage**, voici des zones industrielles AFI disponibles :",
                    "en": "For your **pharma / high-tech / solar / recycling** project, here are available AFI industrial zones:",
                    "ar": "لمشروعك في **الأدوية / التكنولوجيا / الطاقة الشمسية / الرسكلة**، إليك مناطق صناعية متاحة من AFI:",
                    "tn": "Lel machrou3 **pharma / high-tech / solaire / recyclage**, hadhoma manate9 sina3iya AFI dispo:",
                    "note_fr": "**Incitations TIA :** en zone de développement régional (Zone 1 ou 2 définie par la TIA), vous pouvez bénéficier de la prime d'investissement (15 % ou 30 %), de la prise en charge de 65 % ou 85 % des **travaux d'infrastructure** (limite 10 % du coût du projet) et d'exonérations fiscales.",
                    "note_en": "**TIA incentives:** in regional development zones (Zone 1 or 2 defined by TIA), eligible projects may access investment grants (15% or 30%), 65% or 85% coverage of **infrastructure works** (up to 10% of project cost), and tax exemptions.",
                    "note_ar": "**حوافز TIA:** في مناطق التنمية الجهوية (المنطقة 1 أو 2 حسب TIA)، يمكن الانتفاع بمنحة الاستثمار (15% أو 30%) ومنحة **أشغال البنية التحتية** (65% أو 85% في حدود 10% من كلفة المشروع) وإعفاءات جبائية.",
                    "note_tn": "**Imtiyezet TIA:** fi manate9 el tanmiya el jihawiya (Zone 1 walla 2 7asb TIA), famma prime d'investissement w subvention 3la **a3mel el banya el ta7tiya** (65% walla 85%) w exonérations fiscales.",
                },
            }
            cm = cat_meta[proj_cat]
            lk = "en" if is_en_s else ("ar" if is_ar_s else ("tn" if is_tn_lat else "fr"))
            # Ask once, after confirmed state is updated, using every known requirement.
            followup = ''
            extra_note = json.dumps({
                "category": proj_cat,
                "header": ((_ADVICE_INTRO[lk] + "\n") if advice_turn else "") + cm[lk],
                "agencies": cm["agencies"],
                "compliance_note": cm[f"note_{lk}"],
                "followup": followup,
            }, ensure_ascii=False)
            for z_item in zones[:3]:
                for l in z_item.get("matching_lots", [])[:2]:
                    lots.append({**l, "code_zone": z_item["code_zone"], "zone_name_fr": z_item["zone_name_fr"]})
            if len(zones) >= 2:
                comparison = compare_zones([z["code_zone"] for z in zones[:3]])
            if eff_surf_rec:
                priced_z = next((z for z in zones if (z.get("prix_m2_dt") or 0) > 0), zones[0])
                cost_estimate = estimate_lot_cost(priced_z["code_zone"], eff_surf_rec)
            sources.append({"title": "Base foncière officielle AFI (afi.db)", "url": "https://www.afi.nat.tn"})
            if proj_cat in ("fisheries", "agrifood"):
                sources.append({"title": "APIA — Investissements agricoles & pêche", "url": "https://www.apia.com.tn"})
            if proj_cat in ("pharma_hightech_green", "mechanical_electronics"):
                sources.append({"title": "TIA — Package d'incitations", "url": "https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/"})
            sources.append({"title": "APII — Industrie & Innovation", "url": "https://www.tunisieindustrie.nat.tn"})
            choices = _localized_onboarding_choices()[:3]
            next_pending_action = "acquisition_docs_and_timeline"
        else:
            action = "guided_onboarding"
            extra_note, choices = _build_smart_clarification(det_lang, script, {
                "governorate": governorate or mem.get("governorate"),
                "sector": sector or mem.get("sector"),
                "surface": surface or mem.get("surface"),
                "total_budget_dt": total_budget or mem.get("total_budget_dt"),
            })
            sources.append({"title": "Portail officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_recommendation_request and not (governorate or matched_zone_name or wants_activity or mem.get('governorate') or mem.get('governorates') or mem.get('sector') or mem.get('surface') or mem.get('total_budget_dt') or mem.get('max_price_m2_dt')):
        action = "proactive_recommendation"
        prior_com = near_commodity or mem.get("near_commodity")
        prior_sec = sector or mem.get("sector")
        picked_zones: list[dict[str, Any]] = []
        seen_rec: set[int] = set()
        if prior_com == "port" or prior_sec == "agroalimentaire":
            r_port = search_lots(near_commodity="port", limit=4)
            for z_item in r_port.get("zones", []):
                if z_item["code_zone"] not in seen_rec and z_item.get("available_lots_count", 0) > 0:
                    seen_rec.add(z_item["code_zone"])
                    picked_zones.append(z_item)
        else:
            # Diverse top-3 curated picks from real afi.db: 1 coastal/port, 1 regional dev, 1 Grand Tunis/Sahel
            for q_kwargs in (
                {"near_commodity": "port", "limit": 2},
                {"dev_regional_only": True, "limit": 2},
                {"governorate": "Ben Arous", "limit": 2},
                {"governorate": "Sousse", "limit": 2},
            ):
                r_q = search_lots(**q_kwargs)
                for z_item in r_q.get("zones", []):
                    if z_item["code_zone"] not in seen_rec and z_item.get("available_lots_count", 0) > 0:
                        seen_rec.add(z_item["code_zone"])
                        picked_zones.append(z_item)
                        break
                if len(picked_zones) >= 3:
                    break
        zones = picked_zones[:4]
        choices = _localized_onboarding_choices()[:3]
        sources.append({"title": "Base foncière officielle AFI (afi.db)", "url": "https://www.afi.nat.tn"})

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
        elif is_small_talk_wellbeing:
            extra_note = "wellbeing"
            choices = _localized_onboarding_choices()
        else:
            extra_note = "greet"
            choices = _localized_onboarding_choices()
        sources.append({"title": "Portail officiel AFI", "url": "https://www.afi.nat.tn"})

    elif has_ambiguous_quantity and not is_service_intent and not is_small_talk:
        amb = qty_res.ambiguities[0]
        alts = amb.get("alternatives") or []
        raw_q = amb.get("raw_text", "")
        action = "quantity_clarification"
        if det_lang == "en":
            opts_txt = " or ".join(f"**{_fmt_num(a['value'])} {a['unit']}**" for a in alts[:2])
            extra_note = f"To avoid any misunderstanding on « {raw_q} », could you please confirm whether you mean {opts_txt}?"
        elif script == "arabic":
            opts_txt = " أو ".join(f"**{_fmt_num(a['value'])} {a['unit']}**" for a in alts[:2])
            extra_note = f"لتفادي أي التباس حول « {raw_q} »، هل تقصد {opts_txt}؟"
        elif det_lang == "tn":
            opts_txt = " walla ".join(f"**{_fmt_num(a['value'])} {a['unit']}**" for a in alts[:2])
            extra_note = f"Bech ma ykounch famma ghalta fi « {raw_q} », t9sed {opts_txt}?"
        else:
            opts_txt = " ou ".join(f"**{_fmt_num(a['value'])} {a['unit']}**" for a in alts[:2])
            extra_note = f"Afin d'éviter toute ambiguïté sur « {raw_q} », souhaitez-vous préciser {opts_txt} ?"
        choices = [f"{_fmt_num(a['value'])} {a['unit']}" for a in alts[:2]]
        sources.append({"title": "Base foncière officielle AFI", "url": "https://www.afi.nat.tn"})

    elif has_unspecified_location and governorate is None and matched_zone_name is None:
        action = "location_clarification"
        choices = [
            "Ben Arous (Mghira)",
            "Sfax",
            "Sousse",
            "Bizerte",
        ]
        sources.append({"title": "Base foncière officielle AFI", "url": "https://www.afi.nat.tn"})

    elif is_onboarding and not explicit_browsing:
        action = "guided_onboarding"
        _ob_slots = {
            "governorate": governorate or mem.get("governorate"),
            "sector": sector or mem.get("sector"),
            "surface": surface if surface is not None else mem.get("surface"),
            "total_budget_dt": total_budget if total_budget is not None else mem.get("total_budget_dt"),
        }
        _sales_q = _next_sales_question(investor_profile, _ob_slots, det_lang, script)
        extra_note, choices = _build_smart_clarification(det_lang, script, _ob_slots)
        if _sales_q:
            extra_note = _sales_q
        if investor_profile.get('pending_question') != 'location':
            choices = []
        sources.append({"title": "Portail officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_predossier_request:
        # Stage 2 #5: Explicit cahier PDF / pre-dossier summary request uses confirmed SessionState + active zones!
        active_codes = list(dict.fromkeys(mem["zone_codes"] + mem["compared_zones"]))[:4]
        if not active_codes and mem.get("governorate"):
            tmp_z = search_lots(governorate=mem["governorate"], min_surface=mem.get("surface"), total_budget_dt=mem.get("total_budget_dt"), limit=3)
            zones = tmp_z.get("zones", [])
        elif active_codes:
            zones = compare_zones(active_codes).get("zones", [])
        action = "lot_search" if zones else "cahiers_info"
        if zones:
            if mem.get("surface"):
                cost_estimate = estimate_lot_cost(zones[0]["code_zone"], float(mem["surface"]))
            sources.append({"title": "Base foncière officielle AFI (afi.db)", "url": "https://www.afi.nat.tn"})
            for z_item in zones[:3]:
                if z_item.get("cahier_pdf"):
                    sources.append({"title": f"Cahier des charges {z_item['zone_name_fr']}", "url": f"/data/cahier_charges/{z_item['cahier_pdf']}"})
            choices = ["Générer un pré-dossier PDF", "Liste des pièces à fournir"]
        else:
            choices = ["Cahier des charges Mghira III", "Cahier des charges Soliman", "Cahier des charges Sbikha"]
            sources.append({"title": "23 Cahiers des charges officiels AFI", "url": "https://www.afi.nat.tn"})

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
                    extra_note = f"Pour **{z0['zone_name_fr']}** ({z0['governorate_fr']}), la zone EST classée Zone de développement régional (incitations de l'État selon la zone 1 ou 2 définie par la TIA)."
                else:
                    extra_note = f"Pour **{z0['zone_name_fr']}** ({z0['governorate_fr']}), cette zone est en zone littorale / standard (hors développement régional prioritaire). Voici les incitations prévues en zones de développement régional selon la TIA :"
        choices = [
            "Voir les zones de développement régional disponibles",
            "Rechercher un lot près d'un port",
            "Pièces à fournir pour l'acquisition",
        ]
        sources.append({"title": "TIA — Package d'incitations (Développement Régional)", "url": "https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/"})
        sources.append({"title": "APII — Incitations & Développement Régional", "url": "https://www.tunisieindustrie.nat.tn"})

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
        target_surface = float(surface or mem["surface"]) if surface is not None or mem["surface"] is not None else None

        if candidate_codes:
            if contexte.get('zone_id'):
                target_code = int(contexte['zone_id'])
            elif ordinal_zone_code is not None:
                target_code = ordinal_zone_code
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

        if target_surface is None or (len(candidate_codes) > 1 and not wants_cheapest and not (selected_zone_override or ordinal_zone_code or contexte.get('zone_id'))):
            action = 'conversation_clarification'
            question_key = 'surface' if target_surface is None else 'reference'
            extra_note = discovery_copy(det_lang, script, question_key)
            investor_profile['pending_question'] = question_key
        elif target_code is not None:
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
            choices = _localized_onboarding_choices()[:3]
            sources.append({"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"})

    elif is_lot_intent:
        action = "lot_search"
        if not governorate and not matched_zone_name and not explicit_national_price_search:
            governorate = mem.get('governorate')
            if not all_governorates and mem.get('governorates'):
                all_governorates = list(mem['governorates'])
        # Stage 2 #5: Drive tool queries from the single confirmed SessionState!
        effective_surface = surface if surface is not None else (mem["surface"] if has_prior_context else None)
        effective_sector = sector if sector is not None else (mem["sector"] if has_prior_context else None)
        effective_budget = total_budget if total_budget is not None else (mem.get("total_budget_dt") if has_prior_context else None)
        effective_max_price = max_price if max_price is not None else mem.get('max_price_m2_dt')
        effective_commodity = near_commodity or mem.get('near_commodity')
        effective_dev_reg = wants_dev_reg or bool(mem.get('wants_dev_reg'))
        effective_exclude_gov = exclude_governorate
        if not effective_exclude_gov and not governorate and not matched_zone_name and mem.get("excluded_governorates"):
            effective_exclude_gov = mem["excluded_governorates"][-1]
        # If user explicitly switched governorate, reset stale compared zones from previous governorate
        if governorate and mem.get("governorate") and _norm_ar(governorate) != _norm_ar(mem["governorate"]) and not matched_zone_name:
            compared_zone_codes = []

        min_surf = effective_surface * 0.8 if effective_surface else None
        max_surf = effective_surface * 2.0 if effective_surface else None
        named_zone_size_alternatives = False

        # Multi-governorate OR preservation (e.g. "ben arous wala sfax" -> fetch zones from BOTH!)
        if len(all_governorates) >= 2:
            merged_zones: list[dict[str, Any]] = []
            seen_zc: set[int] = set()
            for g_alt in all_governorates[:3]:
                r_alt = search_lots(
                    governorate=g_alt,
                    min_surface=min_surf,
                    max_surface=max_surf,
                    max_price_m2=effective_max_price,
                    total_budget_dt=effective_budget,
                    near_commodity=effective_commodity,
                    dev_regional_only=effective_dev_reg,
                    enchere_only=wants_enchere,
                    exclude_governorate=effective_exclude_gov,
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
                max_price_m2=effective_max_price,
                total_budget_dt=effective_budget,
                near_commodity=effective_commodity,
                dev_regional_only=effective_dev_reg,
                enchere_only=wants_enchere,
                exclude_governorate=effective_exclude_gov,
                limit=5,
                sort_by=sort_mode,
            )
            region_ctx = governorate or mem.get('governorate')
            if wants_cheapest and region_ctx and res.get('zones'):
                local_prices = [float(z['prix_m2_dt']) for z in res['zones'] if (z.get('prix_m2_dt') or 0) > 0]
                if local_prices:
                    national = search_lots(
                        min_surface=min_surf, max_surface=max_surf, max_price_m2=effective_max_price,
                        total_budget_dt=effective_budget, near_commodity=effective_commodity,
                        dev_regional_only=effective_dev_reg, enchere_only=wants_enchere,
                        exclude_governorate=effective_exclude_gov, limit=8, sort_by='price_asc',
                    )
                    cheaper_elsewhere = [
                        z for z in national.get('zones', [])
                        if (z.get('prix_m2_dt') or 0) > 0 and float(z['prix_m2_dt']) < min(local_prices) and z.get('governorate_fr') != region_ctx
                    ][:2]
                    cheaper_context_note = _cheaper_context_note(det_lang, script, region_ctx, min(local_prices), cheaper_elsewhere)
                    cheaper_widen_offered = bool(cheaper_elsewhere)
                    cheapest_local = [z for z in res['zones'] if (z.get('prix_m2_dt') or 0) > 0 and float(z['prix_m2_dt']) == min(local_prices)]
                    shown_codes = set(mem.get('zone_codes') or [])
                    cheaper_same_as_shown = bool(shown_codes) and {z['code_zone'] for z in res['zones']} <= shown_codes

            if not res.get('zones') and matched_zone_name and effective_surface:
                # Explicit named-zone exploration may show clearly labelled larger
                # alternatives. Keep the requested minimum and every price/location
                # constraint; never use this path for an unqualified national search.
                res = search_lots(
                    governorate=governorate, zone_name=matched_zone_name,
                    min_surface=effective_surface,
                    max_price_m2=effective_max_price, total_budget_dt=effective_budget,
                    near_commodity=effective_commodity, dev_regional_only=effective_dev_reg,
                    enchere_only=wants_enchere, exclude_governorate=effective_exclude_gov,
                    limit=5, sort_by=sort_mode,
                )
                named_zone_size_alternatives = bool(res.get('zones'))

        zones = res.get("zones", [])
        if named_zone_size_alternatives:
            for zone in zones:
                zone['size_alternative'] = True
            extra_note = (
                'The estimate uses your requested area as a unit-price calculation. The larger listed parcels cost according to their actual areas; they are not exact size matches.' if det_lang == 'en'
                else ('الحساب التقديري يستعمل المساحة اللي طلبتها فقط. المقاسم الأكبر المعروضة تتكلف حسب مساحتها الحقيقية وما تطابقش المساحة المطلوبة.' if script == 'arabic'
                      else "L'estimation ci-dessous applique le tarif à la superficie demandée. Le prix des parcelles plus grandes affichées dépend de leur superficie réelle ; elles ne correspondent pas exactement à votre besoin de surface.")
            )
        if not zones:
            action = "no_matching_lots"
            alternatives = closest_local_options(
                search_lots, governorates=all_governorates or ([governorate] if governorate else []),
                zone_name=matched_zone_name, surface=effective_surface, budget=effective_budget,
                max_price=effective_max_price, near_commodity=effective_commodity,
                dev_regional_only=effective_dev_reg, enchere_only=wants_enchere,
                exclude_governorate=effective_exclude_gov,
                excluded_governorates=mem.get('excluded_governorates') or [],
            )
            next_question = 'budget' if effective_budget is None and 'budget' not in investor_profile.get('declined_questions', []) else 'tradeoff'
            investor_profile['pending_question'] = next_question
            extra_note = render_no_match_advice(
                alternatives, lang=det_lang, script=script, location=matched_zone_name or governorate,
                surface=effective_surface, budget=effective_budget, max_price=effective_max_price,
                next_question=next_question,
            )
            choices = []
            sources.append({"title": "Base foncière officielle AFI (afi.db)", "url": "https://www.afi.nat.tn"})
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
                # Attach up to 3 real alternative available zones from afi.db (excluding the prohibited zone)
                prohib_code = activity_res.get("code_zone")
                alt_cat = _detect_project_category(positive_msg, effective_sector) or "agrifood"
                alt_picks = _recommend_zones_for_project(
                    alt_cat,
                    min_surface=effective_surface,
                    total_budget_dt=effective_budget,
                    exclude_zone_codes={prohib_code} if prohib_code else None,
                )
                existing_codes = {z["code_zone"] for z in zones}
                for ap in alt_picks[:3]:
                    if ap["code_zone"] not in existing_codes:
                        zones.append(ap)
                        existing_codes.add(ap["code_zone"])
                if det_lang == "en":
                    choices = ["Explore alternative industrial zones", "Contact AFI directly"]
                elif script == "arabic":
                    choices = ["استكشاف مناطق صناعية بديلة", "التواصل مباشرة مع الوكالة"]
                elif det_lang == "tn":
                    choices = ["Chouf manate9 sina3iya badila", "Etwaselm3a l'AFI direct"]
                else:
                    choices = ["Voir d'autres zones industrielles compatibles", "Contacter directement l'AFI"]
            else:
                ask_docs_prompt = True
                next_pending_action = "acquisition_docs_and_timeline"
                if action == "lot_search" and not extra_note:
                    extra_note = _next_sales_question(
                        investor_profile,
                        {"governorate": governorate or mem.get('governorate'), "zone_name": matched_zone_name or mem.get('zone_name'), "sector": effective_sector, "surface": effective_surface, "total_budget_dt": effective_budget},
                        det_lang,
                        script,
                    )
                sales_question_text = extra_note if action == "lot_search" else None
                if action == "lot_search" and cheaper_context_note:
                    extra_note = cheaper_context_note + (("\n\n" + extra_note) if extra_note else "")
                surf_btn = int(effective_surface) if effective_surface else None
                if det_lang == "en":
                    choices = [
                        "Required documents & deadlines",
                        (f"Estimate total cost for {surf_btn} m²" if surf_btn else "Estimate total cost"),
                        "Generate PDF pre-dossier",
                    ]
                elif script == "arabic":
                    choices = [
                        "الوثائق المطلوبة والآجال",
                        (f"تقدير التكلفة لمساحة {surf_btn} م²" if surf_btn else "تقدير التكلفة"),
                        "إنشاء ملف أولي PDF",
                    ]
                else:
                    choices = [
                        "Liste des pièces à fournir",
                        (f"Estimer le coût pour {surf_btn} m²" if surf_btn else "Estimer le coût"),
                        "Générer un pré-dossier PDF",
                    ]
                if action == "lot_search" and cheaper_widen_offered:
                    choices = [_WIDEN_CHOICE[_dialogue_loc(det_lang, script)]] + choices[:2]
                if action == "lot_search" and cheaper_same_as_shown:
                    # The visitor already sees these zones: explain the price context instead of re-listing them.
                    action = "price_context"
                    loc_p = _dialogue_loc(det_lang, script)
                    extra_note = _cheaper_repeat_note(det_lang, script, region_ctx, cheapest_local, cheaper_elsewhere)
                    if cheaper_elsewhere:
                        investor_profile['pending_question'] = 'widen'
                        choices = [_WIDEN_CHOICE[loc_p], _KEEP_REGION_CHOICE[loc_p].format(g=region_ctx)]
                    elif sales_question_text:
                        extra_note += "\n\n" + sales_question_text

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
            choices = _localized_onboarding_choices()[:3]
            sources.append({"title": "Contact officiel AFI", "url": "https://www.afi.nat.tn"})

    if action in ('guided_onboarding', 'conversation_clarification') and investor_profile.get('pending_question') == 'project':
        choices = project_choices(det_lang, script)
    if action in ('service_info', 'acquisition_docs_and_timeline') and service_res and service_res.get('matched'):
        investor_profile['last_service_key'] = service_res.get('service_code')
    if localized_choices(det_lang) is not None and choices and not (action in ('guided_onboarding', 'conversation_clarification') and investor_profile.get('pending_question')):
        choices = localized_choices(det_lang)
    # For requests with no verified answer, ask for the missing intent rather than retrieving a random article.
    if action == 'out_of_scope' and not is_out_of_scope_personal:
        action = 'conversation_clarification'
        extra_note = discovery_copy(det_lang, script, 'unknown')
    if action == 'conversation_clarification' and not choices:
        key = investor_profile.get('pending_question')
        choices = ['1 000 m²', '2 000 m²'] if key == 'surface' else ([] if key else _localized_onboarding_choices()[:3])

    if action in ('project_recommendation', 'proactive_recommendation') and zones and (sector or mem.get('sector')):
        activity_res = check_zone_activity_and_neighbors(zones[0]['code_zone'], sector or mem['sector'])

    # Persist structured SessionState via validated slot patches (single confirmed state object!)
    if business_meaning and not nonindustrial_business:
        investor_profile['business_interpretation'] = business_meaning
    persisted_zones = (
        [selected_zone_override] if selected_zone_override is not None
        else ([z["code_zone"] for z in zones] if zones else mem["zone_codes"])
    )
    store = get_session_store()
    session_state = store.get_or_create(session_id)
    apply_slot_patches(
        session_state,
        input_analysis,
        persisted_zones=persisted_zones,
        compared_zones=compared_zone_codes,
        next_pending_action=next_pending_action,
    )
    # A supplied slot answers its pending question; do not consume the next question here.
    pending = investor_profile.get('pending_question')
    answered = {'location': bool(governorate or matched_zone_name), 'project': bool(sector), 'surface': surface is not None, 'budget': total_budget is not None}
    if answered.get(pending):
        investor_profile['pending_question'] = None
    store.save(session_state)

    # Keep legacy _SESSION_STATE mirror updated for any older inspection helpers
    _SESSION_STATE[session_id] = {
        "last_zones": list(session_state.selected_zone_codes),
        "last_compared_zones": list(session_state.compared_zone_codes),
        "last_governorate": session_state.confirmed_slots.governorate,
        "last_surface": session_state.confirmed_slots.surface_m2,
        "last_sector": session_state.confirmed_slots.sector,
        "last_lang": det_lang,
        "pending_followup_action": session_state.pending_followup_action,
    }
    while len(_SESSION_STATE) > 500:
        _SESSION_STATE.pop(next(iter(_SESSION_STATE)))

    # Build typed Decision & ReplyPlan from the single confirmed SessionState + tool outputs
    decision = Decision(
        action=action,
        activity_verdict=(activity_res.get("verdict") if activity_res else None),
        zones=zones,
        lots=lots,
        comparison=comparison,
        cost_estimate=cost_estimate,
        service_res=service_res,
        activity_check=activity_res,
        knowledge_res=knowledge_res,
        afi_stats=afi_stats_data,
        evidence_refs=[EvidenceRef(title=s.get("title", ""), url=s.get("url", "")) for s in sources],
        extra_note=extra_note,
    )

    base_reply = _build_deterministic_message(
        lang=det_lang,
        script=script,
        action=decision.action,
        zones=decision.zones,
        cost_estimate=decision.cost_estimate,
        service_res=decision.service_res,
        activity_res=decision.activity_check,
        knowledge_res=decision.knowledge_res,
        ontology_res=ontology_res,
        choices=choices,
        ask_docs_prompt=ask_docs_prompt,
        extra_note=decision.extra_note,
        wants_cheapest=wants_cheapest,
    )
    if action == 'acquisition_docs_and_timeline' and requested_presentation in ('table','summary'):
        base_reply = render_acquisition_view(service_res, det_lang, script, requested_presentation, decision.extra_note)
    if action in ('out_of_scope', 'no_matching_lots') and 'afi.nat.tn' not in base_reply:
        base_reply += '\nContact AFI : https://www.afi.nat.tn'

    if action in ('project_recommendation', 'proactive_recommendation') and not (activity_res and activity_res.get('verdict') == 'prohibited'):
        question = _next_sales_question(investor_profile, {'governorate': session_state.confirmed_slots.governorate, 'zone_name': session_state.confirmed_slots.zone_name, 'sector': session_state.confirmed_slots.sector, 'surface': session_state.confirmed_slots.surface_m2, 'total_budget_dt': session_state.confirmed_slots.total_budget_dt}, det_lang, script)
        if question:
            base_reply += '\n\n' + question

    loc_reply = _dialogue_loc(det_lang, script)
    # Foreign-currency budget: acknowledge it, never store it as DT, never invent an exchange rate.
    if foreign_budget and action not in ('small_talk', 'out_of_scope'):
        amount = re.sub(r"\s+", " ", (foreign_budget.group('amount') or foreign_budget.group('amount2') or '').strip())
        if foreign_budget.group('k'):
            amount = f"{amount} {'k' if loc_reply in ('fr', 'en') else foreign_budget.group('k')}"
        cur_raw = (foreign_budget.group('cur') or foreign_budget.group('cur2') or '').lower()
        if re.search(r'eur|€|يورو|أورو|اورو', cur_raw):
            currency = _CURRENCY_LABEL['euro'][loc_reply]
        elif re.search(r'\$|usd|dol|دولار', cur_raw):
            currency = _CURRENCY_LABEL['dollar'][loc_reply]
        else:
            currency = (foreign_budget.group('cur') or foreign_budget.group('cur2') or '').strip()
        base_reply = _FOREIGN_BUDGET_NOTE[loc_reply].format(amount=amount, currency=currency) + "\n\n" + base_reply

    # Safety net: never send the exact same reply twice in a row. Data replies say the AFI result is unchanged;
    # anything else (clarification, small talk...) is reformulated instead of claiming a "result".
    reply_sig = hashlib.sha256(base_reply.encode('utf-8')).hexdigest()
    if investor_profile.get('last_reply_sig') == reply_sig:
        prefix = _SAME_RESULT_PREFIX if (action in _DATA_ACTIONS and zones) else _REPEAT_VARIANT_PREFIX
        base_reply = prefix[loc_reply] + base_reply
    investor_profile['last_reply_sig'] = hashlib.sha256(base_reply.encode('utf-8')).hexdigest()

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
        clean_message,
        base_reply,
        det_lang,
        script,
        facts_bundle,
        required_tags,
        action=action,
        token_callback=token_callback,
        profile_line=profile_summary_line(session_state),
    )
    reply_lang = det_lang
    if not supports_templates(det_lang) and provider.startswith('deterministic'):
        final_reply = discovery_copy('en', 'latin', 'unknown')
        reply_lang = 'en'
        script = 'latin'
        rtl = False
        if action in ('out_of_scope', 'no_matching_lots'):
            final_reply += '\nContact AFI: https://www.afi.nat.tn'

    pdf_inputs = build_pdf_inputs(session_state, zones)
    reply_id = f"r_{uuid.uuid4().hex[:16]}"
    spoken_plan = strip_interactive_tags(final_reply)
    try:
        from backend.services.voice import get_speech_plan_store
        get_speech_plan_store().register(
            reply_id=reply_id,
            session_id=session_id,
            spoken_plan=spoken_plan,
            lang=reply_lang,
            script=script,
        )
    except Exception:
        pass

    reply_plan = ReplyPlan(
        action=action,
        lang=reply_lang,
        script=script,
        rtl=rtl,
        rendered_message=final_reply,
        structured_cards={
            "zones": zones,
            "lots": lots,
            "comparison": comparison,
            "cost_estimate": cost_estimate,
            "activity_check": activity_res,
        },
        choices=choices,
        interactive_tags=required_tags,
        citations=sources,
        pdf_inputs=pdf_inputs,
        spoken_plan=spoken_plan,
    )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    analytics_recorded = None
    if settings.analytics_enabled and contexte.get('analytics_consent', True) is not False:
        from backend.services.client_analytics import get_insights
        analytics_recorded = get_insights().record(session_id, str(contexte.get('request_id') or uuid.uuid4()), session_state, input_analysis.to_dict(), {'action': action, 'detected_lang': det_lang, 'provider': provider, 'latency_ms': latency_ms, 'voice_reviewed': contexte.get('voice_reviewed', False)})
    flagged = action == "out_of_scope"
    log_id = _log_chat_to_db(session_id, raw_message, final_reply, det_lang, provider, not flagged, flagged)

    return {
        "reply_id": reply_id,
        "analytics_recorded": analytics_recorded,
        "reply_lang": reply_lang,
        "pending_question": investor_profile.get('pending_question'),
        "language_support": 'localized_template' if supports_templates(det_lang) else 'model_assisted_or_fallback',
        "message": reply_plan.rendered_message,
        "detected_lang": det_lang,
        "script": script,
        "rtl": rtl,
        "zones": zones,
        "lots": lots,
        "alternatives": alternatives,
        "comparison": comparison,
        "cost_estimate": cost_estimate,
        "activity_check": activity_res,
        "activity_verdict": decision.activity_verdict,
        "choices": choices,
        "source": sources[0]["url"] if sources else "https://www.afi.nat.tn",
        "sources": sources,
        "ontology_reasoning": ontology_res,
        "session_state": session_state.to_dict(),
        "pdf_inputs": pdf_inputs,
        "reply_plan": reply_plan.to_summary_dict(),
        "provider": provider,
        "routed_model": routed_model,
        "routing_reason": routing_reason,
        "latency_ms": latency_ms,
        "log_id": log_id,
        "action": action,
    }
