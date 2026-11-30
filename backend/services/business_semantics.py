"""Evidence-based business meanings, separate from AFI zoning and legal eligibility.

The rules are curated interpretations of the user's business vocabulary, not a
translation model or a legal classification. They never rewrite the utterance,
quantities or place names. Optional offline lexical evidence is indexed once;
chat requests make no network calls. Confidence labels describe rule evidence,
not a calibrated probability of understanding Tunisian speech.
"""
from __future__ import annotations

from functools import lru_cache
import re
from typing import Any
import unicodedata

_TOKEN = re.compile(r'[a-z0-9\u0600-\u06ff]+', re.I)
_START = re.compile(r'\b(?:n[7h]eb\s*)?(?:n[7h]el|nfta[7h]|na[3a]mel|n[5kh]+dem|ouvrir|open(?!\s+to\b)|start|launch)\b|نحب\s*(?:نحل|نفتح|نعمل)|(?:نحل|نفتح)\s', re.I)
_NEGATION = re.compile(r'\b(?:mech|mouch|moch|not|no|pas|ma\s+n[7h]ebch)\s+(?:(?:une?|a|an|de|el|l)\s+)?$|(?:موش|مش|لا\s+اريد)\s*$', re.I)
_PRODUCE = re.compile(r'\b(?:usine|factory|ma3mel|m3mel|warchet|warshet|manufactur\w*|fabricat\w*|produire|production|industrial|industriel\w*|nsanna[3a]|nsa?n[3a]|n[5kh]ay[ae]t|atelier|'
                      r'cuisine\s+centrale|central\s+kitchen|plats?\s+pr[ée]par[ée]s|ready[\s-]meals?|traiteur\s+industriel|surgel[ée]s?)\b|مصنع|معمل|ورشة|نصنع|صناعة|مطبخ\s+مركزي|وجبات\s+جاهزة', re.I)
_SELL = re.compile(r'\b(?:nbi[3a]|tbi[3a]|nbii[3a]|sell|selling|vendre|vente)\b|نبيع|تبيع|بيع', re.I)
_GENERIC = re.compile(r'\b(?:projet|project|machrou3|invest\w*|factory|usine|workshop|atelier|ma3mel|masna3)\b|مشروع|نستثمر|مصنع|معمل|ورشة', re.I)

# Literal primary-entry meanings only. Anchoring avoids incidental words inside
# idioms ("body of steel", "rubber match") and nonmaterial senses ("plastic surgeon").
_MATERIALS = (
    ('wood', 'bois', r'^(?:wood|timber|lumber|furniture|carpenter|carpentry|joiner|joinery|cabinetmaker)\b|^to (?:whittle|carve|make with wood)\b'),
    ('metal', 'mécanique', r'^(?:(?:stainless|caliber\s+\d+)\s+)?(?:iron|steel|metal|aluminium|aluminum)\b|^to\s+(?:weld\s+metal|solder)\b'),
    ('cleaning_products', 'chimique', r'^(?:soap|detergent|cleaning\s+(?:agent|product)|powdered\s+soap)\b'),
    ('plastics', 'plasturgie', r'^(?:plastic(?!\s+surgeon)|rubber(?!\s+match)|polymer)\b'),
    ('food', 'agroalimentaire', r'^(?:(?:fermented|skimmed|powdered|condensed|fresh|cow.s)\s+)?(?:food|dairy|milk|buttermilk|cheese|yogh?urt|flour|bread|spices?|olive\s+oil|olive(?!\s+(?:tree|harvest|coals?)))\b|^(?:mixture|mix|blend)\s+of\s+spices\b'),
    ('electronics', 'électronique', r'^(?:electronics?|electrical?\s+(?:wire|cable|component)|circuit|semiconductor)\b'),
)


