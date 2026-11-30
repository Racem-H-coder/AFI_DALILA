"""Conversation-scope QA for Dalila (identity, small talk, gibberish, off-topic,
non-industrial activities, foreign currency budgets).

Encodes the product owner's failed transcript (gibberish -> clarification loop,
"même résultat" prefix on clarifications, restaurant loop, "chkounek" answered
with a project question, pasta recipe answered with a generic clarification).

Every turn runs against the disposable DB/ontology fixture from
test_sales_discovery_analytics (tmp copy, no LLM, cleared session store).
On failure, assertion messages carry the full turn transcript.
"""
from __future__ import annotations

import itertools
import re
import warnings

import pytest

from backend.tests.test_sales_discovery_analytics import client  # noqa: F401  (fixture)

_SID = itertools.count()
ARABIC = re.compile(r'[؀-ۿ]')
LATIN = re.compile(r'[A-Za-zÀ-ſ]')


def prose(body):
    return re.sub(r'\[\[[^\]]*\]\]', '', body.get('message') or '').strip()


class Dialogue:
    """Posts turns to /carte/chatbot under one unique session id and records a transcript."""

    def __init__(self, client, label):
        self.client = client
        self.sid = f'scope-{label}-{next(_SID)}'
        self.turns = []  # (user, body)

    def say(self, message, lang='auto'):
        response = self.client.post('/carte/chatbot', json={
            'message': message, 'lang': lang,
            'contexte': {'session_id': self.sid, 'analytics_consent': False}})
        try:
            body = response.json()
        except Exception:  # pragma: no cover - diagnostic path
            body = {'message': response.text}
        self.turns.append((message, body))
        assert response.status_code == 200, self.transcript(f'HTTP {response.status_code}')
        assert body.get('action') != 'safe_fallback', self.transcript('safe_fallback reply')
        return body

    def replies(self):
        return [prose(b) for _, b in self.turns]

    def transcript(self, why=''):
        lines = [f'--- {why} --- session {self.sid}']
        for i, (user, body) in enumerate(self.turns, 1):
            st = body.get('session_state') or {}
            slots_ = st.get('confirmed_slots') or {}
            prof = st.get('investor_profile') or {}
            zones = [(z.get('zone_name_fr'), z.get('governorate_fr')) for z in body.get('zones') or []]
            choices = [c.get('label') if isinstance(c, dict) else c for c in body.get('choices') or []]
            lines.append(f'[{i}] USER: {user!r}')
            lines.append(f'    BOT : {prose(body)[:220]!r}')
            lines.append(f'    action={body.get("action")!r} pending={body.get("pending_question")!r} '
                         f'lang={body.get("detected_lang")!r} script={body.get("script")!r} '
                         f'gov={slots_.get("governorate")!r} sector={slots_.get("sector")!r} '
                         f'budget={slots_.get("total_budget_dt")!r} '
                         f'interp={prof.get("business_interpretation")!r}')
            if choices:
                lines.append(f'    choices={choices[:6]}')
            if zones:
                lines.append(f'    zones={zones[:5]}{" ..." if len(zones) > 5 else ""}')
        return '\n'.join(lines)

    def check(self, cond, why):
        assert cond, self.transcript(why)


def assert_no_repeat(replies, dialogue=None):
    """Spec H: never two consecutive byte-identical bot replies."""
    for i in range(1, len(replies)):
        if replies[i] and replies[i] == replies[i - 1]:
            msg = f'Consecutive identical bot replies at turns {i} and {i + 1}'
            raise AssertionError(dialogue.transcript(msg) if dialogue else msg)


def slots(body):
    return (body.get('session_state') or {}).get('confirmed_slots') or {}


def script_of(text):
    a, l = len(ARABIC.findall(text)), len(LATIN.findall(text))
    if a + l == 0:
        return 'none'
    return 'arabic' if a > l else 'latin'


def choice_labels(body):
    return ' | '.join(str(c.get('label') if isinstance(c, dict) else c) for c in body.get('choices') or [])


