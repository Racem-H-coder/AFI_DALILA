"""Phase 2 (Hardened): OWL 2 / RDF Knowledge Graph, SPARQL 1.1 & Semantic Reasoning for Dalila (AFI).

Implements BF16, BF17, BF20, BNF15, and BNF19 from the official AFI Cahier des Charges:
  - 9 mandatory concept families (Lieu, Lot, SecteurActivite, CommoditeProximite,
    Demarche, Incitation, Organisme, Projet, ServiceAFI)
  - Complete 8-language + Arabizi labels (@fr, @en, @ar, @ar-TN, @ar-DZ, @ar-LY, @de, @tr, @tn-Latn)
  - In-memory singleton with pre-normalized exact/phonetic/fuzzy lookup index (< 50 ms warm calls)
  - Spelling-resilient Arabizi & fuzzy matching (e.g., gat3a, sardina, hypotek, sfeks)
  - Live-DB separation (Section IV.5): NO stale prices, surfaces, or statuses on afi:Lot
  - Versioned snapshots + structured BNF15 provenance log in data/ontology_versions/
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, SKOS, XSD

from backend.db.queries import AFI_SERVICES_CATALOG, GOVERNORATES

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = PROJECT_ROOT / "data" / "afi.db"
OFFICIAL_SOURCES_PATH = PROJECT_ROOT / "data" / "official_sources.json"
CAHIERS_INDEX_PATH = PROJECT_ROOT / "data" / "zone_cahiers_index.json"
ONTOLOGY_PATH = PROJECT_ROOT / "data" / "dalila_ontology.ttl"
VERSIONS_DIR = PROJECT_ROOT / "data" / "ontology_versions"
PROVENANCE_LOG_PATH = VERSIONS_DIR / "provenance_log.json"

SEMANTIC_STOPWORDS: set[str] = {
    "de", "la", "le", "les", "du", "des", "un", "une", "en", "au", "aux", "et", "ou", "a", "à",
    "ce", "cet", "cette", "ces", "je", "tu", "il", "elle", "nous", "vous", "mon", "ma", "mes",
    "moi", "toi", "lui", "leur", "leurs", "aidez", "aide", "aider", "plait", "plaît", "maintenant",
    "svp", "merci", "bonjour", "salut", "veuillez", "sil", "s'il", "comment", "combien", "quoi",
    "sais", "commencer", "creer", "créer", "fama", "famma", "fammech", "savoir", "peux", "pouvez", "voulez", "voudrais",
    "pour", "par", "sur", "dans", "avec", "sans", "est", "sont", "qui", "que", "oui", "non",
    "in", "to", "of", "the", "and", "or", "for", "on", "at", "by", "is", "are", "was", "an", "my",
    "help", "please", "now", "need", "want", "hello", "thanks",
    "fi", "f", "men", "w", "el", "al", "li", "bi", "wala",
    "في", "من", "على", "عن", "إلى", "الى", "مع", "أو", "او", "هو", "هي", "ما", "هل", "ان", "أن",
}

AFI = Namespace("https://afi.nat.tn/ontology/dalila#")

MANDATORY_FAMILIES: list[str] = [
    "Lieu",
    "Lot",
    "SecteurActivite",
    "CommoditeProximite",
    "Demarche",
    "Incitation",
    "Organisme",
    "Projet",
    "ServiceAFI",
]

SPARQL_FORBIDDEN_RE = re.compile(
    r"(?<![?$:])\b(INSERT|DELETE|DROP|CLEAR|LOAD|CREATE|COPY|MOVE|ADD|WITH|SERVICE|FROM)\b",
    flags=re.I,
)

CORE_DISJOINT_PAIRS: list[tuple[str, str]] = [
    ("Lot", "ServiceAFI"),
    ("Lot", "Organisme"),
    ("Lot", "Incitation"),
    ("Lieu", "ServiceAFI"),
    ("Organisme", "ServiceAFI"),
]

COM_ID_TO_ONTOLOGY: dict[int, str] = {
    1: "Aeroport",
    2: "Port",
    3: "GareFerroviaire",
    4: "Autoroute",
    6: "Electricite",
    7: "EauPotable",
    8: "GazNaturel",
    11: "FibreOptique",
    12: "Assainissement",
}

SERVICE_CODE_TO_URI: dict[str, str] = {
    "acquisition": "ServiceAcquisition",
    "encheres": "ServiceEncheres",
    "situation_fonciere": "ServiceSituationFonciere",
    "hypotheque": "ServiceHypotheque",
    "mainlevee": "ServiceMainlevee",
    "contrat_final": "ServiceContratFinal",
    "leasing": "ServiceLeasing",
    "copie_conforme": "ServiceCopieConforme",
}

# Full 8-language + Arabizi labels for the 8 official AFI services
SERVICE_MULTILINGUAL_LABELS: dict[str, dict[str, list[str]]] = {
    "acquisition": {
        "fr": ["Acquisition d'un lot industriel", "acheter un lot", "achat de terrain"],
        "en": ["Industrial plot acquisition", "buy plot", "purchase land"],
        "ar": ["اقتناء مقسم صناعي", "شراء أرض صناعية"],
        "ar-TN": ["شراء مقسم", "نشري أرض صناعية"],
        "ar-DZ": ["شراء قطعة أرض صناعية"],
        "ar-LY": ["شراء أرض صناعية"],
        "de": ["Grundstückserwerb", "Industriegrundstück kaufen"],
        "tr": ["Sanayi arsası alımı", "arsa satın alma"],
        "tn-Latn": ["nechri lot", "chira 9at3a", "acquisition"],
    },
    "encheres": {
        "fr": ["Vente aux enchères publiques", "enchères", "adjudication"],
        "en": ["Public auction", "auction sale"],
        "ar": ["البيع بالمزاد العلني", "مزاد علني"],
        "ar-TN": ["بيع بالمزاد", "مزاد"],
        "ar-DZ": ["مزاد علني"],
        "ar-LY": ["مزاد علني"],
        "de": ["Öffentliche Versteigerung", "Auktion"],
        "tr": ["Açık artırma", "ihale satışı"],
        "tn-Latn": ["mazed", "encheres"],
    },
    "situation_fonciere": {
        "fr": ["Attestation de situation foncière", "certificat foncier"],
        "en": ["Land status certificate", "property status certificate"],
        "ar": ["شهادة في الوضعية العقارية", "وضعية عقارية"],
        "ar-TN": ["شهادة وضعية عقارية"],
        "ar-DZ": ["شهادة الوضعية العقارية"],
        "ar-LY": ["شهادة الوضع العقاري"],
        "de": ["Grundbuchauszug", "Grundstücksstatus-Bescheinigung"],
        "tr": ["Tapu durumu belgesi", "arazi durum belgesi"],
        "tn-Latn": ["situation fonciere", "chahadet wad3iya"],
    },
    "hypotheque": {
        "fr": ["Attestation d'insertion d'hypothèque", "hypothèque", "prêt bancaire"],
        "en": ["Mortgage registration certificate", "bank loan mortgage", "mortgage"],
        "ar": ["شهادة ترسيم رهن عقاري", "رهن عقاري", "قرض بنكي"],
        "ar-TN": ["شهادة رهن للبنك", "ورقة قرض بنكي"],
        "ar-DZ": ["شهادة رهن عقاري"],
        "ar-LY": ["شهادة رهن عقاري"],
        "de": ["Hypothek", "Hypothekenbescheinigung", "Bankkredit"],
        "tr": ["İpotek", "ipotek tescil belgesi", "banka kredisi"],
        "tn-Latn": ["hypotheque", "rahn", "9ardh banka"],
    },
    "mainlevee": {
        "fr": ["Attestation de mainlevée", "mainlevée", "lever l'hypothèque"],
        "en": ["Mortgage release certificate", "release of lien"],
        "ar": ["شهادة رفع اليد", "رفع الرهن"],
        "ar-TN": ["رفع اليد"],
        "ar-DZ": ["رفع اليد"],
        "ar-LY": ["فك الرهن"],
        "de": ["Löschungsbewilligung", "Hypothekenlöschung"],
        "tr": ["İpotek fekki", "fek belgesi"],
        "tn-Latn": ["mainlevee", "raf3 el yad"],
    },
    "contrat_final": {
        "fr": ["Acte de précision ou contrat final", "contrat final", "acte définitif"],
        "en": ["Final deed or precision contract", "final contract"],
        "ar": ["العقد النهائي أو عقد التكميل", "عقد نهائي"],
        "ar-TN": ["عقد نهائي", "رسم عقاري"],
        "ar-DZ": ["العقد النهائي"],
        "ar-LY": ["العقد النهائي"],
        "de": ["Endgültiger Vertrag", "Kaufurkunde"],
        "tr": ["Kesin sözleşme", "tapu devir sözleşmesi"],
        "tn-Latn": ["contrat final", "3a9d nihe2i"],
    },
    "leasing": {
        "fr": ["Autorisation de vente (leasing)", "leasing", "crédit-bail"],
        "en": ["Leasing sale authorization", "leasing"],
        "ar": ["رخصة بيع لمؤسسة إيجار مالي", "إيجار مالي"],
        "ar-TN": ["ليزينغ", "إيجار مالي"],
        "ar-DZ": ["إيجار مالي"],
        "ar-LY": ["تأجير تمويلي"],
        "de": ["Leasing-Verkaufsgenehmigung", "Finanzierungsleasing"],
        "tr": ["Finansal kiralama", "leasing satış izni"],
        "tn-Latn": ["leasing", "lizing"],
    },
    "copie_conforme": {
        "fr": ["Copie conforme du contrat", "copie conforme", "duplicata"],
        "en": ["Certified true copy", "certified copy"],
        "ar": ["نسخة مطابقة للأصل من العقد", "نسخة مطابقة للأصل"],
        "ar-TN": ["نسخة مطابقة للأصل"],
        "ar-DZ": ["نسخة مطابقة للأصل"],
        "ar-LY": ["صورة طبق الأصل"],
        "de": ["Beglaubigte Kopie", "Vertragskopie"],
        "tr": ["Aslı gibidir", "onaylı sözleşme sureti"],
        "tn-Latn": ["copie conforme", "noskha"],
    },
}

PRESET_SPARQL_QUERIES: list[dict[str, str]] = [
    {
        "id": "dev_regional_near_port",
        "title": "Zones de développement régional proches d'un port",
        "description": "Liste les zones industrielles classées développement régional (incitations de l'État selon la TIA) reliées à un port.",
        "query": """PREFIX afi: <https://afi.nat.tn/ontology/dalila#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?code ?labelFr ?labelAr WHERE {
  ?z rdf:type afi:ZoneDevRegional ;
     afi:procheDe afi:Port ;
     afi:codeZone ?code ;
     rdfs:label ?labelFr .
  FILTER(LANG(?labelFr) = "fr")
  OPTIONAL { ?z rdfs:label ?labelAr . FILTER(LANG(?labelAr) = "ar") }
} ORDER BY ?labelFr LIMIT 15""",
    },
    {
        "id": "secteur_peche_reasoning",
        "title": "Raisonnement BF20 : Secteur Pêche → Organismes & Commodités",
        "description": "Démontre l'inférence OWL reliant le secteur pêche/sardine à l'APIA/APII et au Port.",
        "query": """PREFIX afi: <https://afi.nat.tn/ontology/dalila#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?relation ?target ?targetLabel WHERE {
  { afi:SecteurPeche afi:releveDeOrganisme ?target . BIND("releveDeOrganisme" AS ?relation) }
  UNION
  { afi:SecteurPeche afi:necessiteCommodite ?target . BIND("necessiteCommodite" AS ?relation) }
  ?target rdfs:label ?targetLabel .
  FILTER(LANG(?targetLabel) = "fr")
}""",
    },
    {
        "id": "eight_official_afi_services",
        "title": "Les 8 services officiels AFI (avec IDs de connaissances)",
        "description": "Retourne les 8 prestations officielles AFI (BF22-BF24) et leurs liens vers chatbot_connaissances.",
        "query": """PREFIX afi: <https://afi.nat.tn/ontology/dalila#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?service ?labelFr (GROUP_CONCAT(STR(?kid); SEPARATOR=", ") AS ?knowledgeIds) WHERE {
  ?service rdf:type afi:ServiceAFI ;
           rdfs:label ?labelFr ;
           afi:connaissanceId ?kid .
  FILTER(LANG(?labelFr) = "fr")
} GROUP BY ?service ?labelFr ORDER BY ?labelFr""",
    },
    {
        "id": "lot_multilingual_synonyms",
        "title": "Synonymes multilingues (8 langues + arabizi) de afi:Lot",
        "description": "Montre tous les libellés et synonymes multilingues pointant vers le concept unique afi:Lot.",
        "query": """PREFIX afi: <https://afi.nat.tn/ontology/dalila#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT ?term (LANG(?term) AS ?lang) WHERE {
  { afi:Lot rdfs:label ?term . }
  UNION
  { afi:Lot skos:altLabel ?term . }
} ORDER BY ?lang ?term""",
    },
]


def _normalize(text: str | None) -> str:
    """Lowercase, strip Latin accents/punctuation, and normalize Arabic alef/teh-marbuta."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKD", str(text))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().strip()
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = s.replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"[^\w\u0600-\u06FF\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