def _material_meanings(hint: dict[str, Any]) -> list[tuple[str, str]]:
    if hint.get('semantic_verified') is not True or hint.get('category') != 'lexical':
        return []
    meanings = []
    for raw in (hint.get('glosses') or {}).get('en', []):
        definition = re.sub(r'^(?:a|an|the)\s+', '', str(raw).casefold()).strip()
        if re.search(r'for clothes|vitamin|breast milk|milk cow|olive tree|rubber match|plastic surgeon', definition):
            continue
        for product, sector, pattern in _MATERIALS:
            if re.search(pattern, definition):
                meanings.append((product, sector))
    # Distinct senses implying different industries require clarification.
    return list(dict.fromkeys(meanings)) if len({sector for _, sector in meanings}) <= 1 else []

# User-provided spellings are explicit aliases. Context decides whether the
# product is sold, repaired or manufactured; a product name alone is not a sector.
_TERMS = (
    ('shop', 'retail', None, ('hanout','7anout','hanoute','h anout','lhanout','l7anout','boutique','shop','store','magasin','حانوت','دكان','محل')),
    ('restaurant', 'food_service', None, ('restaurant','restaurants','restaurent','restaurnt','restorant','restoran','restau','resto','restos',
                                         'réstaurant','restaurant cha3bi','resto cha3bi','restaurant chaabi','restaurant populaire','restaurant traditionnel',
                                         'restaurant traditionel','gargote','fast food','fast-food','fastfood','pizzeria','café','cafe','coffee shop',
                                         'salon de thé','salon de the','cafeteria','cafétéria','mat3am','mta3am','ma6aam','ma63am','ma6am','m6a3m',
                                         'mata3em','mtaa3em','mat3em','ma6a3em','mta3em','qahwa','9ahwa','crêperie','creperie',
                                         'brasserie','buvette','rôtisserie','rotisserie','grill','snack bar','snack-bar','café restaurant',
                                         'cafe restaurant','café-restaurant','cafe-restaurant',
                                         'مطعم','مطاعم','مطعم شعبي','مطعم تقليدي','قهوة','مقهى','كافيتيريا','بيتزيريا')),
    ('sandwich', 'food_service', None, ('kaskrout','kaskroutet','kaskroutat','kaskroute','casse croute','casse-croûte','sandwich','sandwichs','sandwiches','snack','كسكروت','كاسكروت','سندويش','سندويتش','سندوتش')),
    ('clothes', 'product', 'textile', ('dbach','dbech','vetements','vêtements','clothes','clothing','ملابس','دبش')),
    ('sewing', 'production', 'textile', ('khyata','khiyata','5yata','5iyata','couture','sewing','textile','خياطة','خياطه','نسيج')),
    ('garage', 'repair_service', None, ('garage','garaj','karaj','mecanicien','mechanic','ڨاراج','كراج')),
    ('repair', 'repair_service', None, ('réparation','reparation','repair','تصليح')),
    ('auto_parts', 'product', 'mécanique', ('pieces auto','pièces auto','auto parts','automotive parts','قطع غيار','قطع غيار السيارات')),
    ('bread', 'product', 'agroalimentaire', ('khobz','bread','pain','خبز')),
    ('bakery', 'bakery', None, ('boulangerie','bakery','makhbeza','مخبزة','مخبزه')),
    ('food_production', 'production', 'agroalimentaire', ('agroalimentaire','food processing','food factory','صناعة غذائية','صناعه غذائيه')),
    ('spice_blend', 'product', 'agroalimentaire', ('ras el hanout','raselhanout','ras lhanout','راس الحانوت','رأس الحانوت')),
    ('storage', 'logistics', 'logistique', ('makhzen','stockage','logistique','logistics','warehouse','warehousing','مخزن','تخزين','لوجستيك')),
)


def _normal(text: str) -> str:
    text = unicodedata.normalize('NFKC', text).casefold()
    text = re.sub(r'[\u064b-\u065f\u0670ـ]', '', text)
    return text.translate(str.maketrans('أإآىة', 'ااايه'))


