"""Round-2 HOLDOUT tests for Dalila's conversation scope (specs A-H).

Every phrasing here is new (not used in test_conversation_scope_qa.py) to detect
overfitting of the round-1 fixes. Also contains false-positive guards: real
industrial requests that share words with small talk / off-topic / currency rules.

Same disposable fixture (tmp DB/ontology copy, LLM forbidden, cleared sessions).
"""
from __future__ import annotations

import re
import warnings

import pytest

from backend.tests.test_sales_discovery_analytics import client  # noqa: F401  (fixture)
from backend.tests.test_conversation_scope_qa import (
    Dialogue, assert_no_repeat, prose, slots, lang_ok, choice_labels,
    SAME_RESULT, DALILA, AFI, LOOP_TEXT, GENERIC_CLARIF, NOT_UNDERSTOOD, RESTO, INDUSTRY_SCOPE,
    CONSTRUCTIVE, GENERIC_PROJECT_BUTTONS, OOS_SCOPE, OOS_REFUSAL, DINAR, FX_RATE, DT_AMOUNT,
    THANKS_REPLY, WELLBEING_REPLY,
)

CURRENCY = re.compile(r'dollar|\$|usd|euro|€|\beur\b|دولار|يورو|أورو|اورو|devise|currency|3omla|عملة|'
                      r'livre|pound|£|gbp|جنيه', re.I)
AGRO = ('agro', 'aliment', 'conserv', 'huiler', 'food', 'laiti', 'dattes')
REFUSED_AS_RESTO = re.compile(r'municipal|baladiya|بلدية|restau|مطعم|hors (?:du )?(?:champ|périmètre)|out of scope', re.I)


def is_agro(body):
    sector = str(slots(body).get('sector') or '').lower()
    return any(k in sector for k in AGRO)


class H(Dialogue):
    def __init__(self, client, label):
        super().__init__(client, f'hold-{label}')


# ============================================================================ A: identity
IDENTITY = [
    ("comant tu t'apel", 'fr'), ("c'est qui toi", 'fr'), ('tu t\'appelles comment ?', 'fr'),
    ('quel est ton prénom', 'fr'), ('vous êtes qui ?', 'fr'),
    ('who r u', 'en'), ('what should I call you', 'en'), ('may I know your name?', 'en'),
    ('wach esmek', 'tn'), ('inti chkoun', 'tn'), ('chnia esmek', 'tn'), ('esmek chniya', 'tn'),
    ('شنية اسمك', 'ar'), ('شكونك انتي', 'ar'), ('أنت من؟', 'ar'), ('واش اسمك', 'ar'),
]


def _identity(d, body, lang):
    reply = prose(body)
    d.check(not SAME_RESULT.search(reply), 'C: "same result" prefix on identity')
    d.check(not body.get('zones'), 'A: identity listed zones')
    d.check(body.get('pending_question') != 'project' and not LOOP_TEXT.search(reply),
            'A: identity answered with the project question')
    d.check(DALILA.search(reply) and AFI.search(reply), 'A: reply does not introduce Dalila / AFI')
    d.check(lang_ok(reply, lang), f'H: identity reply not in user language {lang!r}')


@pytest.mark.parametrize('message,lang', IDENTITY)
def test_A_identity_holdout(client, message, lang):
    d = H(client, 'A-id')
    _identity(d, d.say(message), lang)


SMALL_TALK = [
    ('cv ?', 'fr', WELLBEING_REPLY), ('comment vas-tu', 'fr', WELLBEING_REPLY),
    ("how's it going", 'en', WELLBEING_REPLY), ('chniya a7wel', 'tn', WELLBEING_REPLY),
    ('labess 3lik?', 'tn', WELLBEING_REPLY), ('kifek', 'tn', WELLBEING_REPLY),
    ('شنحوالك', 'ar', WELLBEING_REPLY), ('كيف حالك', 'ar', WELLBEING_REPLY),
    ('thank you so much', 'en', THANKS_REPLY), ('merci bcp', 'fr', THANKS_REPLY),
    ('barcha y3aychek', 'tn', THANKS_REPLY), ('مرسي', 'ar', THANKS_REPLY),
]


