"""Procedure intent, verified context references and requested presentation.

This layer does not choose land, change requirements or decide legal eligibility.
Acquisition summaries use the same official AFI service facts as the full reply.
"""
from __future__ import annotations

import re
import unicodedata


def normalize(text: str) -> str:
    text = unicodedata.normalize('NFKD', text or '').casefold()
    text = ''.join(char for char in text if not unicodedata.combining(char))
    return text.translate(str.maketrans('أإآىة','ااايه'))


_ACQUISITION = re.compile(r'\b(?:acquisition|acquerir|acheter|achat|buy|buying|purchase|purchasing)\b|اقتناء|شراء|نشري',re.I)
_PROCEDURE = re.compile(r'\b(?:etapes?|procedures?|demarches?|formalites|documents?|dossiers?|comment|explique\w*|steps?|process|how|explain)\b|مراحل|اجراء|وثائق|كيف|لخص',re.I)
_LAND = re.compile(r'\b(?:terrain|terrains|land|plot|plots|lot|lots|afi)\b|ارض|مقسم|الوكاله',re.I)
_NEXT = re.compile(r'\b(?:prochaines?\s+etapes?|next\s+steps?|ce\s+meme\s+marche|same\s+(?:process|procedure|contract))\b|المراحل\s+القادمه|الخطوات\s+التاليه',re.I)
_PRESENTATION = re.compile(r'\b(?:tableau|table|resume\w*|resumer|recap\w*|synthese|summari[sz]\w*|brief|short|concise)\b|جدول|لخص|ملخص|اختصر',re.I)


def presentation(text: str) -> str | None:
    text = normalize(text)
    if re.search(r'\b(?:tableau|table)\b|جدول', text):
        return 'table'
    if _PRESENTATION.search(text):
        return 'summary'
    return None


def acquisition_request(text: str, profile: dict) -> tuple[bool, bool]:
    """Return (verified-topic procedure request, unresolved reference)."""
    text = normalize(text)
    explicit = bool(_ACQUISITION.search(text) and _LAND.search(text)
                    and (_PROCEDURE.search(text) or _PRESENTATION.search(text)))
    reference = bool(_NEXT.search(text) or (_PRESENTATION.search(text) and _PROCEDURE.search(text)))
    prior = profile.get('last_service_key') == 'acquisition'
    return explicit or (prior and reference), bool(reference and not explicit and not prior)


def reference_question(lang: str, script: str) -> str:
    if script == 'arabic':
        return 'تقصد إجراءات اقتناء أرض AFI ولا ملف أو سوق آخر؟ وضّحلي المرجع باش نعطيك المراحل الصحيحة.'
    if lang == 'tn':
        return "Ta9sed dossier chira ardh AFI walla marche e5er? 9olli 3la chnoua ta7ki bech na3tik el mara7el s7a7."
    if lang == 'en':
        return 'Do you mean an AFI land-acquisition file or another procedure or contract? Please identify it so I can give the right next steps.'
    return "Parlez-vous du dossier d'acquisition d'un terrain AFI ou d'un autre marché ou processus ? Précisez lequel pour que je vous donne les bonnes étapes."


_VIEWS = {
    'fr': {
        'title': "Résumé des étapes d'acquisition d'un terrain AFI",
        'headers': ('Étape','À préparer ou vérifier'),
        'rows': (
            ('Besoin et projet','Demande et rapport justifiant la surface.'),
            ('Étude et déclaration','Étude technico-économique et déclaration d’investissement auprès de l’organisme compétent (APII/APIA/TIA).'),
            ('Dossier et environnement','Pièces juridiques, identité et validation environnementale ANPE.'),
            ('Attribution et règlement','Attendre la notification officielle AFI puis respecter le délai applicable à la zone.'),
        ),
        'standard': 'Zone littorale/standard : paiement dans les 30 jours après notification, hors instruction.',
        'regional': 'Zone de développement régional : 4 mois après la lettre d’affectation pour compléter le dossier et finaliser l’acquisition.',
        'source':'Source officielle',
    },
    'en': {
        'title':'AFI land-acquisition steps',
        'headers':('Step','Prepare or verify'),
        'rows':(
            ('Project and area','Application and report justifying the requested area.'),
            ('Study and declaration','Techno-economic study and investment declaration to the competent body (APII/APIA/TIA).'),
            ('File and environment','Legal documents, ID and ANPE environmental validation.'),
            ('Allocation and payment','Wait for official AFI notification and follow the deadline applicable to the zone.'),
        ),
        'standard':'Coastal/standard zone: payment within 30 days after notification; review time is separate.',
        'regional':'Regional development zone: 4 months after the allocation letter to complete the file and acquisition.',
        'source':'Official source',
    },
    'ar': {
        'title':'ملخص مراحل اقتناء أرض AFI',
        'headers':('المرحلة','ما يجب تحضيره أو التثبت منه'),
        'rows':(
            ('المشروع والمساحة','مطلب وتقرير يبرر المساحة المطلوبة.'),
            ('الدراسة والتصريح','دراسة فنية واقتصادية وتصريح بالاستثمار لدى الهيكل المختص (APII/APIA/TIA).'),
            ('الملف والبيئة','الوثائق القانونية والهوية والموافقة البيئية ANPE.'),
            ('الإسناد والدفع','انتظار الإشعار الرسمي من AFI واحترام أجل المنطقة المعنية.'),
        ),
        'standard':'المنطقة الساحلية/العادية: الخلاص خلال 30 يوماً بعد الإشعار، دون مدة دراسة الملف.',
        'regional':'منطقة التنمية الجهوية: 4 أشهر بعد رسالة التخصيص لاستكمال الملف وإتمام الاقتناء.',
        'source':'المصدر الرسمي',
    },
    'tn': {
        'title':"Mara7el chira ardh AFI bel mokhta9er",
        'headers':('Mar7la','Chnoua t7adhdher walla tetthabet'),
        'rows':(
            ('El machrou3 w el misa7a','Talab w rapport yfassar el misa7a elli 7achtek biha.'),
            ('Etude w declaration','Etude technico-economique w declaration investissement 3and el haykel el mokhtass (APII/APIA/TIA).'),
            ('El dossier w el bi2a','Awra9 9anouniya, carte identite w validation ANPE.'),
            ('El attribution w el khlas',"Testanna ech3ar rasmi mel AFI w tetba3 ajal el zone."),
        ),
        'standard':'Zone littorale/standard: khlas fi 30 nhar ba3d ech3ar, men ghir wa9t etude el dossier.',
        'regional':'Zone tanmiya jihawiya: 4 chhour ba3d lettre affectation bech tkammel el dossier w el chira.',
        'source':'Source officielle',
    },
}


def render_acquisition_view(service: dict, lang: str, script: str, mode: str, deadline_note: str | None) -> str:
    """Render a compact view only after the acquisition service was verified."""
    if not service.get('matched') or service.get('service_code') != 'acquisition':
        raise ValueError('A verified acquisition service is required')
    view = _VIEWS['ar' if script == 'arabic' else lang if lang in _VIEWS else 'en']
    lines = [view['title']]
    if mode == 'table':
        lines += ['| ' + ' | '.join(view['headers']) + ' |', '| --- | --- |']
        lines += ['| ' + ' | '.join(row) + ' |' for row in view['rows']]
    else:
        lines += [f'{index}. {label} : {detail}' for index,(label,detail) in enumerate(view['rows'],1)]
    lines.append(view['regional'] if deadline_note == 'REGIONAL_DEADLINE' else view['standard'])
    lines.append(f"{view['source']} : {service['source_url']}")
    return '\n'.join(lines)
