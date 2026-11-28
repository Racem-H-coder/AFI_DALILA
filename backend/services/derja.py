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

ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
# Arabizi digit-in-word (excluding metrics/roads like 2000m2, m2, a1, gp1, rn1, 50dt, 5km, 150k, 3d)
ARABIZI_DIGIT_WORD_RE = re.compile(r"\b(?:[a-z]*[235789][a-z]+|[a-z]+[235789][a-z]*)\b", flags=re.I)
METRIC_TOKEN_RE = re.compile(r"^(?:\d+m2|m2|a\d|gp\d|rn\d|\d+dt|\d+km|\d+k|3d|2d|\d+h)$", flags=re.I)

# Collapse 3+ repeated letters (barchaaaa -> barcha, marhbaaa -> marhba, برشاااا -> برشا)
# NEVER collapse uppercase Roman numerals like III!
ELONGATED_LATIN_RE = re.compile(r"([a-zA-Z])\1{2,}")
ROMAN_NUMERAL_RE = re.compile(r"^[IVX]{2,4}$")
ELONGATED_ARABIC_RE = re.compile(r"([\u0621-\u064A])\1{2,}")

# English words that disambiguate English "win" (verb) from Tunisian "win" (where)
ENGLISH_DISAMBIG_WORDS: set[str] = {
    "how", "can", "could", "would", "will", "the", "a", "an", "at", "to", "my",
    "your", "contract", "auction", "tender", "prize", "want", "need", "help", "what", "where",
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
    "n7eb", "nheb", "7achti", "hachti", "3andi", "andi", "barcha", "barsha",
    "win", "famma", "fama", "fammech", "famech", "mafamech", "9addeh", "9adech",
    "kadeh", "chnowa", "chnoua", "chnia", "chniya", "chkoun", "behi", "brabbi",
    "y3aychek", "3aychek", "ya3tik", "mte3", "mta3", "9at3a", "gat3a", "ardh",
    "blasa", "blassa", "sfe9es", "sfks", "tounes", "khedma", "5edma", "nechri",
    "machrou3", "ma3mel", "ma3sra", "ma3sret", "9rib", "9riba", "banka", "9ardh",
    "kridi", "krid", "awra9", "wra9", "doussi", "chahada", "chahadet", "aslema",
    "aaslema", "3aslema", "marhba", "mar7ba", "nlawej", "nlawaj", "flous",
    "melyoun", "malyoun", "min7a", "min7", "soum", "kifech", "kifesh", "kifeh",
    "ta3mel", "na3mel", "enty", "enti", "ar5es", "a5ess", "arkhes", "rkhis",
    "sghir", "sghira", "ansa", "9olli", "lkol", "najem", "najjem", "n7ot",
    "raf3", "fekki", "mazed", "yetkallef", "tetkallef", "beslema", "3lech",
    "tawa", "zeda", "moch", "mouch", "wala", "walla", "sardina", "5iyata",
    "nsej", "stokaj", "mitrou", "bghit", "talba", "y3awenni", "y3aweni",
}