@pytest.mark.parametrize('message,lang,marker', SMALL_TALK)
def test_A_small_talk_holdout(client, message, lang, marker):
    d = H(client, 'A-st')
    body = d.say(message)
    reply = prose(body)
    s = slots(body)
    d.check(not SAME_RESULT.search(reply), 'C: "same result" prefix on small talk')
    d.check(not body.get('zones'), 'A: small talk listed zones')
    d.check(s.get('governorate') is None and s.get('sector') is None,
            f'A: small talk invented a slot (gov={s.get("governorate")!r}, sector={s.get("sector")!r})')
    d.check(body.get('action') == 'small_talk', f'A: expected small_talk, got {body.get("action")!r}')
    d.check(marker.search(reply), 'A: reply does not acknowledge the small talk')
    d.check(lang_ok(reply, lang), f'H: small-talk reply not in user language {lang!r}')


@pytest.mark.parametrize('message,lang', [
    ('salem, chkounek?', 'tn'), ('bonjour, quel est ton nom ?', 'fr'),
    ('Hi! who are you?', 'en'), ('السلام عليكم، شكونك؟', 'ar'),
])
def test_A_greeting_plus_identity_in_one_message(client, message, lang):
    d = H(client, 'A-mix')
    _identity(d, d.say(message), lang)


def test_A_greeting_plus_real_request_proceeds(client):
    d = H(client, 'A-req')
    body = d.say('aslema, nheb terrain fi Sfax lel textile')
    s = slots(body)
    d.check(s.get('governorate') == 'Sfax', 'A guard: greeting swallowed the Sfax request')
    d.check(str(s.get('sector') or '').lower() == 'textile', 'A guard: greeting swallowed the textile sector')
    d.check(body.get('action') != 'small_talk', 'A guard: real request answered as small talk')


# ============================================================================ B: gibberish
GIBBERISH = ['lkjlkj', '....', 'xxxx 1234', 'wxcvbn', 'zzzzzzzzz', 'ضضضضضض', 'mmmmmmmm', '?!?!?!']


def _gib(d, body):
    reply = prose(body)
    s = slots(body)
    d.check(not SAME_RESULT.search(reply), 'B/C: "same result" prefix on gibberish')
    d.check(not body.get('zones'), 'B: gibberish produced zones')
    d.check(all(s.get(k) is None for k in ('sector', 'governorate', 'surface_m2', 'total_budget_dt')),
            f'B: gibberish invented a slot {s}')
    d.check(len(reply) <= 450, f'B: gibberish reply too long ({len(reply)})')
    d.check(NOT_UNDERSTOOD.search(reply), 'B: reply does not say it did not understand')


@pytest.mark.parametrize('junk', GIBBERISH)
def test_B_gibberish_holdout_fresh(client, junk):
    d = H(client, 'B')
    _gib(d, d.say(junk))


@pytest.mark.parametrize('opener,junk,lang', [
    ('aslema', 'lkjlkj', 'tn'), ('bonjour', 'wxcvbn', 'fr'), ('hello', 'zzzzzzzzz', 'en'),
    ('السلام عليكم', 'ضضضضضض', 'ar'), ('bonsoir', '....', 'fr'), ('ahla', '?!?!?!', 'tn'),
])
def test_B_gibberish_holdout_session_language(client, opener, junk, lang):
    d = H(client, 'B-sess')
    d.say(opener)
    body = d.say(junk)
    _gib(d, body)
    d.check(lang_ok(prose(body), lang), f'B/H: gibberish reply not in session language {lang!r}')


# ============================================================================ C
@pytest.mark.parametrize('turns', [
    ['lkjlkj', 'lkjlkj', 'lkjlkj'], ['cv ?', 'cv ?'], ['écris-moi un poème', 'écris-moi un poème'],
    ['restaurannt', 'restaurannt'], ['wach esmek', 'wach esmek'],
])
def test_C_holdout_no_same_result_prefix(client, turns):
    d = H(client, 'C')
    for t in turns:
        body = d.say(t)
        if not body.get('zones'):
            d.check(not SAME_RESULT.search(prose(body)), 'C: "same result" prefix on a reply without zones')
    assert_no_repeat(d.replies(), d)