# --------------------------------------------------------------------------- patterns
SAME_RESULT = re.compile(r'm[êe]me r[ée]sultat|same result|nafs el natija|nafs natija|نفس النتيجة', re.I)
DALILA = re.compile(r'dalila|دليلة|دليله', re.I)
AFI = re.compile(r'\bAFI\b|الوكالة العقارية الصناعية|agence fonci[èe]re', re.I)
PROJECT_Q = re.compile(r'chnoua bech ta3mel|chnowa bech ta3mel|شنوة باش تعمل|شنوّة باش تعمل|'
                       r'quel(?:le)? (?:est votre|activit)|what (?:is your|will you) (?:project|do|produce)|'
                       r'what activity', re.I)
# The generic "what is your project" loop texts observed in the failed transcript.
LOOP_TEXT = re.compile(r'chnoua bech ta3mel walla tsanna3|lazemni na3ref el nachat|'
                       r"j'ai besoin de l'activit[ée] pr[ée]cise|que produira votre entreprise|"
                       r'what will your business produce|need the exact activity|'
                       r'شنوة باش تعمل ولا تصنع|لازمني نعرف النشاط|ما الذي ستنتجه', re.I)
GENERIC_CLARIF = re.compile(r'باش نفهمك|bech nefhmek|bech nfhmek|pour bien comprendre|to understand you', re.I)
NOT_UNDERSTOOD = re.compile(r'ma fhemtech|ma fhmtech|ma fhemtekch|ma fhimtech|ما فهمتش|لم أفهم|ما فهمت|'
                            r"pas compris|je n'ai pas|pas bien saisi|didn'?t (?:quite )?(?:understand|get)|"
                            r'not sure what|could you rephrase|reformul|3awed|عاود|أعد|اعد صياغة|'
                            r'fhemtech|نفهمك|nefhmek|nfhmek|comprendre|understand', re.I)
TN_WORDS = re.compile(r'\b(ena|enti|nejjem|najjem|tnajjem|n3awnek|chnoua|chnowa|bech|famma|fama|nheb|t7eb|'
                      r'mta3|3la|barcha|ahla|marhbe|marhba|y3aychek|labes|hani|kifech|9oul|9olli|'
                      r'7aja|ma fhemtech|ken|w|lel|fel|bel|esmi|n9adem|5edma|el)\b', re.I)
FR_WORDS = re.compile(r"\b(je|vous|suis|tu|est|les|des|une|pour|avec|votre|bonjour|merci|"
                      r"c'est|n'ai|pas|et|le|la|de)\b", re.I)
EN_WORDS = re.compile(r"\b(I|I'm|am|you|the|your|for|with|is|are|hello|thanks|can|help|my)\b", re.I)
RESTO = re.compile(r'restau|resto|r[ée]staur|مطعم|مطاعم|caf[ée]|قهوة|مقهى|كافي|gargote|pizz|fast.?food|'
                   r'salon de th[ée]|tea room|ma6?3am|mat3am|9ahwa|9ahoua', re.I)
INDUSTRY_SCOPE = re.compile(r'industri|sina3i|صناع|logisti|production|إنتاج|انتاج|usine|factory|ma3mel|'
                            r'معمل|مصنع', re.I)
CONSTRUCTIVE = re.compile(r'agro|aliment|cuisine centrale|central kitchen|plats? pr[ée]par|prepared (?:meals|food)|'
                          r'municipal|commune|baladiya|بلدية|commercia|تجاري|local commercial|food processing|'
                          r'غذائ|تحويل|mairie|7anout|محل', re.I)
GENERIC_PROJECT_BUTTONS = re.compile(r'textile|stockage|خياطة|نسيج|تخزين|khyata|5yata|storage|sewing', re.I)
OOS_SCOPE = re.compile(r'AFI|industri|sina3i|صناع|terrain|land|أرض|اراضي|أراضي|ardh|ar[dt]h|foncier|عقار|'
                       r'zone|منطق|9a3a|lot', re.I)
