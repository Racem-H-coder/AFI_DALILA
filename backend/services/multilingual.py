"""Fast localized discovery and structured fact rendering without a second model call."""
from __future__ import annotations
from typing import Any
from backend.services.discovery import copy
from backend.services.conversation_intents import scope_message

_WORDS = {
    'de': ['Verifizierte AFI-Angaben', 'Verfügbare Grundstücke', 'Preis nicht veröffentlicht', 'Geschätzter Grundstückspreis', 'Kein passendes verfügbares Grundstück gefunden.', 'Für diese Tätigkeit muss die Eignung der Zone geprüft werden.', 'Die Tätigkeit ist in dieser Zone untersagt.', 'Die Tätigkeit ist nur unter Auflagen zulässig.', 'Offizielle Unterlagen', 'Grundstücke suchen', 'Kosten vergleichen', 'Erwerbsverfahren', 'Bitte wählen Sie zuerst ein Grundstück und geben Sie die benötigte Fläche an.'],
    'tr': ['Doğrulanmış AFI bilgileri', 'Mevcut arsalar', 'Fiyat yayımlanmamış', 'Tahmini arsa bedeli', 'Uygun ve mevcut bir arsa bulunamadı.', 'Bu faaliyet için bölgenin uygunluğu doğrulanmalıdır.', 'Bu bölgede bu faaliyet yasaktır.', 'Bu faaliyete yalnızca koşullu olarak izin verilir.', 'Resmî belgeler', 'Arsa ara', 'Maliyetleri karşılaştır', 'Satın alma işlemleri', 'Önce bir arsa seçin ve gerekli alanı belirtin.'],
    'es': ['Datos verificados de AFI', 'Parcelas disponibles', 'Precio no publicado', 'Coste estimado del terreno', 'No se encontró una parcela disponible que cumpla los criterios.', 'Debe verificarse la compatibilidad de esta actividad con la zona.', 'Esta actividad está prohibida en esta zona.', 'Esta actividad está sujeta a condiciones.', 'Documentos oficiales', 'Buscar terrenos', 'Comparar costes', 'Trámites de adquisición', 'Seleccione primero una parcela e indique la superficie necesaria.'],
    'it': ['Dati verificati AFI', 'Lotti disponibili', 'Prezzo non pubblicato', 'Costo stimato del terreno', 'Nessun lotto disponibile corrisponde ai criteri.', 'La compatibilità di questa attività con la zona deve essere verificata.', 'Questa attività è vietata in questa zona.', 'Questa attività è soggetta a condizioni.', 'Documenti ufficiali', 'Cercare terreni', 'Confrontare i costi', 'Procedure di acquisto', 'Selezioni prima un lotto e indichi la superficie necessaria.'],
}

def localized_choices(lang: str) -> list[str] | None:
    return _WORDS[lang][9:12] if lang in _WORDS else None

def _n(value: Any) -> str:
    return f'{float(value):.6f}'.rstrip('0').rstrip('.')

def render(lang: str, script: str, action: str, zones: list[dict], cost: dict | None, service: dict | None, activity: dict | None, choices: list[str], note: str | None) -> str | None:
    if action == 'conversation_clarification':
        return (note or copy(lang, script, 'unknown')) + ('\n' + '\n'.join(f'[[CHOIX:{c}]]' for c in choices) if choices else '')
    if lang not in _WORDS:
        return None
    w = _WORDS[lang]
    if action == 'small_talk':
        return copy(lang, script, 'thanks' if note == 'thanks' else 'welcome')
    if action == 'guided_onboarding':
        return (note or copy(lang, script, 'location')) + '\n' + '\n'.join(f'[[CHOIX:{c}]]' for c in choices)
    if action == 'out_of_scope' and note in ('OFF_TOPIC_GENERAL', 'OFF_TOPIC_PERSONAL', 'OFF_TOPIC_CODING'):
        return scope_message(lang) + ('\n' + '\n'.join(f'[[CHOIX:{c}]]' for c in choices) if choices else '')
    if action in ('out_of_scope', 'service_clarification', 'quantity_clarification'):
        return copy(lang, script, 'unknown')
    if action == 'no_matching_lots':
        return w[4] + ' ' + copy(lang, script, 'location')
    lines = [w[0] + ':']
    if activity:
        verdict = activity.get('verdict', 'needs_verification')
        lines.append({'prohibited': w[6], 'conditional': w[7]}.get(verdict, w[5]))
    for z in zones[:4]:
        price = z.get('prix_m2_dt')
        price_label = f'{_n(price)} DT/m²' if price and float(price) > 0 else w[2]
        lines.append(f"- [[ZONE:{z['code_zone']}:{z['zone_name_fr']}]] ({z.get('governorate_fr','')}) — {price_label} — {w[1]}: {z.get('available_lots_count',0)}")
    if cost and cost.get('found'):
        lines.append(f"{w[3]}: {_n(cost['surface_m2'])} m² × {_n(cost['prix_unitaire_dt_m2'])} DT/m² = {_n(cost['cout_total_estime_dt'])} DT.")
    if service and service.get('title_fr'):
        lines.append(f"{w[8]}: {service['title_fr']}")
        if service.get('exact_fee_dt'):
            lines.append(str(service['exact_fee_dt']))
        # Keep official document titles verbatim; do not invent a translated legal procedure.
        for item in (service.get('pieces_requises') or service.get('required_documents') or [])[:8]:
            if isinstance(item, str):
                lines.append('- ' + item)
    if not zones and not cost and not service and not activity:
        return copy(lang, script, 'unknown')
    if note and not note.lstrip().startswith('{') and action not in ('activity_check', 'incentives_info', 'location_not_found'):
        lines.append(note)
    return '\n'.join(lines)
