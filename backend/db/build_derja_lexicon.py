"""Build compact Tunisian Derja / Arabizi lexicon (data/derja_lexicon.json).

Automatically downloads lightweight open-source Tunisian Derja & Arabizi corpora
(with graceful fallback if any remote host is unreachable):
  1. eligugliotta/tarc (GitHub — Tunisian Arabish <-> Arabic CODA pairs)
  2. Dhiadev-tn/tunisian-darija-english (HuggingFace — Tunisian Derja + Arabizi phrases)
  3. rabeeeehh/arabizi-kit-corpus (HuggingFace — Arabizi <-> Arabic pairs, bounded sample)

Merges downloaded entries with the curated AFI Industrial & Real-Estate Derja Pack
(~300 high-precision terms) into compact data/derja_lexicon.json (< 2 MB).
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
OUT_PATH = ROOT / "data" / "derja_lexicon.json"

ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_RE = re.compile(r"[A-Za-z]")
CLEAN_ARABIZI_RE = re.compile(r"^[a-z0-9' -]{2,32}$")
CLEAN_ARABIC_RE = re.compile(r"^[\u0600-\u06FF\s]{2,40}$")

# ---------------------------------------------------------------------------
# Curated AFI Industrial & Real-Estate Derja Pack (highest priority)
# Tuple format: (arabizi, arabic_derja, canonical_fr, category)
# ---------------------------------------------------------------------------
CURATED_AFI_PACK: list[tuple[str, str, str, str]] = [
    # --- Land, plots & units ---
    ("9at3a", "قطعة", "lot terrain industriel", "land"),
    ("gat3a", "قطعة", "lot terrain industriel", "land"),
    ("9at3et", "قطعة", "lot terrain industriel", "land"),
    ("9at3a ardh", "قطعة أرض", "lot terrain industriel", "land"),
    ("gat3a ardh", "قطعة أرض", "lot terrain industriel", "land"),
    ("ardh", "أرض", "terrain industriel", "land"),
    ("ard", "أرض", "terrain industriel", "land"),
    ("ardh sina3iya", "أرض صناعية", "terrain industriel", "land"),
    ("blasa", "بلاصة", "terrain zone industrielle", "land"),
    ("blassa", "بلاصة", "terrain zone industrielle", "land"),
    ("blays", "بلايص", "zones industrielles", "land"),
    ("ma9sem", "مقسم", "lot industriel", "land"),
    ("ma9asem", "مقاسم", "lots industriels", "land"),
    ("manta9a sina3iya", "منطقة صناعية", "zone industrielle", "land"),
    ("zona", "منطقة صناعية", "zone industrielle", "land"),
    ("mitrou", "متر", "m²", "unit"),
    ("mitro", "متر", "m²", "unit"),
    ("mitrouet", "متر", "m²", "unit"),
    ("melyoun", "مليون", "1000 DT", "unit"),
    ("malyoun", "مليون", "1000 DT", "unit"),
    ("mlayen", "ملايين", "1000 DT", "unit"),
    ("melyar", "مليار", "1000000 DT", "unit"),
    ("malyar", "مليار", "1000000 DT", "unit"),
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
    ("b3id", "بعيد", "loin de", "proximity"),
    ("b3ida", "بعيدة", "loin de", "proximity"),
    ("mina", "ميناء", "port", "proximity"),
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
    ("flous", "فلوس", "budget financement", "price"),
    ("mizaniya", "ميزانية", "budget", "price"),
    ("ras mel", "راس مال", "budget capital", "price"),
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
    # --- Questions, greetings, connectors & verbs ---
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
    ("mafamech", "مافماش", "pas disponible", "question"),
    ("najem", "نجم", "puis-je possible", "verb"),
    ("najjem", "نجم", "puis-je possible", "verb"),
    ("tnajem", "تنجم", "peux-tu", "verb"),
    ("tnajjem", "تنجم", "peux-tu", "verb"),
    ("n7eb", "نحب", "je veux", "verb"),
    ("nheb", "نحب", "je veux", "verb"),
    ("t7eb", "تحب", "tu veux", "verb"),
    ("7achti", "حاجتي", "j'ai besoin", "verb"),
    ("hachti", "حاجتي", "j'ai besoin", "verb"),
    ("3andi", "عندي", "j'ai", "verb"),
    ("andi", "عندي", "j'ai", "verb"),
    ("ma3andich", "ماعنديش", "je n'ai pas", "verb"),
    ("ma 3andich", "ماعنديش", "je n'ai pas", "verb"),
    ("nlawej", "نلوج", "je cherche", "verb"),
    ("nlawaj", "نلوج", "je cherche", "verb"),
    ("nechri", "نشري", "acheter", "verb"),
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
    "نص هكتار": "5000 m²",
    "مليون": "1000 DT",
    "فلوس": "budget financement",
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


def fetch_tarc(client: httpx.Client, max_pairs: int = 1800) -> list[tuple[str, str]]:
    """Fetch Tunisian Arabish <-> Arabic CODA pairs from eligugliotta/tarc on GitHub."""
    pairs: list[tuple[str, str]] = []
    # Try known TARC raw files on GitHub (master / main)
    candidate_urls = [
        "https://raw.githubusercontent.com/eligugliotta/tarc/master/TARC_v1.0.tsv",
        "https://raw.githubusercontent.com/eligugliotta/tarc/main/TARC_v1.0.tsv",
        "https://raw.githubusercontent.com/eligugliotta/tarc/master/tarc.tsv",
        "https://raw.githubusercontent.com/eligugliotta/tarc/main/tarc.tsv",
        "https://raw.githubusercontent.com/eligugliotta/tarc/master/data/TARC.tsv",
    ]
    # Also query GitHub repo tree API to discover exact tsv/csv filename
    try:
        r = client.get("https://api.github.com/repos/eligugliotta/tarc/git/trees/master?recursive=1", timeout=10.0)
        if r.status_code != 200:
            r = client.get("https://api.github.com/repos/eligugliotta/tarc/git/trees/main?recursive=1", timeout=10.0)
        if r.status_code == 200:
            tree = r.json().get("tree", [])
            branch = "master" if "/master" in str(r.url) else "main"
            for item in tree:
                p = item.get("path", "")
                if p.lower().endswith((".tsv", ".csv", ".txt")) and "readme" not in p.lower() and "license" not in p.lower():
                    candidate_urls.insert(0, f"https://raw.githubusercontent.com/eligugliotta/tarc/{branch}/{p}")
    except Exception:
        pass

    seen = set()
    for url in candidate_urls[:6]:
        if len(pairs) >= max_pairs:
            break
        try:
            resp = client.get(url, timeout=12.0)
            if resp.status_code != 200 or len(resp.text) < 50:
                continue
            delim = "\t" if "\t" in resp.text[:500] else ","
            reader = csv.reader(io.StringIO(resp.text), delimiter=delim)
            for row in reader:
                if len(pairs) >= max_pairs:
                    break
                if len(row) < 2:
                    continue
                lat_cand = ""
                ar_cand = ""
                for cell in row[:6]:
                    c = cell.strip()
                    if not c:
                        continue
                    if not lat_cand and LATIN_RE.search(c) and not ARABIC_RE.search(c):
                        lat_cand = _clean_latin(c)
                    elif not ar_cand and ARABIC_RE.search(c) and not LATIN_RE.search(c):
                        ar_cand = _clean_arabic(c)
                if lat_cand and ar_cand and CLEAN_ARABIZI_RE.match(lat_cand) and CLEAN_ARABIC_RE.match(ar_cand):
                    if len(lat_cand.split()) <= 2 and len(ar_cand.split()) <= 2 and lat_cand not in seen:
                        seen.add(lat_cand)
                        pairs.append((lat_cand, ar_cand))
        except Exception:
            continue
    return pairs


def fetch_hf_rows(client: httpx.Client, dataset: str, max_rows: int = 500) -> list[dict[str, Any]]:
    """Fetch bounded rows from HuggingFace Datasets Server API."""
    rows: list[dict[str, Any]] = []
    # First discover valid config & split
    config, split = "default", "train"
    try:
        sr = client.get(
            "https://datasets-server.huggingface.co/splits",
            params={"dataset": dataset},
            timeout=10.0,
        )
        if sr.status_code == 200:
            splits = sr.json().get("splits", [])
            if splits:
                config = splits[0].get("config", "default")
                split = splits[0].get("split", "train")
    except Exception:
        pass

    offset = 0
    page_size = 100
    while offset < max_rows:
        try:
            r = client.get(
                "https://datasets-server.huggingface.co/rows",
                params={"dataset": dataset, "config": config, "split": split, "offset": offset, "length": page_size},
                timeout=12.0,
            )
            if r.status_code != 200:
                break
            batch = r.json().get("rows", [])
            if not batch:
                break
            for item in batch:
                if isinstance(item, dict) and isinstance(item.get("row"), dict):
                    rows.append(item["row"])
            if len(batch) < page_size:
                break
            offset += page_size
        except Exception:
            break
    return rows


def extract_pairs_from_hf_rows(rows: list[dict[str, Any]], max_pairs: int = 1200) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Extract (arabizi -> arabic) and (arabizi -> en/fr) clean short entries from HF rows."""
    ar_pairs: list[tuple[str, str]] = []
    en_pairs: list[tuple[str, str]] = []
    seen_ar = set()
    seen_en = set()

    for row in rows:
        vals = {k.lower(): str(v).strip() for k, v in row.items() if isinstance(v, str) and v.strip()}
        if not vals:
            continue
        arabizi = ""
        arabic = ""
        english = ""
        for k, v in vals.items():
            if any(x in k for x in ("arabizi", "latin", "darija", "tunisian", "tun", "src", "input")):
                if LATIN_RE.search(v) and not ARABIC_RE.search(v) and not arabizi:
                    arabizi = v
                elif ARABIC_RE.search(v) and not arabic:
                    arabic = v
            elif any(x in k for x in ("arab", "coda", "tgt", "output", "ar")):
                if ARABIC_RE.search(v) and not arabic:
                    arabic = v
            elif any(x in k for x in ("eng", "en", "fr", "trans")):
                if LATIN_RE.search(v) and not ARABIC_RE.search(v) and not english:
                    english = v

        # Fallback: classify by script if column names were generic
        if not arabizi or (not arabic and not english):
            for v in vals.values():
                if ARABIC_RE.search(v) and not arabic:
                    arabic = v
                elif LATIN_RE.search(v) and not ARABIC_RE.search(v):
                    if not arabizi:
                        arabizi = v
                    elif not english and v != arabizi:
                        english = v

        # Word-aligned extraction when sentence lengths match closely, plus short phrases
        if arabizi and arabic:
            lat_toks = [_clean_latin(t) for t in arabizi.split()]
            ar_toks = [_clean_arabic(t) for t in arabic.split()]
            if len(lat_toks) <= 2 and len(ar_toks) <= 2:
                lk = _clean_latin(arabizi)
                ak = _clean_arabic(arabic)
                if CLEAN_ARABIZI_RE.match(lk) and CLEAN_ARABIC_RE.match(ak) and lk not in seen_ar:
                    seen_ar.add(lk)
                    ar_pairs.append((lk, ak))
            elif len(lat_toks) == len(ar_toks) and 1 <= len(lat_toks) <= 12:
                for lt, at in zip(lat_toks, ar_toks):
                    if len(ar_pairs) >= max_pairs:
                        break
                    if CLEAN_ARABIZI_RE.match(lt) and CLEAN_ARABIC_RE.match(at) and lt not in seen_ar:
                        seen_ar.add(lt)
                        ar_pairs.append((lt, at))

        if arabizi and english and len(en_pairs) < max_pairs:
            lk = _clean_latin(arabizi)
            ek = _clean_latin(english)
            if CLEAN_ARABIZI_RE.match(lk) and 1 <= len(lk.split()) <= 3 and 1 <= len(ek.split()) <= 4 and lk not in seen_en:
                seen_en.add(lk)
                en_pairs.append((lk, ek))

    return ar_pairs[:max_pairs], en_pairs[:max_pairs]