# Unambiguous Tunisian Arabic-script markers (distinguish tn/arabic from Standard Arabic ar/arabic)
STRONG_TN_ARABIC_MARKERS: set[str] = {
    "فماش", "فما", "برشا", "برشة", "شنوة", "شني", "شنية", "نحب", "حاجتي",
    "وين", "قداش", "باهي", "بربي", "يعيشك", "يعطيك الصحة", "متاع", "تاع",
    "بلاصة", "نلوج", "نشري", "عسلامة", "كيفاش", "علاش", "توا", "مانيش",
    "مافماش", "هكا", "هكة", "زادة", "شكون", "يعاونني", "يعاوني", "نلقى",
    "نبدأ", "موش", "نجم", "نعمل", "نحط", "فلوس", "كريدي", "بنكة", "دوسي",
    "سوم", "أرخص", "نص هكتار", "قولي", "تتكلف", "يتكلف", "ماعنديش",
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
    (re.compile(r"(?:المقيرة|المغيرا|مغيرة|المقيره)"), "المغيرة"),
    # Only rewrite السبيكة/سبيكة when in industrial-zone/location context (NEVER corrupt سبيكة ذهب!)
    (re.compile(r"((?:في|منطقة|مقسم|أرض|ولا|القيروان)\s+)(?:السبيكة|سبيكة|السبيكه)"), r"\1السبيخة"),
    (re.compile(r"(?:السبيكة|السبيكه)(?=\s+(?:القيروان|الصناعية|منطقة|مقسم))"), "السبيخة"),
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


def normalize_orthography(text: str) -> str:
    """Collapse repeated letters (preserving Roman numerals like III), split Tunisian clitics, and normalize Arabizi variants (< 0.2 ms)."""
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
        return f"{prefix} "

    s = CLITIC_HYPHEN_RE.sub(_split_clitic, s)
    # Token-level elongation collapse (preserving Roman numerals II/III) + phonetic normalization
    parts = re.split(r"(\s+|[.,!?;:()/\-]+)", s)
    out: list[str] = []
    for part in parts:
        if not part or re.match(r"^\s+$|^[.,!?;:()/\-]+$", part):
            out.append(part)
            continue
        if ROMAN_NUMERAL_RE.match(part):
            out.append(part)
            continue
        collapsed = ELONGATED_LATIN_RE.sub(r"\1", part)
        low = collapsed.lower()
        # Preserve pure numbers and metric tokens like 2000m2, 50dt
        if low.isdigit() or METRIC_TOKEN_RE.match(low):
            out.append(collapsed)
            continue
        repl = PHONETIC_VARIANTS.get(low)
        out.append(repl if repl is not None else collapsed)
    return "".join(out)


def normalize_tunisian_query(text: str) -> dict[str, Any]:
    """Fast (< 2 ms CPU) Tunisian Derja detector & semantic bridge to canonical FR/AR terms."""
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
        }

    lex = _load_lexicon()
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

    # 1. Detect Arabizi digit-words (excluding metrics)
    arabizi_digit_words = [
        w for w in ARABIZI_DIGIT_WORD_RE.findall(low_norm)
        if not METRIC_TOKEN_RE.match(w)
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
        # Mixed Arabic + Latin: Tunisian if ANY Arabizi digit-word, strong Arabizi cue, or strong TN Arabic cue
        if arabizi_digit_words or strong_arabizi_hits or strong_ar_hits:
            is_tunisian = True
            confidence = 0.94 if (arabizi_digit_words or strong_ar_hits) else 0.88
    else:
        # Latin only — guard English "win" (verb) from triggering Tunisian "win" (where)
        en_disambig_hits = sum(1 for w in lat_tokens if w in ENGLISH_DISAMBIG_WORDS)
        eff_strong_arabizi = [
            w for w in strong_arabizi_hits
            if not (w == "win" and en_disambig_hits >= 2 and not arabizi_digit_words)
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
                "n7eb", "nheb", "7achti", "hachti", "3andi", "barcha", "chnoua",
                "chnowa", "chkoun", "9addeh", "fama", "famma", "fammech", "9at3a", "gat3a", "brabbi",
                "nlawej", "win", "marhba", "3aslema", "kifech", "ar5es", "a5ess",
                "enty", "melyoun", "flous", "soum", "ma3sret", "ma3sra", "sghir",
                "banka", "kridi", "doussi", "awra9", "mazed", "fekki", "ya3tik",
                "y3aychek", "beslema", "bghit", "najem", "sardina", "5iyata",
            }
            or extra_arabizi_hits
        ):
            is_tunisian = True
            detected_script = "arabizi"
            confidence = 0.88

    # 3. Build canonical_fr_ar expansion (preserving numbers, units, and city names)
    matched_terms: list[dict[str, str]] = []
    expanded = norm

    # 3a. Expand Tunisian numeric unit idioms cleanly:
    #   - Explicit dinar ("2 مليون دينار", "1 million DT") -> N * 1,000,000 DT
    #   - Bare Tunisian "50 melyoun" / "50 مليون" (no dinar after) -> N * 1,000 DT (millimes)
    #   - Bare Tunisian "1 malyar" / "1 milliard" / "1 مليار" (no dinar after) -> N * 1,000,000 DT (millimes)
    def _explicit_million_dinar_repl(m: re.Match[str]) -> str:
        val = int(float(m.group(1).replace(",", ".")) * 1_000_000)
        matched_terms.append({"term": m.group(0), "canonical": f"{val} DT", "source": "unit"})
        return f"{val} DT"

    expanded = re.sub(
        r"\b(\d+(?:[.,]\d+)?)\s*(?:millions?|مليون|ملايين)\s*(?:dt|tnd|dinars?|دينار)\b",
        _explicit_million_dinar_repl,
        expanded,
        flags=re.I,
    )

    def _melyoun_repl(m: re.Match[str]) -> str:
        val = int(float(m.group(1).replace(",", ".")) * 1000)
        matched_terms.append({"term": m.group(0), "canonical": f"{val} DT", "source": "unit"})
        return f"{val} DT"

    expanded = re.sub(
        r"\b(\d+(?:[.,]\d+)?)\s*(?:melyoun|malyoun|mlayen|مليون|ملايين)(?!\s*(?:dt|tnd|dinars?|دينار))\b",
        _melyoun_repl,
        expanded,
        flags=re.I,
    )

    def _malyar_repl(m: re.Match[str]) -> str:
        val = int(float(m.group(1).replace(",", ".")) * 1_000_000)
        matched_terms.append({"term": m.group(0), "canonical": f"{val} DT", "source": "unit"})
        return f"{val} DT"

    expanded = re.sub(
        r"\b(\d+(?:[.,]\d+)?)\s*(?:melyar|malyar|milliard|مليار)(?!\s*(?:dt|tnd|dinars?|دينار))\b",
        _malyar_repl,
        expanded,
        flags=re.I,
    )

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

    # 3d. Token-level Arabizi & Arabic Derja expansion
    arabizi_canon_map: dict[str, str] = lex["arabizi_to_canonical"]
    parts = re.split(r"(\s+|[.,!?;:()/\-]+)", expanded)
    bridged_parts: list[str] = []
    seen_terms = {m["term"] for m in matched_terms}

    for part in parts:
        if not part or re.match(r"^\s+$|^[.,!?;:()/\-]+$", part):
            bridged_parts.append(part)
            continue
        low = part.lower()
        # Keep numbers, surfaces, metrics intact
        if low.isdigit() or METRIC_TOKEN_RE.match(low):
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
    }