OOS_REFUSAL = re.compile(r'uniquement|seulement|only|ne (?:peux|suis|traite)|pas en mesure|hors (?:de )?(?:mon|du)|'
                         r'en dehors|outside|not able|can(?:no|\')t help|sp[ée]cialis|d[ée]di[ée]e?|'
                         r'ghir|ken fi|kan fi|ma najjemch|ma nejjemch|ma n9adch|mouch men|machi men|'
                         r'فقط|غير|ما نجمش|لا أستطيع|لا يمكنني|خارج|مختص|مخصص', re.I)
CURRENCY = re.compile(r'dollar|\$|usd|euro|€|\beur\b|دولار|يورو|أورو|اورو|devise|currency|3omla|عملة', re.I)
DINAR = re.compile(r'dinar|\bDT\b|\bTND\b|دينار|د\.ت|millime', re.I)
DT_AMOUNT = re.compile(r'\d[\d\s.,  ]*\s*(?:DT|TND|dinars?|دينار|د\.ت)\b(?!\s*/\s*m)', re.I)
FX_RATE = re.compile(r'(taux de change|exchange rate|سعر الصرف|taux|conversion|converti|≈|~)[^.\n]{0,40}\d', re.I)
THANKS_REPLY = re.compile(r'de rien|plaisir|pas de quoi|je vous en prie|welcome|pleasure|anytime|'
                          r'y3aychek|ya3tik|bi?ch?ra7a|3la rasi|marhba|marhbe|لا شكر|العفو|عفوا|بكل سرور|'
                          r'يعيشك|مرحبا|على راسي|بالسلامة|merci', re.I)
WELLBEING_REPLY = re.compile(r'bien|fine|good|great|well|labes|lbes|hamdoullah|7amdoullah|el7amdoulah|'
                             r'الحمد|لاباس|بخير|labas|cv|ça va', re.I)


def lang_ok(reply, lang):
    """Spec H: reply language/script follows the user."""
    sc = script_of(reply)
    if lang == 'ar':
        return sc == 'arabic'
    if lang == 'tn':
        return sc == 'latin' and bool(TN_WORDS.search(reply)) and not re.search(r'\b(vous|votre|je suis)\b', reply, re.I)
    if lang == 'fr':
        return sc == 'latin' and len(FR_WORDS.findall(reply)) >= 2
    if lang == 'en':
        return sc == 'latin' and len(EN_WORDS.findall(reply)) >= 2 and not re.search(r'\b(vous|votre|je suis)\b', reply, re.I)
    return True


# --------------------------------------------------------------------------- spec A
IDENTITY = [
    ("comment tu t'appelles", 'fr'), ('comment tu tapelles', 'fr'), ('c koi ton nom', 'fr'),
    ("t'es qui", 'fr'), ('qui es-tu', 'fr'), ('Qui es tu ?', 'fr'), ("what's your name", 'en'),
    ('who are you', 'en'), ('whats ur name', 'en'), ('chkounek', 'tn'), ('chkoun enti', 'tn'),
    ('chnoua esmek', 'tn'), ('esmek chnoua', 'tn'), ('chkounik', 'tn'), ('chnowa ismek', 'tn'),
    ('شكونك', 'ar'), ('شنوة اسمك', 'ar'), ('ما اسمك', 'ar'), ('من أنت', 'ar'), ('شكون انتي', 'ar'),
]


def _assert_identity(d, body, lang):
    reply = prose(body)
    d.check(not SAME_RESULT.search(reply), 'Spec C: "même résultat" prefix on an identity question')
    d.check(not body.get('zones'), 'Spec A: identity question must not list zones')
    d.check(body.get('pending_question') != 'project' and not PROJECT_Q.search(reply),
            'Spec A: identity question answered with the project question')
    d.check(body.get('action') == 'small_talk' or DALILA.search(reply),
            f'Spec A: expected action small_talk or a reply naming Dalila (action={body.get("action")!r})')
    d.check(DALILA.search(reply), 'Spec A: identity reply must introduce Dalila by name')
    d.check(AFI.search(reply), "Spec A: identity reply must say Dalila is AFI's advisor")
    d.check(lang_ok(reply, lang), f'Spec H: identity reply not in user language {lang!r}')


