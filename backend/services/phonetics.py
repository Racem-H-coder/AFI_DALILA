"""General Data-Driven Phonetic & Consonant-Skeleton Domain Resolver (0 VRAM, Read-Only afi.db).

Dynamically loads all canonical AFI domain entities from data/afi.db (read-only):
  - All 24 Tunisian governorates (FR & AR)
  - All AFI industrial zone names (FR & AR)
  - All 8 official AFI services & industrial sectors

Provides:
  1. Arabic/Tunisian consonant-skeleton normalization (strips short vowels/diacritics,
     normalizes أ/إ/آ->ا, ة->ه, ى->ي, splits fused prepositions ف/ب/ل/ال like 'فريانة' -> 'في أريانة',
     and unifies Tunisian phonetic confusions ق/غ/ك, ت/ط, س/ص, ذ/ز/ظ, د/ض).
  2. French/Latin phonetic normalization (context-gated homophones like 'de l'eau' -> 'des lots',
     'les lilas' at greeting -> 'Dalila', fused 'a'+'zone' like 'Amgira' -> 'à Mghira',
     and phonetic skeleton matching like 'Anfida' -> 'Enfidha').
  3. Confidence-Gated Recovery with Protected-Token Shield:
     - High confidence (>= 0.86 + domain context): recovers canonical entity cleanly.
     - Medium confidence (0.72..0.85): DOES NOT silently overwrite; returns suggested_correction
       and sets needs_confirmation=True.
     - Protected-Token Shield: NEVER alters technical codes (MGHIRA III, ISO9001, B2B, 3D),
       numbers/currencies, or unrelated common nouns (سبيكة ذهب).
"""

from __future__ import annotations

import difflib
import re
import sqlite3
import threading
import unicodedata
from dataclasses import dataclass
from typing import Any, Optional

from backend.config import settings
from backend.db.queries import AFI_SERVICES_CATALOG, GOVERNORATES
from backend.services.derja import is_protected_code

_AR_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_AR_WORD_RE = re.compile(r"[\u0600-\u06FF]+")
_LAT_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9']+")

# Common nouns / non-domain words that MUST NEVER be rewritten into zone/governorate names
_AR_ANTI_CORRUPT_WORDS: set[str] = {
    "ذهب", "فضة", "خزانة", "سبيكة", "سبايك", "مكتب", "سيارة", "منزل", "دار", "مدرسة",
    "الوثائق", "المطلوبة", "شهادة", "الرهن", "قرض", "مليون", "مليار", "ألفين", "ميتين",
    "عسلامة", "مرحبا", "دليلة", "نحب", "نشري", "نعمل", "أرض", "ارض", "صناعية", "قطعة",
    "مساحتها", "قداش", "السوم", "فماش", "قرب", "الوكالة", "مقسم", "منطقة", "ولاية",
}
_LAT_ANTI_CORRUPT_WORDS: set[str] = {
    "bonjour", "bonsoir", "salut", "merci", "dalila", "cherche", "veux", "voudrais", "besoin",
    "terrain", "terrains", "industriel", "industriels", "industrielle", "industrielles",
    "zone", "zones", "prix", "metre", "metres", "carre", "carres", "budget", "surface",
    "usine", "projet", "huilerie", "textile", "logistique", "recommande", "notre", "certifiee",
    "est", "sont", "pour", "dans", "avec", "sans", "quel", "quelle", "combien", "elle",
    "need", "want", "square", "meter", "meters", "plot", "land", "industrial", "available",
    "lots", "disponibles", "port", "aeroport", "autoroute", "contrat", "attestation",
}

# Short words that must never be read as a truncated place name ('à mon avis' is not Monastir).
_LAT_SHORT_STOPWORDS: set[str] = {
    "les", "des", "une", "mon", "ton", "son", "nos", "vos", "ses", "mes", "tes", "ces", "cet", "par", "sur", "pas",
    "qui", "que", "est", "ils", "leur", "lui", "moi", "toi", "nous", "vous", "tout", "bon", "bien", "sud", "nord",
    "the", "and", "for", "our", "you", "can", "new", "big", "all", "any", "one", "two", "six", "ten", "bel", "ben",
    "bir", "ain", "dar", "sidi", "oued", "el", "al", "fel", "fil", "lel", "bel", "w", "wel", "ama", "kif", "chnoua",
}
_AR_LOC_PREPS = {"في", "ف", "ب", "ل", "من", "الى", "إلى", "قرب", "بحذا", "منطقة", "ولاية", "مقسم", "أرض", "ارض"}
_LAT_LOC_PREPS = {"a", "à", "au", "aux", "en", "dans", "vers", "pres", "près", "de", "d", "in", "at", "near", "fi", "f", "zone", "et", "ou"}