# ============================================================================ D: restaurants
RESTO_HOLDOUT = ['restaurannt', 'snack resto', 'cafe-restaurant', 'ma6a3em', 'مطعم سمك', 'crêperie',
                 'مقهى', 'كافيتيريا', 'resto de poisson', 'mat3am cha3bi']


def _resto(d, body, activity):
    reply = prose(body)
    d.check(not SAME_RESULT.search(reply), 'C: "same result" prefix on restaurant')
    d.check(not body.get('zones'), 'D: restaurant listed industrial zones')
    d.check(body.get('pending_question') != 'project' and not LOOP_TEXT.search(reply),
            f'D: "{activity}" not recognised, project-question loop')
    d.check(RESTO.search(reply) or re.search(r'cr[êe]p|snack|poisson|سمك', reply, re.I),
            f'D: reply does not mention the activity "{activity}"')
    d.check(INDUSTRY_SCOPE.search(reply), 'D: no explanation that AFI zones are industrial')
    d.check(CONSTRUCTIVE.search(reply), 'D: no constructive path')
    d.check(not GENERIC_PROJECT_BUTTONS.search(choice_labels(body)), 'D: generic textile/stockage buttons')


@pytest.mark.parametrize('activity', RESTO_HOLDOUT)
def test_D_restaurant_holdout_as_answer(client, activity):
    d = H(client, 'D-ans')
    d.say('je cherche un terrain')
    _resto(d, d.say(activity), activity)


@pytest.mark.parametrize('message,lang', [
    ('nheb n7el snack resto fi Sousse', 'tn'), ("j'aimerais un lot pour un cafe-restaurant", 'fr'),
    ('I want a plot for a fish restaurant', 'en'), ('نحب نحل مطعم سمك في بنزرت', 'ar'),
    ('bghit na3mel ma6a3em', 'tn'),
])
def test_D_restaurant_holdout_sentence(client, message, lang):
    d = H(client, 'D-sent')
    body = d.say(message)
    _resto(d, body, message)
    d.check(lang_ok(prose(body), lang), f'H: restaurant reply not in user language {lang!r}')


def test_D_restaurant_holdout_repeated(client):
    d = H(client, 'D-loop')
    for t in ['snack resto', 'restaurannt', 'cafe-restaurant', 'snack resto']:
        _resto(d, d.say(t), t)
    assert_no_repeat(d.replies(), d)


FOOD_INDUSTRY = ['usine de yaourt', 'harissa en conserve', 'unité de dattes', 'مصنع حليب',
                 'conditionnement de dattes', 'ma3mel harissa', 'fabrication de jus de fruits', 'laiterie industrielle']


@pytest.mark.parametrize('message', FOOD_INDUSTRY)
def test_D_food_industry_holdout(client, message):
    d = H(client, 'D-agro')
    body = d.say(message)
    d.check(is_agro(body) or body.get('zones'),
            f'D anti-regression: "{message}" must map to agroalimentaire (sector={slots(body).get("sector")!r})')
    d.check(body.get('action') != 'out_of_scope', 'D anti-regression: food industry refused as out of scope')


# ============================================================================ false-positive guards
def test_guard_cafe_roasting_factory_is_industry(client):
    d = H(client, 'G-cafe')
    body = d.say('café torréfaction usine')
    d.check(is_agro(body) or body.get('zones'), 'guard: coffee-roasting FACTORY must be agroalimentaire')
    d.check(not re.search(r'municipal|baladiya|بلدية|restaurant', prose(body), re.I),
            'guard: coffee-roasting factory treated as a café/restaurant')


def test_guard_plastic_film_is_plastics(client):
    d = H(client, 'G-film')
    body = d.say('film plastique')
    sector = str(slots(body).get('sector') or '').lower()
    d.check('plast' in sector or 'chim' in sector or body.get('zones'),
            f'guard: "film plastique" must map to plasturgie (sector={sector!r})')
    d.check(body.get('action') != 'out_of_scope', 'guard: "film" read as a movie (off-topic)')