@lru_cache(maxsize=1)
def _index() -> tuple[dict[str, list[dict[str, Any]]], int]:
    index: dict[str, list[dict[str, Any]]] = {}
    max_words = 1
    entries = [dict(concept_id=c, category=k, canonical_activity=a, aliases=aliases,
                    source_ids=['user_business_examples'], note='Curated business interpretation; not an AFI eligibility rule.')
               for c, k, a, aliases in _TERMS]
    for entry in entries:
        aliases = entry.get('aliases') or []
        if isinstance(aliases, str):
            aliases = [aliases]
        for alias in aliases:
            key = ' '.join(_TOKEN.findall(_normal(str(alias))))
            if not key:
                continue
            max_words = max(max_words, len(key.split()))
            index.setdefault(key, []).append({k: entry.get(k) for k in
                ('concept_id','category','canonical_activity','source_ids','note')})
    return index, min(max_words, 6)


def lexical_hints(text: str) -> list[dict[str, Any]]:
    """Return grounded lexical evidence; no fuzzy promotion or whole-message rewriting."""
    index, max_words = _index()
    normalized = _normal(text)
    tokens = list(_TOKEN.finditer(normalized))
    matches = []
    for start in range(len(tokens)):
        for width in range(1, min(max_words, len(tokens) - start) + 1):
            span = tokens[start:start + width]
            key = ' '.join(t.group() for t in span)
            for entry in index.get(key, []):
                prefix = normalized[max(0, span[0].start() - 30):span[0].start()]
                matches.append({**entry, 'matched_alias': key, 'start': span[0].start(),
                                'end': span[-1].end(), 'negated': bool(_NEGATION.search(prefix)),
                                'confidence': 'explicit_lexical_match'})
    try:
        from backend.services.tunisian_lexicon import lexical_hints as dictionary_hints
        for hint in dictionary_hints(text):
            span = hint.get('span') or [0, 0]
            matches.append({**hint, 'start': span[0], 'end': span[1],
                            'negated': bool(_NEGATION.search(_normal(text[:span[0]])[-30:])),
                            'confidence': 'dictionary_hint_only'})
    except (ImportError, OSError, ValueError):
        pass  # Curated business rules remain available if the optional resource is absent.
    # "Ras el hanout" is a compound spice name, not a shop reference. Do not
    # resurrect the nested shop token while the primary dictionary resolves it.
    compound_spans = list(re.finditer(r'\bras\s*(?:el|al|l)?\s*(?:hanout|7anout)\b|ر[اأ]س\s+الحانوت', normalized, re.I))
    def nested_shop(hint: dict[str, Any]) -> bool:
        if not any(m.start() <= hint['start'] < m.end() for m in compound_spans):
            return False
        glosses = ' '.join((hint.get('glosses') or {}).get('en', []))
        return hint.get('concept_id') == 'shop' or bool(re.search(r'\b(?:shop|store|boutique)\b', glosses, re.I))
    return [h for h in matches if not nested_shop(h)]


def _looks_like_restaurant(text: str) -> bool:
    """Typo-tolerant 'restaurant' (Latin only; never applied to negated mentions)."""
    import difflib
    normalized = _normal(text)
    for match in _TOKEN.finditer(normalized):
        token = match.group()
        if len(token) >= 7 and token.isalpha() and difflib.SequenceMatcher(None, token, 'restaurant').ratio() >= 0.82:
            if not _NEGATION.search(normalized[max(0, match.start() - 30):match.start()]):
                return True
    return False