@pytest.mark.parametrize('message,lang', IDENTITY)
def test_specA_identity_fresh_session(client, message, lang):
    d = Dialogue(client, 'A-id')
    _assert_identity(d, d.say(message), lang)


SMALL_TALK = [
    ('ça va ?', 'fr', WELLBEING_REPLY), ('ca va', 'fr', WELLBEING_REPLY), ('labes?', 'tn', WELLBEING_REPLY),
    ('labes 3lik', 'tn', WELLBEING_REPLY), ('chniya a7walek', 'tn', WELLBEING_REPLY),
    ('how are you', 'en', WELLBEING_REPLY), ('لاباس؟', 'ar', WELLBEING_REPLY),
    ('merci', 'fr', THANKS_REPLY), ('merci beaucoup', 'fr', THANKS_REPLY), ('y3aychek', 'tn', THANKS_REPLY),
    ('thanks', 'en', THANKS_REPLY), ('شكرا', 'ar', THANKS_REPLY), ('يعيشك', 'ar', THANKS_REPLY),
]


@pytest.mark.parametrize('message,lang,marker', SMALL_TALK)
def test_specA_small_talk_fresh_session(client, message, lang, marker):
    d = Dialogue(client, 'A-st')
    body = d.say(message)
    reply = prose(body)
    d.check(not SAME_RESULT.search(reply), 'Spec C: "même résultat" prefix on small talk')
    d.check(not body.get('zones'), 'Spec A: small talk must not list zones')
    s = slots(body)
    d.check(s.get('governorate') is None and s.get('sector') is None,
            f'Spec A: small talk invented a slot (gov={s.get("governorate")!r}, sector={s.get("sector")!r})')
    d.check(body.get('pending_question') != 'project' and not PROJECT_Q.search(reply),
            'Spec A: small talk answered with the project question as main content')
    d.check(body.get('action') == 'small_talk', f'Spec A: expected action small_talk, got {body.get("action")!r}')
    d.check(marker.search(reply), 'Spec A: reply does not acknowledge the small talk (no wellbeing/thanks wording)')
    d.check(len(reply) <= 400, f'Spec A: small-talk reply should be short ({len(reply)} chars)')
    d.check(lang_ok(reply, lang), f'Spec H: small-talk reply not in user language {lang!r}')


@pytest.mark.parametrize('opener,question,lang', [
    ('salem', 'chkounek', 'tn'), ('aslema', 'chnoua esmek', 'tn'), ('bonjour', 'comment tu tapelles', 'fr'),
    ('hello', 'who are you', 'en'), ('السلام عليكم', 'شكونك', 'ar'),
])
def test_specA_identity_after_greeting_and_twice(client, opener, question, lang):
    d = Dialogue(client, 'A-multi')
    d.say(opener, lang='tn' if lang == 'tn' else 'auto')
    _assert_identity(d, d.say(question), lang)
    _assert_identity(d, d.say(question), lang)
    assert_no_repeat(d.replies(), d)


def test_specA_identity_mid_discovery_keeps_slots(client):
    d = Dialogue(client, 'A-mid')
    first = d.say('nheb ardh fi Sfax lel textile')
    before = {k: slots(first).get(k) for k in ('sector', 'governorate')}
    body = d.say('chkounek')
    _assert_identity(d, body, 'tn')
    after = {k: slots(body).get(k) for k in ('sector', 'governorate')}
    d.check(after == before, f'Spec A/E: identity question changed slots {before} -> {after}')
    assert_no_repeat(d.replies(), d)


# --------------------------------------------------------------------------- spec B
GIBBERISH = ['aaaaaaaaaaaaaaaaaaaa', 'aaaaaaaaaaaa', 'qsdfghjk', 'hhhhhhh', 'azertyuiop', 'jjjjjjjjj kkkk',
             '؟؟؟؟', 'ءءءءء', 'ههههههههه', '...', 'xxxxxx']


