"""Phase 3 — Language & Script Detection + Arabizi Transliteration (BF1, BF2, BF3).

v1 core modes:
  - tn: Tunisian Derja (Arabic script OR Arabizi 3=ع, 7=ح, 9=ق + FR code-switching)
  - ar: Standard Arabic (RTL)
  - fr: French
  - en: English
Extensible to dz, ly, de, tr via backend.config.LANGUAGE_REGISTRY.
"""

from __future__ import annotations

import re
from typing import Any

from backend.services.derja import normalize_tunisian_query, transliterate_arabizi_to_arabic

ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
# Arabizi digit-in-word pattern (e.g., n7eb, 7achti, 3andi, 9at3a, 9addeh, 5edma)
ARABIZI_WORD_RE = re.compile(r"\b(?:[a-z]*[235789][a-z]+|[a-z]+[235789][a-z]*)\b", flags=re.I)

TUNISIAN_ARABIZI_MARKERS = {
    "n7eb", "nheb", "7achti", "hachti", "3andi", "andi", "barcha", "win", "famma", "fama",
    "fammech", "famech", "9addeh", "9adech", "kadeh", "chnowa", "chnoua", "chnia", "behi",
    "brabbi", "y3aychek", "ya3tik", "mte3", "mta3", "mta", "9at3a", "gat3a", "ardh", "blasa",
    "sfe9es", "tounes", "khedma", "5edma", "nechri", "machrou3", "ma3mel", "9rib", "banka",
    "9ardh", "awra9", "doussi", "chahada", "chahad", "aslema", "aaslema", "marhba", "3aslema", "sbeh",
    "nlawaj", "nlawej", "flous", "melyoun", "malyoun", "min7", "min7a", "krid", "kridi", "soum",
    "kifech", "kifesh", "ta3mel", "enty", "a5ess", "sghir",
    "ansa", "9olli", "lkol", "f", "fi",
}

TUNISIAN_ARABIC_MARKERS = {
    "فماش", "فما", "برشا", "شنوة", "شني", "شنية", "نحب", "حاجتي", "عندي", "وين", "قداش",
    "باهي", "بربي", "يعيشك", "متاع", "تاع", "بلاصة", "نلوج", "نشري", "قريب", "عسلامة",
    "كيفاش", "علاش", "توا", "برشة", "مانيش", "مافماش", "هكا", "هكة", "زادة",
    "شكون", "يعاونني", "يعاوني", "نلقى", "نبدأ",
}

STANDARD_ARABIC_MARKERS = {
    "أريد", "اريد", "أبحث", "ابحث", "ما هي", "كيف يمكنني", "أرغب", "مقسم صناعي", "منطقة صناعية",
    "الوكالة", "الحوافز", "شهادة", "إجراءات", "الوثائق", "المطلوبة", "الاستثمار",
}

ENGLISH_MARKERS = {
    "the", "need", "want", "looking", "help", "me", "invest", "business", "hello", "hi",
    "thanks", "thank", "goodbye", "bye", "cheapest", "cheap", "foreign", "difficult", "investor", "tunisia",
    "property", "workshop", "warehouse", "space", "build", "food", "sqm", "subsidies",
    "mortg", "auct", "subsi", "indus",
    "industrial", "plot", "land", "zone", "near", "port", "airport", "highway", "price",
    "subsidy", "incentive", "bank", "loan", "mortgage", "how", "what", "where", "which",
    "please", "project", "factory", "available", "compare", "cost", "with", "for", "from",
    "can", "could", "would", "buy", "purchase", "certificate", "copy",
}

FRENCH_MARKERS = {
    "je", "veux", "voudrais", "cherche", "besoin", "terrain", "lot", "zone", "industrielle",
    "pres", "près", "port", "aeroport", "aéroport", "autoroute", "prix", "subvention",
    "banque", "pret", "prêt", "hypotheque", "hypothèque", "attestation", "papier", "contrat",
    "comment", "quel", "quelle", "quels", "quelles", "combien", "pour", "dans", "avec", "une",
    "des", "les", "mon", "ma", "mes", "acheter", "acquérir", "enchères", "mainlevée", "leasing",
    "bonjour", "salut", "merci", "projet", "usine", "surface", "superficie", "dossier",
}

