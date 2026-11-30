"""Tunisian Derja Text Normalizer, Semantic Bridge & Speech Helper (< 2 ms CPU, 0 VRAM).

Uses data/derja_lexicon.json (built by backend/db/build_derja_lexicon.py) to:
  1. Collapse elongated letters (barchaaaa -> barcha) & normalize Arabizi phonetic variants
  2. Detect Tunisian Derja (arabizi | arabic | mixed) with high precision vs Standard Arabic & French
  3. Bridge Derja queries into canonical FR/AR terms (canonical_fr_ar) while preserving numbers,
     units, and city names for downstream intent, slot, and OWL ontology extraction
  4. Transliterate Arabizi -> natural Tunisian Arabic for edge-tts (ar-TN-ReemNeural)
  5. Clean common Whisper STT mishearings of Tunisian industrial zones & Derja investor phrases
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from backend.config import settings
from backend.services.quantities import parse_quantities

ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
# Arabizi digit-in-word (excluding metrics/roads/technical codes like 2000m2, m2, a1, gp1, rn1, 50dt, 5km, 150k, 3d, B2B, ISO9001, 4G, 5G)
ARABIZI_DIGIT_WORD_RE = re.compile(r"\b(?:[a-z]*[235789][a-z]+|[a-z]+[235789][a-z]*)\b", flags=re.I)
METRIC_TOKEN_RE = re.compile(
    r"^(?:\d+(?:[.,]\d+)?m[2²]|m[2²]|a\d+|gp\d+|rn\d+|\d+(?:[.,]\d+)?dt(?:/m[2²])?|\d+(?:[.,]\d+)?km|\d+(?:[.,]\d+)?k|\d+(?:[.,]\d+)?ml|3d|2d|4g|5g|b2b|b2c|b2g|c2b|iso\d+|\d+h|lot[-_]?\d+)$",
    flags=re.I,
)
# Case-sensitive uppercase alphanumeric codes (ISO9001, B2B, 3D, 4G, 5G, A1, GP1, RN1, C2B, X99, etc.)
TECH_CODE_RE = re.compile(r"^(?:[A-Z]{1,5}\d+[A-Z0-9]*|\d+[A-Z]{1,3}|[A-Z]\d[A-Z])$")
# Official acronyms preserved across normalization, detection, ontology & TTS
OFFICIAL_ACRONYMS: set[str] = {
    "afi", "apii", "apia", "tia", "anpe", "sicad", "fipa", "ins", "dt", "tnd", "mdt", "rne", "gmg", "tfp",
}

# Collapse 3+ repeated letters (barchaaaa -> barcha, marhbaaa -> marhba, برشاااا -> برشا)
# NEVER collapse Roman numerals in ANY casing (II, III, IV, ii, iii, iv)!
ELONGATED_LATIN_RE = re.compile(r"([a-zA-Z])\1{2,}")
ROMAN_NUMERAL_RE = re.compile(r"^(?:ii|iii|iv|vi|vii|viii)$", flags=re.I)
ELONGATED_ARABIC_RE = re.compile(r"([\u0621-\u064A])\1{2,}")

# Protected span patterns (immutable offsets preserved through normalization, detection, ontology & TTS)
_PROTECTED_SPAN_RE = re.compile(
    r"(?P<url>https?://[^\s\])>\"',;]+)"
    r"|(?P<email>[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})"
    r"|(?P<phone>(?:\+216[\s.-]?)?\b\d{2}[\s.-]?\d{3}[\s.-]?\d{3}\b)"
    r"|(?P<zone_roman>\b(?:mghira|el\s+mghira|soliman|sbikha|utique|enfidha|zarzis|borj\s+cedria)\s+(?:iii|ii|iv)\b)"
    r"|(?P<unit_num>\b\d+(?:[.,]\d+)?\s*(?:dt\s*/\s*m[2²]|m[2²]|ml|km|ha)\b)"
    r"|(?P<tech_ci>\b(?:iso\d+|b2b|b2c|b2g|c2b|3d|2d|4g|5g|a\d+|gp\d+|rn\d+|lot[-_]?\d+)\b)"
    r"|(?P<roman>\b(?:iii|ii|iv)\b)",
    flags=re.I,
)


def is_protected_code(token: str) -> bool:
    """Return True if token is a casing-invariant Roman numeral, road/tech/product code, metric, or official acronym."""
    t = (token or "").strip()
    if not t:
        return False
    low = t.lower()
    return bool(
        ROMAN_NUMERAL_RE.match(t)
        or METRIC_TOKEN_RE.match(low)
        or TECH_CODE_RE.match(t)
        or re.fullmatch(r'\d+(?:[.,]\d+)?[xyz](?:\^?\d+)?', low)
        or low in OFFICIAL_ACRONYMS
    )


def find_protected_spans(text: str) -> list[dict[str, Any]]:
    """Identify immutable protected spans with character offsets in original_text."""
    raw = text or ""
    spans: list[dict[str, Any]] = []
    seen_ranges: list[tuple[int, int]] = []
    for m in _PROTECTED_SPAN_RE.finditer(raw):
        s, e = m.span()
        if any(not (e <= cs or s >= ce) for cs, ce in seen_ranges):
            continue
        kind = m.lastgroup or "protected"
        seen_ranges.append((s, e))
        spans.append({"kind": kind, "text": raw[s:e], "start": s, "end": e})
    # Also catch case-sensitive uppercase alphanumeric codes not covered above
    for m in re.finditer(r"\b[A-Za-z0-9]{2,12}\b", raw):
        tok = m.group(0)
        if not TECH_CODE_RE.match(tok):
            continue
        s, e = m.span()
        if any(not (e <= cs or s >= ce) for cs, ce in seen_ranges):
            continue
        seen_ranges.append((s, e))
        spans.append({"kind": "tech_code", "text": tok, "start": s, "end": e})
    spans.sort(key=lambda x: x["start"])
    return spans

# English words that disambiguate English "win" (verb) from Tunisian "win" (where)
ENGLISH_DISAMBIG_WORDS: set[str] = {
    "i", "how", "can", "could", "would", "will", "the", "a", "an", "at", "to", "my", "we", "in",
    "your", "contract", "auction", "tender", "prize", "want", "need", "help", "what", "where",
    "is", "are", "for", "of", "this", "that", "our", "they", "you", "do", "does", "did", "have",
    "has", "get", "about", "business", "project", "price", "land", "plot", "zone", "factory",
    "tunisia", "buy", "start", "please", "with", "from",
}

# High-precision phonetic / orthographic variant normalization (Arabizi token-level)
PHONETIC_VARIANTS: dict[str, str] = {
    "kifesh": "kifech",
    "kifeh": "kifech",
    "a5ess": "ar5es",
    "arkhes": "ar5es",
    "ar5as": "ar5es",
    "arkhas": "ar5es",
    "r5is": "rkhis",
    "r5isa": "rkhisa",
    "ma3sra": "ma3sret",
    "maasra": "ma3sret",
    "sfks": "sfax",
    "sfe9es": "sfax",
    "sfeks": "sfax",
    "sfa9es": "sfax",
    "mghir": "mghira",
    "mghra": "mghira",
    "lmghira": "mghira",
    "benzart": "bizerte",
    "banzart": "bizerte",
    "susa": "sousse",
    "soussa": "sousse",
    "9irwen": "kairouan",
    "9ayrawen": "kairouan",
    "sbe5a": "sbikha",
    "sbika": "sbikha",
    "slimen": "soliman",
    "gat3a": "9at3a",
    "9t3a": "9at3a",
    "9at3et": "9at3a",
    "malyoun": "melyoun",
    "mlayen": "melyoun",
    "chnowa": "chnoua",
    "chniya": "chnia",
    "hachti": "7achti",
    "7chti": "7achti",
    "nheb": "n7eb",
    "n7b": "n7eb",
    "andi": "3andi",
    "3ndi": "3andi",
    "mte3": "mta3",
    "wra9": "awra9",
    "dossi": "doussi",
    "krid": "kridi",
    "krdi": "kridi",
    "bnka": "banka",
    "9dh": "9addeh",
    "fms": "fammech",
    "blsa": "blasa",
    "slm": "salam",
    "m3ml": "ma3mel",
    "5yata": "5iyata",
    "kimya2i": "chimique",
    "kimyawi": "chimique",
    "m3sra": "ma3sret",
    "m3srt": "ma3sret",
    "min7": "min7a",
    "men7a": "min7a",
    "mouch": "moch",
    "walla": "wala",
    "amma": "ama",
    "enti": "enty",
    "aslema": "3aslema",
    "aaslema": "3aslema",
    "mar7ba": "marhba",
    "barsha": "barcha",
    "fama": "famma",
    "famech": "fammech",
    "nlawaj": "nlawej",
    "9adech": "9addeh",
    "9adeh": "9addeh",
    "kadeh": "9addeh",
    "kadech": "9addeh",
    "najjem": "najem",
    "tnajjem": "tnajem",
    "n7ott": "n7ot",
    "blassa": "blasa",
    "ouzine": "ouzina",
    "maamel": "ma3mel",
    "khiyata": "5iyata",
    "khyata": "5iyata",
    "5yata": "5iyata",
    "5edma": "khedma",
    "5adamet": "khadamet",
    "ro5sa": "rokhsa",
    "nos5a": "noskha",
    "ta5zin": "takhzin",
    "7out": "hout",
    "7adid": "hadid",
    "y3aweni": "y3awenni",
    "9oli": "9olli",
    "9ard": "9ardh",
    "rahen": "rahn",
    "kountra": "kontra",
    "besslema": "beslema",
    "mitro": "mitrou",
    "mitrouet": "mitrou",
    "tounis": "tounes",
    "benarous": "ben arous",
    "aryena": "ariana",
    "mannouba": "manouba",
    "nebel": "nabeul",
    "mestir": "monastir",
    "mahdiya": "mahdia",
    "gebes": "gabes",
    "9abes": "gabes",
    "9afsa": "gafsa",
    "zaghwen": "zaghouan",
    "9asrin": "kasserine",
    "touzer": "tozeur",
    "9bili": "kebili",
    "mednin": "medenine",
    "tatawin": "tataouine",
    "jarjis": "zarzis",
    "outik": "utique",
    "nfidha": "enfida",
}

# Unambiguous single-token Tunisian Arabizi cues (never collide with FR/EN)
STRONG_TN_ARABIZI_TOKENS: set[str] = {
    "n7eb", "nheb", "n7b", "7achti", "hachti", "7chti", "3andi", "3ndi", "andi", "barcha", "barsha",
    "win", "famma", "fama", "fammech", "famech", "famechi", "fammachi", "fms", "mafamech",
    "chfamma", "chna3mel", "chyelzem", "chyelzemni", "chmatloub", "wa9teh", "wa9tech",
    "9addeh", "9adech", "9dh", "kadeh", "chnowa", "chnoua", "chnia", "chniya", "chkoun",
    "behi", "brabbi", "y3aychek", "3aychek", "ya3tik", "mte3", "mta3",
    "9at3a", "gat3a", "kat3a", "9t3a", "ardh", "bo93a", "blasa", "blsa", "blassa", "m9assam",
    "lfoulaneya", "sfe9es", "sfks", "tounes", "khedma", "5edma", "nechri", "ne5ou",
    "machrou3", "ma3mel", "m3ml", "ma3sra", "m3sra", "ma3sret", "9rib", "9riba", "ba7dha", "bjanb", "9oddem",
    "banka", "bnka", "9ardh", "kridi", "krdi", "krid", "awra9", "wra9", "doussi", "chahada", "chahadet",
    "aslema", "aaslema", "3aslema", "marhba", "mar7ba", "nlawej", "nlawaj", "nfarkes", "ndawer",
    "flous", "melyoun", "malyoun", "melyar", "malyar", "min7a", "min7", "soum", "kifech", "kifesh", "kifeh",
    "ta3mel", "na3mel", "enty", "enti", "ar5es", "a5ess", "arkhes", "rkhis",
    "sghir", "sghira", "ansa", "9olli", "lkol", "najem", "najjem", "n7ot",
    "raf3", "fekki", "mazed", "yetkallef", "tetkallef", "beslema", "3lech",
    "tawa", "zeda", "moch", "mouch", "wala", "walla", "sardina", "5iyata", "5yata",
    "nsej", "stokaj", "mitrou", "bghit", "talba", "y3awenni", "y3aweni",
    "9aren", "9arenli", "a7sen", "5ir", "mer5es", "masmou7", "mamnou3", "bort",
    "5las", "khalas", "nkhalles", "tkhalles",
}

# Unambiguous Tunisian Arabic-script markers (distinguish tn/arabic from Standard Arabic ar/arabic)
STRONG_TN_ARABIC_MARKERS: set[str] = {
    "فماشي", "فماش", "فمش", "فما", "برشا", "برشة", "برشه", "شنوة", "شني", "شنية", "نحب", "حاجتي",
    "وين", "قداش", "باهي", "بربي", "يعيشك", "يعطيك الصحة", "متاع", "تاع",
    "بلاصة", "نلوج", "نشري", "عسلامة", "كيفاش", "علاش", "توا", "مانيش", "مانحبش", "نحبش",
    "مافماش", "هكا", "هكة", "زادة", "شكون", "يعاونني", "يعاوني", "نلقى",
    "نبدأ", "موش", "نجم", "نعمل", "نحط", "فلوس", "كريدي", "بنكة", "دوسي",
    "سوم", "أرخص", "نص هكتار", "قولي", "أعطيني", "تتكلف", "يتكلف", "ماعنديش",
    "سردينة", "خياطة", "تربية البط",
}

# Standard Arabic cues (when present with zero strong TN markers -> ar/arabic)
STANDARD_ARABIC_CUES: set[str] = {
    "أريد", "اريد", "أبحث", "ابحث", "ما هي", "كيف يمكنني", "أرغب",
    "الوكالة", "الحوافز", "إجراءات", "الوثائق", "المطلوبة", "الاستثمار",
    "للاستثمار", "الصناعي", "دينار",
    "منطقة صناعية", "مقسم صناعي", "المناطق الصناعية",
}

# Common Whisper STT mishearings of Tunisian zones & Derja investor phrases
STT_TUNISIAN_CORRECTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:Maghira|M'ghira|Meghira|El\s+Maghira)\b", flags=re.I), "Mghira"),
    (re.compile(r"\b(?:Sfaks|Asfax|Karias\s+Fax|Sfaxs|S\s+Fax)\b", flags=re.I), "Sfax"),
    (re.compile(r"\b(?:Sbika|Sbekha|Esbika)\b", flags=re.I), "Sbikha"),
    (re.compile(r"\b(?:Ben\s+Arouz|Ben\s+Arouse|Binarous)\b", flags=re.I), "Ben Arous"),
    (re.compile(r"\b(?:Ootik|Outik|Utik)\b", flags=re.I), "Utique"),
    (re.compile(r"\b(?:Solimane|Slimen|Slimane)\b", flags=re.I), "Soliman"),
    (re.compile(r"\b(?:Kayrouan|Kairawan|Kairouane)\b", flags=re.I), "Kairouan"),
    (re.compile(r"\bA\.\s*F\.\s*I\.?", flags=re.I), "AFI"),
    (re.compile(r"\bA\.\s*P\.\s*I\.\s*I\.?", flags=re.I), "APII"),
    (re.compile(r"\bA\.\s*P\.\s*I\.\s*A\.?", flags=re.I), "APIA"),
    (re.compile(r"(?:س\s*فاكس|صفاكس|سفكس|سفاقس)"), "صفاقس"),
    (re.compile(r"(?:الالمغيرة|(?<!ال)(?:المقيرة|المغيرا|مغيرة|المقيره))"), "المغيرة"),
    # Only rewrite السبيكة/سبيكة when directly adjacent to explicit industrial-zone/location context
    # (NEVER corrupt 'سبيكة ذهب' or 'في الخزانة سبيكة ذهب'!)
    (re.compile(r"((?:منطقة|مقسم|أرض|ولاية|القيروان)\s+)(?:السبيكة|سبيكة|السبيكه)"), r"\1السبيخة"),
    (re.compile(r"(?:السبيكة|السبيكه)(?=\s+(?:القيروان|الصناعية|منطقة|مقسم))"), "السبيخة"),
    (re.compile(r"((?:ولا|في)\s+)(?:السبيكة|السبيكه)(?!\s+ذهب)"), r"\1السبيخة"),
    (re.compile(r"(?:ماسرة|معصره|ماصرة)"), "معصرة"),
    (re.compile(r"(?:بن\s*عاروس|بنعروس)"), "بن عروس"),
    (re.compile(r"(?:رفع\s*اليات|رفع\s*الاياد)"), "رفع اليد"),
    (re.compile(r"(?:شهادة\s*رهان|شهاده\s*رهن)"), "شهادة رهن"),
    (re.compile(r"(?:مزاد\s*علاني|مزاد\s*اعلاني)"), "مزاد علني"),
]

_LEXICON_LOCK = threading.Lock()
_LEXICON_CACHE: dict[str, Any] | None = None
_PHRASE_PATTERNS: list[tuple[re.Pattern[str], str, dict[str, str]]] = []
_ARABIC_PHRASE_KEYS: list[str] = []


def _load_lexicon() -> dict[str, Any]:
    """Thread-safe lazy loader for data/derja_lexicon.json (0 VRAM, < 2 ms load)."""
    global _LEXICON_CACHE, _PHRASE_PATTERNS, _ARABIC_PHRASE_KEYS
    if _LEXICON_CACHE is not None:
        return _LEXICON_CACHE
    with _LEXICON_LOCK:
        if _LEXICON_CACHE is not None:
            return _LEXICON_CACHE
        path = settings.derja_lexicon_file
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        else:
            data = {}
        _LEXICON_CACHE = {
            "arabizi_to_ar": data.get("arabizi_to_ar", {}),
            "arabizi_to_canonical": data.get("arabizi_to_canonical", {}),
            "arabic_derja_to_canonical": data.get("arabic_derja_to_canonical", {}),
            "phrases": data.get("phrases", {}),
            "markers_arabizi": set(data.get("markers_arabizi", [])),
            "markers_arabic": set(data.get("markers_arabic", [])),
            "metadata": data.get("metadata", {}),
        }
        # Precompile multi-word phrase patterns (longest first) for O(1)-fast matching
        phrases_dict: dict[str, dict[str, str]] = _LEXICON_CACHE["phrases"]
        sorted_phrases = sorted(phrases_dict.items(), key=lambda kv: len(kv[0]), reverse=True)
        _PHRASE_PATTERNS = [
            (re.compile(r"(?<!\w)" + re.escape(p) + r"(?!\w)", flags=re.I), p, meta)
            for p, meta in sorted_phrases
        ]
        ar_dict: dict[str, str] = _LEXICON_CACHE["arabic_derja_to_canonical"]
        _ARABIC_PHRASE_KEYS = sorted(
            [k for k in ar_dict.keys() if " " in k],
            key=len,
            reverse=True,
        )
        return _LEXICON_CACHE


def get_lexicon_stats() -> dict[str, Any]:
    """Return metadata/counts of the loaded Derja lexicon."""
    lex = _load_lexicon()
    return dict(lex.get("metadata", {}))


# Safe Tunisian clitic prefixes (b-/l-/f-/w-) attached with hyphen or apostrophe (never corrupts French words or zone names)
CLITIC_HYPHEN_RE = re.compile(r"\b([blfw])[-'](?=[a-z0-9]{3,})", flags=re.I)

# Space-less Tunisian preposition+article contractions (expanded conditionally on Tunisian context)
TN_CONTRACTIONS: dict[str, str] = {
    "fl": "fi el",
    "fel": "fi el",
    "fil": "fi el",
    "ml": "men el",
    "mel": "men el",
    "bl": "bi el",
    "bel": "bi el",
    "ll": "li el",
    "lel": "li el",
    "wl": "w el",
    "wel": "w el",
    "3al": "3la el",
    "3l": "3la el",
}

# French words around "fil" that prove French noun usage (e.g. "au fil du temps", "fil électrique")
_FRENCH_FIL_NEIGHBORS: set[str] = {
    "au", "du", "le", "un", "de", "electrique", "électrique", "conducteur", "temps", "eau", "fer", "cuivre",
}

# Known Tunisian stems that frequently fuse with definite article 'l' (lblasa -> el blasa)
# Note: 'foulaneya' is intentionally NOT split here so 'lfoulaneya' stays a clean placeholder token!
FUSED_L_STEMS: set[str] = {
    "blasa", "blsa", "blassa", "mghira", "mghra", "banka", "bnka", "9at3a", "gat3a", "kat3a",
    "kridi", "krdi", "mazed", "mzd", "ardh", "awra9", "wra9", "bo93a", "bort", "brt", "soum",
    "min7a", "war9a", "doussi", "dossi", "ma3mel", "m3ml", "ma3sra", "m3sra",
    "machrou3", "manta9a", "zona", "matar", "mina", "flous", "dawla", "5edma", "khedma",
}

# --- Structured Pragmatics Patterns (Interrogatives, Negation, Alternatives, Corrections, Placeholders) ---
_AVAILABILITY_Q_RE = re.compile(
    r"(?:\b(?:fama|famma|fammech|famech|famechi|fammachi|fms|chfamma)\b|(?:فماشي|فماش|فما|شفما))",
    flags=re.I,
)
_NEGATIVE_AVAILABILITY_RE = re.compile(
    r"(?:\b(?:mafamech|mafammech|ma\s+fama\s*ch|ma\s+famma\s*ch|ma\s+fammech|ma\s+famech)\b|(?:مافماش|ما\s+فماش))",
    flags=re.I,
)
_PERMISSION_Q_RE = re.compile(
    r"(?:\b(?:najem|najjem|tnajem|yetsir|ysir|masmou7|mer5es|puis[\-\s]je|est[\-\s]ce\s+possible|can\s+i|is\s+it\s+(?:allowed|permitted))\b|"
    r"(?:نجم|يصير|مسموح|مرخص|هل\s+يمكن))",
    flags=re.I,
)
_NEGATED_POSSESSION_RE = re.compile(
    r"(?:\b(?:ma3andich|ma\s+3andich|ma3ndich|ma\s+3ndich|maandich)\b|(?:ماعنديش|ما\s+عنديش))",
    flags=re.I,
)
_NEGATED_ACTIVITY_RE = re.compile(
    r"(?:man7eb(?:e)?ch|ma\s+n7eb(?:e)?ch|ma\s+nheb(?:e)?ch|m(?:o|ou)ch|men\s+ghir|pas\s+d[e']\s*|sans\s+|not\s+|no\s+|ما\s*نحبش|موش|بدون|من\s+غير)\s*"
    r"(?:un[e]?\s+|el\s+)?(huilerie|ma3sret(?:\s+zit)?|ma3sra|m3sret(?:\s+zt)?|chimique|chimie|kimya2i|kimyawi|polluant\w*|textile|5iyata|sardine|sardina|معصرة(?:\s+زيت)?|كيميائي|كيمياء)",
    flags=re.I,
)
_NEGATED_PLACE_RE = re.compile(
    r"(?:pas\s+[àa]|sauf|hors|not\s+in|except|men\s+ghir|man7eb(?:e)?ch(?:\s+(?:f|fi))?|ma\s+n7eb(?:e)?ch(?:\s+(?:f|fi))?|ma\s+nheb(?:e)?ch(?:\s+(?:f|fi))?|manich\s+nlawej\s+(?:f|fi)|m(?:o|ou)ch(?:\s+(?:f|fi))?|موش\s+في|مش\s+في|ما\s*نحبش(?:\s+في)?|ليس\s+في)\s+([A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF'\- ]{3,25})",
    flags=re.I,
)


def strip_negated_activity_spans(text: str) -> str:
    """Remove explicitly negated activity spans BEFORE semantic bridging or ontology matching."""
    return re.sub(r"\s+", " ", _NEGATED_ACTIVITY_RE.sub(" ", text or "")).strip()
_MA_NEGATION_RE = re.compile(
    r"(?:\bma\s+(?:n7eb\w*|nheb\w*|3andi\w*|fama\w*|famma\w*|fammech|famech|najem\w*|tnajem\w*|tji\w*|temchi\w*|ysir\w*|yetsir\w*|ne5ou\w*|nechri\w*|nlawej\w*|nfarkes\w*|bghit\w*|3and\w*)\b|"
    r"\b(?:man7ebch|manhebch|ma3andich|mafamech|mafammech|manajemch|manich|mahouch|mahich)\b|"
    r"(?:ما\s+(?:نحبش|عنديش|فماش|نجمش|نلوجش|نشريش)|مانحبش|ماعنديش|مافماش|مانيش))",
    flags=re.I,
)
_MA_WATER_RE = re.compile(
    r"(?:\b(?:el\s+ma|l['’]ma|ma\s+w\s+(?:dhaw|gaz|électricité|electricite)|(?:dhaw|gaz|électricité|electricite)\s+w\s+(?:el\s+)?ma|eau\s+potable)\b|"
    r"(?:الماء|ماء\s+صالح|ماء\s+و\s*ضو|ضو\s+و\s*ماء))",
    flags=re.I,
)
_ALTERNATIVE_RE = re.compile(
    r"(?:\b(?:wala|walla|ou|or)\b|(?:ولا|أو))",
    flags=re.I,
)
_CORRECTION_RE = re.compile(
    r"(?:non\s+finalement|en\s+fait\s+non|en\s+fait\s+je\s+pr[eé]f[eè]re|je\s+pr[eé]f[eè]re\s+finalement|plut[ôo]t(?!\s+que)|actually\s+no|no\s+actually|actually\s+i\s+prefer|le\s+le(?:\s+fel\s+7a9i9a)?|la\s+la(?:\s+fel\s+7a9i9a)?|baddelt\s+rayi|fel\s+7a9i9a|لا\s+لا\s+في\s+الحقيقة|لا\s+في\s+الحقيقة)\s*[:,.\-–—]?\s*(.+)",
    flags=re.I,
)
_PLACEHOLDER_LOCATION_RE = re.compile(
    r"(?:\b(?:(?:blasa|blassa|blsa|manta9a|zona)\s+)?(?:l['’]?|el\s+)?foulan(?:eya|iya|i|a)\b|"
    r"(?:(?:البلاصة|بلاصة|المكان|المنطقة)\s+)?(?:الفلانية|الفلاني|فلانية|فلاني))",
    flags=re.I,
)


def analyze_tunisian_pragmatics(raw_text: str, normalized_text: str) -> dict[str, Any]:
    """Separate interrogatives, negation, ma-disambiguation, alternatives, corrections, and placeholders."""
    raw = raw_text or ""
    norm = normalized_text or raw
    has_qmark = ("?" in raw) or ("؟" in raw)

    # 1. Availability question vs negative question vs no-availability assertion
    has_neg_avail = bool(_NEGATIVE_AVAILABILITY_RE.search(raw) or _NEGATIVE_AVAILABILITY_RE.search(norm))
    has_avail_cue = bool(_AVAILABILITY_Q_RE.search(raw) or _AVAILABILITY_Q_RE.search(norm))
    # Crucial: famechi / fammech (without preceding "ma") is ALWAYS an availability question, NEVER "nothing available"!
    is_negative_question = has_neg_avail and has_qmark
    has_no_availability_assertion = has_neg_avail and not has_qmark
    is_availability_question = (has_avail_cue and not has_neg_avail) or is_negative_question

    # 2. Permission question
    is_permission_question = bool(_PERMISSION_Q_RE.search(raw) or _PERMISSION_Q_RE.search(norm))

    # 3. Negated preferences (activities, places, possession)
    negated_activities = [m.group(1).strip() for m in _NEGATED_ACTIVITY_RE.finditer(raw)]
    if not negated_activities and norm != raw:
        negated_activities = [m.group(1).strip() for m in _NEGATED_ACTIVITY_RE.finditer(norm)]
    negated_places = [m.group(1).strip() for m in _NEGATED_PLACE_RE.finditer(raw)]
    negated_possession = bool(_NEGATED_POSSESSION_RE.search(raw) or _NEGATED_POSSESSION_RE.search(norm))

    # 4. Contextual disambiguation of "ma" (negation vs water utility)
    has_ma_neg = bool(_MA_NEGATION_RE.search(raw) or _MA_NEGATION_RE.search(norm))
    has_ma_water = bool(_MA_WATER_RE.search(raw) or _MA_WATER_RE.search(norm))
    if has_ma_neg and has_ma_water:
        ma_sense = "both"
    elif has_ma_neg:
        ma_sense = "negation"
    elif has_ma_water:
        ma_sense = "water"
    else:
        ma_sense = "none"

    # 5. Alternatives
    alt_match = _ALTERNATIVE_RE.search(raw)
    has_alternatives = bool(alt_match)
    alternative_connector = alt_match.group(0) if alt_match else None

    # 6. Self-corrections
    corr_match = _CORRECTION_RE.search(raw)
    has_correction = bool(corr_match and len(corr_match.group(1).strip()) >= 3)
    superseded_text = raw[:corr_match.start()].strip() if has_correction and corr_match else None
    active_text = corr_match.group(1).strip() if has_correction and corr_match else None

    # 7. Unspecified-location placeholders (lfoulaneya / البلاصة الفلانية)
    placeholder_terms = [m.group(0).strip() for m in _PLACEHOLDER_LOCATION_RE.finditer(raw)]
    has_unspecified_location = bool(placeholder_terms)

    return {
        "interrogatives": {
            "is_availability_question": is_availability_question,
            "is_permission_question": is_permission_question,
            "is_negative_question": is_negative_question,
        },
        "negation": {
            "has_no_availability_assertion": has_no_availability_assertion,
            "negated_activities": negated_activities,
            "negated_places": negated_places,
            "negated_possession": negated_possession,
        },
        "ma_sense": ma_sense,
        "alternatives": {
            "has_alternatives": has_alternatives,
            "connector": alternative_connector,
        },
        "corrections": {
            "has_correction": has_correction,
            "superseded_text": superseded_text,
            "active_text": active_text,
        },
        "placeholders": {
            "has_unspecified_location": has_unspecified_location,
            "terms": placeholder_terms,
        },
    }


def normalize_orthography(text: str) -> str:
    """Collapse repeated letters (preserving Roman numerals in ANY casing & protected codes),
    contextually split Tunisian clitics/contractions, and normalize Arabizi variants (< 0.3 ms)."""
    if not text:
        return ""
    s = ELONGATED_ARABIC_RE.sub(r"\1", text)
    # Split Tunisian clitics like b-soum -> b soum, f-sfax -> f sfax, w-n7eb -> w n7eb, l-banka -> l banka
    # while preserving French elisions (l'AFI, l'industrie) and acronyms/hyphenated terms (B-to-B)
    def _split_clitic(m: re.Match[str]) -> str:
        prefix = m.group(1).lower()
        rest_start = m.end()
        next_ch = s[rest_start:rest_start + 1].lower()
        if m.group(0).endswith("'") and prefix == "l" and next_ch in "aeiouyéèêàh":
            return m.group(0)
        if m.group(1).isupper() and m.group(0).endswith("-"):
            return m.group(0)
        return f"{prefix} "

    s = CLITIC_HYPHEN_RE.sub(_split_clitic, s)

    # Pre-check whether the sentence has plausible Tunisian context for ambiguous contractions ('fil', 'ml')
    raw_low_tokens = re.findall(r"[a-z0-9']+", s.lower())
    has_tn_cue_in_sentence = any(
        t in STRONG_TN_ARABIZI_TOKENS
        or (bool(ARABIZI_DIGIT_WORD_RE.fullmatch(t)) and not is_protected_code(t))
        for t in raw_low_tokens
    ) or bool(ARABIC_CHAR_RE.search(s))

    # Token-level elongation collapse (preserving Roman numerals in ANY casing & protected codes) + clitic + phonetic normalization
    parts = re.split(r"(\s+|[.,!?;:()/\-]+)", s)
    # Track previous/next non-whitespace word tokens for contextual disambiguation of 'fil' and 'ml'
    word_indices = [i for i, p in enumerate(parts) if p and not re.match(r"^\s+$|^[.,!?;:()/\-]+$", p)]
    pos_in_words = {idx: pos for pos, idx in enumerate(word_indices)}

    out: list[str] = []
    for idx, part in enumerate(parts):
        if not part or re.match(r"^\s+$|^[.,!?;:()/\-]+$", part):
            out.append(part)
            continue
        if is_protected_code(part):
            out.append(part)
            continue
        collapsed = ELONGATED_LATIN_RE.sub(r"\1", part)
        low = collapsed.lower()
        # Preserve pure numbers and protected codes after collapse check
        if low.isdigit() or is_protected_code(collapsed):
            out.append(collapsed)
            continue

        # Context-aware Tunisian preposition+article contractions
        if low in TN_CONTRACTIONS:
            wpos = pos_in_words.get(idx, -1)
            prev_w = parts[word_indices[wpos - 1]].lower() if wpos > 0 else ""
            next_w = parts[word_indices[wpos + 1]].lower() if 0 <= wpos < len(word_indices) - 1 else ""
            if low == "ml":
                # "500 ml" is millilitres, NEVER "men el"!
                if prev_w.isdigit() or re.match(r"^\d+(?:[.,]\d+)?$", prev_w):
                    out.append(collapsed)
                    continue
                if has_tn_cue_in_sentence or next_w in FUSED_L_STEMS or next_w in STRONG_TN_ARABIZI_TOKENS:
                    out.append(TN_CONTRACTIONS[low])
                    continue
                out.append(collapsed)
                continue
            if low == "fil":
                # French "au fil du temps", "fil électrique" must NOT become "fi el"!
                if prev_w in _FRENCH_FIL_NEIGHBORS or next_w in _FRENCH_FIL_NEIGHBORS or not has_tn_cue_in_sentence:
                    out.append(collapsed)
                    continue
                out.append(TN_CONTRACTIONS[low])
                continue
            if has_tn_cue_in_sentence or next_w in FUSED_L_STEMS or next_w in STRONG_TN_ARABIZI_TOKENS or low in ("fl", "fel", "3al", "3l"):
                out.append(TN_CONTRACTIONS[low])
                continue

        # Safe fused definite article l<known_tn_stem> (lblasa -> el blasa, lmghira -> el mghira)
        if low.startswith("l") and len(low) >= 4 and low[1:] in FUSED_L_STEMS:
            stem = PHONETIC_VARIANTS.get(low[1:], low[1:])
            out.append(f"el {stem}")
            continue
        repl = PHONETIC_VARIANTS.get(low)
        out.append(repl if repl is not None else collapsed)
    return "".join(out)


def normalize_tunisian_query(text: str) -> dict[str, Any]:
    """Fast (< 2 ms CPU) Tunisian Derja detector, protected-span analyzer, quantity parser & semantic bridge."""
    raw = (text or "").strip()
    if not raw:
        return {
            "original_text": "",
            "normalized_text": "",
            "detected_script": "latin",
            "is_tunisian": False,
            "confidence": 0.0,
            "canonical_fr_ar": "",
            "matched_derja_terms": [],
            "protected_spans": [],
            "quantities": parse_quantities("").to_dict(),
            "pragmatics": analyze_tunisian_pragmatics("", ""),
        }

    lex = _load_lexicon()
    protected_spans = find_protected_spans(raw)
    norm = normalize_orthography(raw)

    ar_chars = len(ARABIC_CHAR_RE.findall(norm))
    lat_chars = len(LATIN_CHAR_RE.findall(norm))
    if ar_chars > 0 and lat_chars > 0:
        detected_script = "mixed"
    elif ar_chars > 0:
        detected_script = "arabic"
    else:
        detected_script = "latin"

    low_norm = norm.lower()
    lat_tokens = re.findall(r"[a-z0-9']+", low_norm)
    ar_tokens = re.findall(r"[\u0600-\u06FF]+", norm)

    # 1. Detect Arabizi digit-words (excluding protected metrics, road codes & tech codes like ISO9001, B2B, 3D)
    raw_protected_tokens = {t.lower() for t in re.findall(r"[A-Za-z0-9]+", raw) if is_protected_code(t)}
    arabizi_digit_words = [
        w for w in ARABIZI_DIGIT_WORD_RE.findall(low_norm)
        if not is_protected_code(w) and w not in raw_protected_tokens
    ]
    strong_arabizi_hits = [w for w in lat_tokens if w in STRONG_TN_ARABIZI_TOKENS]
    lex_arabizi_markers = lex["markers_arabizi"]
    extra_arabizi_hits = [
        w for w in lat_tokens
        if w in lex_arabizi_markers and w not in strong_arabizi_hits and len(w) >= 3
    ]

    # 2. Detect Tunisian Arabic-script markers
    ar_token_set = set(ar_tokens)
    strong_ar_hits = [
        m for m in STRONG_TN_ARABIC_MARKERS
        if ((" " in m and m in norm) or (m in ar_token_set))
    ]
    std_ar_hits = [m for m in STANDARD_ARABIC_CUES if m in norm]

    # Determine is_tunisian + confidence + refined script ("arabizi" when Latin-only Tunisian)
    is_tunisian = False
    confidence = 0.0

    if detected_script == "arabic":
        if strong_ar_hits and len(strong_ar_hits) >= len(std_ar_hits):
            is_tunisian = True
            confidence = min(0.97, 0.88 + 0.03 * len(strong_ar_hits))
    elif detected_script == "mixed":
        if arabizi_digit_words or strong_arabizi_hits or strong_ar_hits:
            is_tunisian = True
            confidence = 0.94 if (arabizi_digit_words or strong_ar_hits) else 0.88
    else:
        # Latin only — guard English "win" (verb) from triggering Tunisian "win" (where)
        en_disambig_hits = sum(1 for w in lat_tokens if w in ENGLISH_DISAMBIG_WORDS)
        eff_strong_arabizi = [
            w for w in strong_arabizi_hits
            if not (w == "win" and en_disambig_hits >= 1 and not arabizi_digit_words and len(strong_arabizi_hits) == 1)
        ]
        if arabizi_digit_words:
            is_tunisian = True
            detected_script = "arabizi"
            confidence = 0.95
        elif len(eff_strong_arabizi) >= 2:
            is_tunisian = True
            detected_script = "arabizi"
            confidence = 0.92
        elif len(eff_strong_arabizi) == 1 and (
            eff_strong_arabizi[0] in {
                "n7eb", "nheb", "n7b", "7achti", "hachti", "7chti", "3andi", "3ndi", "barcha", "chnoua",
                "chnowa", "chkoun", "9addeh", "9dh", "fama", "famma", "fammech", "famech", "famechi", "fammachi",
                "fms", "chfamma", "chna3mel", "chyelzem", "chyelzemni", "chmatloub", "wa9teh",
                "9at3a", "gat3a", "kat3a", "ardh", "bo93a", "blasa", "m9assam", "ma9sem", "brabbi", "nlawej", "nfarkes", "win", "marhba", "3aslema",
                "kifech", "ar5es", "a5ess", "enty", "melyoun", "malyar", "flous", "soum", "ma3sret", "ma3sra",
                "sghir", "banka", "kridi", "doussi", "awra9", "mazed", "fekki", "ya3tik", "y3aychek",
                "beslema", "bghit", "najem", "sardina", "5iyata", "9aren", "9arenli", "ba7dha", "masmou7", "mamnou3",
            }
            or extra_arabizi_hits
        ):
            is_tunisian = True
            detected_script = "arabizi"
            confidence = 0.88

    # 3. Unified exact quantity parsing & structured pragmatics
    qty_res = parse_quantities(raw, is_tunisian_context=is_tunisian)
    pragmatics = analyze_tunisian_pragmatics(raw, norm)

    matched_terms: list[dict[str, str]] = []
    expanded = norm

    # 3a. Bridge ONLY unambiguous total-budget spans using the unified quantity parser
    budget_items = [
        it for it in qty_res.items
        if it.kind == "total_budget" and not it.needs_confirmation
        and it.interpretation_mode in ("explicit_dinar", "tunisian_millimes", "explicit_k_dt")
    ]
    for it in budget_items:
        val_str = str(int(it.value)) if it.value == it.value.to_integral_value() else str(it.value.normalize())
        canon_qty = f"{val_str} DT"
        pat_raw = re.compile(re.escape(it.raw_text), flags=re.I)
        if pat_raw.search(expanded):
            expanded = pat_raw.sub(canon_qty, expanded, count=1)
            matched_terms.append({"term": it.raw_text, "canonical": canon_qty, "source": "unit"})
        else:
            # Handle orthographic variant (e.g. malyoun -> melyoun in norm)
            norm_span = normalize_orthography(it.raw_text)
            if norm_span and re.search(re.escape(norm_span), expanded, flags=re.I):
                expanded = re.sub(re.escape(norm_span), canon_qty, expanded, count=1, flags=re.I)
                matched_terms.append({"term": it.raw_text, "canonical": canon_qty, "source": "unit"})

    # If query is clearly English/French (not Tunisian), do NOT rewrite English words like "win" -> "où"!
    if not is_tunisian and detected_script == "latin":
        return {
            "original_text": raw,
            "normalized_text": norm,
            "detected_script": detected_script,
            "is_tunisian": False,
            "confidence": round(confidence, 3),
            "canonical_fr_ar": expanded,
            "matched_derja_terms": matched_terms,
            "protected_spans": protected_spans,
            "quantities": qty_res.to_dict(),
            "pragmatics": pragmatics,
        }

    # 3b. Longest-first multi-word Arabizi phrases
    for pat, phrase_key, meta in _PHRASE_PATTERNS:
        if pat.search(expanded):
            canon = meta.get("canonical", "")
            if canon:
                expanded = pat.sub(canon, expanded)
                matched_terms.append({"term": phrase_key, "canonical": canon, "source": "phrase"})

    # 3c. Longest-first multi-word Arabic Derja phrases
    ar_canon_map: dict[str, str] = lex["arabic_derja_to_canonical"]
    for phrase_key in _ARABIC_PHRASE_KEYS:
        if phrase_key in expanded:
            canon = ar_canon_map[phrase_key]
            expanded = expanded.replace(phrase_key, f" {canon} ")
            matched_terms.append({"term": phrase_key, "canonical": canon, "source": "arabic_phrase"})

    # 3d. Token-level Arabizi & Arabic Derja expansion (protecting codes, Roman numerals, placeholders)
    arabizi_canon_map: dict[str, str] = lex["arabizi_to_canonical"]
    parts = re.split(r"(\s+|[.,!?;:()/\-]+)", expanded)
    bridged_parts: list[str] = []
    seen_terms = {m["term"] for m in matched_terms}

    for part in parts:
        if not part or re.match(r"^\s+$|^[.,!?;:()/\-]+$", part):
            bridged_parts.append(part)
            continue
        low = part.lower()
        # Keep numbers, protected codes, Roman numerals, and unspecified-location placeholders intact
        if low.isdigit() or is_protected_code(part) or low in ("lfoulaneya", "foulaneya", "الفلانية"):
            bridged_parts.append(part)
            continue
        if low in arabizi_canon_map:
            canon = arabizi_canon_map[low]
            bridged_parts.append(canon)
            if low not in seen_terms:
                seen_terms.add(low)
                matched_terms.append({"term": low, "canonical": canon, "source": "arabizi"})
            continue
        if part in ar_canon_map:
            canon = ar_canon_map[part]
            bridged_parts.append(canon)
            if part not in seen_terms:
                seen_terms.add(part)
                matched_terms.append({"term": part, "canonical": canon, "source": "arabic"})
            continue
        bridged_parts.append(part)

    canonical_fr_ar = re.sub(r"\s+", " ", "".join(bridged_parts)).strip()

    return {
        "original_text": raw,
        "normalized_text": norm,
        "detected_script": detected_script,
        "is_tunisian": is_tunisian,
        "confidence": round(confidence, 3),
        "canonical_fr_ar": canonical_fr_ar,
        "matched_derja_terms": matched_terms,
        "protected_spans": protected_spans,
        "quantities": qty_res.to_dict(),
        "pragmatics": pragmatics,
    }


# Dalila's OWN Arabizi reply vocabulary (from her Tunisian templates), so ar-TN-ReemNeural reads her answers
# in natural Tunisian Arabic. French loanwords that Tunisians say as-is (zone, lots, port, autoroute, budget,
# dispo, recherche, export) deliberately stay in Latin script.
_REPLY_ARABIZI_TO_AR: dict[str, str] = {
    "ma": "ما", "manate9": "مناطق", "manta9a": "منطقة", "sina3iya": "صناعية", "sina3i": "صناعي", "ken": "كان",
    "bech": "باش", "3la": "على", "wilaya": "ولاية", "wilayet": "ولايات", "elli": "اللي", "eli": "اللي",
    "ena": "أنا", "ana": "أنا", "n3awnek": "نعاونك", "7asb": "حسب", "misa7a": "مساحة", "rasmeya": "رسمية",
    "rasmiya": "رسمية", "moustachara": "مستشارة", "koufla": "كلفة", "imtiyezet": "امتيازات", "tanmiya": "تنمية",
    "jihawiya": "جهوية", "men": "من", "7achtek": "حاجتك", "nachat": "نشاط", "najamch": "نجمش", "na3tik": "نعطيك",
    "tal9a": "تلقى", "no3": "نوع", "biha": "بيها", "sa9f": "سقف", "hadhoma": "هاذوما", "hedhom": "هاذم",
    "hadhom": "هاذم", "bedhabt": "بالضبط", "tnesbek": "تناسبك", "mta3ek": "متاعك", "mazelt": "مازلت",
    "nwasse3": "نوسع", "t9tar7": "تقترح", "n9tar7": "نقترح", "a3tini": "أعطيني", "samahni": "سامحني",
    "nbaddel": "نبدل", "esm": "اسم", "esmha": "اسمها", "ay": "أي", "ma3louma": "معلومة", "te7seb": "تحسب",
    "ta3ref": "تعرف", "t7addedha": "تحددها", "a3mel": "أعمال", "banya": "بنية", "ta7tiya": "تحتية",
    "tchouf": "تشوف", "chouf": "شوف", "mokhtassa": "مختصة", "ta7wil": "تحويل", "kima": "كيما",
    "machrou3ek": "مشروعك", "3andek": "عندك", "3andekch": "عندكش", "tsanna3": "تصنع", "mithel": "مثلاً",
    "n9tara7li": "نقترحلي", "mochkla": "مشكلة", "ikhtar": "اختار", "boutonet": "البوتونات", "ta7t": "تحت",
    "ekteb": "اكتب", "ta3rafch": "تعرفش", "hedhi": "هاذي", "9orb": "قرب", "o5rin": "أخرين", "ijra2et": "إجراءات",
    "ta9riban": "تقريباً", "3am": "عام", "jiha": "جهة", "kif": "كيف", "kallemni": "كلمني", "mrattbin": "مرتبين",
    "a8la": "أغلى", "warritek": "وريتك", "nasi7ti": "نصيحتي", "ikhtartlek": "اخترتلك", "mnasba": "مناسبة",
    "5ater": "خاطر", "kol": "كل", "lkol": "الكل", "tounes": "تونس", "t7eb": "تحب", "nab9a": "نبقى",
    "natija": "نتيجة", "tbadlet": "تبدلت", "7atta": "حتى", "7aja": "حاجة", "deja": "ديجا", "fama": "فما",
    "famma": "فما", "mafamech": "ما فماش", "ma3andekch": "ما عندكش", "mo3ayna": "معينة", "blasa": "بلاصة",
    "m9ayda": "مقيدة", "warritek-ha": "وريتهالك", "3andi": "عندي", "net2akked": "نتأكد", "lazemni": "لازمني",
    "na3ref": "نعرف", "ghidha2iya": "غذائية", "plastique": "بلاستيك", "ar5es": "أرخص", "fel": "في", "kelma": "كلمة",
    "wa7da": "وحدة", "ta3mel": "تعمل", "9olli": "قلي", "tenzel": "تنزل", "bouton": "البوتون",
}
# Tunisian prepositions fused with the article before a noun ("fel wilaya" -> "في الولاية").
_ARTICLE_GLUE = {"el": "ال", "l": "ل", "lel": "لل", "fel": "في ال", "mel": "من ال", "bel": "بال", "wel": "وال"}


def transliterate_arabizi_to_arabic(text: str) -> str:
    """Convert Tunisian Arabizi text into natural, well-pronounced Tunisian Arabic using data/derja_lexicon.json.
    Strictly preserves protected identifiers (ISO9001, B2B, 3D, 4G, 5G, A1, GP1, RN1, Roman numerals in any casing,
    and adjacent numbers/units like 2000m2, 32DT/m2) without arbitrary character transliteration.
    """
    if not text:
        return ""
    lex = _load_lexicon()
    arabizi_to_ar: dict[str, str] = lex["arabizi_to_ar"]

    # 1. Orthography normalization (preserves Roman numerals & protected codes)
    cleaned = normalize_orthography(text)

    # 2. Multi-word phrase replacement (longest first)
    for pat, _phrase_key, meta in _PHRASE_PATTERNS:
        ar_val = meta.get("ar", "")
        if ar_val and pat.search(cleaned):
            cleaned = pat.sub(ar_val, cleaned)

    # 3. Token-level lexicon lookup + safe Arabizi fallback (NEVER corrupts product/tech codes!)
    char_map = {
        "3": "ع", "7": "ح", "9": "ق", "5": "خ", "2": "أ", "8": "غ",
        "a": "ا", "b": "ب", "c": "ك", "d": "د", "e": "ي", "f": "ف",
        "g": "ق", "h": "ه", "i": "ي", "j": "ج", "k": "ك", "l": "ل",
        "m": "م", "n": "ن", "o": "و", "p": "ب", "q": "ق", "r": "ر",
        "s": "س", "t": "ت", "u": "و", "v": "ف", "w": "و", "x": "كس",
        "y": "ي", "z": "ز",
    }

    tokens = re.split(r"(\s+|[.,!?;:()/\-]+)", cleaned)
    out: list[str] = []
    for tok in tokens:
        if not tok or re.match(r"^\s+$|^[.,!?;:()/\-]+$", tok):
            out.append(tok)
            continue
        # Already Arabic or pure number
        if ARABIC_CHAR_RE.search(tok) or tok.isdigit():
            out.append(tok)
            continue
        low = tok.lower()
        # Preserve official acronyms, Roman numerals (any casing), technical/road codes, and attached units
        if low in ("afi", "apii", "apia", "tia", "anpe", "sicad", "fipa", "ins"):
            out.append(tok.upper())
            continue
        if low == "m2":
            out.append("متر مربع")
            continue
        if low == "dt":
            out.append("دينار")
            continue
        if is_protected_code(tok):
            out.append(tok)
            continue
        if low in arabizi_to_ar:
            out.append(arabizi_to_ar[low])
            continue
        if low in _ARTICLE_GLUE:
            out.append(f"⁠{low}⁠")  # marker: glued to the following Arabic noun below
            continue
        if low in _REPLY_ARABIZI_TO_AR:
            out.append(_REPLY_ARABIZI_TO_AR[low])
            continue
        # Preserve pure Tunisian glue tokens even if not in lexicon
        if low == "f":
            out.append("في")
            continue
        if low == "b":
            out.append("ب")
            continue
        if low == "w":
            out.append("و")
            continue
        # Handle common French-Tunisian prefix el-/l' (e.g. l'afi, el-banka)
        if low.startswith("l'") and low[2:] in arabizi_to_ar:
            out.append("ال" + arabizi_to_ar[low[2:]])
            continue
        if low.startswith("el") and len(low) > 4 and low[2:] in arabizi_to_ar:
            out.append("ال" + arabizi_to_ar[low[2:]])
            continue
        # Safe character-level fallback ONLY for genuine lowercase Arabizi stems (len >= 4, Arabizi digit 3/7/9/5/8 + letters)
        # Never arbitrarily transliterate unknown product codes or uppercase alphanumeric tokens!
        if len(tok) >= 4 and tok == low and re.search(r"[37958]", low) and re.search(r"[a-z]{2,}", low):
            converted = "".join(char_map.get(ch, ch) for ch in low)
            out.append(converted)
        else:
            # Keep standard French/English loanwords & unknown codes readable intact
            out.append(tok)

    joined = "".join(out)

    def glue(m: re.Match[str]) -> str:
        article = _ARTICLE_GLUE[m.group(1)]
        nxt = m.group(2)
        if re.match(r"[؀-ۿ]", nxt):
            # Arabic noun: attach the article (drop a duplicated one: "ال" + "الكل").
            return article + (nxt[2:] if article.endswith("ال") and nxt.startswith("ال") else nxt)
        return f"{article} {nxt}"
    joined = re.sub(r"⁠(\w+)⁠\s+(\S+)", glue, joined)
    joined = re.sub(r"⁠(\w+)⁠", lambda m: _ARTICLE_GLUE[m.group(1)], joined)
    return re.sub(r"\s+", " ", joined).strip()


def clean_stt_tunisian_terms(raw_text: str) -> str:
    """Fix common Whisper STT mishearings of Tunisian industrial zones & Derja investor phrases."""
    cleaned = raw_text or ""
    for pat, repl in STT_TUNISIAN_CORRECTIONS:
        cleaned = pat.sub(repl, cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()
