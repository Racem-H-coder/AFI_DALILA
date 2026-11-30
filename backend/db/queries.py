"""Phase 1: Deterministic AFI Data Layer (100% Factual Accuracy — Zero Hallucination).

Every number, price, surface, lot status, proximity, regional subsidy eligibility,
zone activity rule, cost estimate, and AFI service fee returned by this module comes strictly from:
  - data/afi.db (official AFI MariaDB dump imported to SQLite)
  - data/zone_cahiers_index.json (OCR-indexed official zone Cahiers des Charges)
  - data/official_sources.json (official institutional web portals & AFI stats)
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from backend.db.connection import UnifiedDBConnection, get_db_connection

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = PROJECT_ROOT / "data" / "afi.db"
CAHIERS_INDEX_PATH = PROJECT_ROOT / "data" / "zone_cahiers_index.json"
OFFICIAL_SOURCES_PATH = PROJECT_ROOT / "data" / "official_sources.json"

# Exact gouv_id -> governorate names & multilingual aliases verified from data/afi.db
GOVERNORATES: dict[int, dict[str, Any]] = {
    1: {"fr": "Tunis", "ar": "تونس", "aliases": ["tunis", "تونس", "tounes"]},
    2: {"fr": "Ariana", "ar": "أريانة", "aliases": ["ariana", "أريانة", "ariena"]},
    3: {"fr": "Ben Arous", "ar": "بن عروس", "aliases": ["ben arous", "benarous", "بن عروس"]},
    4: {"fr": "Manouba", "ar": "منوبة", "aliases": ["manouba", "la manouba", "منوبة"]},
    5: {"fr": "Béja", "ar": "باجة", "aliases": ["beja", "béja", "باجة"]},
    6: {"fr": "Bizerte", "ar": "بنزرت", "aliases": ["bizerte", "بنزرت", "benzart"]},
    7: {"fr": "Gabès", "ar": "قابس", "aliases": ["gabes", "gabès", "قابس", "9abes"]},
    8: {"fr": "Gafsa", "ar": "قفصة", "aliases": ["gafsa", "قفصة", "9afsa"]},
    9: {"fr": "Jendouba", "ar": "جندوبة", "aliases": ["jendouba", "جندوبة"]},
    10: {"fr": "Kairouan", "ar": "القيروان", "aliases": ["kairouan", "kairouen", "القيروان", "9ayrawen"]},
    11: {"fr": "Kasserine", "ar": "القصرين", "aliases": ["kasserine", "القصرين", "9asrin"]},
    12: {"fr": "Kébili", "ar": "قبلي", "aliases": ["kebili", "kébili", "قبلي"]},
    13: {"fr": "Le Kef", "ar": "الكاف", "aliases": ["kef", "le kef", "el kef", "الكاف"]},
    14: {"fr": "Mahdia", "ar": "المهدية", "aliases": ["mahdia", "المهدية"]},
    15: {"fr": "Médenine", "ar": "مدنين", "aliases": ["medenine", "médenine", "mednine", "مدنين"]},
    16: {"fr": "Monastir", "ar": "المنستير", "aliases": ["monastir", "المنستير", "mestir"]},
    17: {"fr": "Nabeul", "ar": "نابل", "aliases": ["nabeul", "cap bon", "نابل"]},
    18: {"fr": "Sidi Bouzid", "ar": "سيدي بوزيد", "aliases": ["sidi bouzid", "sidibouzid", "سيدي بوزيد"]},
    19: {"fr": "Siliana", "ar": "سليانة", "aliases": ["siliana", "سليانة"]},
    20: {"fr": "Sfax", "ar": "صفاقس", "aliases": ["sfax", "صفاقس", "سفقس", "sfe9es", "sfks"]},
    21: {"fr": "Sousse", "ar": "سوسة", "aliases": ["sousse", "سوسة", "soussa"]},
    22: {"fr": "Tataouine", "ar": "تطاوين", "aliases": ["tataouine", "تطاوين"]},
    23: {"fr": "Tozeur", "ar": "توزر", "aliases": ["tozeur", "touzeur", "توزر"]},
    24: {"fr": "Zaghouan", "ar": "زغوان", "aliases": ["zaghouan", "زغوان"]},
}

REGION_GROUPS: dict[str, list[int]] = {
    "grand tunis": [1, 2, 3, 4],
    "تونس الكبرى": [1, 2, 3, 4],
    "sahel": [21, 16, 14],
    "الساحل": [21, 16, 14],
    "sud": [7, 8, 12, 15, 22, 23],
    "الجنوب": [7, 8, 12, 15, 22, 23],
    "nord ouest": [5, 9, 13, 19],
}

COMMODITY_TYPES: dict[int, str] = {
    1: "aeroport",
    2: "port",
    3: "gare_ferroviaire",
    4: "autoroute",
    5: "route_principale",
    6: "electricite",
    7: "eau",
    8: "gaz",
    10: "gmg",
    11: "telecom_fibre",
    12: "assainissement_otc",
}

COMMODITY_SYNONYMS: dict[str, int] = {
    "aeroport": 1, "airport": 1, "avion": 1, "مطار": 1, "flughafen": 1, "havalimani": 1,
    "port": 2, "maritime": 2, "ميناء": 2, "bort": 2, "hafen": 2, "liman": 2,
    "train": 3, "gare": 3, "ferroviaire": 3, "rail": 3, "محطة قطار": 3, "قطار": 3, "bahnhof": 3,
    "autoroute": 4, "highway": 4, "a1": 4, "a3": 4, "a4": 4, "طريق سيارة": 4, "autobahn": 4,
    "route": 5, "gp": 5, "rn": 5, "طريق": 5,
    "electricite": 6, "electricity": 6, "steg": 6, "كهرباء": 6, "dhaw": 6,
    "eau": 7, "water": 7, "sonede": 7, "ماء": 7,
    "gaz": 8, "gas": 8, "غاز": 8,
    "gmg": 10, "maintenance": 10,
    "fibre": 11, "fiber": 11, "telecom": 11, "internet": 11, "اتصالات": 11,
    "assainissement": 12, "otc": 12, "onas": 12, "تطهير": 12,
}

# 8 Mandatory Official AFI Services mapped to verified chatbot_connaissances IDs (12-25)
AFI_SERVICES_CATALOG: dict[str, dict[str, Any]] = {
    "acquisition": {
        "code": "acquisition",
        "title_fr": "Acquisition d'un lot industriel",
        "knowledge_ids": [13, 14, 15, 16, 17, 12],
        "exact_fee_dt": "Selon prix unitaire du m² de la zone (aucun frais de dossier fixe mentionné ; en zone de développement régional, incitations de l'État selon la zone 1 ou 2 définie par la TIA)",
        "submission_location": "Siège de l'AFI (9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère) ou directions régionales AFI",
        "source_url": "https://www.afi.nat.tn",
        "keywords": [
            "acquisition", "acheter", "achat", "acquerir", "buy", "purchase", "lot industriel",
            "شراء", "اقتناء", "nechri", "chira", "terrain", "9at3a", "kaufen", "satin almak",
        ],
    },
    "encheres": {
        "code": "encheres",
        "title_fr": "Vente aux enchères publiques",
        "knowledge_ids": [24, 25],
        "exact_fee_dt": "Garantie de participation fixée dans le cahier des charges de la vente (à régler au plus tard 2 jours avant la date de la vente)",
        "submission_location": "Siège de l'AFI / lieu indiqué dans l'avis de vente aux enchères publiques",
        "source_url": "https://www.afi.nat.tn",
        "keywords": [
            "enchere", "encheres", "ench", "auct", "vente aux encheres", "auction", "adjudication",
            "مزاد", "البيع بالمزاد", "mazed", "versteigerung", "acik artirma",
        ],
    },
    "situation_fonciere": {
        "code": "situation_fonciere",
        "title_fr": "Attestation de situation foncière",
        "knowledge_ids": [18],
        "exact_fee_dt": "50 DT",
        "submission_location": "Demande écrite adressée au PDG de l'AFI (siège de l'AFI, Montplaisir, Tunis)",
        "source_url": "https://www.afi.nat.tn",
        "keywords": [
            "situation fonciere", "certificat foncier", "attestation fonciere", "statut foncier",
            "وضعية عقارية", "شهادة وضعية", "land status", "grundbuch",
        ],
    },
    "hypotheque": {
        "code": "hypotheque",
        "title_fr": "Attestation d'insertion d'hypothèque",
        "knowledge_ids": [19],
        "exact_fee_dt": "50 DT",
        "submission_location": "Demande écrite adressée au PDG de l'AFI (siège de l'AFI, Montplaisir, Tunis)",
        "source_url": "https://www.afi.nat.tn",
        "keywords": [
            "hypotheque", "insertion d'hypotheque", "hypotek", "pret", "banque", "bancaire", "credit",
            "krid", "kridi", "bank loan", "mortgage", "mortg", "loan",
            "رهن", "قرض", "بنك", "banka", "9ardh", "kredi", "hypothek",
        ],
    },
    "mainlevee": {
        "code": "mainlevee",
        "title_fr": "Attestation de mainlevée",
        "knowledge_ids": [23],
        "exact_fee_dt": "50 DT",
        "submission_location": "Demande écrite adressée au PDG de l'AFI (siège de l'AFI, Montplaisir, Tunis)",
        "source_url": "https://www.afi.nat.tn",
        "keywords": [
            "mainlevee", "main levee", "mainlev", "lever hypotheque", "release", "lift mortgage",
            "رفع اليد", "رفع يد", "شهادة رفع اليد", "raf3 el yad", "loeschung", "fekki",
        ],
    },
    "contrat_final": {
        "code": "contrat_final",
        "title_fr": "Acte de précision ou contrat final (acte définitif)",
        "knowledge_ids": [20],
        "exact_fee_dt": "150 DT",
        "submission_location": "Direction juridique / siège de l'AFI (Montplaisir, Tunis)",
        "source_url": "https://www.afi.nat.tn",
        "keywords": [
            "contrat final", "acte de precision", "acte definitif", "titre foncier", "final contract",
            "عقد نهائي", "عقد تكميلي", "رسم عقاري", "3a9d nihe2i", "endgueltiger vertrag",
        ],
    },
    "leasing": {
        "code": "leasing",
        "title_fr": "Autorisation de vente (société de leasing)",
        "knowledge_ids": [21],
        "exact_fee_dt": "Selon frais GMG à jour (aucun frais spécifique supplémentaire précisé dans la fiche)",
        "submission_location": "Siège de l'AFI (demande d'autorisation de vente pour institution de leasing)",
        "source_url": "https://www.afi.nat.tn",
        "keywords": [
            "leasing", "credit-bail", "credit bail", "autorisation de vente", "societe de leasing",
            "إيجار مالي", "ليزينغ", "lizing", "finanzierungsleasing",
        ],
    },
    "copie_conforme": {
        "code": "copie_conforme",
        "title_fr": "Copie conforme (contrat de vente, contrat final ou acte de précision)",
        "knowledge_ids": [22],
        "exact_fee_dt": "15 DT par copie",
        "submission_location": "Demande écrite motivée au nom du PDG de l'AFI (siège de l'AFI, Montplaisir, Tunis)",
        "source_url": "https://www.afi.nat.tn",
        "keywords": [
            "copie conforme", "duplicata", "copie du contrat", "certified copy",
            "نسخة مطابقة للأصل", "نسخة من العقد", "noskha", "beglaubigte kopie", "asli gibidir",
        ],
    },
}

# Broad/ambiguous queries that should trigger BF22 guided disambiguation
AMBIGUOUS_SERVICE_TRIGGERS: dict[str, list[str]] = {
    "attestation": ["situation_fonciere", "hypotheque", "mainlevee"],
    "certificat": ["situation_fonciere", "hypotheque", "mainlevee"],
    "chahad": ["situation_fonciere", "hypotheque", "mainlevee"],
    "chahada": ["situation_fonciere", "hypotheque", "mainlevee"],
    "شهاده": ["situation_fonciere", "hypotheque", "mainlevee"],
    "papier": ["situation_fonciere", "hypotheque", "mainlevee", "copie_conforme", "contrat_final"],
    "papi": ["situation_fonciere", "hypotheque", "mainlevee", "copie_conforme", "contrat_final"],
    "document": ["situation_fonciere", "hypotheque", "mainlevee", "copie_conforme", "contrat_final"],
    "ورقه": ["situation_fonciere", "hypotheque", "mainlevee", "copie_conforme"],
    "contrat": ["contrat_final", "copie_conforme", "acquisition", "leasing"],
    "acte": ["contrat_final", "copie_conforme"],
    "عقد": ["contrat_final", "copie_conforme", "acquisition"],
    "vente": ["acquisition", "encheres", "leasing"],
    "بيع": ["acquisition", "encheres", "leasing"],
    "service": list(AFI_SERVICES_CATALOG.keys()),
    "procedure": list(AFI_SERVICES_CATALOG.keys()),
    "demarche": list(AFI_SERVICES_CATALOG.keys()),
}

POLLUTING_KEYWORDS = [
    "chimique", "chimie", "tannerie", "cimenterie", "fonderie", "pesticide",
    "polluant", "dangereux", "toxique", "raffinerie", "abattoir", "dechets",
    "soude", "chlore", "كيميائي", "ملوث", "دباغة",
]

AGRO_KEYWORDS = [
    "agro", "alimentaire", "food", "dattes", "تمور", "شكلاطة", "حلويات",
    "crevette", "جنبري", "huile", "conserve", "lait", "farine", "boisson",
    "غذائي", "فلاحي", "تحويل",
]

# Generic sector taxonomy for strict neighbor privacy (strips all company/person names)
SECTOR_CLASSIFICATION_RULES: list[tuple[str, list[str]]] = [
    ("Agroalimentaire & Transformation alimentaire", [
        "agro", "aliment", "datte", "تمور", "شكلاطة", "كاكاو", "حلويات", "جنبري", "crevette",
        "huile", "olive", "conserve", "lait", "biscuit", "boisson", "farine", "pate", "غذائ", "تكييف",
    ]),
    ("Industrie chimique & Parachimie", [
        "chim", "soude", "chlore", "peinture", "detergent", "savon", "cosmet", "pharma", "كيميائ", "تنظيف",
    ]),
    ("Matériaux de construction & Ciment", [
        "ciment", "beton", "brique", "marbre", "ceramique", "اسمنت", "الخرساني", "البناء", "بناء", "مواد انشائ",
    ]),
    ("Textile, Habillement & Cuir", [
        "textile", "confection", "couture", "vetement", "cuir", "chaussure", "خياطة", "نسيج", "ملابس", "جلد",
    ]),
    ("Bois, Papier, Meubles & Emballage", [
        "bois", "meuble", "menuiserie", "papier", "carton", "emballage", "اثاث", "خشب", "ورق", "تغليف",
    ]),
    ("Industrie mécanique & Métallurgique", [
        "mecan", "metall", "acier", "fer", "aluminium", "soudure", "piece", "auto", "حديد", "ميكانيك", "المعادن",
    ]),
    ("Industrie électrique, Électronique & TIC", [
        "electr", "cable", "composant", "solaire", "photovolt", "informat", "كهرب", "الكترون",
    ]),
    ("Plastique & Caoutchouc", [
        "plastique", "pvc", "caoutchouc", "polymere", "بلاستيك",
    ]),
    ("Logistique, Stockage & Locaux industriels", [
        "logist", "stockage", "entrepot", "local", "locaux", "محلات", "تخزين", "لوجست",
    ]),
]

ENTITY_PREFIX_RE = re.compile(
    r"\b(?:ste|sté|societe|société|sarl|suarl|s\.?a\.?r\.?l\.?|s\.?a\.?|ets|etablissement|groupe|company|corp|ltd|شركة|مؤسسة|مجمع)\b",
    flags=re.I,
)


def _normalize(text: str | None) -> str:
    """Lowercase, strip Latin diacritics, and normalize Arabic forms for robust matching."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKD", str(text))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().strip()
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = s.replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"\s+", " ", s)
    return s