def build_lexicon() -> dict[str, Any]:
    arabizi_to_ar: dict[str, str] = {}
    arabizi_to_canonical: dict[str, str] = {}
    arabic_derja_to_canonical: dict[str, str] = dict(CURATED_ARABIC_DERJA)
    phrases: dict[str, dict[str, str]] = {}
    sources_stats: dict[str, int] = {}

    headers = {"User-Agent": "Dalila-AFI-Derja-Builder/1.0"}
    with httpx.Client(headers=headers, follow_redirects=True) as client:
        # 1. eligugliotta/tarc (GitHub)
        print("[1/3] Fetching eligugliotta/tarc (GitHub)...")
        tarc_pairs = fetch_tarc(client, max_pairs=1800)
        sources_stats["eligugliotta/tarc"] = len(tarc_pairs)
        print(f"      -> {len(tarc_pairs)} pairs")
        for lat, ar in tarc_pairs:
            arabizi_to_ar.setdefault(lat, ar)

        # 2. Dhiadev-tn/tunisian-darija-english (HuggingFace)
        print("[2/3] Fetching Dhiadev-tn/tunisian-darija-english (HuggingFace)...")
        dhia_rows = fetch_hf_rows(client, "Dhiadev-tn/tunisian-darija-english", max_rows=600)
        dhia_ar, dhia_en = extract_pairs_from_hf_rows(dhia_rows, max_pairs=900)
        sources_stats["Dhiadev-tn/tunisian-darija-english"] = len(dhia_ar) + len(dhia_en)
        print(f"      -> {len(dhia_rows)} rows -> {len(dhia_ar)} ar pairs, {len(dhia_en)} en pairs")
        for lat, ar in dhia_ar:
            arabizi_to_ar.setdefault(lat, ar)
        for lat, en in dhia_en:
            if len(lat.split()) == 1:
                arabizi_to_canonical.setdefault(lat, en)
            elif 2 <= len(lat.split()) <= 3:
                phrases.setdefault(lat, {"ar": "", "canonical": en, "category": "corpus"})

        # 3. rabeeeehh/arabizi-kit-corpus (HuggingFace)
        print("[3/3] Fetching rabeeeehh/arabizi-kit-corpus (HuggingFace)...")
        kit_rows = fetch_hf_rows(client, "rabeeeehh/arabizi-kit-corpus", max_rows=600)
        kit_ar, _ = extract_pairs_from_hf_rows(kit_rows, max_pairs=1200)
        sources_stats["rabeeeehh/arabizi-kit-corpus"] = len(kit_ar)
        print(f"      -> {len(kit_rows)} rows -> {len(kit_ar)} ar pairs")
        for lat, ar in kit_ar:
            arabizi_to_ar.setdefault(lat, ar)

    # Cap total corpus-derived entries so lexicon stays crisp (~2,000-4,000 entries, < 2 MB)
    if len(arabizi_to_ar) > 3400:
        # Prioritize entries containing Arabizi digits (2,3,5,7,8,9) or short tokens
        items = list(arabizi_to_ar.items())
        items.sort(key=lambda kv: (0 if re.search(r"[235789]", kv[0]) else 1, len(kv[0])))
        arabizi_to_ar = dict(items[:3400])

    # Merge curated AFI Industrial & Real-Estate Derja Pack LAST so it ALWAYS overrides generic pairs
    curated_count = 0
    for arabizi, ar_derja, canonical, cat in CURATED_AFI_PACK:
        curated_count += 1
        key = _clean_latin(arabizi)
        if not key:
            continue
        if " " in key:
            phrases[key] = {"ar": ar_derja, "canonical": canonical, "category": cat}
        else:
            arabizi_to_ar[key] = ar_derja
            if len(key) >= 2 and key not in {"m2", "dt", "fi", "bik"}:
                arabizi_to_canonical[key] = canonical
        if ar_derja and ar_derja not in arabic_derja_to_canonical and cat in ("land", "unit", "price", "sector", "service", "incentive", "question", "verb", "place"):
            arabic_derja_to_canonical[ar_derja] = canonical

    sources_stats["curated_afi_pack"] = curated_count

    # High-precision markers for language.py & derja.py
    markers_arabizi = sorted({
        _clean_latin(a)
        for a, _, _, cat in CURATED_AFI_PACK
        if " " not in a and cat in ("land", "price", "sector", "service", "incentive", "greeting", "question", "verb", "connector")
        and _clean_latin(a) not in {"banque", "depot", "plastique", "sardine", "frigo", "gaz", "ma", "délai", "zone", "terrain", "port"}
    })
    markers_arabic = sorted(set(CURATED_ARABIC_DERJA.keys()))

    lexicon = {
        "metadata": {
            "version": "1.0.0",
            "built_at": datetime.now(timezone.utc).isoformat(),
            "sources": sources_stats,
            "counts": {
                "arabizi_to_ar": len(arabizi_to_ar),
                "arabizi_to_canonical": len(arabizi_to_canonical),
                "arabic_derja_to_canonical": len(arabic_derja_to_canonical),
                "phrases": len(phrases),
                "total_entries": len(arabizi_to_ar) + len(arabic_derja_to_canonical) + len(phrases),
            },
        },
        "arabizi_to_ar": arabizi_to_ar,
        "arabizi_to_canonical": arabizi_to_canonical,
        "arabic_derja_to_canonical": arabic_derja_to_canonical,
        "phrases": phrases,
        "markers_arabizi": markers_arabizi,
        "markers_arabic": markers_arabic,
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(lexicon, ensure_ascii=False, indent=1), encoding="utf-8")
    size_kb = OUT_PATH.stat().st_size / 1024.0
    print(f"\nSaved {OUT_PATH} ({size_kb:.1f} KB)")
    print("Counts:", json.dumps(lexicon["metadata"]["counts"], ensure_ascii=False))
    print("Sources:", json.dumps(sources_stats, ensure_ascii=False))
    return lexicon


if __name__ == "__main__":
    build_lexicon()