_ONT_PROTECTED_TOKEN_RE = re.compile(
    r"^(?:ii|iii|iv|iso\d+|b2b|b2c|b2g|c2b|3d|2d|4g|5g|a\d+|gp\d+|rn\d+|\d+m2|m2|\d+dt|\d+km|\d+ml|\d+h)$",
    flags=re.I,
)


def _phonetic_normalize(text: str | None) -> str:
    """Arabizi & spelling-resilient phonetic normalizer (9/q/k/g, 3/a, 7/h, ou/u, ch/sh, ph/f).
    Preserves casing-invariant Roman numerals (ii/iii/iv) and protected technical/road codes.
    """
    s = _normalize(text)
    if not s or re.search(r"[\u0600-\u06FF]", s):
        return s
    out_tokens: list[str] = []
    for tok in s.split():
        if _ONT_PROTECTED_TOKEN_RE.match(tok):
            out_tokens.append(tok)
            continue
        t = tok.replace("ph", "f").replace("ch", "sh").replace("ou", "u").replace("qu", "q")
        t = t.replace("9", "q").replace("k", "q").replace("g", "q")
        t = t.replace("3", "a").replace("2", "a").replace("7", "h").replace("5", "kh")
        t = t.replace("y", "i").replace("z", "s")
        # Collapse repeated characters (e.g., "sardiiine" -> "sardine")
        t = re.sub(r"(.)\1+", r"\1", t)
        out_tokens.append(t)
    return " ".join(out_tokens)


def _add_labels(g: Graph, uri: URIRef, labels: dict[str, list[str]]) -> None:
    for lang, terms in labels.items():
        for i, term in enumerate(terms):
            pred = RDFS.label if i == 0 else SKOS.altLabel
            g.add((uri, pred, Literal(term, lang=lang)))


