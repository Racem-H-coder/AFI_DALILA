"""Round-3 HOLDOUT: advice requests at the location step ("choose for me").

Product-owner bug: "nheb ardh" -> "bch na3mel machrou3 khyata" -> (location question)
-> "i9tarih" re-asked the location question instead of advising.
Rule under test: once the activity is known, an advice request at the location step
yields action == 'project_recommendation' with zones from >= 2 governorates, in the
user's language/script, without repeating the location question. Phrasings below
were NOT seen by the fixer. Guards check that similar-looking words keep normal behaviour.
"""
from __future__ import annotations

import re
import warnings

import pytest

from backend.tests.test_sales_discovery_analytics import client  # noqa: F401  (fixture)
from backend.tests.test_conversation_scope_qa import Dialogue, assert_no_repeat, prose, slots, lang_ok
from backend.services.discovery import _COPY

LOCATION_QS = [rows[1] for lang, rows in _COPY.items() if lang in ('en', 'fr', 'ar', 'tn', 'tn-ar')]
ACTIVITY_HINT = re.compile(r'activit|nachat|nachatek|نشاط|machrou3|مشروع|project|projet|produire|produce|business|'
                           r'ta3mel|tsanna3|تعمل|تصنع|ستنتج|secteur|sector|9otta3|قطاع', re.I)

FLOWS = {
    'tn': ('nheb ardh', 'bch na3mel machrou3 khyata'),
    'tn-ar': ('نحب أرض', 'باش نعمل مشروع خياطة'),
    'ar': ('أبحث عن أرض صناعية', 'مشروعي في الخياطة والنسيج'),
    'fr': ('je cherche un terrain', 'un atelier de couture'),
    'en': ('I need land', 'a sewing workshop for garments'),
}
SCRIPT_LANG = {'tn': 'tn', 'tn-ar': 'ar', 'ar': 'ar', 'fr': 'fr', 'en': 'en'}


def govs(body):
    return {z.get('governorate_fr') for z in body.get('zones') or [] if z.get('governorate_fr')}


def repeats_location_q(body):
    reply = prose(body)
    return any(q in reply for q in LOCATION_QS)


def is_multi_gov_advice(body):
    return body.get('action') == 'project_recommendation' and len(govs(body)) >= 2


class A(Dialogue):
    def __init__(self, client, label):
        super().__init__(client, f'advice-{label}')


def at_location_step(client, flow, label):
    d = A(client, label)
    opener, activity = FLOWS[flow]
    d.say(opener)
    body = d.say(activity)
    d.check(body.get('pending_question') == 'location',
            f'precondition: after the activity, Dalila should ask the location (flow {flow})')
    d.check(str(slots(body).get('sector') or '').lower() == 'textile', f'precondition: sector textile not set (flow {flow})')
    return d


# ============================================================================ advice at location step
ADVICE = [
    # Arabizi
    ('t9ta7li', 'tn'), ('9tarhli', 'tn'), ('na9tara7', 'tn'), ('ensa7ni', 'tn'), ('nsa7ni chnoua na3mel', 'tn'),
    ('ikhtar enti', 'tn'), ('chouf enti', 'tn'), ('chnoua t9oli enti', 'tn'), ('win t9oli', 'tn'),
    ('ech t9tara7?', 'tn'), ('chnoua ra2yek', 'tn'), ('a3tini ra2yek', 'tn'), ('nsa7ni win nemchi', 'tn'),
    ('win a7sen blasa?', 'tn'), ('9olli enti win', 'tn'),
    # Tunisian Arabic script
    ('شنوة تنصحني', 'tn-ar'), ('وين تنصحني', 'tn-ar'), ('إنت اختار', 'tn-ar'), ('شوف إنت', 'tn-ar'),
    ('وين تقلي', 'tn-ar'), ('شنوة رايك', 'tn-ar'),
    # MSA
    ('بماذا تنصحني', 'ar'), ('ما رأيك', 'ar'), ('اقترحي علي', 'ar'), ('أين تنصحني', 'ar'),
    ('اختر لي أنت', 'ar'), ('ما هي أفضل ولاية؟', 'ar'),
    # French
    ('tu me suggères quoi ?', 'fr'), ("qu'est-ce que tu proposes", 'fr'), ('aide-moi à choisir', 'fr'),
    ('je te fais confiance', 'fr'), ('tu as une idée ?', 'fr'), ("où me conseilles-tu d'aller ?", 'fr'),
    ('quelle région serait la meilleure ?', 'fr'), ('je ne sais pas, choisis', 'fr'), ('fais-moi une proposition', 'fr'),
    # English
    ('any suggestions?', 'en'), ('which one would you choose', 'en'), ('help me pick', 'en'), ('your call', 'en'),
    ('what would you suggest', 'en'), ('where should I go?', 'en'), ('I trust you', 'en'),
    ('whichever you think is best', 'en'),
]