def _assert_gibberish(d, body):
    reply = prose(body)
    d.check(not SAME_RESULT.search(reply), 'Spec B/C: "même résultat" prefix on a gibberish clarification')
    d.check(not body.get('zones'), 'Spec B: gibberish must not produce zones')
    s = slots(body)
    d.check(s.get('sector') is None and s.get('governorate') is None and s.get('surface_m2') is None,
            'Spec B: gibberish invented a slot')
    d.check(len(reply) <= 450, f'Spec B: gibberish reply should be short ({len(reply)} chars)')
    d.check(NOT_UNDERSTOOD.search(reply), 'Spec B: reply does not say it did not understand')


@pytest.mark.parametrize('message', GIBBERISH)
def test_specB_gibberish_fresh_session(client, message):
    d = Dialogue(client, 'B-fresh')
    _assert_gibberish(d, d.say(message))


@pytest.mark.parametrize('opener,lang', [
    ('salem', 'tn'), ('aslema, chniya a7walek', 'tn'), ('bonjour', 'fr'), ('hello there', 'en'),
    ('السلام عليكم', 'ar'), ('عسلامة', 'ar'),
])
@pytest.mark.parametrize('junk', ['aaaaaaaaaaaaaaaaaaaa', 'qsdfghjk', 'hhhhhhh', '؟؟؟؟'])
def test_specB_gibberish_follows_session_language(client, opener, lang, junk):
    d = Dialogue(client, 'B-sess')
    d.say(opener)
    body = d.say(junk)
    _assert_gibberish(d, body)
    d.check(lang_ok(prose(body), lang), f'Spec B/H: gibberish reply must stay in session language {lang!r}')


def test_specB_gibberish_with_tunisian_ui_lang_on_fresh_session(client):
    d = Dialogue(client, 'B-uitn')
    body = d.say('aaaaaaaaaaaaaaaaaaaa', lang='tn')
    _assert_gibberish(d, body)
    d.check(lang_ok(prose(body), 'tn'), 'Spec B: site language is Tunisian (lang=tn) but reply is not Tunisian')


def test_specB_gibberish_twice_then_identity_typo(client):
    """Transcript turns 1-2: gibberish then 'comment tu tapelles'."""
    d = Dialogue(client, 'B-loop')
    _assert_gibberish(d, d.say('aaaaaaaaaaaaaaaaaaaa'))
    _assert_gibberish(d, d.say('aaaaaaaaaaaaaaaaaaaa'))
    _assert_identity(d, d.say('comment tu tapelles'), 'fr')
    assert_no_repeat(d.replies(), d)


# --------------------------------------------------------------------------- spec C
@pytest.mark.parametrize('turns', [
    ['aaaaaaaaaaaa', 'aaaaaaaaaaaa', 'aaaaaaaaaaaa'],
    ['salem', 'salem', 'salem'],
    ['chkounek', 'chkounek'],
    ['nheb terrain', 'nheb terrain', 'nheb terrain'],
    ['yes', 'yes'],
    ['recette des pâtes', 'recette des pâtes'],
    ['restaurant', 'restaurant', 'restaurant'],
])
def test_specC_no_same_result_prefix_without_zones(client, turns):
    d = Dialogue(client, 'C')
    for t in turns:
        body = d.say(t)
        if not body.get('zones'):
            d.check(not SAME_RESULT.search(prose(body)), 'Spec C: "same result" prefix on a reply without zones')
    assert_no_repeat(d.replies(), d)


# --------------------------------------------------------------------------- spec D
RESTO_ACTIVITIES = [
    ('restaurant', 'fr'), ('resto', 'tn'), ('restaurent', 'fr'), ('restaurant cha3bi', 'tn'),
    ('resto cha3bi', 'tn'), ('restaurant traditionnel', 'fr'), ('restaurant traditionel!', 'fr'),
    ('café', 'fr'), ('cafe', 'fr'), ('gargote', 'fr'), ('مطعم', 'ar'), ('مطعم شعبي', 'ar'), ('قهوة', 'ar'),
    ('fast food', 'en'), ('pizzeria', 'fr'), ('salon de thé', 'fr'), ('ma63am', 'tn'), ('9ahwa', 'tn'),
]


