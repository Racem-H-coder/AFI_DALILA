"""Build reproducible, provenance-tracked, license-safe Tunisian Derja / Arabizi lexicon (data/derja_lexicon.json).

Dataset Provenance & License Audit Policy:
  - Default production profile ('production_curated') ships ONLY first-party reviewed AFI domain entries
    (curated_afi_pack, revision 2.0.0) with full per-entry provenance (source, license, revision, sense,
    context, allowed_use, alternatives).
  - Unapproved / non-commercial / unverified-upstream datasets are STRICTLY EXCLUDED from the production artifact:
      * Dhiadev-tn/tunisian-darija-english -> REJECTED (CC-BY-NC-SA-4.0; ALL entries purged)
      * eligugliotta/tarc                  -> RESTRICTED (CC-BY-NC-SA-4.0; excluded from production)
      * jlassi1/Machine_Translation_Derjja_English -> REJECTED (scraped from Derja.Ninja; unverified upstream terms)
      * rabeeeehh/arabizi-kit-corpus       -> REJECTED (unverified upstream provenance)
  - Rebuilds deterministically from clean approved inputs (never mutating prior mixed JSON), computes a
    deterministic SHA-256 content_hash, and snapshots prior artifacts in data/lexicon_versions/ for rollback.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUT_PATH = ROOT / "data" / "derja_lexicon.json"
VERSIONS_DIR = ROOT / "data" / "lexicon_versions"

LEXICON_SCHEMA_VERSION = "2.0.0"
CURATED_REVISION = "afi-curated-2026.11.28-r2"

DATASET_AUDIT_REGISTRY: dict[str, dict[str, str]] = {
    "curated_afi_pack": {
        "status": "approved",
        "license": "first_party_afi_dalila",
        "revision": CURATED_REVISION,
        "allowed_use": "production",
        "reason": "First-party curated AFI industrial real-estate & investor Derja lexicon.",
    },
    "Dhiadev-tn/tunisian-darija-english": {
        "status": "rejected",
        "license": "CC-BY-NC-SA-4.0",
        "revision": "excluded",
        "allowed_use": "none",
        "reason": "Non-commercial share-alike license; all prior entries purged.",
    },
    "eligugliotta/tarc": {
        "status": "restricted_nc_pending_review",
        "license": "CC-BY-NC-SA-4.0",
        "revision": "excluded",
        "allowed_use": "research_only_excluded_from_production",
        "reason": "Non-commercial share-alike license; kept out of production artifact.",
    },
    "jlassi1/Machine_Translation_Derjja_English": {
        "status": "rejected",
        "license": "unverified_upstream_scrape",
        "revision": "excluded",
        "allowed_use": "none",
        "reason": "Scraped from Derja.Ninja without verified upstream reuse permissions.",
    },
    "rabeeeehh/arabizi-kit-corpus": {
        "status": "rejected",
        "license": "unverified_upstream",
        "revision": "excluded",
        "allowed_use": "none",
        "reason": "Unverified upstream provenance and noisy alignment.",
    },
}

ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_RE = re.compile(r"[A-Za-z]")
CLEAN_ARABIZI_RE = re.compile(r"^[a-z0-9' -]{2,32}$")
CLEAN_ARABIC_RE = re.compile(r"^[\u0600-\u06FF\s]{2,40}$")

# Unspecified-location placeholders (NEVER mapped to real zones!)
UNSPECIFIED_LOCATION_PLACEHOLDERS: list[dict[str, str]] = [
    {"arabizi": "lfoulaneya", "ar": "الفلانية", "sense": "unspecified_location_placeholder", "context": "clarify_location"},
    {"arabizi": "el foulaneya", "ar": "الفلانية", "sense": "unspecified_location_placeholder", "context": "clarify_location"},
    {"arabizi": "blasa lfoulaneya", "ar": "البلاصة الفلانية", "sense": "unspecified_location_placeholder", "context": "clarify_location"},
]

# ---------------------------------------------------------------------------
# Curated AFI Industrial & Real-Estate Derja Pack (highest priority)
# Tuple format: (arabizi, arabic_derja, canonical_fr, category)
# ---------------------------------------------------------------------------
CURATED_AFI_PACK: list[tuple[str, str, str, str]] = [
    # --- Land, plots & units ---
    ("9at3a", "قطعة", "lot terrain industriel", "land"),
    ("gat3a", "قطعة", "lot terrain industriel", "land"),
    ("kat3a", "قطعة", "lot terrain industriel", "land"),
    ("9t3a", "قطعة", "lot terrain industriel", "land"),
    ("9at3et", "قطعة", "lot terrain industriel", "land"),
    ("9at3a ardh", "قطعة أرض", "lot terrain industriel", "land"),
    ("gat3a ardh", "قطعة أرض", "lot terrain industriel", "land"),
    ("ardh", "أرض", "terrain industriel", "land"),
    ("ard", "أرض", "terrain industriel", "land"),
    ("ardh sina3iya", "أرض صناعية", "terrain industriel", "land"),
    ("bo93a", "بقعة", "lot terrain industriel", "land"),
    ("blasa", "بلاصة", "terrain zone industrielle", "land"),
    ("blsa", "بلاصة", "terrain zone industrielle", "land"),
    ("blassa", "بلاصة", "terrain zone industrielle", "land"),
    ("blays", "بلايص", "zones industrielles", "land"),
    ("ma9sem", "مقسم", "lot industriel", "land"),
    ("m9assam", "مقسم", "lot industriel", "land"),
    ("ma9asem", "مقاسم", "lots industriels", "land"),
    ("manta9a sina3iya", "منطقة صناعية", "zone industrielle", "land"),
    ("zona", "منطقة صناعية", "zone industrielle", "land"),
    ("mitrou", "متر", "m²", "unit"),
    ("mitro", "متر", "m²", "unit"),
    ("mitrouet", "متر", "m²", "unit"),
    ("nos hektar", "نص هكتار", "5000 m²", "unit"),
    ("noss hektar", "نص هكتار", "5000 m²", "unit"),
    ("nous hektar", "نص هكتار", "5000 m²", "unit"),
    ("hektar", "هكتار", "10000 m²", "unit"),
    ("kbira", "كبيرة", "grande surface", "land"),
    ("kbir", "كبير", "grande surface", "land"),
    ("sghira", "صغيرة", "petite surface", "land"),
    ("sghir", "صغير", "petit", "land"),
    ("9rib", "قريب", "près de", "proximity"),
    ("9riba", "قريبة", "près de", "proximity"),
    ("ba7dha", "بحذا", "près de", "proximity"),
    ("bjanb", "بجنب", "près de", "proximity"),
    ("janb", "جنب", "près de", "proximity"),
    ("9oddem", "قدام", "près de", "proximity"),
    ("b3id", "بعيد", "loin de", "proximity"),
    ("b3ida", "بعيدة", "loin de", "proximity"),
    ("mina", "ميناء", "port", "proximity"),
    ("bort", "ميناء", "port", "proximity"),
    ("matar", "مطار", "aéroport", "proximity"),
    ("tri9 sayara", "طريق سيارة", "autoroute", "proximity"),
    ("otourout", "أوتوروت", "autoroute", "proximity"),
    ("dhaw", "ضو", "électricité", "proximity"),
    ("gaz", "غاز", "gaz naturel", "proximity"),
    ("el ma", "الماء", "eau", "proximity"),
    ("brt", "ميناء", "port", "proximity"),
    ("ml", "من", "de", "connector"),
    # --- Cheapest, price & budget ---
    ("ar5es", "أرخص", "moins cher", "price"),
    ("a5ess", "أرخص", "moins cher", "price"),
    ("arkhes", "أرخص", "moins cher", "price"),
    ("ar5as", "أرخص", "moins cher", "price"),
    ("arkhas", "أرخص", "moins cher", "price"),
    ("rkhis", "رخيص", "moins cher", "price"),
    ("r5is", "رخيص", "moins cher", "price"),
    ("rkhisa", "رخيصة", "moins cher", "price"),
    ("r5isa", "رخيصة", "moins cher", "price"),
    ("ghali", "غالي", "cher", "price"),
    ("ghalya", "غالية", "cher", "price"),
    ("soum", "سوم", "prix", "price"),
    ("aswem", "أسوام", "prix", "price"),
    ("9addeh", "قداش", "combien prix", "price"),
    ("9adech", "قداش", "combien prix", "price"),
    ("9adeh", "قداش", "combien prix", "price"),
    ("kadeh", "قداش", "combien prix", "price"),
    ("kadech", "قداش", "combien prix", "price"),
    ("yetkallef", "يتكلف", "coût estimation", "price"),
    ("tetkallef", "تتكلف", "coût estimation", "price"),
    ("taklfa", "تكلفة", "coût estimation", "price"),
    ("b1 prix", "بسوم باهي", "bon prix", "price"),
    ("flous", "فلوس", "budget", "price"),
    ("mizaniya", "ميزانية", "budget", "price"),
    ("ras mel", "راس مال", "budget capital", "price"),
    ("9dh", "قداش", "combien prix", "price"),
    ("dinar", "دينار", "DT", "unit"),
    # --- Sectors & industrial activities ---
    ("ma3sret zit", "معصرة زيت", "huilerie", "sector"),
    ("m3sret zt", "معصرة زيت", "huilerie", "sector"),
    ("m3sra", "معصرة", "huilerie", "sector"),
    ("m3srt", "معصرة", "huilerie", "sector"),
    ("ma3sra", "معصرة", "huilerie", "sector"),
    ("maasra", "معصرة", "huilerie", "sector"),
    ("ma3sret", "معصرة", "huilerie", "sector"),
    ("ma3sret zitouna", "معصرة زيتون", "huilerie", "sector"),
    ("zit zitouna", "زيت زيتون", "huilerie", "sector"),
    ("ma3mel", "معمل", "usine", "sector"),
    ("m3ml", "معمل", "usine", "sector"),
    ("maamel", "معمل", "usine", "sector"),
    ("ouzina", "أوزينة", "usine", "sector"),
    ("ouzine", "أوزينة", "usine", "sector"),
    ("masna3", "مصنع", "usine", "sector"),
    ("machrou3", "مشروع", "projet industriel", "sector"),
    ("machrou3 sghir", "مشروع صغير", "petit projet industriel", "sector"),
    ("warsha", "ورشة", "atelier", "sector"),
    ("warcha", "ورشة", "atelier", "sector"),
    ("sardina", "سردينة", "agroalimentaire sardine", "sector"),
    ("sardine", "سردين", "agroalimentaire sardine", "sector"),
    ("hout", "حوت", "agroalimentaire poisson", "sector"),
    ("7out", "حوت", "agroalimentaire poisson", "sector"),
    ("ghidhe2i", "غذائي", "agroalimentaire", "sector"),
    ("mekla", "ماكلة", "agroalimentaire", "sector"),
    ("5iyata", "خياطة", "textile confection", "sector"),
    ("5yata", "خياطة", "textile confection", "sector"),
    ("khiyata", "خياطة", "textile confection", "sector"),
    ("nsej", "نسيج", "textile", "sector"),
    ("nasij", "نسيج", "textile", "sector"),
    ("depot", "ديبو", "logistique entrepôt", "sector"),
    ("dipo", "ديبو", "logistique entrepôt", "sector"),
    ("stokaj", "ستوكاج", "logistique stockage", "sector"),
    ("takhzin", "تخزين", "logistique stockage", "sector"),
    ("ta5zin", "تخزين", "logistique stockage", "sector"),
    ("kimiya", "كيمياء", "chimique", "sector"),
    ("kimya2i", "كيميائي", "chimique", "sector"),
    ("kimyawi", "كيميائي", "chimique", "sector"),
    ("chimik", "كيميائي", "chimique", "sector"),
    ("plastik", "بلاستيك", "plastique", "sector"),
    ("plastique", "بلاستيك", "plastique", "sector"),
    ("hadid", "حديد", "métallurgie mécanique", "sector"),
    ("7adid", "حديد", "métallurgie mécanique", "sector"),
    ("mikanik", "ميكانيك", "mécanique", "sector"),
    ("iliktronik", "إلكترونيك", "électronique", "sector"),
    ("najara", "نجارة", "menuiserie bois", "sector"),
    ("lou7", "لوح", "bois", "sector"),
    ("tabrid", "تبريد", "entrepôt frigorifique", "sector"),
    ("frigo", "فريغو", "entrepôt frigorifique", "sector"),
    ("fela7a", "فلاحة", "agricole APIA", "sector"),
    ("fila7a", "فلاحة", "agricole APIA", "sector"),
    ("flaha", "فلاحة", "agricole APIA", "sector"),
    # --- Services, finance & procedures ---
    ("banka", "بنكة", "banque hypothèque", "service"),
    ("bnka", "بنكة", "banque hypothèque", "service"),
    ("banque", "بنكة", "banque hypothèque", "service"),
    ("9ardh", "قرض", "crédit bancaire hypothèque", "service"),
    ("9ard", "قرض", "crédit bancaire hypothèque", "service"),
    ("kridi", "كريدي", "crédit bancaire hypothèque", "service"),
    ("krdi", "كريدي", "crédit bancaire hypothèque", "service"),
    ("krid", "كريدي", "crédit bancaire hypothèque", "service"),
    ("rahn", "رهن", "hypothèque", "service"),
    ("rahen", "رهن", "hypothèque", "service"),
    ("chahadet rahn", "شهادة رهن", "attestation hypothèque", "service"),
    ("raf3 el yad", "رفع اليد", "mainlevée hypothèque", "service"),
    ("raf3 lyad", "رفع اليد", "mainlevée hypothèque", "service"),
    ("raf3 yad", "رفع اليد", "mainlevée hypothèque", "service"),
    ("rf3 yd", "رفع اليد", "mainlevée hypothèque", "service"),
    ("rf3 el yd", "رفع اليد", "mainlevée hypothèque", "service"),
    ("fekki", "فك الرهن", "mainlevée hypothèque", "service"),
    ("fak rahn", "فك الرهن", "mainlevée hypothèque", "service"),
    ("mazed", "مزاد", "enchères publiques", "service"),
    ("mzd", "مزاد", "enchères publiques", "service"),
    ("mazed 3alani", "مزاد علني", "enchères publiques", "service"),
    ("mzd 3lni", "مزاد علني", "enchères publiques", "service"),
    ("bn 3rous", "بن عروس", "Ben Arous", "place"),
    ("awra9", "أوراق", "documents dossier", "service"),
    ("wra9", "أوراق", "documents dossier", "service"),
    ("war9a", "ورقة", "attestation document", "service"),
    ("doussi", "دوسي", "dossier", "service"),
    ("dossi", "دوسي", "dossier", "service"),
    ("chahada", "شهادة", "attestation", "service"),
    ("chahadet", "شهادة", "attestation", "service"),
    ("chahad", "شهادة", "attestation", "service"),
    ("3a9d", "عقد", "contrat", "service"),
    ("kontra", "كونترا", "contrat", "service"),
    ("kountra", "كونترا", "contrat", "service"),
    ("noskha", "نسخة", "duplicata copie", "service"),
    ("nos5a", "نسخة", "duplicata copie", "service"),
    ("min7a", "منحة", "subvention incitations", "incentive"),
    ("min7", "منحة", "subvention incitations", "incentive"),
    ("men7a", "منحة", "subvention incitations", "incentive"),
    ("dawla", "دولة", "État subvention", "incentive"),
    ("tamwil", "تمويل", "financement subvention", "incentive"),
    ("tashilet", "تسهيلات", "avantages incitations", "incentive"),
    ("tanmiya jihawiya", "تنمية جهوية", "développement régional", "incentive"),
    ("lizing", "ليزينغ", "leasing crédit-bail", "service"),
    ("ijar mali", "إيجار مالي", "leasing crédit-bail", "service"),
    ("taslim", "تسليم", "réception remise", "service"),
    ("ro5sa", "رخصة", "autorisation permis", "service"),
    ("rokhsa", "رخصة", "autorisation permis", "service"),
    ("kores chourout", "كراس شروط", "cahier des charges", "service"),
    ("karras chourout", "كراس شروط", "cahier des charges", "service"),
    ("ajal", "أجل", "délai", "service"),
    ("délai", "أجل", "délai", "service"),
    ("wa9tech", "وقتاش", "quand délai", "service"),
    ("wa9teh", "وقتاش", "quand délai", "service"),
    ("9addeh yo93ed", "قداش يقعد", "combien de temps délai", "service"),
    # --- Questions, greetings, connectors & verbs ---
    ("slm", "سلام", "bonjour", "greeting"),
    ("marhba", "مرحبا", "bonjour", "greeting"),
    ("mar7ba", "مرحبا", "bonjour", "greeting"),
    ("3aslema", "عسلامة", "bonjour", "greeting"),
    ("aslema", "عسلامة", "bonjour", "greeting"),
    ("aaslema", "عسلامة", "bonjour", "greeting"),
    ("ahla", "أهلا", "bonjour", "greeting"),
    ("salam", "سلام", "bonjour", "greeting"),
    ("sbeh el khir", "صباح الخير", "bonjour", "greeting"),
    ("sbeh", "صباح الخير", "bonjour", "greeting"),
    ("ya3tik essa7a", "يعطيك الصحة", "merci", "greeting"),
    ("ya3tik sa7a", "يعطيك الصحة", "merci", "greeting"),
    ("y3aychek", "يعيشك", "merci", "greeting"),
    ("3aychek", "عيشك", "merci", "greeting"),
    ("baraka allahou fik", "بارك الله فيك", "merci", "greeting"),
    ("beslema", "بالسلامة", "au revoir", "greeting"),
    ("besslema", "بالسلامة", "au revoir", "greeting"),
    ("kifech", "كيفاش", "comment", "question"),
    ("kifesh", "كيفاش", "comment", "question"),
    ("kifeh", "كيفاش", "comment", "question"),
    ("chnoua", "شنوة", "quoi quel", "question"),
    ("chnowa", "شنوة", "quoi quel", "question"),
    ("chnia", "شنية", "quelle", "question"),
    ("chniya", "شنية", "quelle", "question"),
    ("chkoun", "شكون", "qui quel organisme", "question"),
    ("win", "وين", "où", "question"),
    ("3lech", "علاش", "pourquoi", "question"),
    ("famma", "فما", "il y a disponible", "question"),
    ("fama", "فما", "il y a disponible", "question"),
    ("fammech", "فماش", "y a-t-il disponible", "question"),
    ("famech", "فماش", "y a-t-il disponible", "question"),
    ("famechi", "فماشي", "y a-t-il disponible", "question"),
    ("fammachi", "فماشي", "y a-t-il disponible", "question"),
    ("fms", "فماش", "y a-t-il disponible", "question"),
    ("mafamech", "مافماش", "pas disponible", "question"),
    ("chfamma", "شفما", "qu'y a-t-il disponible", "question"),
    ("chna3mel", "شنعمل", "que faire procédure", "question"),
    ("chyelzem", "شيلزم", "que faut-il documents", "question"),
    ("chyelzemni", "شيلزمني", "que me faut-il documents", "question"),
    ("chmatloub", "شمطلوب", "pièces requises documents", "question"),
    ("najem", "نجم", "puis-je possible", "verb"),
    ("najjem", "نجم", "puis-je possible", "verb"),
    ("tnajem", "تنجم", "peux-tu", "verb"),
    ("tnajjem", "تنجم", "peux-tu", "verb"),
    ("n7eb", "نحب", "je veux", "verb"),
    ("nheb", "نحب", "je veux", "verb"),
    ("n7b", "نحب", "je veux", "verb"),
    ("t7eb", "تحب", "tu veux", "verb"),
    ("7achti", "حاجتي", "j'ai besoin", "verb"),
    ("hachti", "حاجتي", "j'ai besoin", "verb"),
    ("7chti", "حاجتي", "j'ai besoin", "verb"),
    ("3andi", "عندي", "j'ai", "verb"),
    ("3ndi", "عندي", "j'ai", "verb"),
    ("andi", "عندي", "j'ai", "verb"),
    ("ma3andich", "ماعنديش", "je n'ai pas", "verb"),
    ("ma 3andich", "ماعنديش", "je n'ai pas", "verb"),
    ("nlawej", "نلوج", "je cherche", "verb"),
    ("nlawaj", "نلوج", "je cherche", "verb"),
    ("nfarkes", "نفركس", "je cherche", "verb"),
    ("ndawer", "ندور", "je cherche", "verb"),
    ("nechri", "نشري", "acheter", "verb"),
    ("ne5ou", "ناخو", "acheter obtenir", "verb"),
    ("9aren", "قارن", "comparer", "verb"),
    ("9arenli", "قارنلي", "comparer", "verb"),
    ("9aren binethom", "قارن بيناتهم", "comparer les deux", "verb"),
    ("far9", "فرق", "différence comparer", "question"),
    ("a7sen", "أحسن", "meilleur", "connector"),
    ("5ir", "خير", "meilleur", "connector"),
    ("khir", "خير", "meilleur", "connector"),
    ("el oula", "الأولى", "la première", "connector"),
    ("el thenya", "الثانية", "la deuxième", "connector"),
    ("tji", "تجي", "convient possible", "verb"),
    ("temchi", "تمشي", "convient possible", "verb"),
    ("yetsir", "يصير", "possible autorisé", "verb"),
    ("ysir", "يصير", "possible autorisé", "verb"),
    ("mer5es", "مرخص", "autorisé permis", "service"),
    ("masmou7", "مسموح", "autorisé permis", "service"),
    ("mamnou3", "ممنوع", "interdit", "service"),
    ("n7ot", "نحط", "installer", "verb"),
    ("n7ott", "نحط", "installer", "verb"),
    ("na3mel", "نعمل", "faire créer", "verb"),
    ("ta3mel", "تعمل", "tu fais", "verb"),
    ("nebda", "نبدأ", "commencer", "verb"),
    ("nal9a", "نلقى", "trouver", "verb"),
    ("y3awenni", "يعاونني", "m'aider accompagner", "verb"),
    ("y3aweni", "يعاوني", "m'aider accompagner", "verb"),
    ("t3awenni", "تعاونني", "m'aider", "verb"),
    ("3awenni", "عاونني", "aide-moi", "verb"),
    ("na3ref", "نعرف", "savoir", "verb"),
    ("9olli", "قولي", "dis-moi", "verb"),
    ("9oli", "قولي", "dis-moi", "verb"),
    ("talba", "طالبة", "demande exige", "verb"),
    ("taleb", "طالب", "demande", "verb"),
    ("bghit", "بغيت", "je veux", "verb"),
    ("ansa", "أنسى", "oublie plutôt", "connector"),
    ("walla", "ولا", "ou", "connector"),
    ("wala", "ولا", "ou", "connector"),
    ("moch", "موش", "pas", "connector"),
    ("mouch", "موش", "pas", "connector"),
    ("mahouch", "ماهوش", "n'est pas", "connector"),
    ("barcha", "برشا", "beaucoup", "connector"),
    ("barsha", "برشا", "beaucoup", "connector"),
    ("chwaya", "شوية", "un peu", "connector"),
    ("behi", "باهي", "bien d'accord", "connector"),
    ("brabbi", "بربي", "s'il vous plaît", "connector"),
    ("mta3", "متاع", "de", "connector"),
    ("mte3", "متاع", "de", "connector"),
    ("lkol", "الكل", "tous", "connector"),
    ("tawa", "توا", "maintenant", "connector"),
    ("zeda", "زادة", "aussi", "connector"),
    ("enty", "إنتي", "toi", "connector"),
    ("enti", "إنتي", "toi", "connector"),
    ("ama", "أما", "mais", "connector"),
    ("amma", "أما", "mais", "connector"),
    ("khedma", "خدمة", "travail activité", "connector"),
    ("5edma", "خدمة", "travail activité", "connector"),
    ("khadamet", "خدمات", "services", "connector"),
    ("5adamet", "خدمات", "services", "connector"),
    # --- Cities, governorates & industrial zone variants ---
    ("sfks", "صفاقس", "Sfax", "place"),
    ("sfe9es", "صفاقس", "Sfax", "place"),
    ("sfeks", "صفاقس", "Sfax", "place"),
    ("sfax", "صفاقس", "Sfax", "place"),
    ("sfa9es", "صفاقس", "Sfax", "place"),
    ("mghira", "المغيرة", "Mghira", "place"),
    ("mghir", "المغيرة", "Mghira", "place"),
    ("el mghira", "المغيرة", "Mghira", "place"),
    ("lmghira", "المغيرة", "Mghira", "place"),
    ("benzart", "بنزرت", "Bizerte", "place"),
    ("banzart", "بنزرت", "Bizerte", "place"),
    ("bizerte", "بنزرت", "Bizerte", "place"),
    ("susa", "سوسة", "Sousse", "place"),
    ("soussa", "سوسة", "Sousse", "place"),
    ("sousse", "سوسة", "Sousse", "place"),
    ("9irwen", "القيروان", "Kairouan", "place"),
    ("9ayrawen", "القيروان", "Kairouan", "place"),
    ("kairouan", "القيروان", "Kairouan", "place"),
    ("sbe5a", "السبيخة", "Sbikha", "place"),
    ("sbikha", "السبيخة", "Sbikha", "place"),
    ("sbika", "السبيخة", "Sbikha", "place"),
    ("slimen", "سليمان", "Soliman", "place"),
    ("soliman", "سليمان", "Soliman", "place"),
    ("tounes", "تونس", "Tunisie", "place"),
    ("tounis", "تونس", "Tunisie", "place"),
    ("tunis", "تونس", "Tunis", "place"),
    ("f", "في", "dans", "connector"),
    ("fi", "في", "dans", "connector"),
    ("b", "ب", "avec", "connector"),
    ("w", "و", "et", "connector"),
    ("bik", "بيك", "toi", "connector"),
    ("l9itlek", "لقيتلك", "trouvé", "verb"),
    ("m2", "متر مربع", "m²", "unit"),
    ("dt", "دينار", "DT", "unit"),
    ("ben arous", "بن عروس", "Ben Arous", "place"),
    ("benarous", "بن عروس", "Ben Arous", "place"),
    ("aryena", "أريانة", "Ariana", "place"),
    ("ariana", "أريانة", "Ariana", "place"),
    ("manouba", "منوبة", "Manouba", "place"),
    ("mannouba", "منوبة", "Manouba", "place"),
    ("nebel", "نابل", "Nabeul", "place"),
    ("nabeul", "نابل", "Nabeul", "place"),
    ("mestir", "المنستير", "Monastir", "place"),
    ("monastir", "المنستير", "Monastir", "place"),
    ("mahdiya", "المهدية", "Mahdia", "place"),
    ("mahdia", "المهدية", "Mahdia", "place"),
    ("gebes", "قابس", "Gabès", "place"),
    ("9abes", "قابس", "Gabès", "place"),
    ("gabes", "قابس", "Gabès", "place"),
    ("gafsa", "قفصة", "Gafsa", "place"),
    ("9afsa", "قفصة", "Gafsa", "place"),
    ("beja", "باجة", "Béja", "place"),
    ("jendouba", "جندوبة", "Jendouba", "place"),
    ("el kef", "الكاف", "Le Kef", "place"),
    ("siliana", "سليانة", "Siliana", "place"),
    ("zaghwen", "زغوان", "Zaghouan", "place"),
    ("zaghouan", "زغوان", "Zaghouan", "place"),
    ("kasserine", "القصرين", "Kasserine", "place"),
    ("9asrin", "القصرين", "Kasserine", "place"),
    ("sidi bouzid", "سيدي بوزيد", "Sidi Bouzid", "place"),
    ("tozeur", "توزر", "Tozeur", "place"),
    ("touzer", "توزر", "Tozeur", "place"),
    ("kebili", "قبلي", "Kébili", "place"),
    ("9bili", "قبلي", "Kébili", "place"),
    ("medenine", "مدنين", "Médenine", "place"),
    ("mednin", "مدنين", "Médenine", "place"),
    ("tataouine", "تطاوين", "Tataouine", "place"),
    ("tatawin", "تطاوين", "Tataouine", "place"),
    ("zarzis", "جرجيس", "Zarzis", "place"),
    ("jarjis", "جرجيس", "Zarzis", "place"),
    ("rades", "رادس", "Radès", "place"),
    ("utique", "أوتيك", "Utique", "place"),
    ("outik", "أوتيك", "Utique", "place"),
    ("enfida", "النفيضة", "Enfidha", "place"),
    ("nfidha", "النفيضة", "Enfidha", "place"),
    ("ghriba", "الغريبة", "Ghriba", "place"),
    ("el jem", "الجم", "El Jem", "place"),
    ("borj cedria", "برج السدرية", "Borj Cédria", "place"),
    ("borj el amri", "برج العامري", "Borj El Amri", "place"),
    ("djebel oust", "جبل الوسط", "Djebel Oust", "place"),
    ("jbel el oust", "جبل الوسط", "Djebel Oust", "place"),
    ("jebel oust", "جبل الوسط", "Djebel Oust", "place"),
    ("hajeb laayoun", "حاجب العيون", "Hajeb Laayoun", "place"),
    ("gafour", "قعفور", "Gafour", "place"),
]

# Extra Arabic-script Tunisian Derja -> canonical FR mappings
CURATED_ARABIC_DERJA: dict[str, str] = {
    "شكون": "qui quel organisme",
    "يعاونني": "m'aider accompagner",
    "يعاوني": "m'aider accompagner",
    "نلقى": "trouver",
    "نبدأ": "commencer",
    "وين": "où",
    "قداش": "combien prix",
    "كيفاش": "comment",
    "فماش": "y a-t-il disponible",
    "فما": "il y a disponible",
    "مافماش": "pas disponible",
    "شنوة": "quoi",
    "شنية": "quelle",
    "نحب": "je veux",
    "حاجتي": "j'ai besoin",
    "نلوج": "je cherche",
    "بلاصة": "terrain zone industrielle",
    "قطعة": "lot terrain",
    "قطعة أرض": "lot terrain industriel",
    "أرخص": "moins cher",
    "رخيص": "moins cher",
    "رخيصة": "moins cher",
    "سوم": "prix",
    "معصرة": "huilerie",
    "معصرة زيت": "huilerie",
    "معمل": "usine",
    "مشروع صغير": "petit projet industriel",
    "تمويل": "financement subvention",
    "منحة": "subvention incitations",
    "رفع اليد": "mainlevée hypothèque",
    "فك الرهن": "mainlevée hypothèque",
    "شهادة رهن": "attestation hypothèque",
    "مزاد": "enchères publiques",
    "مزاد علني": "enchères publiques",
    "برشا": "beaucoup",
    "برشة": "beaucoup",
    "باهي": "bien",
    "بربي": "s'il vous plaît",
    "يعيشك": "merci",
    "يعطيك الصحة": "merci",
    "عسلامة": "bonjour",
    "مرحبا": "bonjour",
    "توا": "maintenant",
    "زادة": "aussi",
    "موش": "pas",
    "ولا": "ou",
    "مغرة": "Mghira",
    "بقعة": "lot terrain industriel",
    "نفركس": "je cherche",
    "بحذا": "près de",
    "فماشي": "y a-t-il disponible",
    "نص هكتار": "5000 m²",
    "فلوس": "budget",
    "بنكة": "banque hypothèque",
    "كريدي": "crédit bancaire hypothèque",
    "قرض": "crédit bancaire hypothèque",
    "أوراق": "documents dossier",
    "دوسي": "dossier",
    "ورقة": "attestation document",
}


def _clean_latin(s: str) -> str:
    s = re.sub(r"[^\w'\s-]", " ", (s or "").lower())
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _clean_arabic(s: str) -> str:
    s = re.sub(r"[^\u0600-\u06FF\s]", " ", s or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _compute_content_hash(payload: dict[str, Any]) -> str:
    """Deterministic SHA-256 hash over lexicon content (excluding volatile built_at timestamp)."""
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _snapshot_existing_lexicon(out_path: Path, versions_dir: Path) -> str | None:
    """Save a rollback snapshot of the existing lexicon before overwriting."""
    if not out_path.exists():
        return None
    versions_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    snap_path = versions_dir / f"derja_lexicon_{ts}.json"
    shutil.copy2(out_path, snap_path)
    return str(snap_path)


def rollback_lexicon(snapshot_path: Path, out_path: Path = OUT_PATH) -> dict[str, Any]:
    """Restore data/derja_lexicon.json atomically from a verified rollback snapshot."""
    if not snapshot_path.exists():
        raise FileNotFoundError(f"Lexicon snapshot not found: {snapshot_path}")
    data = json.loads(snapshot_path.read_text(encoding="utf-8"))
    tmp_path = out_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    shutil.move(str(tmp_path), str(out_path))
    return data.get("metadata", {})


def build_lexicon(
    *,
    out_path: Path = OUT_PATH,
    versions_dir: Path = VERSIONS_DIR,
    save_snapshot: bool = True,
) -> dict[str, Any]:
    """Build deterministic, provenance-tracked production lexicon strictly from approved first-party inputs."""
    arabizi_to_ar: dict[str, str] = {}
    arabizi_to_canonical: dict[str, str] = {}
    arabic_derja_to_canonical: dict[str, str] = dict(CURATED_ARABIC_DERJA)
    phrases: dict[str, dict[str, str]] = {}
    entries_provenance: dict[str, dict[str, Any]] = {}

    def _record_provenance(key: str, *, sense: str, canonical: str, ar_val: str, context: str) -> None:
        existing = entries_provenance.get(key)
        if existing is None:
            entries_provenance[key] = {
                "source": "curated_afi_pack",
                "license": "first_party_afi_dalila",
                "revision": CURATED_REVISION,
                "allowed_use": "production",
                "sense": sense,
                "context": context,
                "ar": ar_val,
                "alternatives": [canonical] if canonical else [],
            }
        else:
            if canonical and canonical not in existing["alternatives"]:
                existing["alternatives"].append(canonical)
            if ar_val and not existing.get("ar"):
                existing["ar"] = ar_val

    curated_count = 0
    for arabizi, ar_derja, canonical, cat in CURATED_AFI_PACK:
        curated_count += 1
        key = _clean_latin(arabizi)
        if not key:
            continue
        _record_provenance(key, sense=cat, canonical=canonical, ar_val=ar_derja, context="afi_investor_domain")
        if " " in key:
            phrases[key] = {"ar": ar_derja, "canonical": canonical, "category": cat}
        else:
            arabizi_to_ar[key] = ar_derja
            if len(key) >= 2 and key not in {"m2", "dt", "fi", "bik"}:
                arabizi_to_canonical[key] = canonical
        if ar_derja and ar_derja not in arabic_derja_to_canonical and cat in ("land", "unit", "price", "sector", "service", "incentive", "question", "verb", "place"):
            arabic_derja_to_canonical[ar_derja] = canonical

    for ar_k, ar_canon in CURATED_ARABIC_DERJA.items():
        _record_provenance(ar_k, sense="arabic_derja", canonical=ar_canon, ar_val=ar_k, context="afi_investor_domain")

    # Strictly guard against dangerous collisions ("ma" is contextual negation/water; quantities use quantities.py!)
    for banned in ("ma", "melyoun", "malyoun", "mlayen", "melyar", "malyar", "lfoulaneya"):
        arabizi_to_canonical.pop(banned, None)
    arabic_derja_to_canonical.pop("مليون", None)
    arabic_derja_to_canonical.pop("مليار", None)
    arabic_derja_to_canonical.pop("الفلانية", None)

    sources_stats: dict[str, int] = {
        "curated_afi_pack": curated_count,
    }

    markers_arabizi = sorted({
        _clean_latin(a)
        for a, _, _, cat in CURATED_AFI_PACK
        if " " not in a and cat in ("land", "price", "sector", "service", "incentive", "greeting", "question", "verb", "connector")
        and _clean_latin(a) not in {"banque", "depot", "plastique", "sardine", "frigo", "gaz", "ma", "délai", "zone", "terrain", "port"}
    })
    markers_arabic = sorted(set(CURATED_ARABIC_DERJA.keys()))

    core_payload = {
        "arabizi_to_ar": dict(sorted(arabizi_to_ar.items())),
        "arabizi_to_canonical": dict(sorted(arabizi_to_canonical.items())),
        "arabic_derja_to_canonical": dict(sorted(arabic_derja_to_canonical.items())),
        "phrases": dict(sorted(phrases.items())),
        "placeholders": UNSPECIFIED_LOCATION_PLACEHOLDERS,
        "markers_arabizi": markers_arabizi,
        "markers_arabic": markers_arabic,
        "entries_provenance": dict(sorted(entries_provenance.items())),
    }
    content_hash = _compute_content_hash(core_payload)

    snap_saved = _snapshot_existing_lexicon(out_path, versions_dir) if save_snapshot else None

    lexicon = {
        "metadata": {
            "version": LEXICON_SCHEMA_VERSION,
            "profile": "production_curated",
            "revision": CURATED_REVISION,
            "content_hash": content_hash,
            "built_at": datetime.now(timezone.utc).isoformat(),
            "previous_snapshot": snap_saved,
            "sources": sources_stats,
            "dataset_audit": DATASET_AUDIT_REGISTRY,
            "counts": {
                "arabizi_to_ar": len(core_payload["arabizi_to_ar"]),
                "arabizi_to_canonical": len(core_payload["arabizi_to_canonical"]),
                "arabic_derja_to_canonical": len(core_payload["arabic_derja_to_canonical"]),
                "phrases": len(core_payload["phrases"]),
                "placeholders": len(core_payload["placeholders"]),
                "provenance_entries": len(core_payload["entries_provenance"]),
                "total_entries": (
                    len(core_payload["arabizi_to_ar"])
                    + len(core_payload["arabic_derja_to_canonical"])
                    + len(core_payload["phrases"])
                ),
            },
        },
        **core_payload,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(lexicon, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    shutil.move(str(tmp_path), str(out_path))
    size_kb = out_path.stat().st_size / 1024.0
    print(f"Saved {out_path} ({size_kb:.1f} KB) | content_hash={content_hash[:16]}...")
    print("Counts:", json.dumps(lexicon["metadata"]["counts"], ensure_ascii=False))
    print("Sources:", json.dumps(sources_stats, ensure_ascii=False))
    if snap_saved:
        print(f"Rollback snapshot saved: {snap_saved}")
    return lexicon


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or rollback Dalila's provenance-tracked Derja lexicon.")
    parser.add_argument("--rollback", type=str, default="", help="Path to a previous snapshot in data/lexicon_versions/ to restore.")
    parser.add_argument("--no-snapshot", action="store_true", help="Skip saving a pre-build rollback snapshot.")
    args = parser.parse_args()
    if args.rollback:
        meta = rollback_lexicon(Path(args.rollback))
        print("Rolled back lexicon:", json.dumps(meta, ensure_ascii=False))
        return 0
    build_lexicon(save_snapshot=not args.no_snapshot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