@pytest.mark.parametrize('phrase,flow', ADVICE)
def test_advice_request_at_location_step(client, phrase, flow):
    d = at_location_step(client, flow, 'loc')
    body = d.say(phrase)
    d.check(body.get('action') == 'project_recommendation',
            f'advice "{phrase}" must give project_recommendation (got {body.get("action")!r})')
    d.check(len(govs(body)) >= 2, f'advice must span >= 2 governorates (got {sorted(govs(body))})')
    d.check(not repeats_location_q(body), 'advice request answered by repeating the location question')
    d.check(lang_ok(prose(body), SCRIPT_LANG[flow]), f'reply not in user language/script {flow!r}')
    assert_no_repeat(d.replies(), d)


def test_owner_flow_with_unseen_variant_then_second_variant(client):
    """Owner's exact flow, unseen advice verb, then a second unseen variant must not loop."""
    d = at_location_step(client, 'tn', 'owner')
    first = d.say('9tarhli')
    d.check(is_multi_gov_advice(first), 'owner flow: "9tarhli" did not advise')
    second = d.say('chouf enti')
    d.check(not repeats_location_q(second), 'owner flow: location question came back on the second advice turn')
    assert_no_repeat(d.replies(), d)


# ============================================================================ advice before any activity
@pytest.mark.parametrize('phrase,lang', [
    ('9tarhli', 'tn'), ('chnoua t9oli enti', 'tn'), ('شنوة تنصحني', 'ar'), ('بماذا تنصحني', 'ar'),
    ('tu me suggères quoi ?', 'fr'), ('any suggestions?', 'en'),
])
def test_advice_before_activity_asks_for_activity(client, phrase, lang):
    d = A(client, 'noact')
    body = d.say(phrase)
    d.check(not body.get('zones'), 'advice before any activity must never list zones')
    d.check(body.get('action') != 'project_recommendation', 'advice before activity gave a recommendation')
    d.check(body.get('pending_question') == 'project' or ACTIVITY_HINT.search(prose(body)),
            'reply does not explain that the activity is needed')
    d.check(lang_ok(prose(body), lang), f'reply not in user language {lang!r}')


def test_advice_after_bare_land_before_activity(client):
    d = A(client, 'noact2')
    d.say('nheb ardh')
    body = d.say('ikhtar enti')
    d.check(not body.get('zones'), 'advice before activity (after bare land) listed zones')
    d.check(body.get('pending_question') == 'project' or ACTIVITY_HINT.search(prose(body)),
            'reply does not ask for the activity')
    assert_no_repeat(d.replies(), d)


# ============================================================================ guards
def test_guard_n9tari_is_rent_not_advice_fresh(client):
    d = A(client, 'g-rent')
    body = d.say('nheb n9tari ardh f Sfax')
    d.check(slots(body).get('governorate') == 'Sfax', 'guard: "n9tari" (rent) lost the Sfax location')
    d.check(govs(body) <= {'Sfax'}, f'guard: "n9tari" treated as advice, zones from {sorted(govs(body))}')


@pytest.mark.parametrize('phrase,allowed_govs', [
    ('nheb n9tari ardh f Sfax', {'Sfax'}),
    ('je cherche un terrain à Sousse', {'Sousse'}),
    ('the zone is my choice: Bizerte', {'Bizerte'}),
    # Known data gap: Ras Jebel is a delegation (town) of Bizerte; afi.db only knows governorates and AFI zones.
    pytest.param('Ras Jebel', {'Bizerte'}, marks=pytest.mark.xfail(reason='town -> governorate mapping not in afi.db', strict=False)),
    ('le Sahel', {'Sousse', 'Monastir', 'Mahdia'}),
])
def test_guard_location_answers_not_advice(client, phrase, allowed_govs):
    d = at_location_step(client, 'tn' if phrase.startswith('nheb') else 'fr', 'g-loc')
    body = d.say(phrase)
    got = govs(body)
    d.check(got and got <= allowed_govs,
            f'guard: "{phrase}" must search only {sorted(allowed_govs)}, got zones from {sorted(got)} '
            f'(gov slot={slots(body).get("governorate")!r})')


@pytest.mark.parametrize('phrase,flow', [('khater', 'tn'), ('choix du lot 12', 'fr')])
def test_guard_non_advice_words_do_not_trigger_advice(client, phrase, flow):
    d = at_location_step(client, flow, 'g-word')
    body = d.say(phrase)
    d.check(not is_multi_gov_advice(body),
            f'guard: "{phrase}" triggered a multi-governorate advice ({sorted(govs(body))})')


def test_guard_nsa7_3lik_soft(client):
    """'nsa7 3lik' is ambiguous; report what happens without asserting."""
    d = at_location_step(client, 'tn', 'g-nsa7')
    body = d.say('nsa7 3lik')
    warnings.warn(UserWarning(f'soft nsa7 3lik: action={body.get("action")!r} govs={sorted(govs(body))}\n'
                              + d.transcript('soft nsa7 3lik')))
