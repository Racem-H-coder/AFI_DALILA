"""Explain imperfect inventory options without changing the user's requirements."""
from __future__ import annotations

import math
from typing import Any, Callable


def closest_local_options(search: Callable[..., dict], *, governorates: list[str], zone_name: str | None,
                          surface: float | None, budget: float | None, max_price: float | None,
                          near_commodity: str | None, dev_regional_only: bool, enchere_only: bool,
                          exclude_governorate: str | None, excluded_governorates: list[str],
                          limit: int = 2) -> list[dict[str, Any]]:
    """Keep geography and other hard filters; compare real parcel size and total cost.

    Candidates are advice only. They never populate matching zones/lots or confirm
    zoning compatibility. Unknown prices and tiny utility parcels cannot be
    presented as affordable industrial land.
    """
    options = []
    seen = set()
    for governorate in governorates or [None]:
        result = search(governorate=governorate, zone_name=zone_name, min_surface=100,
                        max_price_m2=max_price, near_commodity=near_commodity,
                        dev_regional_only=dev_regional_only, enchere_only=enchere_only,
                        exclude_governorate=exclude_governorate, limit=200)
        for zone in result.get('zones', []):
            if zone.get('governorate_fr') in excluded_governorates:
                continue
            try:
                rate = float(zone['prix_m2_dt'])
            except (TypeError, ValueError, KeyError):
                continue
            if not math.isfinite(rate) or rate <= 0:
                continue
            for lot in zone.get('matching_lots', []):
                area = float(lot.get('surface_m2') or 0)
                if not math.isfinite(area) or area < 100:
                    continue
                key = zone['code_zone'], str(lot['lot_num'])
                if key in seen:
                    continue
                seen.add(key)
                cost = round(area * rate, 2)
                gap = max(0, round(cost - budget, 2)) if budget is not None else None
                delta = round(area - surface, 1) if surface is not None else None
                relaxations = []
                if delta:
                    relaxations.append('surface')
                if gap:
                    relaxations.append('budget')
                options.append({'code_zone': zone['code_zone'], 'zone_name_fr': zone['zone_name_fr'],
                                'governorate_fr': zone['governorate_fr'], 'lot_num': lot['lot_num'],
                                'lot_status': lot['lot_status'], 'surface_m2': area, 'prix_m2_dt': rate,
                                'estimated_cost_dt': cost, 'budget_gap_dt': gap, 'area_delta_m2': delta,
                                'constraint_relaxations': relaxations, 'is_exact_match': False,
                                'eligibility_verified': False, 'source': 'data/afi.db'})
    # Budget shortfall first; among affordable options, closest requested area.
    # With no budget, keep the nearest area then the lower acquisition cost.
    # Do not crowd the answer with a plot that is both more expensive and
    # farther from the requested area than an option already available here.
    frontier = []
    best_difference = float('inf')
    last_point = None
    for option in sorted(options, key=lambda row: (row['estimated_cost_dt'], abs(row['area_delta_m2'] or 0))):
        point = option['estimated_cost_dt'], abs(option['area_delta_m2'] or 0)
        if point[1] < best_difference or point == last_point:
            frontier.append(option)
            best_difference, last_point = point[1], point
    frontier.sort(key=lambda row: (row['budget_gap_dt'] or 0, abs(row['area_delta_m2'] or 0),
                                   row['estimated_cost_dt'], row['code_zone'], str(row['lot_num'])))
    return frontier[:limit]


def _n(value: float) -> str:
    return f'{value:,.3f}'.rstrip('0').rstrip('.').replace(',', ' ')


