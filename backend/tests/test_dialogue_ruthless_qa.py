"""Ruthless multi-turn dialogue QA for Dalila's discovery flow.

Every turn runs against the disposable DB/ontology fixture from
test_sales_discovery_analytics (tmp copy, no LLM, cleared session store).
On failure, assertion messages carry the full turn transcript.
"""
from __future__ import annotations

import itertools
import re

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
        self.sid = f'ruthless-{label}-{next(_SID)}'
        self.turns = []  # (user, body)

    def say(self, message):
        response = self.client.post('/carte/chatbot', json={
            'message': message, 'lang': 'auto',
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
            slots = (body.get('session_state') or {}).get('confirmed_slots') or {}
            prof = (body.get('session_state') or {}).get('investor_profile') or {}
            zones = [(z.get('zone_name_fr'), z.get('governorate_fr'), z.get('prix_m2_dt')) for z in body.get('zones') or []]
            lines.append(f'[{i}] USER: {user!r}')
            lines.append(f'    BOT : {prose(body)[:200]!r}')
            lines.append(f'    action={body.get("action")!r} pending={body.get("pending_question")!r} '
                         f'gov={slots.get("governorate")!r} sector={slots.get("sector")!r} '
                         f'surface={slots.get("surface_m2")!r} budget={slots.get("total_budget_dt")!r} '
                         f'open_regions={prof.get("open_regions")!r}')
            if zones:
                lines.append(f'    zones={zones[:6]}{" ..." if len(zones) > 6 else ""}')
        return '\n'.join(lines)

    def check(self, cond, why):
        assert cond, self.transcript(why)


def assert_no_repeat(replies, dialogue=None):
    """Spec 6: never two consecutive byte-identical bot replies."""
    for i in range(1, len(replies)):
        if replies[i] and replies[i] == replies[i - 1]:
            msg = f'Consecutive identical bot replies at turns {i} and {i + 1}'
            raise AssertionError(dialogue.transcript(msg) if dialogue else msg)


def question_count(body):
    return len(re.findall(r'[?؟]', prose(body)))


def slots(body):
    return body['session_state']['confirmed_slots']


def profile(body):
    return body['session_state'].get('investor_profile') or {}


def script_of(text):
    a, l = len(ARABIC.findall(text)), len(LATIN.findall(text))
    if a + l == 0:
        return 'none'
    return 'arabic' if a > l else 'latin'


# --------------------------------------------------------------------------- variants
BARE_LAND = [
    'nheb 9at3et ardh', 'n7eb ardh', 'nheb terrain', 'n7eb 9a3a sina3iya', 'nheb ardh sina3iya',
    'نحب قطعة أرض', 'نحب أرض صناعية', 'Je cherche un terrain', 'je veux un terrain industriel',
    'I need industrial land', 'looking for a plot',
]
SEWING = ['khyata', '5yata', 'khiyata', '5iyata', 'khaiyata', '5ayata', 'couture', 'textile',
          'خياطة', 'نسيج', 'sewing', 'garments']
NO_PREF = ['la', 'no', 'non', 'lé', 'لا', 'ma 3andich', 'ma 3andich blasa', 'ma 3andich préférence',
           'kif kif', 'win ma ykoun', 'n9tara7li enti', '9tara7li', 'a3tini nasi7a', 'conseille-moi',
           'peu importe', 'anywhere', 'you choose', 'suggest', 'ما عنديش', 'اقترح عليا']
CHEAPER = ['nheb haja ma ar5es', 'nheb haja ar5es fl soum', 'nheb haja arkhes', 'a5ess',
           'I want something cheaper', 'moins cher', 'أرخص']
FULL_EN = 'I need 2000 m² in Bizerte for textiles.'

PRICE_ORDER = re.compile(
    r'cheap|lowest|lower.{0,20}price|price.{0,25}(?:order|ascend|low)|sorted|ranked|'
    r'moins cher|prix.{0,25}(?:bas|croissant|ordre)|class[ée]|tri[ée]|'
    r'ar[k5]h?e?s|ar5es|a5ess|soum|'
    r'أرخص|ارخص|الأرخص|السوم|السعر|الثمن|ترتيب', re.I)
GOV_NAMES = {'Bizerte': re.compile(r'bizert|بنزرت', re.I),
             'Sfax': re.compile(r'sfax|صفاقس', re.I),
             'Sousse': re.compile(r'sousse|سوسة', re.I)}
REASON = re.compile(r'because|since|suited|adapt|recommand|conseil|car |parce|grâce|proche|port|'
                    r'proximit|main.d.?oeuvre|main-d|textile|خاطر|لأن|مناسب|ننصح|نقترح|'
                    r'khater|5ater|mnaseb|recommend|suggest|n9tara7|nansa7|ideal|idéal|access|accès', re.I)
LOCATION_Q = re.compile(r'gouvernorat|governorate|r[ée]gion|zone|wl?aya|ولاية|منطقة|blasa|win|where|où|وين|بلاصة', re.I)


def _project_turn(d, opener):
    body = d.say(opener)
    d.check(body.get('pending_question') == 'project', f'bare land "{opener}" must ask the PROJECT first')
    return body


# --------------------------------------------------------------------------- spec 1
@pytest.mark.parametrize('message', BARE_LAND)
def test_spec1_bare_land_asks_project_first(client, message):
    d = Dialogue(client, 's1')
    body = d.say(message)
    d.check(body.get('pending_question') == 'project', 'Expected pending_question=="project"')
    d.check(not body.get('zones') and not body.get('lots'), 'No zones/lots may be listed before discovery')
    s = slots(body)
    d.check(s.get('governorate') is None and s.get('sector') is None, 'No slot may be invented')
    d.check(question_count(body) == 1, f'Exactly one question mark expected, got {question_count(body)}')


# --------------------------------------------------------------------------- spec 2
@pytest.mark.parametrize('activity', SEWING)
@pytest.mark.parametrize('opener', ['nheb 9at3et ardh', 'Je cherche un terrain', 'I need industrial land'])
def test_spec2_sector_answer_then_location_question(client, opener, activity):
    d = Dialogue(client, 's2')
    _project_turn(d, opener)
    body = d.say(activity)
    d.check(slots(body).get('sector') == 'textile', f'"{activity}" must map sector=textile')
    d.check(body.get('pending_question') == 'location', 'After the project, ask preferred location or advice')
    d.check(not body.get('zones'), 'No zones yet at the location question')
    d.check(question_count(body) == 1, f'Exactly one question mark expected, got {question_count(body)}')
    assert_no_repeat(d.replies(), d)


# --------------------------------------------------------------------------- spec 3
@pytest.mark.parametrize('answer', NO_PREF)
def test_spec3_no_preference_gets_advice(client, answer):
    d = Dialogue(client, 's3')
    _project_turn(d, 'nheb 9at3et ardh')
    loc = d.say('khiyata')
    d.check(loc.get('pending_question') == 'location', 'Precondition: location question pending')
    body = d.say(answer)
    d.check(profile(body).get('open_regions') is True, f'"{answer}" must set open_regions=True')
    d.check(slots(body).get('sector') == 'textile', 'Sector must be kept')
    d.check(slots(body).get('governorate') is None, 'No governorate may be invented')
    d.check(body.get('pending_question') != 'location', 'Location must never be re-asked after "no preference"')
    d.check(prose(body) != prose(loc), 'Reply identical to the location question')
    zones = body.get('zones') or []
    d.check(len(zones) >= 1, 'No-preference answer must be met with ADVICE: recommended zones (got none)')
    d.check(REASON.search(prose(body)) is not None, 'Advice must carry a reason, not a raw list')
    assert_no_repeat(d.replies(), d)


def test_spec3_advice_spans_regions(client):
    d = Dialogue(client, 's3-regions')
    _project_turn(d, 'nheb 9at3et ardh')
    d.say('khiyata')
    body = d.say('a3tini nasi7a')
    govs = {z.get('governorate_fr') for z in body.get('zones') or []}
    d.check(len(govs) >= 2, f'Advice across regions expected; governorates shown: {govs}')


# --------------------------------------------------------------------------- spec 4
@pytest.mark.parametrize('place,gov', [('bizerte', 'Bizerte'), ('f Sfax', 'Sfax'), ('سوسة', 'Sousse')])
def test_spec4_location_answer_filters_governorate(client, place, gov):
    d = Dialogue(client, 's4')
    _project_turn(d, 'nheb 9at3et ardh')
    d.say('khiyata')
    body = d.say(place)
    d.check(slots(body).get('governorate') == gov, f'Expected governorate {gov}')
    d.check(slots(body).get('sector') == 'textile', 'Sector kept')
    zones = body.get('zones') or []
    d.check(all(z.get('governorate_fr') == gov for z in zones), f'All zones must be in {gov}')
    d.check(body.get('pending_question') != 'location', 'Location must not be re-asked')
    assert_no_repeat(d.replies(), d)


# --------------------------------------------------------------------------- spec 5
@pytest.mark.parametrize('opener', ['nheb 9at3et ardh', 'Je cherche un terrain', 'I need industrial land', 'نحب قطعة أرض'])
def test_spec5_out_of_order_governorate_is_acknowledged(client, opener):
    d = Dialogue(client, 's5-gov')
    first = _project_turn(d, opener)
    body = d.say('bizerte')
    d.check(slots(body).get('governorate') == 'Bizerte', 'Out-of-order governorate must be captured')
    d.check(body.get('pending_question') == 'project', 'Project still unknown: Dalila should still ask it')
    d.check(prose(body) != prose(first), 'Reply byte-identical to previous: place not acknowledged')
    d.check(GOV_NAMES['Bizerte'].search(prose(body)) is not None, 'Reply should acknowledge Bizerte by name')
    # then answering the project should move on with the place already known
    nxt = d.say('khyata')
    d.check(slots(nxt).get('sector') == 'textile' and slots(nxt).get('governorate') == 'Bizerte', 'Both slots kept')
    d.check(nxt.get('pending_question') != 'location', 'Location already given; must not be asked again')
    d.check(all(z.get('governorate_fr') == 'Bizerte' for z in nxt.get('zones') or []), 'Zones must stay in Bizerte')
    assert_no_repeat(d.replies(), d)


@pytest.mark.parametrize('generic', ['nheb na3mel projet', "j'ai un projet", 'I have a project', 'عندي مشروع'])
@pytest.mark.parametrize('opener', ['nheb 9at3et ardh', 'Je cherche un terrain'])
def test_spec5_generic_project_answer_rephrases(client, opener, generic):
    d = Dialogue(client, 's5-gen')
    _project_turn(d, opener)
    body = d.say(generic)
    d.check(body.get('pending_question') == 'project', 'Activity still unknown')
    assert_no_repeat(d.replies(), d)
    again = d.say(generic)
    assert_no_repeat(d.replies(), d)
    d.check(again.get('pending_question') == 'project', 'Activity still unknown')


def test_spec5_generic_opener_twice_never_repeats(client):
    d = Dialogue(client, 's5-twice')
    for m in ['nheb na3mel projet', 'nheb na3mel projet', 'nheb na3mel projet']:
        d.say(m)
    assert_no_repeat(d.replies(), d)


# --------------------------------------------------------------------------- spec 7 / 8
CONTEXTS = {
    'darja-3turns': ['nheb 9at3et ardh', 'khiyata', 'bizerte'],
    'english-full': [FULL_EN],
}


def _build_context(d, key):
    body = None
    for m in CONTEXTS[key]:
        body = d.say(m)
    s = slots(body)
    d.check(s.get('governorate') == 'Bizerte' and s.get('sector') == 'textile', 'Precondition: Bizerte+textile')
    return body


SOFT_NOTES = []


@pytest.mark.parametrize('utterance', CHEAPER)
@pytest.mark.parametrize('ctx', list(CONTEXTS))
def test_spec7_cheaper_keeps_context_and_explains(client, ctx, utterance):
    d = Dialogue(client, f's7-{ctx}')
    known = _build_context(d, ctx)
    before = slots(known)
    body = d.say(utterance)
    after = slots(body)
    for key in ('governorate', 'sector', 'surface_m2', 'total_budget_dt'):
        d.check(after.get(key) == before.get(key), f'Slot {key} changed: {before.get(key)!r} -> {after.get(key)!r}')
    d.check(body.get('action') not in ('conversation_clarification', 'knowledge'),
            f'"{utterance}" treated as clarification/knowledge')
    zones = body.get('zones') or []
    d.check(all(z.get('governorate_fr') == 'Bizerte' for z in zones), 'Cheaper must stay inside Bizerte')
    text = prose(body)
    d.check(PRICE_ORDER.search(text) is not None, 'Prose must say it ranks by cheaper price')
    d.check(GOV_NAMES['Bizerte'].search(text) is not None, 'Prose must name the current governorate (Bizerte)')
    prev = [z.get('zone_name_fr') for z in known.get('zones') or []]
    cur = [z.get('zone_name_fr') for z in zones]
    if prev and cur and set(cur) <= set(prev):
        if not re.search(r'already|déjà|deja|déja|9bal|deja|elli werrit|متاع قبل|سبق|wider|élargir|elargir|other region|'
                         r'autres? r[ée]gions?|blays o5rin|ولايات أخرى|wasa3|nwasa3', text, re.I):
            SOFT_NOTES.append(f'[soft spec7] {ctx}/{utterance!r}: cheapest already shown but no "already shown/widen" wording')
    assert_no_repeat(d.replies(), d)


def test_spec7_cheaper_zones_sorted_by_price(client):
    d = Dialogue(client, 's7-sorted')
    _build_context(d, 'darja-3turns')
    body = d.say('nheb haja ar5es')
    prices = [z.get('prix_m2_dt') for z in body.get('zones') or [] if z.get('prix_m2_dt') is not None]
    d.check(prices == sorted(prices), f'Cheaper zones must be in ascending price order: {prices}')


@pytest.mark.parametrize('widen', ['win ma ykoun f tounes', 'anywhere in Tunisia'])
@pytest.mark.parametrize('ctx', list(CONTEXTS))
def test_spec8_explicit_widening_after_cheaper(client, ctx, widen):
    d = Dialogue(client, f's8-{ctx}')
    _build_context(d, ctx)
    d.say('nheb haja ar5es')
    body = d.say(widen)
    d.check(slots(body).get('sector') == 'textile', 'Sector must be kept when widening')
    d.check(slots(body).get('governorate') is None, 'Governorate must be released on explicit widening')
    d.check(profile(body).get('open_regions') is True, 'open_regions must be True after widening')
    zones = body.get('zones') or []
    d.check(len(zones) >= 1, 'Widening should show zones')
    d.check(any(z.get('governorate_fr') != 'Bizerte' for z in zones), 'Widened results should leave Bizerte')
    assert_no_repeat(d.replies(), d)


# --------------------------------------------------------------------------- spec 9
@pytest.mark.parametrize('turns,expected', [
    (['nheb 9at3et ardh'], 'latin'),
    (['nheb 9at3et ardh', 'khiyata'], 'latin'),
    (['nheb 9at3et ardh', 'khiyata', 'la'], 'latin'),
    (['nheb 9at3et ardh', 'khiyata', 'bizerte', 'nheb haja ar5es'], 'latin'),
    (['نحب قطعة أرض'], 'arabic'),
    (['نحب قطعة أرض', 'خياطة'], 'arabic'),
    (['نحب قطعة أرض', 'خياطة', 'ما عنديش'], 'arabic'),
    (['نحب قطعة أرض', 'خياطة', 'سوسة', 'أرخص'], 'arabic'),
    (['Je cherche un terrain'], 'french'),
    (['Je cherche un terrain', 'couture'], 'french'),
    (['Je cherche un terrain', 'couture', 'conseille-moi'], 'french'),
    (['Je cherche un terrain', 'couture', 'Bizerte', 'moins cher'], 'french'),
], ids=lambda v: '|'.join(v) if isinstance(v, list) else v)
def test_spec9_language_consistency(client, turns, expected):
    d = Dialogue(client, 's9')
    for m in turns:
        d.say(m)
    for i, (user, body) in enumerate(d.turns, 1):
        text = prose(body)
        sc = script_of(text)
        if expected == 'arabic':
            d.check(sc == 'arabic', f'turn {i}: Arabic-script user got {sc} reply')
        elif expected == 'latin':
            d.check(sc == 'latin', f'turn {i}: Arabizi user got {sc} reply')
        else:
            d.check(sc == 'latin', f'turn {i}: French user got {sc} reply')
            d.check(re.search(r'\b(?:vous|votre|quel|quelle|est|les|des|pour|une?|je|avez)\b', text, re.I) is not None,
                    f'turn {i}: French user reply does not look French')
            d.check(not re.search(r'\b(?:the|your|which|what|would you)\b', text, re.I),
                    f'turn {i}: French user got English words')
    assert_no_repeat(d.replies(), d)


# --------------------------------------------------------------------------- spec 6 generic long scenarios
LONG = [
    ['nheb 9at3et ardh', 'bizerte', 'nheb na3mel projet', 'khyata', 'nheb haja ar5es', 'nheb haja ar5es',
     'win ma ykoun f tounes', 'a5ess'],
    ['Je cherche un terrain', 'je ne sais pas', 'couture', 'peu importe', 'moins cher', 'moins cher'],
    ['I need industrial land', 'I have a project', 'garments', 'you choose', 'I want something cheaper',
     'I want something cheaper', 'anywhere in Tunisia'],
    ['نحب أرض صناعية', 'عندي مشروع', 'نسيج', 'اقترح عليا', 'أرخص', 'أرخص'],
    ['n7eb ardh', 'la', 'la', '5yata', 'la', 'kif kif'],
]


@pytest.mark.parametrize('script', LONG, ids=lambda s: s[0])
def test_spec6_never_two_identical_replies(client, script):
    d = Dialogue(client, 's6')
    for m in script:
        d.say(m)
        assert_no_repeat(d.replies(), d)


def test_zz_soft_notes_report():
    """Not a failure: surfaces soft spec-7 notes in -rA output."""
    for note in SOFT_NOTES:
        print(note)


# ---------------------------------------------------------------------------
# Widen offer after "cheaper": a yes widens nationwide (never the generic docs follow-up);
# "stay" keeps the region. Regression from the live UI run.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('yes', ['ey', 'behi', 'oui', 'yes', 'Win ma ykoun f tounes, el ar5es'])
def test_widen_offer_yes_searches_cheapest_nationwide(client, yes):
    d = Dialogue(client, 'widen-yes')
    _project_turn(d, 'nheb 9at3et ardh')
    d.say('bizerte')
    d.say('khyata')
    offer = d.say('nheb haja ar5es fl soum')
    d.check(offer.get('pending_question') == 'widen', 'Cheaper on already-shown zones must offer to widen')
    body = d.say(yes)
    zones = body.get('zones') or []
    govs = {z.get('governorate_fr') for z in zones}
    prices = [z['prix_m2_dt'] for z in zones if (z.get('prix_m2_dt') or 0) > 0]
    d.check(body.get('action') == 'lot_search', f'"{yes}" must run the nationwide search, got {body.get("action")}')
    d.check(len(govs - {'Bizerte'}) >= 1, f'Widened search must leave Bizerte: {govs}')
    d.check(prices == sorted(prices), f'Nationwide results must be cheapest first: {prices}')
    d.check(slots(body).get('sector') == 'textile', 'Sector must be kept after widening')
    assert_no_repeat(d.replies(), d)


def test_widen_offer_stay_keeps_region(client):
    d = Dialogue(client, 'widen-stay')
    _project_turn(d, 'nheb 9at3et ardh')
    d.say('bizerte')
    d.say('khyata')
    d.say('nheb haja ar5es fl soum')
    body = d.say('Nab9a fi Bizerte')
    zones = body.get('zones') or []
    d.check(zones and all(z.get('governorate_fr') == 'Bizerte' for z in zones), 'Staying must keep Bizerte zones only')
    assert_no_repeat(d.replies(), d)