# Domain context cues proving the utterance is about industrial land / AFI
_LAND_CONTEXT_RE = re.compile(
    r"(?:\b(?:terrain|lot|lots|zone|industri\w*|m[eè]tre|surface|prix|budget|usine|projet|afi|dalila|acheter|louer|invest\w*|plot|land)\b|"
    r"(?:أرض|ارض|مقسم|منطقة|صناعي|قطعة|مشروع|معمل|سوم|قداش|دليلة|مساحتها|ولاية))",
    flags=re.I,
)


def arabic_consonant_skeleton(word: str) -> str:
    """Normalize Arabic/Tunisian word to a phonetic consonant skeleton."""
    s = _AR_DIACRITICS_RE.sub("", (word or "").strip())
    if not s:
        return ""
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = s.replace("ة", "ه").replace("ى", "ي").replace("ئ", "ي").replace("ؤ", "و")
    # Strip leading definite article ال for root comparison when word is long enough
    if s.startswith("ال") and len(s) >= 5:
        s = s[2:]
    # Unify Tunisian phonetic confusions
    trans = str.maketrans({
        "غ": "ق",
        "ك": "ق",
        "ط": "ت",
        "ص": "س",
        "ذ": "ز",
        "ظ": "ز",
        "ض": "د",
    })
    s = s.translate(trans)
    # Collapse repeated chars
    s = re.sub(r"(.)\1+", r"\1", s)
    return s


def latin_phonetic_skeleton(word: str) -> str:
    """Normalize Latin/French word to a phonetic skeleton (preserving protected codes)."""
    raw = (word or "").strip()
    if not raw or is_protected_code(raw):
        return raw.lower()
    s = unicodedata.normalize("NFKD", raw)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[^a-z0-9]", "", s)
    if not s:
        return ""
    # French/Tunisian Latin phonetic equivalences
    s = s.replace("ph", "f").replace("gh", "g").replace("dh", "d").replace("kh", "k")
    s = s.replace("ch", "s").replace("sh", "s").replace("ou", "u").replace("qu", "k")
    s = s.replace("c", "k").replace("q", "k").replace("y", "i").replace("z", "s")
    s = s.replace("en", "an").replace("em", "am")
    s = s.replace("h", "")
    # Collapse repeated chars
    s = re.sub(r"(.)\1+", r"\1", s)
    return s


@dataclass(frozen=True)
class DomainEntry:
    canonical: str
    kind: str  # "governorate" | "zone" | "sector" | "service"
    lang: str  # "ar" | "lat"
    norm: str
    skeleton: str