def _create_base_graph() -> Graph:
    g = Graph()
    g.bind("afi", AFI)
    g.bind("owl", OWL)
    g.bind("rdf", RDF)
    g.bind("rdfs", RDFS)
    g.bind("skos", SKOS)
    g.bind("xsd", XSD)
    g.bind("dcterms", DCTERMS)

    ont_uri = URIRef("https://afi.nat.tn/ontology/dalila")
    g.add((ont_uri, RDF.type, OWL.Ontology))
    g.add((ont_uri, RDFS.label, Literal("Ontologie Dalila — Agence Foncière Industrielle (AFI)", lang="fr")))
    g.add((ont_uri, RDFS.label, Literal("Dalila Ontology — Industrial Land Agency (AFI Tunisia)", lang="en")))
    g.add((ont_uri, RDFS.label, Literal("أنطولوجيا دليلة — الوكالة العقارية الصناعية", lang="ar")))
    g.add((ont_uri, OWL.versionInfo, Literal("2.1.0")))
    g.add((ont_uri, DCTERMS.created, Literal(datetime.now(timezone.utc).date().isoformat(), datatype=XSD.date)))

    # 1. 9 Mandatory Concept Families (full 8-language + Arabizi coverage)
    class_defs: dict[str, dict[str, list[str]]] = {
        "Lieu": {
            "fr": ["Lieu", "zone industrielle", "gouvernorat", "localisation", "région"],
            "en": ["Location", "industrial zone", "governorate", "region", "area"],
            "ar": ["مكان", "منطقة صناعية", "ولاية", "موقع"],
            "ar-TN": ["بلاصة", "زون صناعية", "ولاية"],
            "ar-DZ": ["بلاصة", "منطقة صناعية"],
            "ar-LY": ["مكان", "منطقة صناعية"],
            "de": ["Standort", "Industriegebiet", "Gouvernorat"],
            "tr": ["Konum", "sanayi bölgesi", "vilayet"],
            "tn-Latn": ["blasa", "zone", "wilaya", "minta9a"],
        },
        "Lot": {
            "fr": ["Lot industriel", "terrain", "parcelle", "lot"],
            "en": ["Industrial plot", "plot", "land", "parcel"],
            "ar": ["مقسم صناعي", "أرض", "قطعة أرض", "مقسم"],
            "ar-TN": ["قطعة أرض", "أرض صناعية", "لو"],
            "ar-DZ": ["قطعة أرض", "أرض"],
            "ar-LY": ["قطعة أرض", "أرض صناعية"],
            "de": ["Grundstück", "Industriegrundstück", "Parzelle"],
            "tr": ["Arsa", "sanayi arsası", "parsel"],
            "tn-Latn": ["9at3a", "ardh", "terrain", "lot"],
        },
        "SecteurActivite": {
            "fr": ["Secteur d'activité", "industrie", "filière", "activité"],
            "en": ["Activity sector", "industry", "sector"],
            "ar": ["قطاع نشاط", "صناعة", "نشاط صناعي"],
            "ar-TN": ["قطاع", "نشاط", "صناعة"],
            "ar-DZ": ["قطاع نشاط"],
            "ar-LY": ["قطاع نشاط"],
            "de": ["Branche", "Industriezweig", "Sektor"],
            "tr": ["Faaliyet sektörü", "sektör", "sanayi"],
            "tn-Latn": ["secteur", "sina3a", "nachat"],
        },
        "CommoditeProximite": {
            "fr": ["Commodité et proximité", "infrastructure", "proximité", "équipement"],
            "en": ["Amenity and proximity", "infrastructure", "utilities"],
            "ar": ["مرفق وقرب", "بنية تحتية", "مرافق"],
            "ar-TN": ["مرافق", "قرب"],
            "ar-DZ": ["مرافق"],
            "ar-LY": ["مرافق"],
            "de": ["Infrastruktur", "Anbindung", "Versorgung"],
            "tr": ["Altyapı", "yakınlık", "olanak"],
            "tn-Latn": ["commodite", "9rib", "infrastructure"],
        },
        "Demarche": {
            "fr": ["Démarche administrative", "procédure", "formalité", "dossier"],
            "en": ["Administrative procedure", "process", "formalities"],
            "ar": ["إجراء إداري", "ملف", "وثائق"],
            "ar-TN": ["إجراءات", "أوراق", "دوسي"],
            "ar-DZ": ["إجراءات"],
            "ar-LY": ["إجراءات"],
            "de": ["Verfahren", "Formalität", "Antrag"],
            "tr": ["İdari işlem", "prosedür", "başvuru"],
            "tn-Latn": ["procedure", "dossier", "awra9", "ijra2at"],
        },
        "Incitation": {
            "fr": ["Incitation fiscale et financière", "subvention", "avantage", "exonération", "prime"],
            "en": ["Fiscal and financial incentive", "subsidy", "grant", "tax exemption"],
            "ar": ["حوافز مالية وجبائية", "منحة", "إعفاء جبائي", "دعم"],
            "ar-TN": ["منحة الدولة", "امتيازات", "إعفاء"],
            "ar-DZ": ["حوافز", "دعم"],
            "ar-LY": ["حوافز", "إعفاء"],
            "de": ["Förderung", "Subvention", "Steuerbefreiung"],
            "tr": ["Teşvik", "hibe", "vergi muafiyeti"],
            "tn-Latn": ["subvention", "min7a", "imtiyezet", "avantage"],
        },
        "Organisme": {
            "fr": ["Organisme partenaire", "agence", "institution"],
            "en": ["Partner agency", "institution", "authority"],
            "ar": ["هيكل شريك", "وكالة", "مؤسسة"],
            "ar-TN": ["وكالة", "إدارة"],
            "ar-DZ": ["وكالة"],
            "ar-LY": ["هيئة"],
            "de": ["Behörde", "Agentur", "Institution"],
            "tr": ["Kurum", "ajans"],
            "tn-Latn": ["organisme", "wakela", "agence"],
        },
        "Projet": {
            "fr": ["Projet d'investissement", "projet", "usine", "unité industrielle"],
            "en": ["Investment project", "project", "factory", "plant"],
            "ar": ["مشروع استثماري", "مشروع", "مصنع", "معمل"],
            "ar-TN": ["مشروع", "معمل"],
            "ar-DZ": ["مشروع", "مصنع"],
            "ar-LY": ["مشروع", "مصنع"],
            "de": ["Investitionsprojekt", "Projekt", "Fabrik"],
            "tr": ["Yatırım projesi", "proje", "fabrika"],
            "tn-Latn": ["projet", "machrou3", "ma3mel"],
        },
        "ServiceAFI": {
            "fr": ["Service officiel de l'AFI", "prestation AFI", "attestation AFI"],
            "en": ["Official AFI service", "AFI certificate"],
            "ar": ["خدمة الوكالة العقارية الصناعية", "شهادة"],
            "ar-TN": ["خدمات الوكالة", "شهادة"],
            "ar-DZ": ["خدمة"],
            "ar-LY": ["خدمة"],
            "de": ["AFI-Dienstleistung", "Bescheinigung"],
            "tr": ["AFI hizmeti", "belge"],
            "tn-Latn": ["service afi", "khedma", "chahada"],
        },
    }

    for cls_name, labels in class_defs.items():
        uri = AFI[cls_name]
        g.add((uri, RDF.type, OWL.Class))
        _add_labels(g, uri, labels)

    for sub, parent in [
        ("Gouvernorat", "Lieu"),
        ("ZoneIndustrielle", "Lieu"),
        ("ZoneDevRegional", "ZoneIndustrielle"),
    ]:
        g.add((AFI[sub], RDF.type, OWL.Class))
        g.add((AFI[sub], RDFS.subClassOf, AFI[parent]))

    _add_labels(
        g,
        AFI.ZoneDevRegional,
        {
            "fr": ["Zone de développement régional", "développement régional", "région intérieure"],
            "en": ["Regional development zone", "regional development"],
            "ar": ["منطقة تنمية جهوية", "التنمية الجهوية"],
            "ar-TN": ["تنمية جهوية", "جهات داخلية"],
            "ar-DZ": ["تنمية جهوية"],
            "ar-LY": ["تنمية جهوية"],
            "de": ["Regionale Entwicklungszone"],
            "tr": ["Bölgesel kalkınma bölgesi"],
            "tn-Latn": ["tanmiya jihawiya", "dev regional", "developpement regional"],
        },
    )

    # 2. OWL Object & Datatype Properties
    for pname, dom, rng in [
        ("dansGouvernorat", "Lieu", "Gouvernorat"),
        ("dansZone", "Lot", "ZoneIndustrielle"),
        ("procheDe", "ZoneIndustrielle", "CommoditeProximite"),
        ("releveDeOrganisme", None, "Organisme"),
        ("necessiteCommodite", "SecteurActivite", "CommoditeProximite"),
        ("eligibleA", None, "Incitation"),
        ("concerneService", None, "ServiceAFI"),
    ]:
        p_uri = AFI[pname]
        g.add((p_uri, RDF.type, OWL.ObjectProperty))
        if dom:
            g.add((p_uri, RDFS.domain, AFI[dom]))
        if rng:
            g.add((p_uri, RDFS.range, AFI[rng]))

    for pname, rng in [
        ("codeZone", XSD.integer),
        ("estDevRegional", XSD.boolean),
        ("lotId", XSD.integer),
        ("urlOfficielle", XSD.anyURI),
        ("hasCahierDesCharges", XSD.string),
        ("connaissanceId", XSD.integer),
        ("tauxSubventionMax", XSD.integer),
        ("natureProjet", XSD.string),
        ("emploisPrevus", XSD.integer),
        ("investissementPrevu", XSD.decimal),
        ("superficieDemandee", XSD.decimal),
    ]:
        p_uri = AFI[pname]
        g.add((p_uri, RDF.type, OWL.DatatypeProperty))
        g.add((p_uri, RDFS.range, rng))

    # 3. Organismes
    official_urls: dict[str, str] = {
        "AFI": "https://www.afi.nat.tn",
        "APII": "https://www.tunisieindustrie.nat.tn",
        "APIA": "https://www.apia.com.tn",
        "TIA": "https://tia.gov.tn",
        "FIPA": "https://www.investintunisia.tn",
        "INS": "https://www.ins.tn",
        "SICAD": "https://www.sicad.gov.tn",
    }
    if OFFICIAL_SOURCES_PATH.exists():
        osrc = json.loads(OFFICIAL_SOURCES_PATH.read_text(encoding="utf-8"))
        for item in osrc.get("sources", []):
            acr = (item.get("acronym") or "").upper()
            if acr in official_urls and item.get("url"):
                official_urls[acr] = item["url"]

    organismes: dict[str, dict[str, list[str]]] = {
        "AFI": {"fr": ["AFI", "Agence Foncière Industrielle"], "en": ["AFI", "Industrial Land Agency"], "ar": ["الوكالة العقارية الصناعية"], "tn-Latn": ["afi", "wakela 3a9ariya"]},
        "APII": {"fr": ["APII", "Agence de Promotion de l'Industrie et de l'Innovation"], "en": ["APII"], "ar": ["وكالة النهوض بالصناعة والتجديد"], "tn-Latn": ["apii"]},
        "APIA": {"fr": ["APIA", "Agence de Promotion des Investissements Agricoles"], "en": ["APIA"], "ar": ["وكالة النهوض بالاستثمارات الفلاحية"], "tn-Latn": ["apia"]},
        "TIA": {"fr": ["TIA", "Instance Tunisienne de l'Investissement"], "en": ["TIA", "Tunisian Investment Authority"], "ar": ["الهيئة التونسية للاستثمار"], "tn-Latn": ["tia"]},
        "FIPA": {"fr": ["FIPA", "Agence de Promotion de l'Investissement Extérieur"], "en": ["FIPA"], "ar": ["وكالة النهوض بالاستثمار الخارجي"], "tn-Latn": ["fipa"]},
        "INS": {"fr": ["INS", "Institut National de la Statistique"], "en": ["INS"], "ar": ["المعهد الوطني للإحصاء"], "tn-Latn": ["ins"]},
        "SICAD": {"fr": ["SICAD"], "en": ["SICAD"], "ar": ["سيكاد"], "tn-Latn": ["sicad"]},
    }
    for org_id, labels in organismes.items():
        uri = AFI[org_id]
        g.add((uri, RDF.type, AFI.Organisme))
        _add_labels(g, uri, labels)
        g.add((uri, AFI.urlOfficielle, Literal(official_urls[org_id], datatype=XSD.anyURI)))

    # 4. Commodites (8 languages + Arabizi)
    commodites: dict[str, dict[str, list[str]]] = {
        "Port": {"fr": ["Port", "port maritime", "port commercial"], "en": ["Port", "seaport", "harbor"], "ar": ["ميناء", "ميناء تجاري"], "ar-TN": ["بورت", "ميناء"], "ar-DZ": ["ميناء"], "ar-LY": ["ميناء"], "de": ["Hafen", "Seehafen"], "tr": ["Liman"], "tn-Latn": ["port", "bort", "mina2"]},
        "Aeroport": {"fr": ["Aéroport", "aéroport international"], "en": ["Airport", "international airport"], "ar": ["مطار", "مطار دولي"], "ar-TN": ["مطار"], "ar-DZ": ["مطار"], "ar-LY": ["مطار"], "de": ["Flughafen"], "tr": ["Havalimanı"], "tn-Latn": ["aeroport", "matar"]},
        "Autoroute": {"fr": ["Autoroute", "accès autoroutier", "A1", "A3", "A4"], "en": ["Highway", "motorway"], "ar": ["طريق سيارة"], "ar-TN": ["أوتوروت", "طريق سيارة"], "ar-DZ": ["طريق سيار"], "ar-LY": ["طريق سريع"], "de": ["Autobahn"], "tr": ["Otoyol"], "tn-Latn": ["autoroute", "tri9 sayara"]},
        "GareFerroviaire": {"fr": ["Gare ferroviaire", "train", "chemin de fer"], "en": ["Train station", "railway", "rail"], "ar": ["محطة قطار", "قطار"], "ar-TN": ["ترينو", "قطار"], "ar-DZ": ["محطة قطار"], "ar-LY": ["قطار"], "de": ["Bahnhof", "Eisenbahn"], "tr": ["Tren istasyonu", "demiryolu"], "tn-Latn": ["train", "gare", "trinou"]},
        "GazNaturel": {"fr": ["Gaz naturel", "réseau de gaz", "gaz"], "en": ["Natural gas", "gas network"], "ar": ["غاز طبيعي", "غاز"], "ar-TN": ["غاز"], "ar-DZ": ["غاز طبيعي"], "ar-LY": ["غاز"], "de": ["Erdgas", "Gas"], "tr": ["Doğalgaz", "gaz"], "tn-Latn": ["gaz", "ghaz"]},
        "FibreOptique": {"fr": ["Fibre optique", "télécommunications", "internet haut débit"], "en": ["Fiber optic", "telecom"], "ar": ["ألياف بصرية", "اتصالات"], "ar-TN": ["فيبر", "أنترنت"], "ar-DZ": ["ألياف بصرية"], "ar-LY": ["ألياف بصرية"], "de": ["Glasfaser", "Telekommunikation"], "tr": ["Fiber optik", "telekom"], "tn-Latn": ["fibre", "fiber", "internet"]},
        "Electricite": {"fr": ["Électricité", "réseau électrique", "STEG"], "en": ["Electricity", "power grid"], "ar": ["كهرباء", "تيار كهربائي"], "ar-TN": ["ضو", "كهرباء"], "ar-DZ": ["كهرباء"], "ar-LY": ["كهرباء"], "de": ["Strom", "Elektrizität"], "tr": ["Elektrik"], "tn-Latn": ["dhaw", "electricite", "steg"]},
        "EauPotable": {"fr": ["Eau potable", "eau industrielle", "SONEDE"], "en": ["Water supply", "water"], "ar": ["ماء صالح للشراب", "ماء"], "ar-TN": ["ماء"], "ar-DZ": ["ماء"], "ar-LY": ["مياه"], "de": ["Wasser", "Wasserversorgung"], "tr": ["Su"], "tn-Latn": ["eau", "sonede"]},
        "Assainissement": {"fr": ["Assainissement", "ONAS", "station d'épuration", "OTC"], "en": ["Sanitation", "wastewater treatment"], "ar": ["تطهير", "صرف صحي"], "ar-TN": ["تطهير", "أوناس"], "ar-DZ": ["صرف صحي"], "ar-LY": ["صرف صحي"], "de": ["Abwasserentsorgung"], "tr": ["Atıksu", "kanalizasyon"], "tn-Latn": ["assainissement", "onas", "tathir"]},
    }
    for cid, labels in commodites.items():
        uri = AFI[cid]
        g.add((uri, RDF.type, AFI.CommoditeProximite))
        _add_labels(g, uri, labels)

    # 5. Secteurs d'Activité + Graph Reasoning Relations (BF20)
    secteurs: dict[str, dict[str, Any]] = {
        "SecteurPeche": {
            "labels": {
                "fr": ["Pêche et transformation des produits de la mer", "sardine", "pêche", "conserverie de poisson", "thon", "crevettes"],
                "en": ["Fishing and seafood processing", "sardine", "fishing", "seafood", "tuna", "shrimp"],
                "ar": ["صيد بحري وتحويل الأسماك", "سردين", "صيد بحري", "أسماك", "تونة", "جنبري"],
                "ar-TN": ["سردين", "حوت", "صيد بحري", "مصبرات حوت"],
                "ar-DZ": ["سردين", "صيد بحري"],
                "ar-LY": ["سردين", "صيد بحري"],
                "de": ["Fischerei", "Sardinen", "Fischverarbeitung"],
                "tr": ["Balıkçılık", "sardalya", "su ürünleri"],
                "tn-Latn": ["sardine", "hout", "7out", "peche", "said bahri", "thon"],
            },
            "organismes": ["APIA", "APII"],
            "commodites": ["Port", "EauPotable", "Assainissement"],
        },
        "SecteurAgroalimentaire": {
            "labels": {
                "fr": ["Industrie agroalimentaire", "agroalimentaire", "huile d'olive", "dattes", "conserverie"],
                "en": ["Agri-food industry", "food processing", "olive oil", "dates"],
                "ar": ["صناعات غذائية", "فلاحة", "زيت زيتون", "تمور"],
                "ar-TN": ["مواد غذائية", "زيت زيتون", "دقلة", "تمور"],
                "ar-DZ": ["صناعات غذائية"],
                "ar-LY": ["صناعات غذائية"],
                "de": ["Lebensmittelindustrie", "Agrarindustrie"],
                "tr": ["Gıda sanayi", "tarım sanayi"],
                "tn-Latn": ["agroalimentaire", "zit zitoun", "dagla", "alimentaire"],
            },
            "organismes": ["APII", "APIA"],
            "commodites": ["EauPotable", "Autoroute", "Electricite"],
        },
        "SecteurTextile": {
            "labels": {
                "fr": ["Textile et habillement", "textile", "confection", "couture", "cuir"],
                "en": ["Textile and apparel", "textile", "garment", "clothing"],
                "ar": ["نسيج وملابس", "نسيج", "خياطة"],
                "ar-TN": ["خياطة", "نسيج", "قماش"],
                "ar-DZ": ["نسيج"],
                "ar-LY": ["نسيج"],
                "de": ["Textilindustrie", "Bekleidung"],
                "tr": ["Tekstil", "konfeksiyon"],
                "tn-Latn": ["textile", "5iyata", "khiyata", "confection"],
            },
            "organismes": ["APII", "FIPA"],
            "commodites": ["Port", "Autoroute", "Electricite"],
        },
        "SecteurMecanique": {
            "labels": {
                "fr": ["Industrie mécanique et métallurgique", "mécanique", "métallurgie", "composants automobiles"],
                "en": ["Mechanical and metallurgical industry", "mechanical", "automotive components"],
                "ar": ["صناعات ميكانيكية ومعدنية", "ميكانيك", "قطع غيار السيارات"],
                "ar-TN": ["ميكانيك", "حدادة"],
                "ar-DZ": ["صناعات ميكانيكية"],
                "ar-LY": ["صناعات ميكانيكية"],
                "de": ["Maschinenbau", "Metallindustrie", "Automobilzulieferer"],
                "tr": ["Makine sanayi", "metal", "otomotiv"],
                "tn-Latn": ["mecanique", "metallurgie", "pieces auto"],
            },
            "organismes": ["APII", "TIA"],
            "commodites": ["Electricite", "Autoroute", "Port"],
        },
        "SecteurElectronique": {
            "labels": {
                "fr": ["Industrie électrique, électronique et TIC", "électronique", "câblage", "composants électroniques"],
                "en": ["Electronics and ICT", "electronics", "wiring", "semiconductors"],
                "ar": ["صناعات كهربائية وإلكترونية", "إلكترونيك", "كوابل"],
                "ar-TN": ["إلكترونيك", "كابلاج"],
                "ar-DZ": ["صناعات إلكترونية"],
                "ar-LY": ["صناعات إلكترونية"],
                "de": ["Elektronikindustrie", "Elektrotechnik"],
                "tr": ["Elektronik sanayi", "kablo"],
                "tn-Latn": ["electronique", "cablage", "electrique"],
            },
            "organismes": ["APII", "TIA", "FIPA"],
            "commodites": ["FibreOptique", "Aeroport", "Electricite"],
        },
        "SecteurChimie": {
            "labels": {
                "fr": ["Industrie chimique et parachimie", "chimie", "chimique", "détergents", "peinture", "pharmaceutique"],
                "en": ["Chemical industry", "chemicals", "pharma", "paint"],
                "ar": ["صناعات كيميائية", "كيمياء", "مواد تنظيف", "أدوية"],
                "ar-TN": ["كيمياء", "أدوية"],
                "ar-DZ": ["صناعات كيميائية"],
                "ar-LY": ["صناعات كيميائية"],
                "de": ["Chemieindustrie", "Pharma"],
                "tr": ["Kimya sanayi", "ilaç"],
                "tn-Latn": ["chimie", "chimique", "kimiya"],
            },
            "organismes": ["APII", "TIA"],
            "commodites": ["Assainissement", "GazNaturel", "Port"],
        },
        "SecteurLogistique": {
            "labels": {
                "fr": ["Logistique, transport et entreposage", "logistique", "entrepôt", "stockage"],
                "en": ["Logistics and warehousing", "logistics", "warehouse", "storage"],
                "ar": ["لوجستيك وتخزين", "لوجستيك", "مستودع"],
                "ar-TN": ["لوجستيك", "ديبو", "تخزين"],
                "ar-DZ": ["لوجستيك"],
                "ar-LY": ["لوجستيك"],
                "de": ["Logistik", "Lagerhaltung"],
                "tr": ["Lojistik", "depolama"],
                "tn-Latn": ["logistique", "stockage", "depot"],
            },
            "organismes": ["APII", "TIA"],
            "commodites": ["Port", "Autoroute", "Aeroport", "GareFerroviaire"],
        },
        "SecteurEnergieSolaire": {
            "labels": {
                "fr": ["Énergie solaire et énergies renouvelables", "énergie solaire", "photovoltaïque", "panneaux solaires"],
                "en": ["Solar and renewable energy", "solar energy", "photovoltaic"],
                "ar": ["طاقة شمسية وطاقات متجددة", "طاقة شمسية", "ألواح شمسية"],
                "ar-TN": ["طاقة شمسية"],
                "ar-DZ": ["طاقة شمسية"],
                "ar-LY": ["طاقة شمسية"],
                "de": ["Solarenergie", "Photovoltaik", "Erneuerbare Energien"],
                "tr": ["Güneş enerjisi", "yenilenebilir enerji"],
                "tn-Latn": ["solaire", "ta9a chamsiya", "photovoltaique"],
            },
            "organismes": ["APII", "TIA"],
            "commodites": ["Electricite", "Autoroute"],
        },
    }
    for sid, spec in secteurs.items():
        uri = AFI[sid]
        g.add((uri, RDF.type, AFI.SecteurActivite))
        _add_labels(g, uri, spec["labels"])
        for org in spec["organismes"]:
            g.add((uri, AFI.releveDeOrganisme, AFI[org]))
        for com in spec["commodites"]:
            g.add((uri, AFI.necessiteCommodite, AFI[com]))

    # 6. Incitations (8 languages)
    incitations: dict[str, dict[str, Any]] = {
        "SubventionDevRegional85": {
            "labels": {
                "fr": ["Incitations de développement régional (TIA)", "incitations développement régional"],
                "en": ["Regional development incentives (TIA)", "state regional incentives"],
                "ar": ["حوافز التنمية الجهوية (TIA)", "منحة التنمية الجهوية"],
                "ar-TN": ["حوافز التنمية الجهوية (TIA)", "امتيازات التنمية الجهوية"],
                "ar-DZ": ["حوافز التنمية الجهوية (TIA)"],
                "ar-LY": ["حوافز التنمية الجهوية (TIA)"],
                "de": ["Regionale Entwicklungsanreize (TIA)", "Förderung"],
                "tr": ["Bölgesel kalkınma teşvikleri (TIA)", "teşvik"],
                "tn-Latn": ["imtiyezet tanmiya jihawiya", "min7a tanmiya jihawiya"],
            },
            "org": "TIA",
        },
        "DeductionAPII": {
            "labels": {
                "fr": ["Incitations de développement régional (TIA)", "accompagnement APII"],
                "en": ["Regional development incentives (TIA)", "APII investment support"],
                "ar": ["حوافز التنمية الجهوية (TIA)", "مرافقة وكالة النهوض بالصناعة"],
                "ar-TN": ["حوافز التنمية الجهوية (TIA)", "مرافقة APII"],
                "de": ["Regionale Entwicklungsanreize (TIA)"],
                "tr": ["Bölgesel kalkınma teşvikleri (TIA)"],
                "tn-Latn": ["imtiyezet tanmiya jihawiya", "moraf9a apii"],
            },
            "org": "TIA",
        },
        "ExonerationFiscale10Ans": {
            "labels": {
                "fr": ["Exonération fiscale et sociale (10 ans)", "exonération d'impôt 10 ans", "exonération CNSS"],
                "en": ["10-year tax and social security exemption"],
                "ar": ["إعفاء جبائي واجتماعي لمدة 10 سنوات"],
                "ar-TN": ["إعفاء 10 سنين"],
                "de": ["10-jährige Steuerbefreiung"],
                "tr": ["10 yıllık vergi muafiyeti"],
                "tn-Latn": ["exoneration 10 ans", "i3fa2 10 snin"],
            },
            "org": "TIA",
        },
        "ExonerationTFP": {
            "labels": {
                "fr": ["Exonération TFP / FOPROLOS", "TFP"],
                "en": ["TFP payroll tax exemption"],
                "ar": ["إعفاء من الأداء على التكوين المهني"],
                "de": ["TFP-Steuerbefreiung"],
                "tr": ["TFP vergi muafiyeti"],
                "tn-Latn": ["exoneration tfp", "tfp"],
            },
            "org": "APII",
        },
    }
    for inc_id, spec in incitations.items():
        uri = AFI[inc_id]
        g.add((uri, RDF.type, AFI.Incitation))
        _add_labels(g, uri, spec["labels"])
        if "max_pct" in spec:
            g.add((uri, AFI.tauxSubventionMax, Literal(spec["max_pct"], datatype=XSD.integer)))
        if "org" in spec:
            g.add((uri, AFI.releveDeOrganisme, AFI[spec["org"]]))
        g.add((AFI.ZoneDevRegional, AFI.eligibleA, uri))

    # 7. Démarches & Projets
    for did, (labels, svc_uri) in {
        "DemarcheAcquisition": ({"fr": ["Démarche d'acquisition de lot", "demande d'achat"], "en": ["Plot acquisition procedure"], "ar": ["إجراءات اقتناء مقسم صناعي"], "tn-Latn": ["chira lot"]}, "ServiceAcquisition"),
        "DemarcheEncheres": ({"fr": ["Participation aux enchères publiques"], "en": ["Public auction procedure"], "ar": ["المشاركة في المزاد العلني"], "tn-Latn": ["mazed"]}, "ServiceEncheres"),
        "DemarcheEtudeProjet": ({"fr": ["Étude de faisabilité et déclaration de projet", "étude de projet"], "en": ["Project feasibility study"], "ar": ["دراسة جدوى وتصريح بالاستثمار"], "tn-Latn": ["etude projet"]}, None),
        "DemarchePiecesDossier": ({"fr": ["Pièces demandées et constitution du dossier", "pièces à fournir"], "en": ["Required documents"], "ar": ["الوثائق المطلوبة"], "tn-Latn": ["awra9 matlouba"]}, None),
    }.items():
        uri = AFI[did]
        g.add((uri, RDF.type, AFI.Demarche))
        _add_labels(g, uri, labels)
        g.add((uri, AFI.releveDeOrganisme, AFI.AFI))
        if svc_uri:
            g.add((uri, AFI.concerneService, AFI[svc_uri]))

    for pid, labels in {
        "ProjetIndustriel": {"fr": ["Projet industriel", "usine industrielle"], "en": ["Industrial project"], "ar": ["مشروع صناعي"], "tn-Latn": ["projet industriel"]},
        "ProjetAgroIndustriel": {"fr": ["Projet agro-industriel"], "en": ["Agro-industrial project"], "ar": ["مشروع فلاحي صناعي"], "tn-Latn": ["projet agro"]},
        "ProjetExportateur": {"fr": ["Projet totalement exportateur"], "en": ["Fully exporting project"], "ar": ["مشروع مصدر كليا"], "tn-Latn": ["exportateur"]},
        "ProjetInteretNational": {"fr": ["Projet d'intérêt national (>= 15 MDT)"], "en": ["Project of national interest"], "ar": ["مشروع ذو أهمية وطنية"], "tn-Latn": ["projet interet national"]},
    }.items():
        uri = AFI[pid]
        g.add((uri, RDF.type, AFI.Projet))
        _add_labels(g, uri, labels)
    g.add((AFI.ProjetAgroIndustriel, AFI.releveDeOrganisme, AFI.APIA))
    g.add((AFI.ProjetInteretNational, AFI.releveDeOrganisme, AFI.TIA))
    g.add((AFI.ProjetExportateur, AFI.releveDeOrganisme, AFI.FIPA))

    # 8. All 8 Mandatory Official AFI Services (full 8 languages + IDs 12-25)
    for code, meta in AFI_SERVICES_CATALOG.items():
        uri = AFI[SERVICE_CODE_TO_URI[code]]
        g.add((uri, RDF.type, AFI.ServiceAFI))
        _add_labels(g, uri, SERVICE_MULTILINGUAL_LABELS[code])
        for kid in meta["knowledge_ids"]:
            g.add((uri, AFI.connaissanceId, Literal(int(kid), datatype=XSD.integer)))
        g.add((uri, AFI.releveDeOrganisme, AFI.AFI))

    # 9. Governorates, Zones, Commodities & Lot Links from afi.db (NO stale prices/statuses!)
    for gid, meta in GOVERNORATES.items():
        g_uri = AFI[f"Gouv_{gid}"]
        g.add((g_uri, RDF.type, AFI.Gouvernorat))
        g.add((g_uri, RDF.type, AFI.Lieu))
        g.add((g_uri, RDFS.label, Literal(meta["fr"], lang="fr")))
        g.add((g_uri, RDFS.label, Literal(meta["ar"], lang="ar")))
        for al in meta["aliases"]:
            if al.lower() != meta["fr"].lower() and al != meta["ar"]:
                lang = "ar" if re.search(r"[\u0600-\u06FF]", al) else "tn-Latn"
                g.add((g_uri, SKOS.altLabel, Literal(al, lang=lang)))

    if DB_PATH.exists():
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        for z in cur.execute(
            "SELECT code_zone, zone_libelle_francais, zone_libelle_arabe, gouv_id, zone_devReg FROM zones"
        ):
            code = int(z["code_zone"])
            z_uri = AFI[f"Zone_{code}"]
            g.add((z_uri, RDF.type, AFI.ZoneIndustrielle))
            g.add((z_uri, RDF.type, AFI.Lieu))
            if z["zone_devReg"] == 1:
                g.add((z_uri, RDF.type, AFI.ZoneDevRegional))
            g.add((z_uri, AFI.codeZone, Literal(code, datatype=XSD.integer)))
            g.add((z_uri, AFI.estDevRegional, Literal(bool(z["zone_devReg"] == 1), datatype=XSD.boolean)))
            if z["zone_libelle_francais"]:
                g.add((z_uri, RDFS.label, Literal(str(z["zone_libelle_francais"]).strip(), lang="fr")))
            if z["zone_libelle_arabe"]:
                g.add((z_uri, RDFS.label, Literal(str(z["zone_libelle_arabe"]).strip(), lang="ar")))
            if z["gouv_id"] in GOVERNORATES:
                g.add((z_uri, AFI.dansGouvernorat, AFI[f"Gouv_{int(z['gouv_id'])}"]))

        for c in cur.execute("SELECT DISTINCT code_zone, com_id FROM zone_commodites"):
            com_cls = COM_ID_TO_ONTOLOGY.get(c["com_id"])
            if com_cls:
                g.add((AFI[f"Zone_{int(c['code_zone'])}"], AFI.procheDe, AFI[com_cls]))

        for l in cur.execute("SELECT LOT_ID, ZONE_ID FROM lots WHERE ZONE_ID IS NOT NULL"):
            zone_id_str = str(l["ZONE_ID"]).strip()
            if not zone_id_str.isdigit():
                continue
            lot_id = int(l["LOT_ID"])
            l_uri = AFI[f"Lot_{lot_id}"]
            g.add((l_uri, RDF.type, AFI.Lot))
            g.add((l_uri, AFI.lotId, Literal(lot_id, datatype=XSD.integer)))
            g.add((l_uri, AFI.dansZone, AFI[f"Zone_{int(zone_id_str)}"]))

        conn.close()

    # Link the 23 indexed Zone Cahiers des Charges into the Knowledge Graph (afi:hasCahierDesCharges)
    if CAHIERS_INDEX_PATH.exists():
        cidx = json.loads(CAHIERS_INDEX_PATH.read_text(encoding="utf-8"))
        for item in cidx.get("cahiers", []):
            zcode = item.get("zone_code_db") or item.get("zone_code")
            fname = item.get("filename")
            if zcode and str(zcode).isdigit() and fname:
                g.add((AFI[f"Zone_{int(zcode)}"], AFI.hasCahierDesCharges, Literal(fname, datatype=XSD.string)))

    return g


