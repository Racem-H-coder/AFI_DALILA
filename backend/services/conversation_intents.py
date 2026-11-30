"""Typo-tolerant conversational intents: identity, wellbeing, thanks, greeting, off-topic topics.

Works on WORDS, not whole phrasings, so unseen variants generalize ("comant tu t'apel", "c'est qui toi",
"wach esmek", "واش اسمك", "écris-moi un poème", "حكيلي حكاية"). A message that talks about land, plots,
prices or production is never small talk / off-topic: the AFI pipeline keeps it.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from functools import lru_cache
from typing import Optional

_WORD = re.compile(r"[a-z0-9ء-ي٠-٩ٱ-ۓ]+", re.I)  # Arabic letters only (no ؟ ، ؛)


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = text.replace("’", "'").replace("'", " ")
    text = re.sub(r"[ً-ٰٟـ]", "", text)
    return text.translate(str.maketrans("أإآىة", "ااايه"))


def _tokens(text: str) -> list[str]:
    return _WORD.findall(_norm(text))


def _lex(*words: str) -> frozenset[str]:
    return frozenset(_norm(w) for w in words)


NAME_WORDS = _lex("nom", "prenom", "name", "esm", "esmek", "ismek", "esmik", "esmk", "ismik", "اسم", "اسمك", "اسمكي",
                  "appelle", "appelles", "appeles", "apelle", "apel", "appel", "apeles", "call")
WHO_WORDS = _lex("qui", "who", "chkoun", "chkounek", "chkounik", "chkon", "chkoune", "شكون", "شكونك", "مين", "من", "منو")
YOU_WORDS = _lex("tu", "toi", "te", "t", "vous", "you", "u", "ur", "your", "enti", "inti", "nti", "enty", "انت", "انتي", "نتي", "إنتي")
SELF_SUFFIXED = _lex("esmek", "ismek", "esmik", "اسمك", "اسمكي", "chkounek", "chkounik", "شكونك")
WELLBEING_WORDS = _lex("cv", "cava", "sava", "labes", "labess", "lebes", "a7wel", "a7wal", "a7walek", "a7welek", "ahwalek",
                       "حوالك", "احوالك", "شنحوالك", "لاباس", "كيفك", "kifek")
WELLBEING_PAIRS = (("ca", "va"), ("how", "going"), ("how", "doing"), ("how", "you"), ("comment", "vas"),
                   ("comment", "allez"), ("كيف", "حالك"), ("شنية", "احوالك"), ("chniya", "a7wel"), ("chniya", "a7walek"))
THANKS_WORDS = _lex("merci", "mersi", "mrc", "thanks", "thank", "thx", "ty", "y3aychek", "3aychek", "yaychek", "مرسي",
                    "شكرا", "يعيشك", "choukran", "chokran", "shukran", "barakallahoufik")
GREET_WORDS = _lex("ahla", "ahlan", "marhba", "mar7ba", "marhbe", "salem", "salam", "slm", "salut", "bonjour", "bjr", "bonsoir",
                   "hello", "hi", "hey", "aslema", "3aslema", "asslema", "عسلامه", "اهلا", "مرحبا", "السلام", "سلام", "dalila", "دليله", "bik", "بيك")
QUESTION_WORDS = _lex("comment", "what", "quel", "quoi", "koi", "wach", "chnoua", "chnowa", "chniya", "chnia", "شنوه", "شنيه",
                      "واش", "ايش", "شنو", "should", "how", "c", "est", "is", "s")

# Clear entertainment/general-knowledge subjects are separate from an unknown
# AFI term. Recognize these before the short-message/numeric gates: a release
# year, the word "plot", or addressing "AFI" does not make movie trivia a sale.
GENERAL_KNOWLEDGE_SUBJECTS = _lex(
    "superman", "batman", "spiderman", "avengers", "marvel", "naruto", "goku", "hogwarts",
    "سوبرمان", "باتمان", "سبايدرمان", "ناروتو", "غوكو",
    "einstein", "napoleon", "shakespeare", "photosynthese", "photosynthesis",
    "dinosaures", "dinosaurs", "astronomie", "astronomy", "اينشتاين", "نابليون", "الديناصورات",
)
GENERAL_KNOWLEDGE_PHRASES = re.compile(
    r"\b(?:harry\s+potter|spider[ -]+man|wonder\s+woman|dragon\s+ball|star\s+wars)\b"
    r"|\b(?:sky|ciel)\b.{0,25}\b(?:blue|bleu)\b|هاري\s+بوتر|لماذا\s+السماء\s+زرقاء", re.I)
BUSINESS_USE = re.compile(
    r"\b(?:entreprises?|societes?|company|companies|business|supplier|fournisseur|"
    r"manufactur\w*|fabriqu\w*|fabrication|produire|production|atelier|workshop|"
    r"industrial|industriel\w*|machines?|equipment|equipement|materiel|"
    r"hanout|7anout|boutiques?|shops?|stores?|retail|garages?|garaj|repair|reparation|"
    r"terrains?|ardh|9at3a|9at3et|parcelles?|industrial\s+land|land\s+(?:budget|price)|"
    r"attestation|hypotheque|cahier|dossier|incitation|subvention|apii|apia|tia|anpe)\b"
    r"|(?:نصنع|تصنيع|شركه|موسسه|مصنع|معمل|مقسم|حانوت|محل|دكان|كراج|ارض\s+صناعيه)"
    r"|\b(?:director|directeur|directrice|services?)\b.{0,30}\bafi\b"
    r"|\bafi\b.{0,30}\b(?:director|directeur|directrice|services?)\b", re.I)


def scope_message(lang: str) -> str | None:
    """Localized scope boundary for languages rendered outside the core templates."""
    return {
        'de': 'Diese Frage liegt außerhalb meines Aufgabenbereichs. Ich bin Dalila, die AFI-Assistentin für Industriegrundstücke und offizielle AFI-Verfahren in Tunesien. Ich kann Ihnen bei der Grundstückssuche, Kosten und Erwerbsverfahren helfen.',
        'es': 'Esta pregunta está fuera de mi ámbito. Soy Dalila, la asistente de AFI para terrenos industriales y trámites oficiales en Túnez. Puedo ayudarle a buscar terrenos, comparar costes o preparar su expediente.',
        'tr': 'Bu soru görev alanımın dışında. Ben Dalila, Tunus’ta sanayi arsaları ve resmî AFI işlemleri için AFI asistanıyım. Arsa arama, maliyet karşılaştırma ve başvuru sürecinde yardımcı olabilirim.',
        'it': 'Questa domanda è fuori dal mio ambito. Sono Dalila, l’assistente AFI per terreni industriali e procedure ufficiali in Tunisia. Posso aiutarla a cercare un terreno, confrontare i costi o preparare la pratica.',
    }.get(lang)

# Off-topic topics (cooking, entertainment, writing, translation, horoscope, weather, sport, jobs...).
OFF_TOPIC_WORDS = _lex(
    "recette", "recettes", "recipe", "recipes", "روسيت", "وصفه", "وصفات",  # not "cuisine": 'cuisine centrale' is an industry
    "musique", "music", "chanson", "chansons", "song", "songs", "ghneya", "ghnaya", "اغنيه", "اغاني", "موسيقى",
    "poeme", "poemes", "poem", "poems", "poesie", "poetry", "قصيده", "شعر",
    "histoire", "story", "stories", "conte", "حكايه", "حكيلي", "7kili", "7kaya", "خرافه",
    "traduis", "traduire", "traduction", "translate", "translation", "ترجم", "ترجملي", "terjem", "terjemli",
    "horoscope", "astrologie", "برجي", "borji", "zodiac",
    "meteo", "weather", "طقس", "الطقس", "ta9s",
    "blague", "blagues", "joke", "jokes", "نكته", "nokta",
    "football", "foot", "الماتش", "كوره", "ligue", "messi", "ronaldo", "الترجي",
    "film", "films", "movie", "movies", "serie", "netflix", "فيلم",
    "jeu", "jeux", "game", "games", "lo3ba",
    "devoir", "devoirs", "homework", "exercice", "dissertation",
    "mariage", "amour", "love", "dating",
)
OFF_TOPIC_NEEDS_CONTEXT = _lex("film", "films", "foot", "jeu", "jeux", "game", "games", "histoire", "story", "conte",
                               "exercice", "love", "amour", "شعر", "serie")  # ambiguous alone
WRITE_VERBS = _lex("ecris", "ecrire", "ecrit", "redige", "rediger", "write", "compose", "fais", "fait", "faire", "aide", "help",
                   "raconte", "tell", "mets", "joue", "play", "regarder", "watch", "chante", "sing", "donne", "give",
                   "اكتب", "اكتبلي", "حكيلي", "عطيني", "nesma3", "nesm3", "نسمع", "شغل", "ektebli", "a3tini")
CV_WORDS = _lex("cv", "resume", "lettre", "motivation")

# Anything about land, prices, plots or production keeps the AFI pipeline in charge.
DOMAIN_WORDS = _lex(
    "terrain", "terrains", "lot", "lots", "zone", "zones", "usine", "factory", "prix", "price", "m2", "metre", "metres", "hectare",
    "budget", "dinar", "dinars", "dt", "ardh", "9at3a", "9at3et", "ارض", "مقسم", "مقاسم", "قطعه", "منطقه", "مصنع", "معمل",
    "plot", "plots", "land", "industrial", "industriel", "industrielle", "production", "fabrication", "afi", "agence",
    "plastique", "plasturgie", "textile", "logistique", "stockage", "huilerie", "projet", "machrou3", "مشروع", "invest", "investir",
    "subvention", "incitation", "attestation", "hypotheque", "dossier", "cahier", "location", "acheter", "achat",
    "centrale", "plats", "prepares", "surgeles", "conserverie", "laiterie", "yaourt", "unite", "atelier", "fabriquer", "produire",
)
AMBIGUOUS_DOMAIN_WORDS = _lex('afi', 'agence', 'plot', 'plots', 'land')


def _fuzzy_in(tok: str, lexicon: frozenset[str]) -> bool:
    if tok in lexicon:
        return True
    if len(tok) < 4 or re.search(r"[؀-ۿ]", tok):
        return False  # short or Arabic tokens: exact only (one letter changes the meaning)
    return bool(difflib.get_close_matches(tok, [w for w in lexicon if len(w) >= 4], n=1, cutoff=0.85))  # 'gabes' must not become 'games'


@lru_cache(maxsize=4096)
def classify(text: str) -> Optional[str]:
    """Return 'meta' | 'wellbeing' | 'thanks' | 'greet' | 'off_topic' | None."""
    normalized = _norm(text)
    toks = _WORD.findall(normalized)
    if not toks:
        return None
    known_subject = (any(t in GENERAL_KNOWLEDGE_SUBJECTS for t in toks)
                     or (len(toks) <= 12 and any(_fuzzy_in(t, GENERAL_KNOWLEDGE_SUBJECTS) for t in toks)))
    business_context = (BUSINESS_USE.search(normalized)
                        or any(t in DOMAIN_WORDS and t not in AMBIGUOUS_DOMAIN_WORDS for t in toks))
    algebra_request = (re.search(r'\b(?:resoudr\w*|solve|equations?)\b|حل\s+المعادله', normalized)
                       and re.search(r'=|\b\d*[xyz]\b|\bequations?\b|المعادله', normalized))
    if algebra_request and not business_context:
        return 'off_topic'
    if (known_subject or GENERAL_KNOWLEDGE_PHRASES.search(normalized)) and not business_context:
        return 'off_topic'
    if len(toks) > 12:
        return None
    from backend.services.discovery import advice_requested  # local import: no cycle at module load
    if advice_requested(text):
        return None  # 'your call', 'chouf enti': the visitor wants advice, not small talk
    if any(t in DOMAIN_WORDS or t.isdigit() for t in toks):
        return None
    has = lambda lex: any(_fuzzy_in(t, lex) for t in toks)  # noqa: E731
    short = len(toks) <= 7

    # Writing a CV / motivation letter, translations, poems, songs, stories...
    if has(CV_WORDS) and has(WRITE_VERBS):
        return "off_topic"
    topic_hits = [t for t in toks if _fuzzy_in(t, OFF_TOPIC_WORDS)]
    if topic_hits:
        strong = [t for t in topic_hits if t not in OFF_TOPIC_NEEDS_CONTEXT]
        if strong or has(WRITE_VERBS):
            return "off_topic"

    if short:
        if any(t in SELF_SUFFIXED for t in toks):
            return "meta"
        if has(NAME_WORDS) and (has(YOU_WORDS) or has(QUESTION_WORDS)):
            return "meta"
        if has(WHO_WORDS) and has(YOU_WORDS):
            return "meta"
        if any(t in WELLBEING_WORDS for t in toks) or any(a in toks and b in toks for a, b in WELLBEING_PAIRS):
            return "wellbeing"
        if len(toks) <= 4 and any(t in THANKS_WORDS for t in toks):
            return "thanks"
        if len(toks) <= 4 and all(t in GREET_WORDS for t in toks):
            return "greet"
    return None