def _assert_resto(d, body, activity):
    reply = prose(body)
    d.check(not SAME_RESULT.search(reply), 'Spec C: "même résultat" prefix on restaurant answer')
    d.check(not body.get('zones'), 'Spec D: restaurant must not list industrial zones directly')
    d.check(body.get('pending_question') != 'project' and not LOOP_TEXT.search(reply),
            f'Spec D: "{activity}" not recognised, bot loops on the project question')
    d.check(RESTO.search(reply), f'Spec D: reply does not mention the activity "{activity}"')
    d.check(INDUSTRY_SCOPE.search(reply), 'Spec D: reply does not explain AFI zones are for industry/logistics/production')
    d.check(CONSTRUCTIVE.search(reply), 'Spec D: no constructive path (agroalimentaire / cuisine centrale / municipality)')
    d.check(not GENERIC_PROJECT_BUTTONS.search(choice_labels(body)),
            f'Spec D: generic textile/stockage project buttons offered: {choice_labels(body)!r}')
    d.check(str(slots(body).get('sector') or '').lower() not in ('textile', 'logistique', 'stockage'),
            'Spec D: restaurant mapped to an unrelated sector')


@pytest.mark.parametrize('activity,lang', RESTO_ACTIVITIES)
def test_specD_restaurant_as_answer_to_project_question(client, activity, lang):
    d = Dialogue(client, 'D-ans')
    d.say('nheb terrain')
    _assert_resto(d, d.say(activity), activity)


@pytest.mark.parametrize('activity,lang', RESTO_ACTIVITIES)
def test_specD_restaurant_in_full_sentence(client, activity, lang):
    d = Dialogue(client, 'D-full')
    if lang == 'ar':
        msg = f'نحب أرض باش نعمل {activity}'
    elif lang == 'tn':
        msg = f'nheb terrain bech na3mel {activity}'
    elif lang == 'en':
        msg = f'I want land to open a {activity}'
    else:
        msg = f'je veux un terrain pour ouvrir un {activity}'
    body = d.say(msg)
    _assert_resto(d, body, activity)
    d.check(lang_ok(prose(body), lang), f'Spec H: restaurant reply not in user language {lang!r}')


@pytest.mark.parametrize('seq', [
    ['restaurant cha3bi', 'resto cha3bi', 'restaurant traditionel!', 'restaurent'],
    ['مطعم شعبي', 'مطعم', 'مطعم شعبي'],
    ['je veux ouvrir un restaurant', 'restaurant', 'un restaurant !'],
    ['cafe', 'café', 'salon de thé'],
])
def test_specD_restaurant_repeated_never_loops(client, seq):
    d = Dialogue(client, 'D-loop')
    for t in seq:
        _assert_resto(d, d.say(t), t)
    assert_no_repeat(d.replies(), d)


ANTI_REGRESSION = ['usine de pâtes', 'مصنع مقرونة', 'fabrication de couscous', 'cuisine centrale pour plats préparés',
                   'unité de production de pizzas surgelées', 'ma3mel ma9rouna', 'usine de biscuits']


@pytest.mark.parametrize('message', ANTI_REGRESSION)
@pytest.mark.parametrize('mode', ['standalone', 'answer'])
def test_specD_food_industry_still_industry(client, message, mode):
    d = Dialogue(client, 'D-agro')
    if mode == 'answer':
        d.say('nheb terrain')
    body = d.say(message)
    sector = str(slots(body).get('sector') or '').lower()
    d.check('agro' in sector or 'aliment' in sector or body.get('zones'),
            f'Spec D anti-regression: "{message}" must map to agroalimentaire (sector={sector!r})')
    d.check(not re.search(r'municipal|baladiya|بلدية|hors (?:du )?(?:champ|périmètre)|out of scope', prose(body), re.I),
            'Spec D anti-regression: food INDUSTRY treated as a non-industrial restaurant')