# Phrase-level Arabizi -> Arabic dictionary for natural Tunisian TTS (ar-TN-ReemNeural)
ARABIZI_LEXICON: dict[str, str] = {
    "3aslema": "عسلامة",
    "aslema": "عسلامة",
    "marhba": "مرحبا",
    "mar7ba": "مرحبا",
    "n7eb": "نحب",
    "nheb": "نحب",
    "7achti": "حاجتي",
    "hachti": "حاجتي",
    "3andi": "عندي",
    "andi": "عندي",
    "barcha": "برشا",
    "famma": "فما",
    "fama": "فما",
    "fammech": "فماش",
    "chnowa": "شنوة",
    "chnoua": "شنوة",
    "chnia": "شنية",
    "9addeh": "قداش",
    "9adech": "قداش",
    "win": "وين",
    "behi": "باهي",
    "brabbi": "بربي",
    "y3aychek": "يعيشك",
    "mte3": "متاع",
    "mta3": "متاع",
    "9at3a": "قطعة أرض",
    "gat3a": "قطعة أرض",
    "ardh": "أرض",
    "blasa": "بلاصة",
    "machrou3": "مشروع",
    "ma3mel": "معمل",
    "9rib": "قريب",
    "9riba": "قريبة",
    "banka": "بنكة",
    "9ardh": "قرض",
    "awra9": "أوراق",
    "nechri": "نشري",
    "nlawej": "نلوج",
    "nlawaj": "نلوج",
    "kifech": "كيفاش",
    "3lech": "علاش",
    "tawa": "توا",
    "zeda": "زادة",
    "f": "في",
    "fi": "في",
    "men": "من",
    "w": "و",
    "m3a": "مع",
    "3la": "على",
    "soum": "سوم",
    "dinar": "دينار",
    "dt": "دينار",
    "m2": "متر مربع",
    "sfax": "صفاقس",
    "mghira": "المغيرة",
    "sousse": "سوسة",
    "tunis": "تونس",
    "bizerte": "بنزرت",
    "nabeul": "نابل",
    "kairouan": "القيروان",
    "sbikha": "السبيخة",
    "manouba": "منوبة",
    "ariana": "أريانة",
    "ben arous": "بن عروس",
    "sardine": "سردين",
    "projet": "مشروع",
    "terrain": "أرض صناعية",
    "zone": "منطقة صناعية",
    "port": "ميناء",
    "subvention": "منحة الدولة",
    "disponible": "متوفر",
    "disponibles": "متوفرين",
    "lot": "مقسم",
    "lots": "مقاسم",
}

TAG_STRIP_RE = re.compile(r"\[\[(?:ZONE|LOT|CHOIX|PDF):[^\]]+\]\]")