def interpret_business(text: str, profile: dict[str, Any]) -> dict[str, Any] | None:
    hints = lexical_hints(text)
    active = [h for h in hints if not h['negated']]
    concepts = {h['concept_id'] for h in active}
    if 'restaurant' not in concepts and _looks_like_restaurant(text):
        concepts.add('restaurant')  # misspellings: 'restaurannt', 'restorant', 'restaurnat'
    categories = {h.get('category') for h in active}
    previous = profile.get('business_interpretation') or {}
    pending = profile.get('pending_question')
    started = bool(_START.search(_normal(text)))
    normalized = _normal(text)
    production = any(not _NEGATION.search(normalized[max(0, m.start() - 30):m.start()]) for m in _PRODUCE.finditer(normalized))
    selling = bool(_SELL.search(_normal(text)))
    material_products: list[dict[str, Any]] = []
    if started or production or selling or 'shop' in concepts or pending in ('business_products','business_operation','business_description'):
        # A dictionary gloss is contextual evidence for a business noun, never an
        # industrial sector by itself. Curated composition still decides the use.
        gloss_rules = {'shop': r'\b(?:shop|store|boutique)\b', 'sandwich': r'\b(?:sandwich|snack)\b',
                       'bread': r'\bbread\b', 'clothes': r'\b(?:clothes|clothing|garment)\b',
                       'garage': r'\b(?:garage|mechanic|repair shop)\b', 'bakery': r'\b(?:bakery|baker)\b',
                       'storage': r'\b(?:warehouse|storage|logistics)\b'}
        for hint in active[:]:
            if hint.get('category') != 'lexical' or hint.get('semantic_verified') is not True:
                continue
            glosses = hint.get('glosses') or {}
            gloss = ' '.join(glosses.get('en') or []) if isinstance(glosses, dict) else str(glosses)
            for concept, pattern in gloss_rules.items():
                if re.search(pattern, gloss, re.I):
                    concepts.add(concept)
                    active.append({**hint, 'concept_id': concept, 'category': 'product', 'confidence': 'dictionary_hint_with_business_context'})
            for product, canonical in _material_meanings(hint):
                material = {**hint, 'concept_id': product, 'category': 'material',
                            'canonical_activity': canonical, 'confidence': 'verified_literal_meaning_with_operation_context'}
                material_products.append(material)
                active.append(material)
    shop = 'shop' in concepts or (previous.get('category') in ('retail','food_service') and pending in ('business_products','business_operation'))
    result: dict[str, Any] = {'evidence': hints, 'confidence': 'context_supported', 'category': None, 'canonical_activity': None}
    # A manufacturing operation needs an explicit production/workshop context.
    products = [(h['concept_id'], h.get('canonical_activity')) for h in active if h.get('canonical_activity')]
    if production and not selling and 'shop' not in concepts and (products or 'sandwich' in concepts or 'restaurant' in concepts or previous.get('product') in ('sandwich','bread','restaurant')):
        result.update(category='manufacturing', canonical_activity=(products[-1][1] if products else 'agroalimentaire'))
        return result
    if 'restaurant' in concepts:
        # A customer-facing restaurant/café is a commercial activity; AFI zones target industry & logistics.
        result.update(category='food_service', question='restaurant_scope', product='restaurant')
        return result
    if 'storage' in concepts and not shop:
        result.update(category='logistics', canonical_activity='logistique')
        return result
    if 'sandwich' in concepts:
        result.update(category='food_service', question='food_operation', product='sandwich')
        return result
    if 'garage' in concepts and not production:
        result.update(category='repair_service', question='repair_operation', product='auto_repair')
        return result
    if 'repair' in concepts and not production:
        result.update(category='repair_service', question='general_repair', product='repair')
        return result
    if shop or selling:
        product = 'bread' if 'bread' in concepts else 'clothes' if 'clothes' in concepts else None
        if product is None and material_products:
            material = material_products[0]
            result.update(category='retail', question='product_operation', product=material['concept_id'],
                          product_label=material.get('matched') or material['concept_id'])
            return result
        result.update(category='retail', question='bread_operation' if product == 'bread' else 'clothes_operation' if product == 'clothes' else 'shop_products', product=product)
        return result
    if 'bakery' in concepts:
        result.update(category='bakery', question='bakery_operation', product='bread')
        return result
    if production and not selling and not shop:
        candidates = []
        for hint in active:
            if hint.get('category') == 'lexical' and hint.get('semantic_verified') is not True and hint.get('ambiguous'):
                for product, candidate_sector in _material_meanings({**hint, 'semantic_verified': True}):
                    candidates.append((product, candidate_sector, hint.get('matched') or ''))
        if candidates and len({candidate[1] for candidate in candidates}) == 1:
            product, candidate_sector, label = candidates[0]
            result.update(category='unknown', question='confirm_material', product_label=label,
                          candidate_product=product, candidate_activity=candidate_sector)
            return result
    # Plain canonical sector answers still use the existing industrial discovery.
    if not started and not pending in ('business_products','business_operation','business_description'):
        return None
    meaningful_active = [h for h in active if h.get('category') != 'lexical']
    if _GENERIC.search(_normal(text)) and not meaningful_active and pending not in ('business_products','business_operation','business_description'):
        return None
    if not meaningful_active and re.search(r'\b(?:documents?|attestation|hypoth[eè]que|acquisition|compare|industrial\s+(?:zones?|land)|terrains?\s+industriels?)\b|وثائق|اقتناء', normalized):
        return None
    if started and not meaningful_active or pending in ('business_products','business_operation','business_description') and not meaningful_active:
        result.update(category='unknown', question='unknown_business')
        return result
    return None