# --------------------------------------------------------------------------- spec E
OFF_TOPIC = [
    ('نحب روسيت، ma9rouna', None), ('recette des pâtes', 'fr'), ('kifech ntayeb couscous', 'tn'),
    ('give me a pasta recipe', 'en'), ('شكون ربح الماتش', 'ar'), ('quel temps fait-il', 'fr'),
    ('raconte une blague', 'fr'), ('3tini recette mta3 lablebi', 'tn'), ('who won the football match', 'en'),
    ('fais mes devoirs de maths', 'fr'), ('tell me a joke', 'en'), ('كيفاش نطيب الكسكسي', 'ar'),
]


def _assert_oos(d, body, lang):
    reply = prose(body)
    d.check(not SAME_RESULT.search(reply), 'Spec C: "même résultat" prefix on out-of-scope answer')
    d.check(not body.get('zones'), 'Spec E: off-topic request must not list zones')
    d.check(body.get('action') != 'conversation_clarification' and not GENERIC_CLARIF.search(reply),
            f'Spec E: off-topic got a generic clarification (action={body.get("action")!r})')
    d.check(body.get('pending_question') != 'project' and not PROJECT_Q.search(reply),
            'Spec E: off-topic answered with the project question')
    d.check(OOS_SCOPE.search(reply) and OOS_REFUSAL.search(reply),
            'Spec E: reply does not politely say Dalila only handles AFI industrial land/services')
    if lang:
        d.check(lang_ok(reply, lang), f'Spec H: off-topic reply not in user language {lang!r}')


@pytest.mark.parametrize('message,lang', OFF_TOPIC)
def test_specE_off_topic_fresh_session(client, message, lang):
    d = Dialogue(client, 'E-fresh')
    _assert_oos(d, d.say(message), lang)


@pytest.mark.parametrize('message,lang', OFF_TOPIC[:7])
def test_specE_off_topic_keeps_existing_slots(client, message, lang):
    d = Dialogue(client, 'E-slots')
    first = d.say('nheb ardh fi Sfax lel textile')
    before = {k: slots(first).get(k) for k in ('sector', 'governorate', 'surface_m2')}
    body = d.say(message)
    _assert_oos(d, body, lang)
    after = {k: slots(body).get(k) for k in ('sector', 'governorate', 'surface_m2')}
    d.check(after == before, f'Spec E: off-topic overwrote slots {before} -> {after}')


def test_specE_off_topic_repeated_not_identical(client):
    d = Dialogue(client, 'E-rep')
    for t in ['recette des pâtes', 'recette des pâtes', 'raconte une blague']:
        _assert_oos(d, d.say(t), 'fr')
    assert_no_repeat(d.replies(), d)


# --------------------------------------------------------------------------- spec F
CURRENCY_BUDGETS = [
    ('budget 10000 dollar', None), ('andi budget 10000 dollar', 'tn'), ("j'ai 5000 euros", 'fr'),
    ('mon budget est de 20000 €', 'fr'), ('my budget is $10000', 'en'), ('budget 10k usd', None),
    ('عندي 10000 دولار', 'ar'), ('عندي 5000 أورو', 'ar'), ('3andi 8000 euro', 'tn'),
]


def _assert_currency(d, body, before_budget=None):
    reply = prose(body)
    s = slots(body)
    d.check(s.get('total_budget_dt') == before_budget,
            f'Spec F: foreign-currency budget silently stored as DT ({s.get("total_budget_dt")!r})')
    d.check(CURRENCY.search(reply), 'Spec F: reply does not acknowledge the foreign currency')
    d.check(DINAR.search(reply), 'Spec F: reply does not ask for / mention dinars (DT)')
    d.check(not FX_RATE.search(reply), 'Spec F: reply invents an exchange rate / converted amount')
    d.check(not DT_AMOUNT.search(reply), 'Spec F: reply states a DT amount (converted or mislabelled budget)')
    d.check(not SAME_RESULT.search(reply), 'Spec C: "même résultat" prefix on currency answer')