class DynamicDomainPhoneticIndex:
    """Thread-safe lazy singleton loading all canonical entities strictly read-only from afi.db."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loaded = False
        self.ar_entries: list[DomainEntry] = []
        self.lat_entries: list[DomainEntry] = []
        self.ar_exact: set[str] = set()
        self.lat_exact: set[str] = set()
        # French zone label (casefolded) -> official Arabic label, read from afi.db (used by the Arabic TTS voice).
        self.zone_fr_to_ar: dict[str, str] = {}
        # Per-token match cache: recovery runs on every transcript, entities never change at runtime.
        self._match_cache: dict[tuple[str, str, bool], tuple[Optional[str], float, Optional[str]]] = {}

    def preload(self) -> int:
        """Build the index once (at startup) so the first transcript pays no loading cost."""
        self._ensure_loaded()
        return len(self.ar_entries) + len(self.lat_entries)

    def zone_arabic_names(self) -> dict[str, str]:
        self._ensure_loaded()
        return self.zone_fr_to_ar

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            ar_seen: set[tuple[str, str]] = set()
            lat_seen: set[tuple[str, str]] = set()

            def _add_ar(canon: str, kind: str) -> None:
                c = (canon or "").strip()
                if not c or len(c) < 3 or " " in c:
                    return
                sk = arabic_consonant_skeleton(c)
                if len(sk) < 3:
                    return
                key = (c, kind)
                if key not in ar_seen:
                    ar_seen.add(key)
                    self.ar_entries.append(DomainEntry(c, kind, "ar", c, sk))
                    self.ar_exact.add(c)

            def _add_lat(canon: str, kind: str) -> None:
                c = (canon or "").strip()
                if not c or len(c) < 4 or " " in c or is_protected_code(c):
                    return
                if c.lower() in _LAT_ANTI_CORRUPT_WORDS:
                    return
                sk = latin_phonetic_skeleton(c)
                if len(sk) < 3:
                    return
                key = (c.lower(), kind)
                if key not in lat_seen:
                    lat_seen.add(key)
                    self.lat_entries.append(DomainEntry(c, kind, "lat", c.lower(), sk))
                    self.lat_exact.add(c.lower())

            # 1. All 24 Governorates (FR & AR)
            for meta in GOVERNORATES.values():
                _add_lat(meta["fr"], "governorate")
                _add_ar(meta["ar"], "governorate")
                # Also index single-word governorate tokens if multi-word (e.g. Bouzid)
                for w in meta["ar"].split():
                    if len(w) >= 4:
                        _add_ar(w, "governorate")

            # 2. All AFI Industrial Zones dynamically from data/afi.db (STRICTLY READ-ONLY URI!)
            db_path = settings.db_file
            if db_path.exists():
                try:
                    uri = f"file:{db_path.as_posix()}?mode=ro"
                    conn = sqlite3.connect(uri, uri=True)
                    rows = conn.execute(
                        "SELECT zone_libelle_francais, zone_libelle_arabe FROM zones"
                    ).fetchall()
                    conn.close()
                    for zfr, zar in rows:
                        if zfr and zar:
                            key_fr = re.sub(r"\s+", " ", str(zfr)).strip().casefold()
                            ar_label = re.sub(r"\s+", " ", str(zar)).strip()
                            # Prefer the most explicit Arabic label (e.g. 'قابس 1 و 2 و 3' over 'قابس').
                            if len(ar_label) > len(self.zone_fr_to_ar.get(key_fr, "")):
                                self.zone_fr_to_ar[key_fr] = ar_label
                        if zfr:
                            # Format title-case clean token (skip Roman numerals & generic words)
                            for tok in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", str(zfr)):
                                low = tok.lower()
                                if low in ("zone", "industrielle", "extension", "pole", "technopole", "el", "ben", "sidi", "bir", "borj", "dar", "ain", "oued"):
                                    continue
                                _add_lat(tok.capitalize() if tok.isupper() else tok, "zone")
                        if zar:
                            for tok in _AR_WORD_RE.findall(str(zar)):
                                if len(tok) >= 4 and tok not in ("منطقة", "الصناعية", "صناعية", "توسعة", "سيدي", "برج", "وادي"):
                                    _add_ar(tok, "zone")
                except Exception:
                    pass

            # 3. Industrial Sectors & Official AFI Services
            for sec_lat, sec_ar in [
                ("textile", "نسيج"), ("huilerie", "معصرة"), ("agroalimentaire", "غذائية"),
                ("logistique", "لوجستيك"), ("plasturgie", "بلاستيك"), ("mécanique", "ميكانيك"),
                ("électronique", "إلكترونيك"), ("pharmaceutique", "أدوية"), ("solaire", "شمسية"),
                ("recyclage", "رسكلة"), ("conserverie", "تصبير"), ("sardine", "سردين"),
                ("budget", "ميزانية"), ("projet", "مشروع"),
            ]:
                _add_lat(sec_lat, "sector")
                _add_ar(sec_ar, "sector")

            for svc in AFI_SERVICES_CATALOG.values():
                for kw in svc.get("keywords", []):
                    if _AR_WORD_RE.fullmatch(kw):
                        _add_ar(kw, "service")
                    elif re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ]{5,}", kw):
                        _add_lat(kw, "service")

            self._loaded = True

    def _best_ar_match(self, token: str, *, allow_fused_prep: bool = True) -> tuple[Optional[str], float, Optional[str]]:
        """Return (canonical_replacement, score, prep_prefix) for an Arabic token (cached)."""
        key = ("ar", token, allow_fused_prep)
        hit = self._match_cache.get(key)
        if hit is None:
            hit = self._best_ar_match_uncached(token, allow_fused_prep=allow_fused_prep)
            if len(self._match_cache) > 20000:
                self._match_cache.clear()
            self._match_cache[key] = hit
        return hit

    def _best_ar_match_uncached(self, token: str, *, allow_fused_prep: bool = True) -> tuple[Optional[str], float, Optional[str]]:
        self._ensure_loaded()
        clean = _AR_DIACRITICS_RE.sub("", token).strip()
        if len(clean) < 3 or clean in _AR_ANTI_CORRUPT_WORDS or clean in self.ar_exact:
            return None, 0.0, None

        # Check fused preposition + place (e.g. فريانة -> في أريانة, الفريانة -> في أريانة, بصفاقس -> ب صفاقس)
        candidates_to_test: list[tuple[str, Optional[str]]] = [(clean, None)]
        if allow_fused_prep and len(clean) >= 5:
            if clean.startswith("في") and len(clean) >= 5:
                candidates_to_test.append((clean[2:], "في"))  # Whisper glue: 'فيقابس' -> 'في قابس'
            if clean.startswith("الف") and len(clean) >= 6:
                candidates_to_test.append((clean[3:], "في"))
            elif clean[0] == "ف" and not clean.startswith("في"):
                candidates_to_test.append((clean[1:], "في"))
            elif clean[0] in ("ب", "ل") and not clean.startswith("بن"):
                candidates_to_test.append((clean[1:], clean[0]))

        best_canon: Optional[str] = None
        best_score = 0.0
        best_prep: Optional[str] = None

        for cand, prep in candidates_to_test:
            # Strip trailing attached pronoun ها/ه when checking zone roots (e.g. سبيخها -> سبيخة)
            cand_variants = [cand]
            if cand.endswith("ها") and len(cand) >= 5:
                cand_variants.append(cand[:-2] + "ة")
            for cv in cand_variants:
                sk = arabic_consonant_skeleton(cv)
                if len(sk) < 3:
                    continue
                for entry in self.ar_entries:
                    if abs(len(entry.skeleton) - len(sk)) > 2:
                        continue
                    matcher = difflib.SequenceMatcher(None, sk, entry.skeleton)
                    prefix_hit = entry.skeleton.startswith(sk) and len(sk) >= 4 and len(entry.skeleton) - len(sk) == 1
                    if not prefix_hit and matcher.real_quick_ratio() < 0.72:
                        continue
                    score = matcher.ratio()
                    # Exact prefix boost for dropped final consonant (e.g. بنزر -> بنزرت)
                    if entry.skeleton.startswith(sk) and len(sk) >= 4 and len(entry.skeleton) - len(sk) == 1:
                        score = max(score, 0.91)
                    if score > best_score:
                        best_score = score
                        best_canon = entry.canonical
                        best_prep = prep

        return best_canon, round(best_score, 3), best_prep

    def _best_lat_match(self, token: str, *, allow_fused_a: bool = True, allow_short: bool = False) -> tuple[Optional[str], float, Optional[str]]:
        """Return (canonical_replacement, score, prep_prefix) for a Latin token (cached)."""
        key = ("lat", token, allow_fused_a, allow_short)
        hit = self._match_cache.get(key)
        if hit is None:
            hit = self._best_lat_match_uncached(token, allow_fused_a=allow_fused_a, allow_short=allow_short)
            if len(self._match_cache) > 20000:
                self._match_cache.clear()
            self._match_cache[key] = hit
        return hit

    def _best_lat_match_uncached(self, token: str, *, allow_fused_a: bool = True, allow_short: bool = False) -> tuple[Optional[str], float, Optional[str]]:
        self._ensure_loaded()
        if not token or is_protected_code(token):
            return None, 0.0, None
        low = token.lower()
        if low in _LAT_ANTI_CORRUPT_WORDS or low in self.lat_exact or low in _LAT_SHORT_STOPWORDS:
            return None, 0.0, None
        if re.search(r"\d", low):
            return None, 0.0, None
        if len(token) < 4:
            # Truncated place names ('sfa' -> Sfax): only a UNIQUE governorate/zone prefix, only when the caller
            # proved a location context (after a place preposition inside a land request).
            if not allow_short or len(token) != 3:
                return None, 0.0, None
            sk = latin_phonetic_skeleton(token)
            owners = {e.canonical for e in self.lat_entries
                      if e.kind in ("governorate", "zone") and e.skeleton.startswith(sk) and len(e.skeleton) - len(sk) <= 2}
            return (next(iter(owners)), 0.87, None) if len(owners) == 1 else (None, 0.0, None)

        candidates_to_test: list[tuple[str, Optional[str]]] = [(token, None)]
        # Fused French 'à' + zone name (e.g. 'Amgira' -> 'à Mghira', 'Asfax' -> 'à Sfax')
        if allow_fused_a and low.startswith("a") and len(low) >= 5:
            candidates_to_test.append((token[1:], "à"))

        best_canon: Optional[str] = None
        best_score = 0.0
        best_prep: Optional[str] = None

        for cand, prep in candidates_to_test:
            sk = latin_phonetic_skeleton(cand)
            if len(sk) < 3:
                continue
            for entry in self.lat_entries:
                if abs(len(entry.skeleton) - len(sk)) > 2:
                    continue
                prefix_hit = entry.skeleton.startswith(sk) and len(sk) >= 4 and len(entry.skeleton) - len(sk) <= 2
                matcher = difflib.SequenceMatcher(None, sk, entry.skeleton)
                if not prefix_hit and matcher.real_quick_ratio() < 0.72:
                    continue
                score = matcher.ratio()
                if prefix_hit:
                    score = max(score, 0.89)
                if score > best_score:
                    best_score = score
                    best_canon = entry.canonical
                    best_prep = prep

        return best_canon, round(best_score, 3), best_prep

    def recover_transcript(self, text: str) -> dict[str, Any]:
        """Apply confidence-gated phonetic recovery with Protected-Token Shield.

        Returns:
          {
            "text": recovered_text,
            "applied_recoveries": [...],
            "suggestions": [{"raw": ..., "suggested": ..., "confidence": ...}],
          }
        """
        raw = (text or "").strip()
        if not raw:
            return {"text": "", "applied_recoveries": [], "suggestions": []}

        has_land_ctx = bool(_LAND_CONTEXT_RE.search(raw))
        applied: list[dict[str, Any]] = []
        suggestions: list[dict[str, Any]] = []
        working = raw

        # "de l'eau" is a real request ("terrain avec de l'eau") unless grammar proves "des lots":
        # an agreeing lot adjective right after it ("de l'eau industriels/disponibles"). Otherwise only suggest.
        if has_land_ctx and re.search(r"\bde\s+l['’]eau\b", working, flags=re.I):
            lot_grammar = re.compile(r"\bde\s+l['’]eau(?=\s+(?:industriels?|disponibles?|libres?|vacants?|viabilis[ée]s?)\b)", flags=re.I)
            water_need = re.search(r"\b(?:avec|sans|acc[eè]s|besoin|alimentation|r[ée]seau|raccord\w*|point|consommation|traitement)\b[^.?!]{0,12}\bde\s+l['’]eau\b", working, flags=re.I)
            if lot_grammar.search(working) and not water_need:
                working = lot_grammar.sub("des lots", working)
                applied.append({"rule": "homophone_lots", "replacement": "des lots"})
            elif not water_need:
                suggestions.append({"raw": "de l'eau", "suggested": "des lots", "confidence": 0.78})

        # "des lois industrielles à Bizerte": laws are not located in a town, plots are. Recover only with a
        # following place (never 'les lois industrielles en Tunisie', a genuine regulation question).
        lois = re.compile(r"\bdes\s+lois\s+industriel(?:le)?s(?=\s+(?:à|a|au|aux|dans|près\s+de|pr[eè]s\s+de|vers)\s+(?!tunisie\b)[A-ZÀ-Ý])", flags=re.I)
        if lois.search(working):
            working = lois.sub("des lots industriels", working)
            applied.append({"rule": "homophone_lots", "replacement": "des lots industriels"})

        # Context-gated French homophone recovery (ONLY when domain context is present!)
        if has_land_ctx:
            for pat, repl, desc in [
                (re.compile(r"\bdes\s+lotes?\b", flags=re.I), "des lots", "homophone_lots"),
                (re.compile(r"^(bonjour|bonsoir|salut)\s+les\s+lilas\b", flags=re.I), r"\1 Dalila", "homophone_dalila"),
                # Arabic transliterated French textile/usine slips in land/project context
                (re.compile(r"(?:ويوسن|يوزين|أوزين)"), "usine", "loanword_usine"),
                (re.compile(r"(?:تكسطيل|تاكستيل|تيكستيل|تكستيل|تاكس\s*تيلف)"), "textile", "loanword_textile"),
                (re.compile(r"قربل(?=\s|[.،؟!?]|$)"), "قرب الport", "tn_port_fused"),
            ]:
                if pat.search(working):
                    working = pat.sub(repl, working)
                    applied.append({"rule": desc, "replacement": repl})

        if has_land_ctx:
            # Amounts are review suggestions, never automatic domain-name corrections.
            for amount in re.finditer(r'(?:ميطيني|ميطين|ميتيني)', working):
                suggestions.append({'raw': amount.group(0), 'suggested': 'ميتين', 'confidence': 0.78})

        # Token-level dynamic afi.db phonetic matching (context-gated & protected-token shielded)
        parts = re.split(r"(\s+|[.,!?;:،؟()/\-]+)", working)
        word_indices = [i for i, p in enumerate(parts) if p and not re.match(r"^\s+$|^[.,!?;:،؟()/\-]+$", p)]
        pos_map = {idx: pos for pos, idx in enumerate(word_indices)}

        for idx in word_indices:
            tok = parts[idx]
            if is_protected_code(tok):
                continue
            wpos = pos_map[idx]
            prev_tok = parts[word_indices[wpos - 1]] if wpos > 0 else ""
            next_tok = parts[word_indices[wpos + 1]] if wpos < len(word_indices) - 1 else ""

            # Arabic token recovery
            if _AR_WORD_RE.fullmatch(tok):
                # Hard anti-corruption shield: NEVER touch سبيكة next to ذهب/خزانة
                if tok in ("سبيكة", "السبيكة", "سبيكه", "السبيكه") and (next_tok.startswith("ذهب") or "ذهب" in working):
                    continue
                after_loc_prep = _AR_DIACRITICS_RE.sub("", prev_tok) in _AR_LOC_PREPS
                if not (after_loc_prep or has_land_ctx):
                    continue
                canon, score, prep = self._best_ar_match(tok, allow_fused_prep=True)
                if not canon:
                    continue
                if score >= 0.86 and (after_loc_prep or prep is not None):
                    repl = f"{prep} {canon}" if prep else canon
                    parts[idx] = repl
                    applied.append({"raw": tok, "recovered": repl, "confidence": score})
                elif 0.72 <= score < 0.86 and after_loc_prep:
                    suggestions.append({"raw": tok, "suggested": canon, "confidence": score})
                continue

            # Latin token recovery
            if re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ]{3,}", tok):
                after_loc_prep = prev_tok.lower() in _LAT_LOC_PREPS
                is_short = len(tok) == 3
                if is_short and not (after_loc_prep and has_land_ctx):
                    continue
                # Also allow fused 'A' + zone name (e.g. 'Amgira 3') when land context or followed by numeral
                has_fused_zone_hint = tok.lower().startswith("a") and (has_land_ctx or re.fullmatch(r"(?:[123]|ii|iii)", next_tok.lower()))
                if not (after_loc_prep or has_fused_zone_hint):
                    continue
                canon, score, prep = self._best_lat_match(tok, allow_fused_a=has_fused_zone_hint and not after_loc_prep, allow_short=is_short)
                if not canon:
                    continue
                if score >= 0.86:
                    repl = f"{prep} {canon}" if prep else canon
                    parts[idx] = repl
                    applied.append({"raw": tok, "recovered": repl, "confidence": score})
                elif 0.72 <= score < 0.86:
                    suggestions.append({"raw": tok, "suggested": canon, "confidence": score})

        recovered = re.sub(r"\s+", " ", "".join(parts)).strip()
        # Preserve clean spacing around punctuation
        recovered = re.sub(r"\s+([.,!?;:،؟])", r"\1", recovered)
        return {
            "text": recovered,
            "applied_recoveries": applied,
            "suggestions": suggestions,
        }


_PHONETIC_INDEX = DynamicDomainPhoneticIndex()


def get_phonetic_index() -> DynamicDomainPhoneticIndex:
    return _PHONETIC_INDEX