class DalilaOntology:
    """In-memory cached RDF/OWL 2 ontology manager (< 50 ms warm semantic analysis)."""

    def __init__(self, ttl_path: Path = ONTOLOGY_PATH) -> None:
        self.ttl_path = ttl_path
        self.versions_dir = VERSIONS_DIR
        self.provenance_path = PROVENANCE_LOG_PATH
        self.graph = Graph()
        self.version = "2.1.0"

        # Fast pre-normalized in-memory lookup indexes
        self._exact_map: dict[str, list[tuple[str, URIRef, str]]] = {}
        self._phonetic_map: dict[str, list[tuple[str, URIRef, str]]] = {}
        self._multiword_labels: list[tuple[str, str, URIRef, str]] = []
        self._single_vocab: list[str] = []
        self._phonetic_vocab: list[str] = []
        self._family_cache: dict[URIRef, str] = {}
        self._relations_cache: dict[URIRef, dict[str, Any]] = {}

        self._load_or_build()

    def _load_or_build(self) -> None:
        if self.ttl_path.exists() and self.ttl_path.stat().st_size > 10_000:
            self.graph.parse(str(self.ttl_path), format="turtle")
        else:
            self.rebuild()
            return
        self._rebuild_fast_indexes()

    def rebuild(self) -> dict[str, Any]:
        self.graph = _create_base_graph()
        self.ttl_path.parent.mkdir(parents=True, exist_ok=True)
        self.graph.serialize(destination=str(self.ttl_path), format="turtle")
        self._rebuild_fast_indexes()
        return self.summary()

    def _compute_family(self, uri: URIRef) -> str:
        local = str(uri).split("#")[-1]
        if local in MANDATORY_FAMILIES:
            return local
        types = {str(t).split("#")[-1] for t in self.graph.objects(uri, RDF.type)}
        for fam in MANDATORY_FAMILIES:
            if fam in types:
                return fam
        if "ZoneIndustrielle" in types or "ZoneDevRegional" in types or "Gouvernorat" in types:
            return "Lieu"
        return "Concept"

    def _rebuild_fast_indexes(self) -> None:
        """Build O(1) exact/phonetic maps and pre-cached OWL relations (invalidated only on mutation)."""
        exact_map: dict[str, list[tuple[str, URIRef, str]]] = {}
        phonetic_map: dict[str, list[tuple[str, URIRef, str]]] = {}
        multiword: list[tuple[str, str, URIRef, str]] = []
        family_cache: dict[URIRef, str] = {}
        relations_cache: dict[URIRef, dict[str, Any]] = {}
        seen_uris: set[URIRef] = set()

        for s, p, o in self.graph:
            if p not in (RDFS.label, SKOS.altLabel) or not isinstance(o, Literal) or not isinstance(s, URIRef):
                continue
            local = str(s).split("#")[-1]
            if local.startswith("Lot_"):
                continue

            orig = str(o)
            lang = o.language or ""
            norm = _normalize(orig)
            if len(norm) < 2:
                continue

            seen_uris.add(s)
            exact_map.setdefault(norm, []).append((orig, s, lang))

            if " " in norm:
                multiword.append((norm, orig, s, lang))
            else:
                phon = _phonetic_normalize(norm)
                if len(phon) >= 3:
                    phonetic_map.setdefault(phon, []).append((orig, s, lang))

        multiword.sort(key=lambda x: -len(x[0]))

        # Pre-cache family & OWL relations for every indexed concept URI
        dev_reg_incentives = [str(i).split("#")[-1] for i in self.graph.objects(AFI.ZoneDevRegional, AFI.eligibleA)]
        for uri in seen_uris:
            family_cache[uri] = self._compute_family(uri)
            is_dr = (uri, RDF.type, AFI.ZoneDevRegional) in self.graph
            relations_cache[uri] = {
                "organisms": [str(x).split("#")[-1] for x in self.graph.objects(uri, AFI.releveDeOrganisme)],
                "commodities": [str(x).split("#")[-1] for x in self.graph.objects(uri, AFI.necessiteCommodite)],
                "incentives": [str(x).split("#")[-1] for x in self.graph.objects(uri, AFI.eligibleA)],
                "services": [str(x).split("#")[-1] for x in self.graph.objects(uri, AFI.concerneService)],
                "is_dev_regional": is_dr,
                "dev_reg_incentives": dev_reg_incentives if is_dr else [],
            }

        self._exact_map = exact_map
        self._phonetic_map = phonetic_map
        self._multiword_labels = multiword
        self._single_vocab = [k for k in exact_map.keys() if " " not in k and len(k) >= 4]
        self._phonetic_vocab = [k for k in phonetic_map.keys() if len(k) >= 4]
        self._family_cache = family_cache
        self._relations_cache = relations_cache

    def _match_token(self, token: str) -> list[tuple[str, URIRef, str, float, str]]:
        """Match a single normalized token via Exact -> Phonetic/Arabizi -> Fuzzy (difflib)."""
        if token in self._exact_map:
            return [(orig, uri, lang, 1.0, "exact") for orig, uri, lang in self._exact_map[token]]

        phon = _phonetic_normalize(token)
        # Short Arabic words change meaning with one letter ('اسمك' your name vs 'سمك' fish): no letter dropping.
        is_short_arabic = len(token) <= 5 and bool(re.search(r"[؀-ۿ]", token))
        if len(phon) >= 3 and phon in self._phonetic_map and not (is_short_arabic and len(phon) < len(token)):
            return [(orig, uri, lang, 0.92, "phonetic") for orig, uri, lang in self._phonetic_map[phon]]

        if len(token) < 4:
            return []

        # Fuzzy match on normalized single-word vocabulary
        best_hits: list[tuple[str, URIRef, str, float, str]] = []
        close = difflib.get_close_matches(token, self._single_vocab, n=2, cutoff=0.9 if is_short_arabic else 0.78)
        for cand in close:
            ratio = round(difflib.SequenceMatcher(None, token, cand).ratio(), 3)
            for orig, uri, lang in self._exact_map[cand]:
                best_hits.append((orig, uri, lang, ratio, "fuzzy"))
        if best_hits:
            return best_hits

        # Fuzzy match on phonetic vocabulary (catches 'sfeks' -> 'sfax' / 'hypotek' -> 'hypothek')
        if len(phon) >= 4:
            close_p = difflib.get_close_matches(phon, self._phonetic_vocab, n=2, cutoff=0.9 if is_short_arabic else 0.76)
            for cand_p in close_p:
                ratio = round(difflib.SequenceMatcher(None, phon, cand_p).ratio() * 0.95, 3)
                for orig, uri, lang in self._phonetic_map[cand_p]:
                    best_hits.append((orig, uri, lang, ratio, "fuzzy_phonetic"))
        return best_hits

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for fam in MANDATORY_FAMILIES:
            q = f"""
            PREFIX afi: <https://afi.nat.tn/ontology/dalila#>
            PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
            PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
            SELECT (COUNT(DISTINCT ?x) AS ?c) WHERE {{
                ?x rdf:type/rdfs:subClassOf* afi:{fam} .
            }}
            """
            res = list(self.graph.query(q))
            counts[fam] = int(res[0][0]) if res else 0

        try:
            rel_path = str(self.ttl_path.relative_to(PROJECT_ROOT)).replace("\\", "/")
        except ValueError:
            rel_path = str(self.ttl_path).replace("\\", "/")

        return {
            "ontology_path": rel_path,
            "version": self.version,
            "total_triples": len(self.graph),
            "mandatory_families_count": len(MANDATORY_FAMILIES),
            "counts_by_family": counts,
            "indexed_labels_count": len(self._exact_map),
            "snapshots_count": len(list(self.versions_dir.glob("*.ttl"))) if self.versions_dir.exists() else 0,
            "provenance_entries_count": len(self.get_provenance_log()),
        }

    def resolve_term(self, term: str) -> list[dict[str, Any]]:
        """Resolve any term (8 languages, Arabizi, or misspelled) with confidence score."""
        norm = _normalize(term)
        if not norm:
            return []

        raw_hits: list[tuple[str, URIRef, str, float, str]] = []
        if norm in self._exact_map:
            raw_hits = [(orig, uri, lang, 1.0, "exact") for orig, uri, lang in self._exact_map[norm]]
        else:
            raw_hits = self._match_token(norm)

        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for orig, uri, lang, conf, mtype in sorted(raw_hits, key=lambda x: -x[3]):
            u_str = str(uri)
            if u_str in seen:
                continue
            seen.add(u_str)
            out.append(
                {
                    "uri": u_str,
                    "local_name": u_str.split("#")[-1],
                    "family": self._family_cache.get(uri, "Concept"),
                    "matched_label": orig,
                    "lang": lang,
                    "confidence": conf,
                    "match_type": mtype,
                }
            )
        return out

    def semantic_analyze(self, text: str, *, allow_fuzzy_sectors: bool = True) -> dict[str, Any]:
        """Ultra-fast (< 50 ms warm) multilingual semantic analysis + BF20 graph reasoning.
        Strictly filters <= 2-char tokens and common FR/EN/AR/TN stopwords to prevent false positives.
        """
        norm_text = _normalize(text)
        tokens = [t for t in norm_text.split() if len(t) > 2 and t not in SEMANTIC_STOPWORDS]
        padded = f" {norm_text} "

        matched_concepts: list[dict[str, Any]] = []
        matched_uris: set[URIRef] = set()

        def _record(uri: URIRef, orig: str, lang: str, conf: float, mtype: str) -> None:
            # Grounded retail/service context contradicts fuzzy sector guesses
            # such as hanout -> hout (fish). Exact evidence remains available.
            if not allow_fuzzy_sectors and self._family_cache.get(uri) == 'SecteurActivite' and mtype.startswith('fuzzy'):
                return
            if uri in matched_uris:
                return
            matched_uris.add(uri)
            matched_concepts.append(
                {
                    "uri": str(uri),
                    "local_name": str(uri).split("#")[-1],
                    "family": self._family_cache.get(uri, "Concept"),
                    "matched_label": orig,
                    "lang": lang,
                    "confidence": conf,
                    "match_type": mtype,
                }
            )

        # 1. Exact multi-word phrases
        for norm_lbl, orig_lbl, uri, lang in self._multiword_labels:
            if f" {norm_lbl} " in padded:
                _record(uri, orig_lbl, lang, 1.0, "exact_phrase")

        # 2. Single tokens (exact -> phonetic/Arabizi -> fuzzy; skip protected tech/road/Roman codes)
        for tok in tokens:
            if _ONT_PROTECTED_TOKEN_RE.match(tok):
                continue
            for orig, uri, lang, conf, mtype in self._match_token(tok):
                _record(uri, orig, lang, conf, mtype)

        # 3. Graph reasoning from pre-cached OWL relations (0 rdflib overhead)
        inferred_organisms: list[str] = []
        recommended_commodities: list[str] = []
        inferred_incentives: list[str] = []
        inferred_services: list[str] = []
        explanations: list[str] = []

        for uri in matched_uris:
            src_name = str(uri).split("#")[-1]
            rel = self._relations_cache.get(uri, {})

            for oname in rel.get("organisms", []):
                if oname not in inferred_organisms:
                    inferred_organisms.append(oname)
                explanations.append(f"{src_name} --[afi:releveDeOrganisme]--> {oname}")

            for cname in rel.get("commodities", []):
                if cname not in recommended_commodities:
                    recommended_commodities.append(cname)
                explanations.append(f"{src_name} --[afi:necessiteCommodite]--> {cname}")

            for iname in rel.get("incentives", []):
                if iname not in inferred_incentives:
                    inferred_incentives.append(iname)
                explanations.append(f"{src_name} --[afi:eligibleA]--> {iname}")

            for sname in rel.get("services", []):
                if sname not in inferred_services:
                    inferred_services.append(sname)
                explanations.append(f"{src_name} --[afi:concerneService]--> {sname}")

            for iname in rel.get("dev_reg_incentives", []):
                if iname not in inferred_incentives:
                    inferred_incentives.append(iname)
                explanations.append(f"{src_name} (ZoneDevRegional) --[afi:eligibleA]--> {iname}")

        return {
            "input_text": text,
            "matched_concepts": matched_concepts,
            "inferred_organisms": inferred_organisms,
            "recommended_commodities": recommended_commodities,
            "inferred_incentives": inferred_incentives,
            "inferred_services": inferred_services,
            "reasoning_links": explanations,
        }

    def run_sparql(self, query_str: str) -> dict[str, Any]:
        cleaned = query_str.strip()
        if not cleaned:
            raise ValueError("Empty SPARQL query.")
        if SPARQL_FORBIDDEN_RE.search(cleaned):
            raise ValueError(
                "Write, update, federated (SERVICE), and external dataset (LOAD/FROM) SPARQL operations are strictly forbidden."
            )
        if not re.search(r"\b(SELECT|ASK)\b", cleaned, flags=re.I):
            raise ValueError("Only read-only SELECT and ASK SPARQL 1.1 queries are allowed.")

        res = self.graph.query(cleaned)
        if res.type == "ASK":
            return {"type": "ASK", "boolean": bool(res.askAnswer)}

        vars_list = [str(v) for v in (res.vars or [])]
        rows = [{v: str(row[i]) if row[i] is not None else "" for i, v in enumerate(vars_list)} for row in res]
        return {"type": "SELECT", "variables": vars_list, "count": len(rows), "rows": rows}

    def get_provenance_log(self) -> list[dict[str, Any]]:
        if not self.provenance_path.exists():
            return []
        try:
            return json.loads(self.provenance_path.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _append_provenance(self, entry: dict[str, Any]) -> None:
        self.versions_dir.mkdir(parents=True, exist_ok=True)
        log = self.get_provenance_log()
        log.append(entry)
        self.provenance_path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")

    def _save_snapshot(self, reason: str) -> tuple[str, str]:
        self.versions_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        safe_reason = re.sub(r"[^a-zA-Z0-9_\-]", "_", reason)[:32]
        version_id = f"v_{ts}"
        snap_name = f"dalila_ontology_{ts}_{safe_reason}.ttl"
        self.graph.serialize(destination=str(self.versions_dir / snap_name), format="turtle")
        return version_id, snap_name

    def _atomic_save_graph(self) -> None:
        tmp_path = self.ttl_path.with_suffix(".ttl.tmp")
        self.graph.serialize(destination=str(tmp_path), format="turtle")
        shutil.move(str(tmp_path), str(self.ttl_path))

    def add_synonym(
        self,
        concept_uri: str,
        label: str,
        lang_tag: str,
        provenance: str = "manual",
    ) -> dict[str, Any]:
        """Add a skos:altLabel synonym with exact added-triple tracking & BNF15 provenance entry."""
        uri = AFI[concept_uri] if not concept_uri.startswith("http") else URIRef(concept_uri)
        if (uri, None, None) not in self.graph:
            raise ValueError(f"Concept URI not found in ontology: {uri}")

        version_id, snapshot = self._save_snapshot(f"before_add_{label}")
        now_iso = datetime.now(timezone.utc).isoformat()
        clean_lbl = label.strip()
        clean_lang = lang_tag.strip()
        lit = Literal(clean_lbl, lang=clean_lang)
        self.graph.add((uri, SKOS.altLabel, lit))
        self.graph.add((uri, DCTERMS.modified, Literal(now_iso, datatype=XSD.dateTime)))
        self._atomic_save_graph()
        self._rebuild_fast_indexes()

        added_triples = [
            [str(uri), str(SKOS.altLabel), clean_lbl, "literal", clean_lang],
        ]

        record = {
            "version_id": version_id,
            "action": "add_synonym",
            "concept_uri": str(uri),
            "label": clean_lbl,
            "lang_tag": clean_lang,
            "added_triples": added_triples,
            "source": provenance,
            "created_at": now_iso,
            "snapshot_before": snapshot,
            "rolled_back": False,
        }
        self._append_provenance(record)
        return record

    def remove_triples(self, triples: list[list[str]], provenance: str = "rollback") -> dict[str, Any]:
        """Remove ONLY the specified RDF triples (publication-specific rollback, preserving all other work)."""
        now_iso = datetime.now(timezone.utc).isoformat()
        removed_count = 0
        for item in triples:
            if len(item) < 4:
                continue
            s_uri = URIRef(item[0])
            p_uri = URIRef(item[1])
            obj_val = item[2]
            obj_kind = item[3]
            extra = item[4] if len(item) > 4 else None
            if obj_kind == "uri":
                o_node: Any = URIRef(obj_val)
            elif extra:
                o_node = Literal(obj_val, lang=extra)
            else:
                o_node = Literal(obj_val)
            if (s_uri, p_uri, o_node) in self.graph:
                self.graph.remove((s_uri, p_uri, o_node))
                removed_count += 1

        self._atomic_save_graph()
        self._rebuild_fast_indexes()
        record = {
            "action": "remove_triples",
            "removed_count": removed_count,
            "source": provenance,
            "created_at": now_iso,
        }
        self._append_provenance(record)
        return record

    def remove_synonym(self, concept_uri: str, label: str, lang_tag: str, provenance: str = "manual") -> dict[str, Any]:
        uri = AFI[concept_uri] if not concept_uri.startswith("http") else URIRef(concept_uri)
        version_id, snapshot = self._save_snapshot(f"before_remove_{label}")
        now_iso = datetime.now(timezone.utc).isoformat()
        lit = Literal(label.strip(), lang=lang_tag.strip())
        existed = (uri, SKOS.altLabel, lit) in self.graph
        self.graph.remove((uri, SKOS.altLabel, lit))
        self._atomic_save_graph()
        self._rebuild_fast_indexes()

        record = {
            "version_id": version_id,
            "action": "remove_synonym",
            "concept_uri": str(uri),
            "label": label.strip(),
            "lang_tag": lang_tag.strip(),
            "source": provenance,
            "created_at": now_iso,
            "existed": existed,
            "snapshot_before": snapshot,
        }
        self._append_provenance(record)
        return record

    def rollback_version(self, snapshot_filename: str) -> dict[str, Any]:
        snap_path = self.versions_dir / snapshot_filename
        if not snap_path.exists():
            raise FileNotFoundError(f"Snapshot not found: {snapshot_filename}")
        shutil.copy2(snap_path, self.ttl_path)
        self.graph = Graph()
        self.graph.parse(str(self.ttl_path), format="turtle")
        self._rebuild_fast_indexes()

        # Mark corresponding provenance record as rolled back
        log = self.get_provenance_log()
        for entry in log:
            if entry.get("snapshot_before") == snapshot_filename:
                entry["rolled_back"] = True
                entry["rolled_back_at"] = datetime.now(timezone.utc).isoformat()
        if log:
            self.provenance_path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")

        return {
            "action": "rollback_version",
            "restored_snapshot": snapshot_filename,
            "total_triples": len(self.graph),
        }

    def validate_ontology(self) -> dict[str, Any]:
        errors: list[str] = []
        fresh = Graph()
        try:
            fresh.parse(str(self.ttl_path), format="turtle")
        except Exception as exc:
            return {"valid": False, "errors": [f"Turtle parse error: {exc}"]}

        for fam in MANDATORY_FAMILIES:
            if (AFI[fam], RDF.type, OWL.Class) not in fresh:
                errors.append(f"Missing mandatory owl:Class afi:{fam}")

        forbidden_lot_preds = {"prixUnitaire", "prix_m2", "lotStatus", "statut", "surface", "disponible"}
        for s in fresh.subjects(RDF.type, AFI.Lot):
            for p in fresh.predicates(subject=s):
                local_p = str(p).split("#")[-1]
                if local_p in forbidden_lot_preds:
                    errors.append(f"Stale live-DB property {local_p} found on {s}")
                    break

        # OWL 2 RL disjointness check: collect explicit owl:disjointWith axioms + core disjoint pairs
        disjoint_pairs: set[tuple[URIRef, URIRef]] = set()
        for c1, c2 in CORE_DISJOINT_PAIRS:
            disjoint_pairs.add((AFI[c1], AFI[c2]))
            disjoint_pairs.add((AFI[c2], AFI[c1]))
        for c1, c2 in fresh.subject_objects(OWL.disjointWith):
            if isinstance(c1, URIRef) and isinstance(c2, URIRef):
                disjoint_pairs.add((c1, c2))
                disjoint_pairs.add((c2, c1))

        # Build transitive rdfs:subClassOf + symmetric owl:equivalentClass map
        super_map: dict[URIRef, set[URIRef]] = {}
        for sub, sup in fresh.subject_objects(RDFS.subClassOf):
            if isinstance(sub, URIRef) and isinstance(sup, URIRef):
                super_map.setdefault(sub, set()).add(sup)
        for c1, c2 in fresh.subject_objects(OWL.equivalentClass):
            if isinstance(c1, URIRef) and isinstance(c2, URIRef):
                super_map.setdefault(c1, set()).add(c2)
                super_map.setdefault(c2, set()).add(c1)

        def _expand_types(direct_types: set[URIRef]) -> set[URIRef]:
            expanded = set(direct_types)
            stack = list(direct_types)
            while stack:
                cur = stack.pop()
                for sup in super_map.get(cur, ()):
                    if sup not in expanded:
                        expanded.add(sup)
                        stack.append(sup)
            return expanded

        subj_types: dict[URIRef, set[URIRef]] = {}
        for s, t in fresh.subject_objects(RDF.type):
            if isinstance(s, URIRef) and isinstance(t, URIRef):
                subj_types.setdefault(s, set()).add(t)

        for s, direct_ts in subj_types.items():
            if len(direct_ts) < 2 and not any(t in super_map for t in direct_ts):
                continue
            all_ts = _expand_types(direct_ts)
            ts_list = list(all_ts)
            found_conflict = False
            for i in range(len(ts_list)):
                for j in range(i + 1, len(ts_list)):
                    if (ts_list[i], ts_list[j]) in disjoint_pairs:
                        c1_name = str(ts_list[i]).split("#")[-1]
                        c2_name = str(ts_list[j]).split("#")[-1]
                        errors.append(f"OWL disjointness contradiction: {s} is typed as both {c1_name} and {c2_name}")
                        found_conflict = True
                        break
                if found_conflict:
                    break

        # OWL 2 RL FunctionalProperty check (respecting Open World Assumption!):
        # - Functional DatatypeProperty with >1 distinct Literal -> contradiction.
        # - Functional ObjectProperty with two URIRefs -> entails owl:sameAs (consistent UNLESS
        #   explicitly owl:differentFrom or their combined types violate owl:disjointWith!).
        different_pairs: set[tuple[URIRef, URIRef]] = set()
        for a, b in fresh.subject_objects(OWL.differentFrom):
            if isinstance(a, URIRef) and isinstance(b, URIRef):
                different_pairs.add((a, b))
                different_pairs.add((b, a))

        for prop in fresh.subjects(RDF.type, OWL.FunctionalProperty):
            is_datatype_prop = (prop, RDF.type, OWL.DatatypeProperty) in fresh
            by_subj: dict[Any, list[Any]] = {}
            for s, o in fresh.subject_objects(prop):
                by_subj.setdefault(s, []).append(o)
            for s, vals in by_subj.items():
                uniq = list(dict.fromkeys(vals))
                if len(uniq) <= 1:
                    continue
                if is_datatype_prop or any(isinstance(v, Literal) for v in uniq):
                    errors.append(
                        f"OWL FunctionalProperty datatype contradiction: {s} has {len(uniq)} distinct literals for {prop}"
                    )
                    continue
                # ObjectProperty: check explicit owl:differentFrom or disjoint types on implied sameAs individuals
                conflict = False
                for i in range(len(uniq)):
                    for j in range(i + 1, len(uniq)):
                        a, b = uniq[i], uniq[j]
                        if (a, b) in different_pairs:
                            errors.append(
                                f"OWL FunctionalProperty contradiction: {s} links {prop} to explicitly different individuals {a} and {b}"
                            )
                            conflict = True
                            break
                        if isinstance(a, URIRef) and isinstance(b, URIRef):
                            ta = _expand_types(subj_types.get(a, set()))
                            tb = _expand_types(subj_types.get(b, set()))
                            if any((x, y) in disjoint_pairs for x in ta for y in tb):
                                errors.append(
                                    f"OWL FunctionalProperty contradiction: implied sameAs({a}, {b}) violates disjointness"
                                )
                                conflict = True
                                break
                    if conflict:
                        break

        return {
            "valid": len(errors) == 0,
            "owl_profile": "OWL2-RL-Disjointness+FunctionalProperty",
            "reloaded_triples": len(fresh),
            "mandatory_families_verified": len(MANDATORY_FAMILIES) - sum(1 for e in errors if "Missing mandatory" in e),
            "errors": errors,
        }


_ONTOLOGY_SINGLETON: Optional[DalilaOntology] = None


def get_ontology() -> DalilaOntology:
    global _ONTOLOGY_SINGLETON
    if _ONTOLOGY_SINGLETON is None:
        _ONTOLOGY_SINGLETON = DalilaOntology()
    return _ONTOLOGY_SINGLETON


def build_and_save_ontology() -> dict[str, Any]:
    ont = get_ontology()
    return ont.rebuild()