def render_no_match_advice(options: list[dict], *, lang: str, script: str, location: str | None,
                           surface: float | None, budget: float | None,
                           max_price: float | None, next_question: str) -> str:
    loc = 'tn-ar' if lang == 'tn' and script == 'arabic' else lang
    if loc not in ('tn', 'tn-ar', 'ar', 'fr', 'en'):
        loc = 'en'
    constraints = [location] if location else []
    if surface is not None:
        constraints.append(f'{_n(surface)} m²')
    if budget is not None:
        constraints.append(f'budget {_n(budget)} DT')
    if max_price is not None:
        constraints.append(f'max {_n(max_price)} DT/m²')
    stated = ', '.join(constraints)
    opening = {
        'en': f'No available AFI plot matches all your requirements ({stated}). Your requirements are unchanged.',
        'fr': f'Aucun lot AFI disponible ne respecte tous vos critères ({stated}). Je conserve vos critères.',
        'tn': f'Ma l9itech lot AFI disponible ywefe9 chouroutek lkol ({stated}). Chouroutek ma tbaddlouch.',
        'tn-ar': f'ما لقيتش مقسم AFI متاح يوافق شروطك الكل ({stated}). شروطك ما تبدلوش.',
        'ar': f'لا يوجد مقسم AFI متاح يطابق جميع معاييرك ({stated}). أبقيت معاييرك كما هي.',
    }[loc]
    lines = [opening]
    if options:
        lines.append({
            'en': 'Closest priced plots in your requested location, ranked by budget shortfall then area difference. These are alternatives, not exact matches:',
            'fr': "Parcelles chiffrées au lieu demandé, classées par dépassement du budget puis écart de surface. Ce sont des alternatives, pas des correspondances exactes :",
            'tn': 'Hadhom a9reb lots bel aswem fi el jiha elli talabtha, 7asb el far9 fel budget ba3d el misa7a. Hadhom alternatives, ma ywef9ouch chouroutek lkol:',
            'tn-ar': 'هاذم أقرب مقاسم بأسعار معلومة في الجهة اللي طلبتها، حسب الفرق في الميزانية وبعد في المساحة. هاذم بدائل وما يوافقوش شروطك الكل:',
            'ar': 'هذه مقاسم بأسعار معلومة في الموقع المطلوب، مرتبة حسب تجاوز الميزانية ثم فرق المساحة؛ هي بدائل وليست مطابقة لكل الشروط:',
        }[loc])
        if budget and min(option['estimated_cost_dt'] for option in options) > 2 * budget:
            lines.append({
                'en': 'These purchase options are far above your budget. A smaller existing workshop or rented premises may be worth investigating; no rental availability or rental price is confirmed in this inventory.',
                'fr': "Ces achats dépassent largement votre budget. Un petit atelier existant ou un local en location serait une piste à étudier ; cet inventaire ne confirme ni disponibilité ni prix de location.",
                'tn': 'El chira mta3 el lots hedhom fou9 el budget barcha. Tnajjem tetthabet men atelier sghir mawjoud walla local bel kre; el base ma t2akkedch disponibilite walla soum el kre.',
                'tn-ar': 'شراء المقاسم هاذم فوق الميزانية ببرشة. تنجم تتثبت من ورشة صغيرة موجودة ولا محل بالكراء؛ القاعدة ما تأكدش التوفر ولا سوم الكراء.',
                'ar': 'شراء هذه المقاسم يتجاوز ميزانيتك بكثير. يمكن استكشاف ورشة صغيرة قائمة أو محل للإيجار؛ هذا المخزون لا يؤكد توفر الإيجار أو سعره.',
            }[loc])
        for option in options:
            row = (f"- {option['zone_name_fr']} ({option['governorate_fr']}), lot {option['lot_num']}: "
                   f"{_n(option['surface_m2'])} m² × {_n(option['prix_m2_dt'])} DT/m² = {_n(option['estimated_cost_dt'])} DT")
            if option['budget_gap_dt'] is not None:
                if option['budget_gap_dt'] > 0:
                    label = {'en':'above your budget', 'fr':'au-dessus du budget', 'tn':'fou9 el budget',
                             'tn-ar':'فوق الميزانية', 'ar':'فوق الميزانية'}[loc]
                    row += f"; +{_n(option['budget_gap_dt'])} DT {label}"
                else:
                    row += '; ' + {'en':'within your budget', 'fr':'dans votre budget', 'tn':'fel budget mta3ek',
                                   'tn-ar':'في حدود الميزانية', 'ar':'ضمن الميزانية'}[loc]
            if option['area_delta_m2'] is not None:
                label = {'en':'area difference', 'fr':'écart de surface', 'tn':'far9 el misa7a',
                         'tn-ar':'الفرق في المساحة', 'ar':'فرق المساحة'}[loc]
                row += f"; {label}: {option['area_delta_m2']:+g} m²"
            if option['lot_status'] == 'enchere':
                row += {'en':'; auction', 'fr':'; enchère', 'tn':'; mazed',
                        'tn-ar':'; مزاد', 'ar':'; مزاد'}[loc]
            lines.append(row + '.')
        lines.append({
            'en': 'Indicative land cost uses each plot’s actual area, before fees. Subdivision, availability and activity compatibility require AFI confirmation.',
            'fr': "Coût foncier indicatif calculé sur la surface réelle de chaque lot, hors frais. Découpage, disponibilité et compatibilité de l'activité à confirmer avec l'AFI.",
            'tn': "El koufla indicative 7asb el misa7a el 7a9i9iya mta3 kol lot, men ghir frais. El ta9sim, el disponibilite w el nachat yetthabthou m3a l'AFI.",
            'tn-ar': 'التكلفة التقريبية حسب المساحة الحقيقية لكل مقسم ومن غير مصاريف. التقسيم والتوفر وتوافق النشاط يلزم تأكيدهم مع AFI.',
            'ar': 'تكلفة الأرض تقديرية حسب المساحة الفعلية لكل مقسم، دون الرسوم. التقسيم والتوفر وتوافق النشاط تستلزم تأكيد الوكالة.',
        }[loc])
    else:
        lines.append({
            'en': 'There is no priced alternative to compare under the remaining constraints. AFI can check other premises or subdivision possibilities; neither is confirmed in this inventory.',
            'fr': "Aucune alternative chiffrée sous les autres contraintes. L'AFI peut vérifier d'autres locaux ou un découpage, sans garantie dans cet inventaire.",
            'tn': "Ma fammech alternative b soum ma3rouf ta7t be9i chouroutek. L'AFI tnajjem tetthabet men locaux e5rin walla ta9sim; mahoumch m2akkdin fel base.",
            'tn-ar': 'ما فماش بديل بسعر معلوم تحت بقية شروطك. الوكالة تنجم تتثبت من محلات أخرى ولا تقسيم؛ موش مؤكدين في القاعدة.',
            'ar': 'لا يتوفر بديل بسعر معلوم مع بقية الشروط. يمكن للوكالة التحقق من محلات أخرى أو إمكانية التقسيم؛ لا يؤكدهما هذا المخزون.',
        }[loc])
    if next_question == 'budget':
        from backend.services.discovery import copy
        lines.append(copy(lang, script, 'budget'))
    else:
        lines.append({
            'en': 'What can you adjust: the budget, the area, or the region?',
            'fr': 'Quel critère pouvez-vous ajuster : le budget, la superficie ou la région ?',
            'tn': 'Chnoua tnajjem tbaddel: el budget, el misa7a, walla el jiha?',
            'tn-ar': 'شنوة تنجم تبدل: الميزانية، المساحة، ولا الجهة؟',
            'ar': 'أي معيار يمكنك تعديله: الميزانية أم المساحة أم المنطقة؟',
        }[loc])
    return '\n'.join(lines)