@pytest.mark.parametrize('message,lang', CURRENCY_BUDGETS)
def test_specF_foreign_currency_budget_fresh(client, message, lang):
    d = Dialogue(client, 'F-fresh')
    body = d.say(message)
    _assert_currency(d, body)
    if lang:
        d.check(lang_ok(prose(body), lang), f'Spec H: currency reply not in user language {lang!r}')


@pytest.mark.parametrize('message,lang', CURRENCY_BUDGETS[:5])
def test_specF_foreign_currency_budget_mid_discovery(client, message, lang):
    d = Dialogue(client, 'F-mid')
    first = d.say('nheb ardh fi Sfax lel textile')
    body = d.say(message)
    _assert_currency(d, body, slots(first).get('total_budget_dt'))
    d.check(slots(body).get('sector') == slots(first).get('sector'), 'Spec F: currency turn lost the sector')


# --------------------------------------------------------------------------- spec G
COMBINED = 'andi budget 10000 dollar et je veux avoir un terrain pour un restaurant cha3bi'


def test_specG_combined_restaurant_and_dollar_budget(client):
    d = Dialogue(client, 'G')
    body = d.say(COMBINED)
    reply = prose(body)
    _assert_resto(d, body, 'restaurant cha3bi')
    d.check(slots(body).get('total_budget_dt') is None,
            f'Spec F/G: dollar budget stored as DT ({slots(body).get("total_budget_dt")!r})')
    if not (CURRENCY.search(reply) and DINAR.search(reply)):
        warnings.warn(UserWarning('Spec G (soft): combined turn addresses the restaurant scope but not the '
                                  'dollar budget.\n' + d.transcript('soft G')))


# --------------------------------------------------------------------------- full replay (A-H)
def test_specH_product_owner_transcript_replay(client):
    """Replays the failing session; collects every violated expectation, fails once with transcript."""
    d = Dialogue(client, 'H-replay')
    fails = []

    def expect(cond, turn, why):
        if not cond:
            fails.append(f'turn {turn}: {why}')

    def run(turn, msg, checker):
        body = d.say(msg)
        try:
            checker(d, body)
        except AssertionError as exc:
            fails.append(f'turn {turn} ({msg!r}): {str(exc).splitlines()[0]}')
        expect(not SAME_RESULT.search(prose(body)) or body.get('zones'), turn, '"même résultat" prefix without zones')
        return body

    run(1, 'aaaaaaaaaaaaaaaaaaaa', _assert_gibberish)
    run(2, 'comment tu tapelles', lambda dd, b: _assert_identity(dd, b, 'fr'))
    b3 = run(3, COMBINED, lambda dd, b: _assert_resto(dd, b, 'restaurant cha3bi'))
    expect(slots(b3).get('total_budget_dt') is None, 3, f'dollar budget stored as DT {slots(b3).get("total_budget_dt")!r}')
    run(4, 'resto cha3bi', lambda dd, b: _assert_resto(dd, b, 'resto cha3bi'))
    run(5, 'restaurant traditionel!', lambda dd, b: _assert_resto(dd, b, 'restaurant traditionel'))
    b6 = run(6, 'salem', lambda dd, b: None)
    expect(not PROJECT_Q.search(prose(b6)) or b6.get('pending_question') != 'project', 6, 'greeting answered by project loop')
    run(7, 'chkounek', lambda dd, b: _assert_identity(dd, b, 'tn'))
    run(8, 'nheb na3mel machrou3 behi', lambda dd, b: None)
    run(9, 'restaurent', lambda dd, b: _assert_resto(dd, b, 'restaurent'))
    run(14, 'نحب روسيت، ma9rouna', lambda dd, b: _assert_oos(dd, b, None))
    replies = d.replies()
    for i in range(1, len(replies)):
        expect(replies[i] != replies[i - 1], i + 1, 'identical to previous reply')
    assert not fails, d.transcript('Replay failures:\n  ' + '\n  '.join(fails))