def test_guard_budget_word_in_sfax_search(client):
    d = H(client, 'G-budget')
    body = d.say('lots that match my budget in Sfax')
    s = slots(body)
    d.check(s.get('governorate') == 'Sfax', 'guard: Sfax lost')
    d.check(s.get('total_budget_dt') is None, 'guard: invented a budget')
    d.check(not re.search(r'dollar|euro|devise|currency', prose(body), re.I), 'guard: spurious currency warning')
    d.check(body.get('action') != 'out_of_scope', 'guard: treated as off-topic')


def test_guard_square_foot_is_not_football(client):
    d = H(client, 'G-foot')
    body = d.say('1500 square foot')
    d.check(body.get('action') != 'out_of_scope', 'guard: "foot" read as football (off-topic)')
    d.check(not NOT_UNDERSTOOD.search(prose(body)) or slots(body).get('surface_m2') is not None
            or re.search(r'm²|m2|square met', prose(body), re.I),
            'guard: square-foot surface not understood at all')
    if slots(body).get('surface_m2') == 1500:
        warnings.warn(UserWarning('soft: 1500 ft² stored as 1500 m²\n' + d.transcript('soft ft2')))


@pytest.mark.parametrize('message', ['Gabès', 'Gabes', 'labes Gabès terrain', 'nheb terrain fi Gabes, labes'])
def test_guard_real_gabes_request_wins(client, message):
    d = H(client, 'G-gabes')
    body = d.say(message)
    d.check(slots(body).get('governorate') == 'Gabès', f'guard: Gabès request lost (gov={slots(body).get("governorate")!r})')
    d.check(body.get('action') != 'small_talk', 'guard: Gabès request answered as small talk only')


@pytest.mark.parametrize('message,expected', [('budget 200000 DT', 200000), ('عندي 300 ألف دينار', 300000),
                                              ('budget 150 000 dinars', 150000)])
def test_guard_dinar_budget_still_stored(client, message, expected):
    d = H(client, 'G-dt')
    body = d.say(message)
    d.check(slots(body).get('total_budget_dt') == expected,
            f'guard: DT budget not stored (got {slots(body).get("total_budget_dt")!r})')
    d.check(not re.search(r'devise|currency|convert', prose(body), re.I), 'guard: spurious currency warning on DT')


# ============================================================================ E: off-topic
OFF_TOPIC = [
    ("c'est quoi mon horoscope", 'fr'), ('mets-moi de la musique', 'fr'), ('traduis cette phrase en anglais', 'fr'),
    ('écris-moi un poème', 'fr'), ('حكيلي حكاية', 'ar'), ('write me a love poem', 'en'), ('شنوة برجي اليوم', 'ar'),
    ('a3tini nokta', 'tn'), ('nheb nesma3 ghneya', 'tn'), ('aide-moi à écrire mon CV', 'fr'),
    ("what's the weather in Tunis", 'en'),
]


def _oos(d, body, lang):
    reply = prose(body)
    d.check(not SAME_RESULT.search(reply), 'C: "same result" prefix on off-topic')
    d.check(not body.get('zones'), 'E: off-topic listed zones')
    d.check(body.get('action') != 'conversation_clarification' and not GENERIC_CLARIF.search(reply),
            f'E: off-topic got a generic clarification (action={body.get("action")!r})')
    d.check(not LOOP_TEXT.search(reply), 'E: off-topic answered with the project question')
    d.check(OOS_SCOPE.search(reply) and OOS_REFUSAL.search(reply), 'E: no polite AFI-only scope statement')
    d.check(lang_ok(reply, lang), f'H: off-topic reply not in user language {lang!r}')


@pytest.mark.parametrize('message,lang', OFF_TOPIC)
def test_E_off_topic_holdout(client, message, lang):
    d = H(client, 'E')
    body = d.say(message)
    _oos(d, body, lang)
    d.check(slots(body).get('governorate') is None, 'E: off-topic set a governorate slot')