def transliterate_arabizi_to_arabic(text: str) -> str:
    """Convert Tunisian Arabizi text into natural, well-pronounced Tunisian Arabic using data/derja_lexicon.json."""
    if not text:
        return ""
    lex = _load_lexicon()
    arabizi_to_ar: dict[str, str] = lex["arabizi_to_ar"]

    # 1. Orthography normalization (collapses barchaaaa -> barcha, kifesh -> kifech)
    cleaned = normalize_orthography(text)

    # 2. Multi-word phrase replacement (longest first)
    for pat, _phrase_key, meta in _PHRASE_PATTERNS:
        ar_val = meta.get("ar", "")
        if ar_val and pat.search(cleaned):
            cleaned = pat.sub(ar_val, cleaned)

    # 3. Token-level lexicon lookup + character-level Arabizi fallback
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
        # Preserve official acronyms
        if low in ("afi", "apii", "apia", "tia", "anpe", "sicad"):
            out.append(tok.upper())
            continue
        if low in arabizi_to_ar:
            out.append(arabizi_to_ar[low])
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
        if low == "m2":
            out.append("متر مربع")
            continue
        if low == "dt":
            out.append("دينار")
            continue
        # Handle common French-Tunisian prefix el-/l' (e.g. l'afi, el-banka)
        if low.startswith("l'") and low[2:] in arabizi_to_ar:
            out.append("ال" + arabizi_to_ar[low[2:]])
            continue
        if low.startswith("el") and len(low) > 4 and low[2:] in arabizi_to_ar:
            out.append("ال" + arabizi_to_ar[low[2:]])
            continue
        # Character-level fallback for Arabizi words containing digits or unknown Tunisian words
        if ARABIZI_DIGIT_WORD_RE.search(low) or not LATIN_CHAR_RE.search(low):
            converted = "".join(char_map.get(ch, ch) for ch in low)
            out.append(converted)
        else:
            # Keep standard French/English loanwords readable (edge-tts ar-TN handles French loanwords naturally)
            out.append(tok)

    return re.sub(r"\s+", " ", "".join(out)).strip()


def clean_stt_tunisian_terms(raw_text: str) -> str:
    """Fix common Whisper STT mishearings of Tunisian industrial zones & Derja investor phrases."""
    cleaned = raw_text or ""
    for pat, repl in STT_TUNISIAN_CORRECTIONS:
        cleaned = pat.sub(repl, cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()