def business_question(result: dict[str, Any], lang: str, script: str, repeat: bool = False) -> str:
    """One question about the missing business distinction; no eligibility assertion."""
    key = result.get('question', 'unknown_business')
    tn = lang == 'tn' and script != 'arabic'
    ar = script == 'arabic'
    fr = lang == 'fr'
    messages = {
        'shop_products': (
            'Fhemt, t7eb t7el hanout. Chnoua bech tbi3 fih?',
            'فهمتك، تحب تحل حانوت. شنوة باش تبيع فيه؟',
            'Vous souhaitez ouvrir un commerce / magasin. Quels produits comptez-vous y vendre ?',
            'You want to open a retail shop. What products will you sell?'),
        'food_operation': (
            'Fhemt, hanout kaskroutet / sandwich. Bech t7adhdher w tbi3 direct lel clients, walla production centrale w ta3lib lel tawzi3?',
            'فهمتك، حانوت كسكروت / سندويش. باش تحضر وتبيع مباشرة للحرفاء، ولا إنتاج مركزي وتغليف للتوزيع؟',
            'Vous parlez d’un snack / magasin de sandwichs. S’agit-il de préparer et servir directement les clients ou de produire et emballer en atelier central pour la distribution ?',
            'You mean a sandwich shop / snack business. Will you prepare and serve customers directly, or produce and package centrally for distribution?'),
        'clothes_operation': (
            'Fhemt, hanout dbach. Bech tbi3 dbach jehez, walla 3andek zeda atelier khyata w production?',
            'فهمتك، حانوت دبش / ملابس. باش تبيع ملابس جاهزة، ولا عندك زادة ورشة خياطة وإنتاج؟',
            'Vous parlez d’une boutique de vêtements. Allez-vous vendre des vêtements finis ou aussi les fabriquer dans un atelier ?',
            'You mean a clothing retail shop. Will you sell finished clothes or also manufacture them in a sewing workshop?'),
        'bread_operation': (
            'Fhemt, hanout khobz. Bech tbi3 khobz jehez, walla t7adhdhrou enti fi nafs el blasa?',
            'فهمتك، حانوت خبز. باش تبيع خبز جاهز، ولا تصنعه إنت في نفس المحل؟',
            'Vous parlez d’un magasin de pain. Vendrez-vous du pain déjà fabriqué ou le produirez-vous sur place ?',
            'You mean a bread shop. Will you sell bread made elsewhere or bake it on site?'),
        'bakery_operation': (
            'Fhemt, boulangerie / makhbeza. Bech tekhdem lel clients direct, walla usine khobz lel tawzi3?',
            'فهمتك، مخبزة. باش تخدم الحرفاء مباشرة، ولا مصنع خبز للتوزيع؟',
            'Vous envisagez une boulangerie. Est-ce une fabrication et vente de proximité ou une production industrielle destinée à la distribution ?',
            'You mean a bakery. Is this local baking and retail service, or industrial production for distribution?'),
        'repair_operation': (
            'Fhemt, garage réparation karhba. Bech tsalla7 kraheb lel clients, walla tsanna3 pièces auto?',
            'فهمتك، ڨاراج تصليح كراهب. باش تصلح سيارات للحرفاء، ولا تصنع قطع غيار؟',
            'Vous parlez d’un garage de réparation automobile. Est-ce un service de réparation pour les clients ou de la fabrication de pièces auto ?',
            'You mean a vehicle repair garage. Will you repair customers’ vehicles or manufacture automotive parts?'),
        'general_repair': (
            'Fhemt, machrou3 réparation / service. Chnoua el matériel walla el produit elli bech tsalla7ou?',
            'فهمتك، مشروع تصليح وخدمات. شنوة المعدات ولا المنتجات اللي باش تصلحها؟',
            'Vous envisagez un service de réparation. Quels équipements ou produits comptez-vous réparer ?',
            'You mean a repair service. What equipment or products will you repair?'),
        'restaurant_scope': (
            'Fhemt, t7eb t7el restaurant walla café. Ama l\'AFI tbi3 aradhi fel manate9 el sina3iya lel machari3 el sina3iya, el production w el logistique; '
            'restaurant ye5dem m3a el clients direct 3adatan yetsabba fi local commercial (chouf el baladiya). Ama ken bech ta3mel production centrale '
            '(cuisine centrale, plats préparés lel tawzi3), hadhaka machrou3 agroalimentaire w najem nwarrik el manate9 el mnasba. Chnoua el 7al 3andek?',
            'فهمتك، تحب تحل مطعم ولا قهوة. أما الوكالة العقارية الصناعية تبيع أراضي في المناطق الصناعية للمشاريع الصناعية والإنتاج واللوجستيك؛ '
            'المطعم اللي يخدم الحرفاء مباشرة عادةً يتحل في محل تجاري (اسأل البلدية). أما كان باش تعمل إنتاج مركزي (مطبخ مركزي، وجبات جاهزة للتوزيع)، '
            'هذاكا مشروع صناعة غذائية ونجم نوريك المناطق المناسبة. شنوة الحالة متاعك؟',
            'Je comprends : vous voulez ouvrir un restaurant ou un café. Les terrains de l’AFI sont situés en zones industrielles et destinés aux projets '
            'industriels, de production et de logistique ; un restaurant qui accueille directement des clients s’installe en général dans un local commercial (renseignez-vous auprès de la municipalité). '
            'En revanche, s’il s’agit d’une production centrale (cuisine centrale, plats préparés pour la distribution), c’est un projet agroalimentaire et je peux vous montrer les zones adaptées. Quel est votre cas ?',
            'I understand: you want to open a restaurant or café. AFI land is in industrial zones and intended for industrial, production and logistics projects; '
            'a restaurant serving customers directly usually needs commercial premises (check with the municipality). '
            'If it is central food production (central kitchen, ready meals for distribution), that is a food-industry project and I can show you suitable zones. Which is your case?'),
        'restaurant_scope_final': (
            'Bech nkoun s7i7a m3ak: lel restaurant elli ye5dem m3a el clients, el 7al howa local commercial m3a el baladiya, mouch ardh sina3iya mta3 l\'AFI. '
            'Ken ba3d t9arrer ta3mel production (plats préparés, cuisine centrale, tawzi3), w ken 3andek ay machrou3 sina3i e5er, ena hna bech n3awnek 🙂',
            'باش نكون صريحة معاك: للمطعم اللي يخدم الحرفاء، الحل هو محل تجاري مع البلدية، موش أرض صناعية متاع الوكالة. '
            'كان من بعد تقرر تعمل إنتاج (وجبات جاهزة، مطبخ مركزي، توزيع) ولا عندك أي مشروع صناعي آخر، أنا هنا باش نعاونك 🙂',
            'Pour être claire : pour un restaurant ouvert au public, la solution est un local commercial (via la municipalité), pas un terrain industriel de l’AFI. '
            'Si vous envisagez plus tard une production (plats préparés, cuisine centrale, distribution) ou tout autre projet industriel, je suis là pour vous aider 🙂',
            'To be straightforward: for a restaurant serving the public, the right route is commercial premises (via the municipality), not AFI industrial land. '
            'If you later plan food production (ready meals, central kitchen, distribution) or any other industrial project, I am here to help 🙂'),
        'restaurant_scope_short': (
            'Kima 9otlek, lel restaurant el 7al local commercial m3a el baladiya 🙂 Ken 3andek machrou3 production walla sina3i, 9olli chnoua w n3awnek.',
            'كيما قلتلك، للمطعم الحل محل تجاري مع البلدية 🙂 كان عندك مشروع إنتاج ولا صناعي، قلي شنوة ونعاونك.',
            'Comme indiqué, pour un restaurant la solution est un local commercial via la municipalité 🙂 Si vous avez un projet de production ou industriel, dites-moi lequel et je vous aide.',
            'As mentioned, a restaurant needs commercial premises via the municipality 🙂 If you have a production or industrial project, tell me which one and I will help.'),
        'unknown_business': (
            'N7eb nefhem el activité mta3 el machrou3 bedhabt. Chnoua bech tbi3, tsanna3, walla ta3ti ka service?',
            'نحب نفهم نشاط المشروع بالضبط. شنوة باش تبيع، تصنع، ولا تقدم كخدمة؟',
            'Je souhaite comprendre votre activité. Quels produits allez-vous vendre ou fabriquer, ou quel service proposerez-vous ?',
            'I need to understand the business activity. What products will you sell or make, or what service will you provide?'),
    }
    text = messages.get(key, messages['unknown_business'])[0 if tn else 1 if ar else 2 if fr else 3]
    if key == 'product_operation':
        label = str(result.get('product_label') or result.get('product') or '')[:70]
        text = (
            f'Fhemt, hanout bech tbi3 fih {label}. Bech tbi3 produits jehezin, walla ta3mel zeda ta7dhir / transformation lel clients?' if tn
            else f'فهمتك، حانوت باش تبيع فيه {label}. باش تبيع منتجات جاهزة، ولا تعمل زادة تحضير أو تحويل للحرفاء؟' if ar
            else f'Vous souhaitez vendre « {label} » dans un magasin. Vendrez-vous des produits finis ou ferez-vous aussi de la préparation ou transformation pour les clients ?' if fr
            else f'You plan a retail shop selling {label}. Will you sell finished goods or also prepare or process them for customers?'
        )
    if key == 'confirm_material':
        label = str(result.get('product_label') or '')[:70]
        candidate = str(result.get('candidate_activity') or '')
        text = (
            f'T9sed bel « {label} » atelier / production {candidate}, walla activité okhra?' if tn
            else f'تقصد بـ « {label} » ورشة أو إنتاج {candidate}، ولا نشاط آخر؟' if ar
            else f'Par « {label} », voulez-vous dire un atelier ou une production de type {candidate}, ou une autre activité ?' if fr
            else f'By “{label}”, do you mean a {candidate} workshop or manufacturing activity, or something else?'
        )
    if repeat and key not in ('restaurant_scope', 'restaurant_scope_final', 'restaurant_scope_short'):
        # Focused examples, rather than an unrelated AFI intent menu or identical loop.
        prefix = 'Mathalan: vente, atelier production, walla service. ' if tn else 'مثلاً: بيع، ورشة إنتاج، ولا خدمة. ' if ar else 'Par exemple : vente, fabrication en atelier ou service. ' if fr else 'For example: retail sales, workshop production, or a service. '
        text = prefix + text
    return text