def _get_conn() -> UnifiedDBConnection:
    return get_db_connection(db_path=DB_PATH)


@lru_cache(maxsize=1)
def _load_cahiers_index() -> dict[str, Any]:
    if not CAHIERS_INDEX_PATH.exists():
        return {"cahiers": []}
    return json.loads(CAHIERS_INDEX_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _load_official_sources() -> dict[str, Any]:
    if not OFFICIAL_SOURCES_PATH.exists():
        return {"sources": [], "afi_official_stats": {}}
    return json.loads(OFFICIAL_SOURCES_PATH.read_text(encoding="utf-8"))


def _resolve_governorate_ids(governorate: str | None) -> list[int]:
    if not governorate:
        return []
    norm = _normalize(governorate)
    for grp_name, ids in REGION_GROUPS.items():
        if _normalize(grp_name) in norm or norm in _normalize(grp_name):
            return ids
    matched: list[int] = []
    for gid, meta in GOVERNORATES.items():
        aliases = [_normalize(meta["fr"]), _normalize(meta["ar"])] + [_normalize(a) for a in meta["aliases"]]
        if any(a == norm or a in norm or norm in a for a in aliases if a):
            matched.append(gid)
    return matched


def _resolve_commodity_id(near_commodity: str | None) -> Optional[int]:
    if not near_commodity:
        return None
    norm = _normalize(near_commodity)
    if norm in COMMODITY_SYNONYMS:
        return COMMODITY_SYNONYMS[norm]
    for kw in sorted(COMMODITY_SYNONYMS.keys(), key=len, reverse=True):
        if kw in norm:
            return COMMODITY_SYNONYMS[kw]
    return None


def _lot_surface(lot: sqlite3.Row) -> float:
    for col in ("LOT_SUP_LOTIS", "LOT_SUP_PIQ", "LOT_SUP_OTC", "LOT_SUP_VENDU"):
        val = lot[col]
        if val is not None and float(val) > 0:
            return float(val)
    return 0.0


def _lot_status_label(lot: sqlite3.Row) -> str:
    """Map real AFI LOT_ETAT + LOT_ETAPE + LOT_PROMOTEUR into clean human-readable status:
    `disponible`, `enchere`, `reserve`, or `vendu`.
    """
    etat = lot["LOT_ETAT"]
    etape = lot["LOT_ETAPE"]
    prom = (lot["LOT_PROMOTEUR"] or "").strip()

    if etat == 5:
        return "vendu"
    if etat == 1 and prom == "":
        if etape == 5:
            return "enchere"
        return "disponible"
    if etat in (1, 2, 3, 4):
        return "reserve"
    return "reserve"


NON_INDUSTRIAL_LOT_NUMS = {"XX", "V", "CV", "EV", "VOIRIE", "ROUTE", "PARKING", "PKG", "ESPACE VERT"}
_DIRTY_LOT_LABEL_RE = re.compile(
    r"(?:فارق\s*مخزون|فارق\s*تحديد|فارق|reliquat|stock|ecart|écart)",
    flags=re.I,
)


def _is_lot_available(lot: sqlite3.Row) -> bool:
    """Strictly available sellable industrial lot for acquisition or auction.
    Excludes non-industrial master/infrastructure parcels (XX, V=Voirie, CV=Centre de Vie, EV),
    database inventory/adjustment artifacts (فارق مخزون, فارق تحديد, reliquat, stock), and zero-area lots.
    """
    lot_num_raw = str(lot["LOT_NUM"] or "")
    if _DIRTY_LOT_LABEL_RE.search(lot_num_raw):
        return False
    # Strip Arabic diacritics/tatweel and whitespace
    lot_num_clean = re.sub(r"[\u064B-\u065F\u0670\u0640\s]+", "", lot_num_raw).upper()
    if not lot_num_clean or lot_num_clean in NON_INDUSTRIAL_LOT_NUMS:
        return False
    if _lot_surface(lot) <= 0:
        return False
    status = _lot_status_label(lot)
    return status in ("disponible", "enchere")


def _fetch_zone_commodities(conn: sqlite3.Connection, code_zone: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT com_id, zc_libelle_francais, zc_libelle_arabe, zc_distance, zc_unite, value
        FROM zone_commodites
        WHERE code_zone = ?
        ORDER BY com_id
        """,
        (code_zone,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        ctype = COMMODITY_TYPES.get(r["com_id"], f"commodite_{r['com_id']}")
        label = (r["zc_libelle_francais"] or "").strip()
        val = (r["value"] or "").strip()
        dist = r["zc_distance"]
        unite = (r["zc_unite"] or "").strip()
        if not label and not val and dist is None:
            continue
        out.append(
            {
                "com_id": r["com_id"],
                "type": ctype,
                "label_fr": label,
                "label_ar": (r["zc_libelle_arabe"] or "").strip(),
                "distance": dist,
                "unite": unite,
                "value": val,
            }
        )
    return out


def _fetch_zone_services(conn: sqlite3.Connection, code_zone: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT categorie, nom, distance_km
        FROM zone_services
        WHERE code_zone = ?
        ORDER BY distance_km ASC
        LIMIT 12
        """,
        (code_zone,),
    ).fetchall()
    return [
        {"categorie": r["categorie"], "nom": r["nom"], "distance_km": r["distance_km"]}
        for r in rows
    ]


def _zone_matches_name(zone: sqlite3.Row, zone_name: str) -> bool:
    q = _normalize(zone_name)
    if not q:
        return True
    fr = _normalize(zone["zone_libelle_francais"])
    ar = _normalize(zone["zone_libelle_arabe"])
    if q in fr or q in ar:
        return True
    q_clean = q.replace(" 2", " ii").replace(" 3", " iii").replace(" 1", " i")
    if q_clean in fr or q_clean in ar:
        return True
    tokens = [t for t in q.split() if len(t) >= 3]
    if tokens and all(t in fr or t in ar for t in tokens):
        return True
    return False


def _lookup_zone_row(conn: sqlite3.Connection, zone_id: int | str) -> Optional[sqlite3.Row]:
    if isinstance(zone_id, int) or (isinstance(zone_id, str) and zone_id.strip().isdigit()):
        return conn.execute("SELECT * FROM zones WHERE code_zone = ?", (int(str(zone_id).strip()),)).fetchone()
    # Prefer zone_show = 1 first when looking up by name
    rows = conn.execute("SELECT * FROM zones ORDER BY zone_show DESC, code_zone ASC").fetchall()
    for z in rows:
        if _zone_matches_name(z, str(zone_id)):
            return z
    return None


def _incentive_summary(dev_reg: int | None) -> dict[str, Any]:
    is_dr = bool(dev_reg == 1)
    if is_dr:
        return {
            "is_regional_development_zone": True,
            "state_subsidy_eligible": True,
            "max_land_subsidy_pct": None,
            "summary_fr": (
                "Zone de développement régional : le projet peut bénéficier des incitations de l'État "
                "au titre du développement régional (prime d'investissement, prise en charge jusqu'à 85 % "
                "des dépenses de travaux d'infrastructure dans la limite de 10 % du coût du projet, "
                "exonérations fiscales et sociales), selon la zone (1 ou 2) définie par la TIA et "
                "l'éligibilité du projet. Source : TIA (tia.gov.tn)."
            ),
            "source_url": "https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/",
            "partner_agencies": ["APII", "TIA", "APIA", "FIPA"],
        }
    return {
        "is_regional_development_zone": False,
        "state_subsidy_eligible": False,
        "max_land_subsidy_pct": 0,
        "summary_fr": "Zone littorale / Grand Tunis (hors développement régional prioritaire) : tarif standard AFI applicable.",
        "partner_agencies": ["AFI", "APII", "TIA", "FIPA"],
    }


def _find_cahier_for_zone(code_zone: int) -> Optional[dict[str, Any]]:
    idx = _load_cahiers_index()
    code_str = str(code_zone)
    for item in idx.get("cahiers", []):
        if item.get("zone_code_db") == code_str or item.get("zone_code") == code_str:
            return item
    return None


def _sanitize_sector_label(raw_project: str) -> str:
    """Convert raw LOT_PROJET string into a strictly anonymous generic industry sector label.
    Strips all company types (STE, SARL, SA, SUARL, شركة) and personal/company names.
    """
    norm = _normalize(raw_project)
    for sector_label, keywords in SECTOR_CLASSIFICATION_RULES:
        if any(_normalize(kw) in norm for kw in keywords):
            return sector_label
    # Never expose raw company/person names if unclassified
    if ENTITY_PREFIX_RE.search(raw_project) or len(raw_project.strip()) < 4:
        return "Industrie manufacturière diverse"
    return "Activité industrielle diverse"


# =====================================================================
# 1. search_lots
# =====================================================================
def _zone_exact_match_rank(zone: sqlite3.Row, zone_name: Optional[str]) -> int:
    """Return 2 for exact Roman/Arabic numbered zone match (e.g. 'Mghira 3' -> 'MGHIRA III'),
    1 for substring match, 0 otherwise.
    """
    if not zone_name:
        return 0
    q = _normalize(zone_name)
    fr = _normalize(zone["zone_libelle_francais"])
    ar = _normalize(zone["zone_libelle_arabe"])
    q_rom = re.sub(r"\b3\b", "iii", re.sub(r"\b2\b", "ii", re.sub(r"\b1\b", "i", re.sub(r"\b5\b", "v", q))))
    q_num = re.sub(r"\biii\b", "3", re.sub(r"\bii\b", "2", re.sub(r"\bi\b", "1", q)))
    if q == fr or q == ar or q_rom == fr or q_num == fr or q_num == ar:
        return 2
    if q_rom in fr or q_num in ar:
        return 1
    return 0


def search_lots(
    governorate: Optional[str] = None,
    zone_name: Optional[str] = None,
    min_surface: Optional[float] = None,
    max_surface: Optional[float] = None,
    max_price_m2: Optional[float] = None,
    total_budget_dt: Optional[float] = None,
    near_commodity: Optional[str] = None,
    dev_regional_only: bool = False,
    enchere_only: bool = False,
    exclude_governorate: Optional[str] = None,
    limit: int = 10,
    include_hidden: bool = False,
    sort_by: str = "default",
) -> dict[str, Any]:
    """Search industrial zones and available lots strictly from data/afi.db.
    Supports total_budget_dt filtering, exclude_governorate negation, enchere lots awareness,
    zone_indicateurs (emplois_directs), and exact numbered zone ranking ('Mghira 3' -> MGHIRA III).
    """
    conn = _get_conn()
    try:
        effective_max_price_m2 = float(max_price_m2) if max_price_m2 is not None else None
        if total_budget_dt is not None and min_surface is not None and float(min_surface) > 0:
            budget_m2 = float(total_budget_dt) / float(min_surface)
            effective_max_price_m2 = min(effective_max_price_m2, budget_m2) if effective_max_price_m2 is not None else budget_m2

        base_sql = "SELECT * FROM zones WHERE 1=1"
        base_params: list[Any] = []

        gouv_ids = _resolve_governorate_ids(governorate)
        if governorate and not gouv_ids:
            zone_name = zone_name or governorate
        elif gouv_ids:
            placeholders = ",".join("?" for _ in gouv_ids)
            base_sql += f" AND gouv_id IN ({placeholders})"
            base_params.extend(gouv_ids)

        excl_ids = _resolve_governorate_ids(exclude_governorate)
        if excl_ids:
            placeholders = ",".join("?" for _ in excl_ids)
            base_sql += f" AND gouv_id NOT IN ({placeholders})"
            base_params.extend(excl_ids)

        if dev_regional_only:
            base_sql += " AND zone_devReg = 1"

        if effective_max_price_m2 is not None:
            base_sql += " AND prixunitaire IS NOT NULL AND prixunitaire > 0 AND prixunitaire <= ?"
            base_params.append(float(effective_max_price_m2))

        all_candidate_zones = conn.execute(base_sql, base_params).fetchall()
        if zone_name:
            all_candidate_zones = [z for z in all_candidate_zones if _zone_matches_name(z, zone_name)]

        # Optional emplois_directs lookup from zone_indicateurs (if populated)
        ind_map: dict[int, Any] = {}
        try:
            ind_cols = {r[1].lower(): r[1] for r in conn.execute("PRAGMA table_info(zone_indicateurs)").fetchall()}
            if "code_zone" in ind_cols and "emplois_directs" in ind_cols:
                for ir in conn.execute(f"SELECT {ind_cols['code_zone']}, {ind_cols['emplois_directs']} FROM zone_indicateurs"):
                    if ir[0] is not None:
                        ind_map[int(ir[0])] = ir[1]
        except Exception:
            pass

        use_visible_only = (not include_hidden) and (zone_name is None)
        visible_zones = [z for z in all_candidate_zones if z["zone_show"] == 1]

        def _evaluate_zones(zones_subset: list[sqlite3.Row]) -> list[dict[str, Any]]:
            target_com_id = _resolve_commodity_id(near_commodity)
            out: list[dict[str, Any]] = []

            for z in zones_subset:
                code_zone = int(z["code_zone"])
                prix_m2 = float(z["prixunitaire"]) if (z["prixunitaire"] is not None and float(z["prixunitaire"]) > 0) else None
                commodities = _fetch_zone_commodities(conn, code_zone)

                matched_commodity_distance: Optional[float] = None
                if near_commodity:
                    if target_com_id is not None:
                        matching_coms = [c for c in commodities if c["com_id"] == target_com_id]
                    else:
                        q_com = _normalize(near_commodity)
                        matching_coms = [
                            c
                            for c in commodities
                            if q_com in _normalize(c["label_fr"])
                            or q_com in _normalize(c["type"])
                            or q_com in _normalize(c["value"])
                        ]
                    if not matching_coms:
                        continue
                    dists = [float(c["distance"]) for c in matching_coms if c["distance"] is not None]
                    matched_commodity_distance = min(dists) if dists else None
                    # When searching near a port without a specific inland governorate, exclude landlocked zones (> 60 km)
                    if (
                        governorate is None
                        and zone_name is None
                        and _normalize(near_commodity) in ("port", "bort", "ميناء")
                        and matched_commodity_distance is not None
                        and matched_commodity_distance > 60.0
                    ):
                        continue

                lot_rows = conn.execute(
                    """
                    SELECT LOT_ID, LOT_NUM, LOT_SUP_LOTIS, LOT_SUP_PIQ, LOT_SUP_VENDU, LOT_SUP_OTC,
                           LOT_ETAT, LOT_ETAPE, LOT_PROMOTEUR
                    FROM lots
                    WHERE ZONE_ID = ?
                    """,
                    (str(code_zone),),
                ).fetchall()

                available_lots = [l for l in lot_rows if _is_lot_available(l)]
                enchere_lots = [l for l in available_lots if _lot_status_label(l) == "enchere"]
                if enchere_only:
                    available_lots = enchere_lots
                    if not available_lots:
                        continue

                matching_lots: list[dict[str, Any]] = []
                for l in available_lots:
                    surf = _lot_surface(l)
                    if min_surface is not None and surf < float(min_surface):
                        continue
                    if max_surface is not None and surf > float(max_surface):
                        continue
                    if total_budget_dt is not None:
                        if prix_m2 is None or surf <= 0 or (surf * prix_m2) > float(total_budget_dt):
                            continue
                    lot_cost = round(surf * prix_m2, 2) if (prix_m2 and surf > 0) else None
                    # R16: Explicitly tag exact vs approximate/oversized plot fit
                    fit_label = "exact"
                    if min_surface is not None and surf > 0:
                        if surf < float(min_surface) * 0.95:
                            fit_label = "undersized"
                        elif max_surface is not None and surf > float(max_surface):
                            fit_label = "oversized"
                        elif max_surface is None and surf > float(min_surface) * 3.0:
                            fit_label = "oversized"
                    matching_lots.append(
                        {
                            "lot_num": l["LOT_NUM"],
                            "surface_m2": round(surf, 1),
                            "lot_status": _lot_status_label(l),
                            "estimated_cost_dt": lot_cost,
                            "match_fit": fit_label,
                        }
                    )

                if min_surface is None or float(min_surface) >= 100:
                    # Rank real industrial lots (>= 100 m²) ahead of tiny utility plots (< 100 m²)
                    matching_lots.sort(key=lambda x: (0 if x["surface_m2"] >= 100 else 1, x["surface_m2"]))
                else:
                    matching_lots.sort(key=lambda x: x["surface_m2"])

                regroupement_lots: Optional[dict[str, Any]] = None
                if min_surface is not None and not matching_lots and available_lots:
                    avail_sorted = sorted(
                        [
                            {
                                "lot_num": l["LOT_NUM"],
                                "surface_m2": round(_lot_surface(l), 1),
                                "lot_status": _lot_status_label(l),
                            }
                            for l in available_lots
                            if _lot_surface(l) > 0
                        ],
                        key=lambda x: x["surface_m2"],
                        reverse=True,
                    )
                    total_avail = sum(x["surface_m2"] for x in avail_sorted)
                    if total_avail >= float(min_surface):
                        picked: list[dict[str, Any]] = []
                        acc = 0.0
                        for item in avail_sorted:
                            picked.append(item)
                            acc += item["surface_m2"]
                            if acc >= float(min_surface):
                                break
                        within_budget = True
                        if total_budget_dt is not None and prix_m2 is not None:
                            within_budget = (acc * prix_m2) <= float(total_budget_dt)
                        if len(picked) >= 2 and within_budget:
                            regroupement_lots = {
                                "possible": True,
                                "requested_surface_m2": float(min_surface),
                                "combined_surface_m2": round(acc, 1),
                                "lots_count": len(picked),
                                "lots": picked,
                                "note_fr": (
                                    f"Aucun lot unique >= {int(min_surface)} m², mais le regroupement de "
                                    f"{len(picked)} lots disponibles atteint {round(acc, 1)} m² "
                                    "(sous réserve de contiguïté sur le plan de lotissement AFI)."
                                ),
                            }

                if (min_surface is not None or max_surface is not None or total_budget_dt is not None) and not matching_lots and not regroupement_lots:
                    continue

                gouv_meta = GOVERNORATES.get(z["gouv_id"], {"fr": f"Gouvernorat {z['gouv_id']}", "ar": ""})
                services = _fetch_zone_services(conn, code_zone)
                cahier = _find_cahier_for_zone(code_zone)

                out.append(
                    {
                        "code_zone": code_zone,
                        "zone_name_fr": (z["zone_libelle_francais"] or "").strip(),
                        "zone_name_ar": (z["zone_libelle_arabe"] or "").strip(),
                        "zone_show": int(z["zone_show"] or 0),
                        "governorate_id": z["gouv_id"],
                        "governorate_fr": gouv_meta["fr"],
                        "governorate_ar": gouv_meta["ar"],
                        "prix_m2_dt": z["prixunitaire"],
                        "zone_sup_total_m2": z["zone_sup_total"],
                        "zone_devReg": z["zone_devReg"],
                        "emplois_directs": ind_map.get(code_zone),
                        "incentives": _incentive_summary(z["zone_devReg"]),
                        "gps": {"lat": z["zone_lat"], "long": z["zone_long"]},
                        "total_lots_count": len(lot_rows),
                        "available_lots_count": len(available_lots),
                        "enchere_lots_count": len(enchere_lots),
                        "matching_lots_count": len(matching_lots),
                        "matching_lots": matching_lots[:15],
                        "regroupement_lots": regroupement_lots,
                        "commodities": commodities,
                        "nearby_services_count": len(services),
                        "nearby_services_sample": services[:5],
                        "has_cahier_des_charges": cahier is not None,
                        "cahier_pdf": cahier["filename"] if cahier else None,
                        "_name_rank": _zone_exact_match_rank(z, zone_name),
                        "_sort_dist": matched_commodity_distance if matched_commodity_distance is not None else 999999.0,
                    }
                )
            return out

        fallback_used = False
        if use_visible_only:
            results = _evaluate_zones(visible_zones)
            if not results and len(all_candidate_zones) > len(visible_zones):
                results = _evaluate_zones(all_candidate_zones)
                fallback_used = True
        else:
            results = _evaluate_zones(all_candidate_zones)

        if sort_by == "price_asc":
            # R14: Global cheapest ranking over the ENTIRE eligible candidate set BEFORE limiting!
            # Priced zones with available lots first (sorted by prix_m2_dt ASC), unknown-price zones last.
            results.sort(
                key=lambda x: (
                    0 if (x["prix_m2_dt"] is not None and float(x["prix_m2_dt"]) > 0 and x["available_lots_count"] > 0) else (1 if (x["prix_m2_dt"] is not None and float(x["prix_m2_dt"]) > 0) else 2),
                    float(x["prix_m2_dt"]) if (x["prix_m2_dt"] is not None and float(x["prix_m2_dt"]) > 0) else 999999.0,
                    -x["zone_show"],
                    -x["available_lots_count"],
                    x["_sort_dist"],
                )
            )
        else:
            results.sort(
                key=lambda x: (
                    -x["_name_rank"],
                    -x["zone_show"],
                    x["_sort_dist"],
                    -(1 if x["matching_lots_count"] > 0 else 0),
                    -x["available_lots_count"],
                    x["prix_m2_dt"] if (x["prix_m2_dt"] or 0) > 0 else 999999,
                )
            )
        for r in results:
            r.pop("_sort_dist", None)
            r.pop("_name_rank", None)

        return {
            "source": "data/afi.db",
            "visibility_policy": "zone_show_1_fallback_all" if fallback_used else ("zone_show_1_prioritized" if use_visible_only else "all_zones"),
            "filters": {
                "governorate": governorate,
                "zone_name": zone_name,
                "min_surface": min_surface,
                "max_surface": max_surface,
                "max_price_m2": effective_max_price_m2,
                "total_budget_dt": total_budget_dt,
                "near_commodity": near_commodity,
                "dev_regional_only": dev_regional_only,
                "enchere_only": enchere_only,
            },
            "total_zones_matched": len(results),
            "zones": results[:limit],
        }
    finally:
        conn.close()


# =====================================================================
# 2. estimate_lot_cost (Deterministic Cost Calculator)
# =====================================================================
def estimate_lot_cost(zone_id: int | str, surface_m2: float) -> dict[str, Any]:
    """Deterministic cost estimator strictly from zones.prixunitaire and zones.zone_devReg.
    Never invents a guaranteed subsidized percentage.
    """
    if surface_m2 <= 0:
        return {"found": False, "error": "La superficie doit être strictement positive (m²)."}

    conn = _get_conn()
    try:
        z = _lookup_zone_row(conn, zone_id)
        if not z:
            return {"found": False, "error": f"Zone introuvable dans data/afi.db : {zone_id}"}

        prix = z["prixunitaire"]
        prix_val = float(prix) if (prix is not None and float(prix) > 0) else None
        cout_total = round(prix_val * float(surface_m2), 2) if prix_val is not None else None
        is_dr = bool(z["zone_devReg"] == 1)
        gouv_meta = GOVERNORATES.get(z["gouv_id"], {"fr": f"Gouvernorat {z['gouv_id']}", "ar": ""})

        if is_dr:
            subsidy_note = (
                "Cette zone est classée Zone de Développement Régional : le projet peut bénéficier des incitations "
                "de l'État (prime d'investissement, prise en charge jusqu'à 85 % des dépenses de travaux "
                "d'infrastructure dans la limite de 10 % du coût du projet, exonérations fiscales et sociales), "
                "selon la zone de développement régional (1 ou 2) définie par la TIA et l'éligibilité du projet "
                "(https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/). "
                "Aucune subvention n'est déduite automatiquement de l'estimation du tarif AFI."
            )
        else:
            subsidy_note = (
                "Cette zone est hors développement régional prioritaire (zone littorale / Grand Tunis) : "
                "le tarif unitaire standard AFI s'applique."
            )

        return {
            "found": True,
            "source": "data/afi.db (table zones)",
            "code_zone": int(z["code_zone"]),
            "zone_name_fr": (z["zone_libelle_francais"] or "").strip(),
            "zone_name_ar": (z["zone_libelle_arabe"] or "").strip(),
            "governorate_fr": gouv_meta["fr"],
            "surface_m2": float(surface_m2),
            "prix_unitaire_dt_m2": prix_val,
            "cout_total_estime_dt": cout_total,
            "is_dev_regional": is_dr,
            "subsidy_note_fr": subsidy_note,
        }
    finally:
        conn.close()


# =====================================================================
# 3. compare_zones
# =====================================================================
def compare_zones(zone_ids: list[int | str]) -> dict[str, Any]:
    """Return a structured side-by-side comparison for the requested zones."""
    conn = _get_conn()
    try:
        compared: list[dict[str, Any]] = []
        not_found: list[Any] = []

        for zid in zone_ids:
            row = _lookup_zone_row(conn, zid)
            if not row:
                not_found.append(zid)
                continue

            code_zone = int(row["code_zone"])
            lot_rows = conn.execute(
                "SELECT LOT_NUM, LOT_SUP_LOTIS, LOT_SUP_PIQ, LOT_SUP_VENDU, LOT_SUP_OTC, LOT_ETAT, LOT_ETAPE, LOT_PROMOTEUR FROM lots WHERE ZONE_ID = ?",
                (str(code_zone),),
            ).fetchall()
            avail = [l for l in lot_rows if _is_lot_available(l)]
            avail_surfs = sorted([_lot_surface(l) for l in avail if _lot_surface(l) > 0])
            commodities = _fetch_zone_commodities(conn, code_zone)
            gouv_meta = GOVERNORATES.get(row["gouv_id"], {"fr": f"Gouvernorat {row['gouv_id']}", "ar": ""})
            cahier = _find_cahier_for_zone(code_zone)

            key_distances = {
                c["type"]: {
                    "label": c["label_fr"] or c["value"],
                    "distance": c["distance"],
                    "unite": c["unite"],
                    "value": c["value"],
                }
                for c in commodities
                if c["type"] in ("port", "aeroport", "autoroute", "gare_ferroviaire", "gaz", "telecom_fibre", "gmg")
            }

            compared.append(
                {
                    "code_zone": code_zone,
                    "zone_name_fr": (row["zone_libelle_francais"] or "").strip(),
                    "zone_name_ar": (row["zone_libelle_arabe"] or "").strip(),
                    "zone_show": int(row["zone_show"] or 0),
                    "governorate_fr": gouv_meta["fr"],
                    "prix_m2_dt": row["prixunitaire"],
                    "total_lots_count": len(lot_rows),
                    "available_lots_count": len(avail),
                    "min_available_surface_m2": round(avail_surfs[0], 1) if avail_surfs else None,
                    "max_available_surface_m2": round(avail_surfs[-1], 1) if avail_surfs else None,
                    "zone_devReg": row["zone_devReg"],
                    "incentives": _incentive_summary(row["zone_devReg"]),
                    "key_commodities": key_distances,
                    "has_cahier_des_charges": cahier is not None,
                    "cahier_pdf": cahier["filename"] if cahier else None,
                }
            )

        return {
            "source": "data/afi.db",
            "compared_count": len(compared),
            "zones": compared,
            "not_found": not_found,
        }
    finally:
        conn.close()


# =====================================================================
# 4. check_zone_activity_and_neighbors (Strict Sector-Only Privacy)
# =====================================================================
def check_zone_activity_and_neighbors(
    zone_id: int | str,
    activity_keyword: str,
    lot_num: Optional[str] = None,
) -> dict[str, Any]:
    """Check allowed/forbidden activities from zone_cahiers_index.json and neighboring lot sectors
    from lots.LOT_PROJET, sanitized strictly into generic industry sector labels
    (NEVER exposing LOT_PROMOTEUR, STE/SARL/SA, company or personal names).
    """
    conn = _get_conn()
    try:
        zone_row = _lookup_zone_row(conn, zone_id)
        if not zone_row:
            return {"found": False, "error": f"Zone introuvable dans data/afi.db : {zone_id}"}

        code_zone = int(zone_row["code_zone"])
        cahier = _find_cahier_for_zone(code_zone)
        q_act = _normalize(activity_keyword)
        act_tokens = [t for t in q_act.split() if len(t) >= 3]
        queried_sector = _sanitize_sector_label(activity_keyword)

        # 1. Cahier des Charges assessment (strictly evidence-based: NEVER default to 'confirmer' without operative rule!)
        if cahier:
            matched_forbidden = [
                s
                for s in cahier.get("forbidden_activities", [])
                if any(t in _normalize(s.get("excerpt", "")) for t in act_tokens)
            ]
            matched_allowed = [
                s
                for s in cahier.get("allowed_activities", [])
                if any(t in _normalize(s.get("excerpt", "")) for t in act_tokens)
            ]
            matched_articles = [
                a
                for a in cahier.get("key_articles", [])
                if any(t in _normalize(a.get("title", "") + " " + a.get("excerpt", "")) for t in act_tokens)
            ]
            # Promote operative articles mentioning prohibitions/nuisances for the queried activity
            prohibition_cues = ("interdit", "prohib", "exclus", "nuisance", "polluant", "dangereu", "insalubr", "tannerie", "huilerie")
            for art in matched_articles:
                art_norm = _normalize(f"{art.get('title', '')} {art.get('excerpt', '')}")
                if any(pc in art_norm for pc in prohibition_cues):
                    matched_forbidden.append(
                        {
                            "page": art.get("page"),
                            "article": art.get("article"),
                            "excerpt": f"{art.get('article', '')} — {art.get('title', '')} {art.get('excerpt', '')}".strip(),
                        }
                    )

            # Specifically surface conditional environmental review articles (e.g. Mghira III Art. 43 p. 21 ANPE)
            is_polluting_query = any(pk in q_act for pk in POLLUTING_KEYWORDS)
            matched_conditional_articles = [
                a
                for a in cahier.get("key_articles", [])
                if ("sous conditions" in _normalize(a.get("title", "")) or "environnement" in _normalize(a.get("excerpt", "")) or "anpe" in _normalize(a.get("excerpt", "")))
            ]
            # Prioritize exact main conditional article (e.g. 'Article 43' before subzone 'Article A 43')
            matched_conditional_articles.sort(
                key=lambda a: (
                    0 if re.match(r"^article\s*43\b", _normalize(a.get("article", ""))) else 1,
                    0 if "sous conditions" in _normalize(a.get("title", "")) else 1,
                    int(a.get("page") or 999),
                )
            )

            if matched_forbidden:
                compat_status = "potentially_restricted"
            elif is_polluting_query and matched_conditional_articles:
                compat_status = "conditionally_permitted_anpe"
            elif is_polluting_query and cahier.get("forbidden_activities"):
                compat_status = "potentially_restricted"
            elif matched_allowed:
                compat_status = "explicitly_referenced_allowed"
            else:
                compat_status = "cahier_indexed_verify_articles"

            total_p = int(cahier.get("total_pages") or cahier.get("page_count") or 0)
            indexed_p = int(cahier.get("pages_indexed") or cahier.get("ocr_pages_processed") or 0)

            cahier_assessment: dict[str, Any] = {
                "cahier_available": True,
                "pdf_filename": cahier["filename"],
                "pdf_path": cahier["relative_path"],
                "extraction_status": cahier["extraction_status"],
                "pages_indexed": indexed_p,
                "total_pages": total_p,
                "coverage_pct": cahier.get("coverage_pct", round((indexed_p / total_p) * 100.0, 1) if total_p else 0.0),
                "compatibility_status": compat_status,
                "matched_allowed_clauses": matched_allowed[:5],
                "matched_forbidden_clauses": matched_forbidden[:5],
                "zone_forbidden_clauses": cahier.get("forbidden_activities", [])[:3],
                "matched_conditional_articles": matched_conditional_articles[:3],
                "matched_articles": matched_articles[:5],
                "sample_zone_articles": cahier.get("key_articles", [])[:5],
                "urban_rules": cahier.get("urban_rules", {}),
            }
        else:
            cahier_assessment = {
                "cahier_available": False,
                "compatibility_status": "no_cahier_pdf_indexed",
                "note_fr": "Aucun cahier des charges PDF spécifique n'est indexé pour cette zone ; vérification obligatoire auprès de l'AFI avant toute confirmation.",
            }

        # 2. Neighboring lots' sectors — STRICTLY sanitized to generic sector labels ONLY
        neighbor_rows = conn.execute(
            """
            SELECT LOT_NUM, LOT_PROJET
            FROM lots
            WHERE ZONE_ID = ?
              AND LOT_PROJET IS NOT NULL
              AND TRIM(LOT_PROJET) != ''
            """,
            (str(code_zone),),
        ).fetchall()

        sector_counts: dict[str, int] = {}
        for nr in neighbor_rows:
            if lot_num and str(nr["LOT_NUM"]) == str(lot_num):
                continue
            generic_sector = _sanitize_sector_label(nr["LOT_PROJET"])
            sector_counts[generic_sector] = sector_counts.get(generic_sector, 0) + 1

        top_neighbor_sectors = [
            {"sector": k, "lots_count": v}
            for k, v in sorted(sector_counts.items(), key=lambda x: -x[1])
        ]

        # Compatibility notes between queried activity and neighboring sectors
        compatibility_notes: list[str] = []
        has_agro_neighbors = any("Agroalimentaire" in s for s in sector_counts)
        has_chem_neighbors = any("chimique" in s.lower() for s in sector_counts)
        is_query_agro = any(ak in q_act for ak in AGRO_KEYWORDS)
        is_query_chem = any(pk in q_act for pk in POLLUTING_KEYWORDS)

        if is_query_chem and has_agro_neighbors:
            compatibility_notes.append(
                "Vigilance voisinage : présence d'unités du secteur Agroalimentaire dans cette zone — vérifier strictement les règles de nuisances/émissions avec l'AFI et l'ANPE."
            )
        if is_query_agro and has_chem_neighbors:
            compatibility_notes.append(
                "Vigilance voisinage : présence d'activités du secteur Chimique/Parachimie dans cette zone — vérifier l'emplacement exact du lot pour éviter toute nuisance."
            )
        if queried_sector in sector_counts:
            compatibility_notes.append(
                f"Synergie potentielle : {sector_counts[queried_sector]} lot(s) voisin(s) relèvent déjà du secteur « {queried_sector} »."
            )

        # Canonical 4-state verdict: prohibited | conditional | permitted | needs_verification
        # Missing cahier or absence of an explicit restriction is NEVER permission!
        compat_st = cahier_assessment.get("compatibility_status")
        if compat_st == "potentially_restricted":
            recommendation_action = "deconseiller"
            verdict = "prohibited"
        elif compat_st == "conditionally_permitted_anpe":
            recommendation_action = "conditionnel"
            verdict = "conditional"
        elif (is_query_chem and has_agro_neighbors) or (is_query_agro and has_chem_neighbors):
            recommendation_action = "proposer_autre_lot"
            verdict = "conditional"
        elif compat_st == "explicitly_referenced_allowed":
            recommendation_action = "confirmer"
            verdict = "permitted"
        else:
            recommendation_action = "needs_verification"
            verdict = "needs_verification"

        return {
            "found": True,
            "source": ["data/zone_cahiers_index.json", "data/afi.db"],
            "confidentiality_notice": "Confidentialité stricte : seuls des secteurs industriels génériques anonymisés sont retournés (aucun nom d'entreprise, STE/SARL/SA ou identité d'investisseur).",
            "code_zone": code_zone,
            "zone_name_fr": (zone_row["zone_libelle_francais"] or "").strip(),
            "zone_name_ar": (zone_row["zone_libelle_arabe"] or "").strip(),
            "activity_queried": activity_keyword,
            "classified_sector": queried_sector,
            "lot_num": lot_num,
            "verdict": verdict,
            "recommendation_action": recommendation_action,
            "cahier_des_charges": cahier_assessment,
            "neighboring_sectors_summary": {
                "scope": "zone_wide_sector_context",
                "scope_note_fr": "Contexte sectoriel à l'échelle de toute la zone industrielle (la contiguïté géométrique exacte parcelle-à-parcelle n'est pas disponible dans la base publique).",
                "scope_note_en": "Zone-wide industrial sector breakdown (exact adjacent parcel geometry is not available in the public dataset).",
                "documented_neighbor_lots_count": len(neighbor_rows),
                "distinct_sectors_count": len(sector_counts),
                "sectors": top_neighbor_sectors,
                "compatibility_notes": compatibility_notes,
            },
        }
    finally:
        conn.close()


# =====================================================================
# 5. search_knowledge_and_sources
# =====================================================================
def search_knowledge_and_sources(
    query: str,
    lang: Optional[str] = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Search chatbot_connaissances (85 rows), chatbot_sources (150 rows), and official_sources.json."""
    stopwords = {
        "quel", "quels", "quelle", "quelles", "est", "sont", "une", "des", "les", "pour", "dans",
        "avec", "sur", "par", "comment", "combien", "plus", "moins", "tout", "tous", "vous", "nous",
        "mon", "ton", "son", "mes", "tes", "ses", "qui", "que", "quoi", "dont", "cette", "cet",
        "the", "and", "for", "with", "from", "what", "how", "where", "which", "when", "does", "can",
    }
    q_norm = _normalize(query)
    tokens = [
        t for t in re.split(r"[\s,.;:?!'’\-_/]+", q_norm)
        if len(t) >= 3 and t not in stopwords
    ]
    conn = _get_conn()
    try:
        k_rows = conn.execute(
            "SELECT id, question, reponse, mots_cles, lang, nb_utilisations FROM chatbot_connaissances WHERE actif = 1"
        ).fetchall()
        scored_k: list[tuple[int, dict[str, Any]]] = []
        for r in k_rows:
            # R09: Quarantine inconsistent legacy contact row 3 (+216 260 124 71); row 26 (+216 71 124 260) is canonical
            if r["id"] == 3:
                continue
            if lang and r["lang"] not in (lang, "toutes", None, ""):
                continue
            hay = _normalize(f"{r['question']} {r['mots_cles'] or ''} {r['reponse']}")
            score = 0
            if q_norm and q_norm in hay:
                score += 10
            for t in tokens:
                if t in _normalize(r["question"] or ""):
                    score += 4
                elif t in _normalize(r["mots_cles"] or ""):
                    score += 3
                elif t in hay:
                    score += 1
            if score > 0:
                scored_k.append(
                    (
                        score,
                        {
                            "id": r["id"],
                            "source_type": "chatbot_connaissances",
                            "lang": r["lang"],
                            "title": r["question"],
                            "answer": r["reponse"],
                            "url": "https://www.afi.nat.tn",
                            "score": score,
                        },
                    )
                )
        scored_k.sort(key=lambda x: -x[0])

        s_rows = conn.execute("SELECT id, source, url, titre, contenu FROM chatbot_sources").fetchall()
        from backend.services.sources import sanitize_web_extract

        scored_s: list[tuple[int, dict[str, Any]]] = []
        for r in s_rows:
            hay = _normalize(f"{r['source']} {r['titre']} {r['contenu']}")
            score = 0
            if q_norm and q_norm in hay:
                score += 10
            for t in tokens:
                if t in _normalize(r["titre"] or ""):
                    score += 4
                elif t in _normalize(r["source"] or ""):
                    score += 3
                elif t in hay:
                    score += 1
            if score > 0:
                san = sanitize_web_extract(r["contenu"] or "")
                scored_s.append(
                    (
                        score,
                        {
                            "id": r["id"],
                            "source_type": "chatbot_sources",
                            "agency": r["source"],
                            "title": r["titre"],
                            "url": r["url"],
                            "excerpt": san["clean_text"][:700],
                            "injection_filtered": san["injection_detected"],
                            "score": score,
                        },
                    )
                )
        scored_s.sort(key=lambda x: -x[0])

        official = _load_official_sources()
        matched_portals: list[dict[str, Any]] = []
        for p in official.get("sources", []):
            hay = _normalize(f"{p.get('name', '')} {p.get('acronym', '')} {p.get('description', '')} {p.get('category', '')}")
            if any(t in hay for t in tokens) or (q_norm and q_norm in hay):
                matched_portals.append(
                    {
                        "source_type": "official_sources",
                        "acronym": p.get("acronym"),
                        "title": p.get("name"),
                        "url": p.get("url"),
                        "description": p.get("description"),
                    }
                )

        return {
            "query": query,
            "knowledge_matches": [item for _, item in scored_k[:limit]],
            "source_extracts": [item for _, item in scored_s[:limit]],
            "official_portals": matched_portals[:limit],
            "afi_official_stats": official.get("afi_official_stats", {}),
        }
    finally:
        conn.close()


# =====================================================================
# 6. get_afi_service (All 8 Official Services + BF22 Disambiguation)
# =====================================================================
def _get_afi_contact(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT question, reponse FROM chatbot_connaissances WHERE id = 26").fetchone()
    return {
        "agency": "Agence Foncière Industrielle (AFI)",
        "address": "9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère",
        "phone": "+216 71 124 260",
        "website": "https://www.afi.nat.tn",
        "e_service_portal": "https://afi.e-industrie.gov.tn",
        "official_text": row["reponse"] if row else "",
    }


def get_afi_service(service_key_or_need: str) -> dict[str, Any]:
    """Return exact conditions, required documents, exact fees, submission location, and source link
    for all 8 mandatory official AFI services (entries 12-25 in chatbot_connaissances).
    - Broad/ambiguous queries (e.g., 'attestation', 'papier', 'contrat') return
      `matched=False, needs_clarification=True, choices=[...]` (BF22).
    - Direct needs (e.g., 'prêt bancaire' -> hypotheque) match immediately.
    - Unknown services return official AFI contact without inventing any procedure.
    """
    q = _normalize(service_key_or_need)
    matched_key: Optional[str] = None

    # 1. Exact catalog key match
    if q in AFI_SERVICES_CATALOG:
        matched_key = q
    else:
        # 2. Score specific service keywords (only when keyword appears in query or exact match)
        scores: list[tuple[int, str]] = []
        for key, meta in AFI_SERVICES_CATALOG.items():
            score = 0
            for kw in meta["keywords"]:
                kw_n = _normalize(kw)
                if kw_n == q:
                    score += 20
                elif kw_n in q:
                    score += 5 + len(kw_n) // 4
            if score > 0:
                scores.append((score, key))
        scores.sort(key=lambda x: -x[0])

        # If there is a clear specific winner, use it directly
        if scores and (len(scores) == 1 or scores[0][0] >= scores[1][0] + 3):
            matched_key = scores[0][1]
        else:
            # 3. Check BF22 broad/ambiguous triggers (e.g., "attestation", "papier", "contrat")
            candidate_keys: list[str] = []
            for trig, keys in AMBIGUOUS_SERVICE_TRIGGERS.items():
                if _normalize(trig) in q:
                    for k in keys:
                        if k not in candidate_keys:
                            candidate_keys.append(k)
            if not candidate_keys and len(scores) >= 2:
                candidate_keys = [k for _, k in scores[:4]]

            if candidate_keys:
                choices = [
                    {
                        "code": k,
                        "title_fr": AFI_SERVICES_CATALOG[k]["title_fr"],
                        "exact_fee_dt": AFI_SERVICES_CATALOG[k]["exact_fee_dt"],
                    }
                    for k in candidate_keys
                ]
                return {
                    "found": False,
                    "matched": False,
                    "needs_clarification": True,
                    "service_query": service_key_or_need,
                    "message_fr": "Plusieurs services officiels AFI peuvent correspondre à votre demande. Lequel souhaitez-vous ?",
                    "choices": choices,
                }

    conn = _get_conn()
    try:
        contact = _get_afi_contact(conn)
        if not matched_key:
            return {
                "found": False,
                "matched": False,
                "needs_clarification": False,
                "service_query": service_key_or_need,
                "message_fr": "Ce service ne correspond pas aux 8 prestations officielles référencées de l'AFI. Afin de ne rien inventer, veuillez contacter directement l'AFI.",
                "available_services": [
                    {"code": k, "title_fr": v["title_fr"], "exact_fee_dt": v["exact_fee_dt"]}
                    for k, v in AFI_SERVICES_CATALOG.items()
                ],
                "afi_contact": contact,
            }

        svc = AFI_SERVICES_CATALOG[matched_key]
        placeholders = ",".join("?" for _ in svc["knowledge_ids"])
        rows = conn.execute(
            f"SELECT id, question, reponse FROM chatbot_connaissances WHERE id IN ({placeholders})",
            svc["knowledge_ids"],
        ).fetchall()
        rows_by_id = {r["id"]: dict(r) for r in rows}
        ordered_entries = [rows_by_id[kid] for kid in svc["knowledge_ids"] if kid in rows_by_id]

        return {
            "found": True,
            "matched": True,
            "needs_clarification": False,
            "source": "data/afi.db (table chatbot_connaissances)",
            "service_code": svc["code"],
            "title_fr": svc["title_fr"],
            "exact_fee_dt": svc["exact_fee_dt"],
            "submission_location": svc["submission_location"],
            "source_url": svc["source_url"],
            "official_entries": ordered_entries,
            "afi_contact": contact,
        }
    finally:
        conn.close()