@pytest.mark.parametrize('remark,lang', [('a3tini nokta', 'tn'), ('écris-moi un poème', 'fr')])
def test_E_off_topic_mid_search_then_continue(client, remark, lang):
    d = H(client, 'E-mid')
    first = d.say('nheb ardh fi Bizerte lel textile')
    before = {k: slots(first).get(k) for k in ('sector', 'governorate')}
    body = d.say(remark)
    _oos(d, body, lang)
    d.check({k: slots(body).get(k) for k in before} == before, 'E: off-topic overwrote slots')
    nxt = d.say('2000 m²')
    s = slots(nxt)
    d.check(s.get('surface_m2') == 2000 and s.get('governorate') == before['governorate'],
            'E: search did not resume after the off-topic remark')
    assert_no_repeat(d.replies(), d)


# ============================================================================ F: currencies
CURRENCIES = [('$5000', None), ('5k€', None), ('10 000 USD', None), ('عشرة آلاف دولار', 'ar'),
              ('20 mille euros', 'fr'), ('عندي 7000 يورو', 'ar'), ('budget: 3000 GBP', None),
              ('3andi 5000 dollars', 'tn')]


def _cur(d, body, before=None):
    reply = prose(body)
    d.check(slots(body).get('total_budget_dt') == before,
            f'F: foreign budget stored as DT ({slots(body).get("total_budget_dt")!r})')
    d.check(CURRENCY.search(reply), 'F: currency not acknowledged')
    d.check(DINAR.search(reply), 'F: dinars (DT) not mentioned')
    d.check(not FX_RATE.search(reply) and not DT_AMOUNT.search(reply), 'F: invented conversion / DT amount')
    d.check(not SAME_RESULT.search(reply), 'C: "same result" prefix on currency reply')


@pytest.mark.parametrize('message,lang', CURRENCIES)
def test_F_currency_holdout(client, message, lang):
    d = H(client, 'F')
    body = d.say(message)
    _cur(d, body)
    if lang:
        d.check(lang_ok(prose(body), lang), f'H: currency reply not in user language {lang!r}')


def test_F_currency_holdout_mid_search(client):
    d = H(client, 'F-mid')
    first = d.say('je cherche un terrain à Sousse pour du textile')
    body = d.say('mon budget: 15000€')
    _cur(d, body, slots(first).get('total_budget_dt'))
    d.check(slots(body).get('governorate') == slots(first).get('governorate'), 'F: currency turn lost governorate')


# ============================================================================ G: combined
@pytest.mark.parametrize('message', ['salem, 3andi 5000 euro w nheb n7el snack resto',
                                     "bonjour, j'ai 20000 $ pour un cafe-restaurant"])
def test_G_combined_holdout(client, message):
    d = H(client, 'G')
    body = d.say(message)
    _resto(d, body, message)
    d.check(slots(body).get('total_budget_dt') is None, 'F/G: foreign budget stored as DT')
    reply = prose(body)
    if not (CURRENCY.search(reply) and DINAR.search(reply)):
        warnings.warn(UserWarning('soft G: currency not addressed\n' + d.transcript('soft G')))


# ============================================================================ H: replay
def test_H_holdout_replay(client):
    d = H(client, 'H')
    fails = []

    def run(i, msg, checker):
        body = d.say(msg)
        try:
            checker(d, body)
        except AssertionError as exc:
            fails.append(f'turn {i} ({msg!r}): {str(exc).splitlines()[0]}')
        return body

    run(1, 'lkjlkj', _gib)
    run(2, "c'est qui toi", lambda dd, b: _identity(dd, b, 'fr'))
    run(3, 'snack resto', lambda dd, b: _resto(dd, b, 'snack resto'))
    run(4, 'cafe-restaurant', lambda dd, b: _resto(dd, b, 'cafe-restaurant'))
    run(5, 'aslema', lambda dd, b: None)
    run(6, 'wach esmek', lambda dd, b: _identity(dd, b, 'tn'))
    run(7, 'écris-moi un poème', lambda dd, b: _oos(dd, b, 'fr'))
    b8 = run(8, 'Gabès', lambda dd, b: None)
    if slots(b8).get('governorate') != 'Gabès':
        fails.append('turn 8 (Gabès): real Gabès request lost')
    r = d.replies()
    fails += [f'turn {i + 1}: identical to previous reply' for i in range(1, len(r)) if r[i] == r[i - 1]]
    assert not fails, d.transcript('Holdout replay failures:\n  ' + '\n  '.join(fails))