def strip_interactive_tags(text: str) -> str:
    """Strip AFI interactive tags ([[ZONE:...]], [[LOT:...]], [[CHOIX:...]], [[PDF:...]]) for clean TTS."""
    def _replace(match: re.Match[str]) -> str:
        raw = match.group(0)[2:-2]
        parts = raw.split(":")
        tag_type = parts[0].upper()
        if tag_type in ("ZONE", "LOT") and len(parts) >= 3:
            return parts[2]
        if tag_type == "PDF" and len(parts) >= 3:
            return parts[-1]
        return ""

    cleaned = TAG_STRIP_RE.sub(_replace, text)
    cleaned = re.sub(r"[*_`#]+", "", cleaned)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def detect_language_and_script(text: str, forced_lang: str | None = None) -> dict[str, Any]:
    """Detect language (tn, ar, fr, en) and script (arabizi, arabic, latin) + RTL flag."""
    raw = (text or "").strip()
    ar_chars = len(ARABIC_CHAR_RE.findall(raw))
    lat_chars = len(LATIN_CHAR_RE.findall(raw))

    if forced_lang and forced_lang not in ("", "auto"):
        fl = forced_lang.lower().strip()
        if ar_chars > lat_chars:
            script = "arabic"
        elif fl == "tn":
            script = "arabizi"
        else:
            script = "latin"
        return {
            "lang": fl,
            "script": script,
            "rtl": script == "arabic",
            "confidence": 1.0,
        }

    # Case 0: Consult fast (< 2 ms) Tunisian Derja normalizer & lexicon bridge
    derja_info = normalize_tunisian_query(raw)
    if derja_info["is_tunisian"]:
        if ar_chars > lat_chars:
            script = "arabic"
        else:
            script = "arabizi"
        return {
            "lang": "tn",
            "script": script,
            "rtl": script == "arabic",
            "confidence": max(0.88, float(derja_info["confidence"])),
            "canonical_fr_ar": derja_info["canonical_fr_ar"],
            "matched_derja_terms": derja_info["matched_derja_terms"],
        }

    # Case 1: Primarily Arabic script -> distinguish Tunisian Arabic (tn) vs Standard Arabic (ar)
    if ar_chars > 0 and ar_chars >= lat_chars:
        tokens = set(re.findall(r"[\u0600-\u06FF]+", raw))
        tn_hits = sum(1 for m in TUNISIAN_ARABIC_MARKERS if m in tokens or m in raw)
        ar_hits = sum(1 for m in STANDARD_ARABIC_MARKERS if m in raw)
        if tn_hits > 0 and tn_hits >= ar_hits:
            return {"lang": "tn", "script": "arabic", "rtl": True, "confidence": 0.92}
        return {"lang": "ar", "script": "arabic", "rtl": True, "confidence": 0.90}

    # Case 2: Latin script -> distinguish Tunisian Arabizi (tn) vs French (fr) vs English (en)
    lower = raw.lower()
    words = re.findall(r"[a-z0-9']+", lower)
    word_set = set(words)

    en_hits = sum(1 for w in words if w in ENGLISH_MARKERS)
    fr_hits = sum(1 for w in words if w in FRENCH_MARKERS)

    # Check Arabizi digit-words (excluding surface/metric tokens like 3000m2, m2, 85%, a1, 50dt)
    arabizi_digit_words = [
        w for w in ARABIZI_WORD_RE.findall(lower)
        if not re.match(r"^(?:\d+m2|m2|a\d|gp\d|rn\d|\d+dt|\d+km|\d+k)$", w)
    ]
    tn_lex_hits = sum(
        1 for w in word_set
        if w in TUNISIAN_ARABIZI_MARKERS and len(w) >= 2 and not (w == "win" and en_hits >= 2 and not arabizi_digit_words)
    )
    # Single-letter 'f' only counts if paired with another Tunisian cue or city
    if arabizi_digit_words or tn_lex_hits >= 2 or (
        tn_lex_hits == 1 and any(
            w in word_set and not (w == "win" and en_hits >= 2)
            for w in ("n7eb", "7achti", "3andi", "barcha", "chnowa", "chnoua", "9addeh", "fama", "famma", "fammech", "9at3a", "gat3a", "brabbi", "nlawej", "win", "marhba", "kifech", "kifesh", "a5ess", "enty")
        )
    ):
        conf = 0.95 if arabizi_digit_words else 0.88
        return {"lang": "tn", "script": "arabizi", "rtl": False, "confidence": conf}

    # French accents are strong cues for French
    if re.search(r"[éèêëàâçîïôùûüœ]", lower):
        fr_hits += 2

    if en_hits > fr_hits and en_hits >= 1:
        return {"lang": "en", "script": "latin", "rtl": False, "confidence": min(0.95, 0.72 + 0.06 * en_hits)}

    return {"lang": "fr", "script": "latin", "rtl": False, "confidence": min(0.95, 0.75 + 0.05 * fr_hits)}


def arabizi_to_arabic(text: str) -> str:
    """Convert Tunisian Arabizi text to readable Arabic script for natural Tunisian TTS (ar-TN-ReemNeural)."""
    if not text:
        return ""
    cleaned = strip_interactive_tags(text)
    return transliterate_arabizi_to_arabic(cleaned)
