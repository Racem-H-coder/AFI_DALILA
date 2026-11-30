"""Bounded sales discovery: explicit question state, refusals, and business-only signals.

This module never calls a model, invents a requirement, or records a sales outcome.
"""
from __future__ import annotations

import re
from typing import Any

KEYS = ('welcome', 'location', 'project', 'surface', 'budget', 'market', 'timeline', 'reference', 'unknown', 'thanks', 'review')
_COPY = {
    'en': [
        "Hello, I'm Dalila, AFI's AI advisor. I can help compare industrial plots, costs and acquisition steps. What would you like to achieve?",
        'Do you have a preferred governorate or industrial zone, or would you like me to suggest regions for your activity?',
        'What will your business produce or do? This helps me check whether an industrial zone is suitable.',
        'What approximate plot area do you need, in m²? An estimate is fine; you can also say you do not know yet.',
        'What approximate budget have you set aside for the land, in Tunisian dinars (DT)? You can skip this question.',
        'Will you mainly serve the local market, export, or both?',
        'When would you like to start: within 3 months, within a year, or are you still exploring?',
        'Which plot, zone or earlier point do you mean? Tell me its name so I can answer accurately.',
        'I need one detail to understand your request: are you looking for land, comparing costs, or asking about an AFI procedure?',
        "You're welcome. If you wish, we can compare suitable plots or review the next acquisition step.",
        'Please review the words or location I heard before I use them to search.',
    ],
    'fr': [
        "Bonjour, je suis Dalila, la conseillère IA de l'AFI. Je peux comparer les terrains industriels, les coûts et les démarches. Quel est votre objectif ?",
        'Avez-vous un gouvernorat ou une zone préférée, ou souhaitez-vous des suggestions de régions pour votre activité ?',
        'Que produira votre entreprise ou quelle activité exercera-t-elle ? Cela aide à vérifier la compatibilité des zones.',
        'Quelle superficie approximative cherchez-vous, en m² ? Une estimation suffit ; vous pouvez aussi dire que vous ne savez pas encore.',
        'Quel budget approximatif réservez-vous au terrain, en dinars tunisiens (DT) ? Vous pouvez passer cette question.',
        'Votre projet vise-t-il le marché local, l’exportation, ou les deux ?',
        'Quand souhaitez-vous démarrer : sous 3 mois, dans l’année, ou êtes-vous encore en réflexion ?',
        'De quel terrain, de quelle zone ou de quel point précédent parlez-vous ? Donnez-moi son nom pour que je réponde précisément.',
        'Pour comprendre votre demande, cherchez-vous un terrain, une comparaison de coûts ou des renseignements sur une démarche AFI ?',
        'Avec plaisir. Si vous le souhaitez, nous pouvons comparer les terrains adaptés ou voir la prochaine démarche.',
        'Vérifiez les mots ou le lieu reconnus avant que je les utilise pour rechercher.',
    ],
    'ar': [
        'مرحباً، أنا دليلة، المستشارة الذكية للوكالة العقارية الصناعية. أساعدك على مقارنة المقاسم والتكاليف ومراحل الاقتناء. ما الذي ترغب في تحقيقه؟',
        'هل لديك ولاية أو منطقة صناعية مفضلة أم ترغب في اقتراح جهات تناسب نشاطك؟',
        'ما الذي ستنتجه مؤسستك أو ما النشاط الذي ستمارسه؟ يساعدني ذلك على التحقق من ملاءمة المنطقة.',
        'ما مساحة الأرض التقريبية التي تحتاجها بالمتر المربع؟ يمكنك القول إنك لم تحددها بعد.',
        'ما الميزانية التقريبية المخصصة للأرض بالدينار التونسي؟ يمكنك تجاوز هذا السؤال.',
        'هل يستهدف مشروعك السوق المحلية أم التصدير أم كليهما؟',
        'متى ترغب في الانطلاق: خلال ثلاثة أشهر، خلال سنة، أم أنك ما زلت تستكشف الخيارات؟',
        'أي مقسم أو منطقة أو نقطة سابقة تقصد؟ اذكر اسمها حتى أجيبك بدقة.',
        'حتى أفهم طلبك، هل تبحث عن أرض أم مقارنة التكاليف أم معلومات عن إجراءات الوكالة؟',
        'على الرحب والسعة. يمكننا مقارنة المقاسم المناسبة أو مراجعة الخطوة التالية في الاقتناء.',
        'يرجى مراجعة الكلمات أو الموقع الذي تعرفت عليه قبل استخدامه في البحث.',
    ],
    'tn': [
        'Marhba bik! Ena Dalila, el conseillère IA mta3 l’AFI. N3awnek tal9a ardh sina3iya w tefhem el soum wel ijra2et. Chnoua t7eb ta3mel?',
        '3andek wilaya walla zone tfaddhelha, walla t7ebni n9tar7 3lik jihet tneseb nachatek?',
        'Chnoua bech ta3mel walla tsanna3 fi machrou3ek? Hakka net2akkdou elli el zone tnesbek.',
        '9addeh ta9riban el misa7a elli 7achtek biha bel m²? Ken mazelt ma ta3rafch, 9olli.',
        '9addeh ta9riban el budget mta3 el ardh bel dinar tounsi (DT)? Tnajjem tet3adda el sou2el.',
        'Bech tekhdem lel sou9 el ma7alli, lel export, walla zouz?',
        'Wa9tech t7eb tebda: fi 3 chhour, fi 3am, walla mazelt tchouf fel choix?',
        'Ana lot walla zone walla no9ta ta9sed? 9olli esmha bech njawebek bedhabt.',
        'Bech nefhemek: t7eb ardh, t9aren el koufla, walla tes2el 3la ijra2et l’AFI?',
        'Y3aychek! Ken t7eb, n9arnou el ardh elli tnesbek walla nchoufou el mar7la ejjeya.',
        'Thabet fel klem wel blasa elli fhemt’hom 9bal ma nesta3melhom fel recherche.',
    ],
    'tn-ar': [
        'مرحبا بيك! أنا دليلة، المستشارة الذكية متاع الوكالة العقارية الصناعية. نعاونك تلقى أرض صناعية وتفهم السوم والإجراءات. شنوة تحب تعمل؟',
        'عندك ولاية ولا منطقة صناعية تفضلها، ولا تحبني نقترح عليك جهات تناسب نشاطك؟',
        'شنوة باش تعمل ولا تصنع في مشروعك؟ هكا نتثبتوا اللي المنطقة تناسبك.',
        'قداش تقريباً المساحة اللي حاجتك بيها بالمتر المربع؟ كان مازلت ما تعرفش، قلي.',
        'قداش تقريباً الميزانية متاع الأرض بالدينار التونسي؟ تنجم تتعدى السؤال هذا.',
        'باش تخدم للسوق المحلية، للتصدير، ولا للزوز؟',
        'وقتاش تحب تبدأ: في ثلاثة شهور، في عام، ولا مازلت تستكشف في الاختيارات؟',
        'أما مقسم ولا منطقة ولا نقطة تقصد؟ قلي اسمها باش نجاوبك بالضبط.',
        'باش نفهمك: تحب أرض، تقارن الكلفة، ولا تسأل على إجراءات الوكالة؟',
        'يعيشك! كان تحب، نقارنوا الأراضي اللي تناسبك ولا نشوفوا المرحلة الجاية.',
        'ثبت في الكلام والبلاصة اللي فهمتهم قبل ما نستعملهم في البحث.',
    ],
    'de': [
        'Guten Tag, ich bin Dalila, die KI-Beraterin der AFI. Ich helfe bei Industriegrundstücken, Kosten und Erwerbsverfahren. Was möchten Sie erreichen?',
        'In welchem Gouvernement oder Industriegebiet suchen Sie? Sie können auch mehrere Regionen in Betracht ziehen.',
        'Was wird Ihr Unternehmen herstellen oder welche Tätigkeit planen Sie?',
        'Wie groß soll das Grundstück ungefähr sein, in m²? Sie können auch sagen, dass Sie es noch nicht wissen.',
        'Welches ungefähre Grundstücksbudget haben Sie in tunesischen Dinar (DT)? Sie können diese Frage überspringen.',
        'Bedienen Sie den lokalen Markt, den Exportmarkt oder beide?',
        'Wann möchten Sie starten: innerhalb von drei Monaten, innerhalb eines Jahres oder prüfen Sie noch Ihre Möglichkeiten?',
        'Welches Grundstück, Gebiet oder welchen vorherigen Punkt meinen Sie? Bitte nennen Sie den Namen.',
        'Suchen Sie ein Grundstück, möchten Sie Kosten vergleichen oder benötigen Sie Informationen zu einem AFI-Verfahren?',
        'Gern. Wir können passende Grundstücke vergleichen oder den nächsten Erwerbsschritt besprechen.',
        'Bitte prüfen Sie die erkannten Wörter und den Ort vor der Suche.',
    ],
    'tr': [
        'Merhaba, ben AFI’nin yapay zekâ danışmanı Dalila. Sanayi arsaları, maliyetler ve satın alma işlemleri konusunda yardımcı olurum. Hedefiniz nedir?',
        'Hangi ilde veya sanayi bölgesinde arsa arıyorsunuz? Birkaç bölgeye de açık olabilirsiniz.',
        'Şirketiniz ne üretecek veya hangi faaliyeti yürütecek?',
        'Yaklaşık kaç m² arsaya ihtiyacınız var? Henüz bilmiyorsanız bunu da söyleyebilirsiniz.',
        'Arsa için yaklaşık bütçeniz Tunus dinarı (DT) olarak ne kadar? Bu soruyu geçebilirsiniz.',
        'Yerel pazarı mı, ihracatı mı, yoksa her ikisini mi hedefliyorsunuz?',
        'Ne zaman başlamayı planlıyorsunuz: üç ay içinde, bir yıl içinde veya hâlâ seçenekleri mi araştırıyorsunuz?',
        'Hangi arsayı, bölgeyi veya önceki konuyu kastediyorsunuz? Lütfen adını belirtin.',
        'Arsa mı arıyorsunuz, maliyetleri mi karşılaştırmak istiyorsunuz, yoksa bir AFI işlemini mi soruyorsunuz?',
        'Rica ederim. Uygun arsaları karşılaştırabilir veya sonraki satın alma adımını görüşebiliriz.',
        'Aramadan önce algılanan kelimeleri ve yeri kontrol edin.',
    ],
    'es': [
        'Hola, soy Dalila, la asesora de IA de AFI. Puedo ayudarle con terrenos industriales, costes y trámites de adquisición. ¿Cuál es su objetivo?',
        '¿En qué gobernación o zona industrial busca terreno? También puede considerar varias regiones.',
        '¿Qué producirá su empresa o qué actividad realizará?',
        '¿Qué superficie aproximada necesita, en m²? Puede indicar que todavía no lo sabe.',
        '¿Qué presupuesto aproximado tiene para el terreno, en dinares tunecinos (DT)? Puede omitir esta pregunta.',
        '¿Su proyecto se dirige al mercado local, a la exportación o a ambos?',
        '¿Cuándo quiere empezar: en tres meses, en un año o todavía está explorando opciones?',
        '¿A qué parcela, zona o punto anterior se refiere? Indique el nombre para que pueda responder con precisión.',
        '¿Busca terreno, quiere comparar costes o necesita información sobre un trámite de AFI?',
        'Con gusto. Podemos comparar terrenos adecuados o revisar el siguiente trámite.',
        'Revise las palabras y el lugar reconocidos antes de realizar la búsqueda.',
    ],
    'it': [
        'Buongiorno, sono Dalila, la consulente IA di AFI. Posso aiutarla con terreni industriali, costi e procedure di acquisto. Qual è il suo obiettivo?',
        'In quale governatorato o zona industriale cerca un terreno? Può anche considerare più regioni.',
        'Che cosa produrrà la sua impresa o quale attività svolgerà?',
        'Di quale superficie approssimativa ha bisogno, in m²? Può anche dire che non lo sa ancora.',
        'Qual è il budget approssimativo per il terreno, in dinari tunisini (DT)? Può saltare questa domanda.',
        'Il progetto si rivolge al mercato locale, alle esportazioni o a entrambi?',
        'Quando vorrebbe iniziare: entro tre mesi, entro un anno o sta ancora esplorando le opzioni?',
        'A quale lotto, zona o punto precedente si riferisce? Mi indichi il nome.',
        'Cerca un terreno, desidera confrontare i costi o informazioni su una procedura AFI?',
        'Volentieri. Possiamo confrontare i terreni adatti o esaminare il prossimo passo.',
        'Controlli le parole e il luogo riconosciuti prima della ricerca.',
    ],
}

def copy(lang: str, script: str, key: str) -> str:
    loc = 'tn-ar' if lang == 'tn' and script == 'arabic' else 'ar' if lang in ('dz', 'ly') else lang
    if key == 'tradeoff':
        return {
            'fr': 'Pour respecter votre budget, quel critère pourriez-vous ajuster : la région, la superficie ou la proximité des transports ?',
            'ar': 'للبقاء ضمن ميزانيتك، أي شرط يمكن تعديله: الجهة أم المساحة أم القرب من وسائل النقل؟',
            'tn-ar': 'باش نبقاو في ميزانيتك، شنوة تنجم تبدل: الجهة، المساحة، ولا القرب من النقل؟',
            'tn': 'Bech neb9aw fel budget mta3ek, chnoua tnajjem tbaddel: el jiha, el misa7a, walla el 9orb men transport?',
            'de': 'Welches Kriterium könnten Sie anpassen, um im Budget zu bleiben: Region, Fläche oder Verkehrsanbindung?',
            'tr': 'Bütçenize uymak için hangi koşulu değiştirebilirsiniz: bölge, alan veya ulaşım bağlantısı?',
            'es': 'Para respetar su presupuesto, ¿qué podría ajustar: la región, la superficie o el acceso al transporte?',
            'it': 'Per rispettare il budget, quale criterio potrebbe modificare: regione, superficie o accesso ai trasporti?',
        }.get(loc, 'To stay within your budget, which requirement could you adjust: region, area, or transport access?')
    return dict(zip(KEYS, _COPY.get(loc, _COPY['en'])))[key]

def supports_templates(lang: str) -> bool:
    return lang in _COPY or lang in ('dz', 'ly')


def project_choices(lang: str, script: str) -> list[str]:
    """Optional activity examples and an honest unknown answer; free text stays valid."""
    if script == 'arabic':
        return ['صناعة النسيج', 'التخزين واللوجستيك', 'مازلت ما نعرفش' if lang == 'tn' else 'لا أعرف']
    return {
        'fr': ['Textile', 'Stockage et logistique', 'Je ne sais pas encore'],
        'tn': ['Textile / khiyata', 'Stockage / logistique', 'Ma na3rafch'],
        'de': ['Textilproduktion', 'Lagerung und Logistik', 'weiß ich nicht'],
        'tr': ['Tekstil üretimi', 'Depolama', 'bilmiyorum'],
        'es': ['Fabricación textil', 'Almacenamiento', 'no lo sé'],
        'it': ['Produzione tessile', 'Magazzino', 'non lo so'],
    }.get(lang, ['Textile manufacturing', 'Warehousing and logistics', 'I do not know yet'])

_SKIP = re.compile(r"^(?:skip|pass|i (?:do not|don't) know(?: yet)?|not sure|(?:i )?prefer not to say|je ne sais pas(?: encore)?|pas encore|je préfère ne pas répondre|passer|aucune idée|ma na3rafch|mana3rafch|mazelt(?: ma ?na3rafch)?|(?:مازلت\s*)?ما\s*نعرفش|لا أعرف|لا اعرف|تعدى|لا أريد الإجابة|bilmiyorum|weiß ich nicht|no lo sé|non lo so)[.!?؟\s]*$", re.I)
_BARE = re.compile(r'^\s*([0-9٠-٩][0-9٠-٩ ,.]*)\s*$')
_YESNO = re.compile(r"^(?:yes|no|oui|non|ok|okay|ey|eyh|behi|la|lé|نعم|لا|اي|إي|ايه|باهي|ja|nein|evet|hayır|sí|si|sì)[.!?؟\s]*$", re.I)
_REFERENCE = re.compile(r"(?:\b(?:that|this|it|the one|suitable for me|ça|cela|celui|celle|lequel|laquelle|hakka|hedha|hedhi)\b|هذا|هذي|ذلك)", re.I)
_NEG_EXPORT = re.compile(r"(?:\b(?:no export|not export|don't export|do not export|local market|marché local|marche local|sans export|pas d.export|sou9.*ma7alli|lokalen? markt|yerel pazar|mercado local|mercato locale)\b|السوق المحلية|السوق المحلي|موش للتصدير|لا نصدر)", re.I)
_EXPORT = re.compile(r'\b(?:export\w*|ihracat|esport\w*|nsadder|tasdir)\b|تصدير|نصدر', re.I)
# Answers to "Shall I widen the search to all of Tunisia?" (pending 'widen').
_WIDEN_YES = re.compile(r"^(?:yes|yeah|sure|ok|okay|go|oui|d.?accord|vas-y|ey|eyh|ih|iyeh|behi|ba7i|wassa3|wasse3|nwasse3|[ée]largi\w*|widen|naam|نعم|اي|إي|ايه|باهي|وسع|موافق)\b", re.I)
_WIDEN_NO = re.compile(r"^(?:no|non|nope|la|lé|لا|nab9a|neb9a|n9a3ed|rester|reste|stay|keep|نبقى|البقاء)\b", re.I)
# "Advise me / suggest / choose for me", recognised by VERB STEMS rather than fixed spellings, because Tunisian
# Arabizi vowels and suffixes vary freely: i9tarih, i9tara7, n9tare7li, 9tara7li, ansahni, insa7ni, nas7ni, nasi7a,
# ikhtarli, 5tarli, اقترح, اقترحلي, انصحني, نصيحة, اختارلي, رشحلي, propose-moi, conseillez, recommend, suggest...
_ADVICE_TOKEN_RE = re.compile(
    r"^(?:"
    r"[aeiyt]?n?[aeiy]?9t[aeiy]?r?[aeiy]?[7h]\w{0,4}"                   # suggest   (اقترح): i9tarih, n9tare7li, t9ta7li
    r"|[aeiy]?n[aeiy]?s[aeiy]?[7h]\w{0,4}"                                # advise    (انصح):  ansahni, nas7ni, nasi7a
    r"|[aeiy]?(?:5|kh)t[aeiy]?r(?:li|lna|ni|lek|lha)?"                   # choose    (اختار): ikhtarli, 5tarli
    r"|ra?ch[ae]?7(?:li|lna|ni)?"                                         # nominate  (رشح):   rache7li
    r"|propos\w*|conseill?\w*|recommand\w*|sugg[eè]r\w*|choisi[rstz]?\w*|orient\w*"
    r"|recommend\w*|suggest\w*|advi[cs]e\w*|pick|choose"
    r")$",
    re.I,
)
_ADVICE_ARABIC_RE = re.compile(r"(?:^|[\s،,])(?:[اتني]?قترح|[اتن]?نصح|نصيح|[اتن]?ختار|اخترلي|[اتن]?رشح)", re.I)
_ADVICE_PHRASE_RE = re.compile(
    r"\b(?:enti|inti|nti|toi|vous|you)\s+(?:9arrer|9arer|e5tar|ikhtar|choisis|choisissez|d[ée]cide[sz]?|decide|pick|choose)\b"
    r"|\b(?:à|a)\s+(?:toi|vous)\s+de\s+(?:voir|choisir|d[ée]cider)\b|\bup\s+to\s+you\b|\bwhatever\s+you\s+(?:think|suggest|recommend)\b"
    r"|\bkima\s+t(?:7eb|chouf|ra)\b|\b(?:what|which)\s+(?:do\s+you|would\s+you)\s+(?:recommend|suggest|advise)\b"
    r"|\bt(?:9tara7|9tare7|ansa7|ansah)\w*\s+(?:3lia|3liya|3liy|3lina)\b|إنت\s+قرر|انت\s+قرر|كيما\s+تحب"
    # Asking for an OPINION, delegating the choice, or trusting Dalila (no advice verb needed).
    r"|\b(?:chnoua|chnowa|chnou|a3tini|9olli|qolli)\s+ra2y(?:ek|ik)\b|\bra2yek\b|\bchouf\s+(?:enti|inti|nti)\b|\b(?:chnoua|chnowa)\s+t9(?:o|ou)l+i\b|\bwin\s+t9(?:o|ou)l+i\b"
    r"|\b9olli\s+(?:enti|inti)\b|\b(?:enti|inti)\s+9olli\b|\bwin\s+(?:n(?:emchi|7el|7ot)|a7sen|ahsen)\b|\ba7sen\s+(?:blasa|wilaya|zone|jiha|7aja)\b"
    r"|\b(?:tu\s+as|t['’]as|vous\s+avez|avez[\s-]vous)\s+(?:une\s+)?(?:id[ée]e|avis|suggestion|conseil)s?\b|\bje\s+(?:te|vous)\s+fais\s+confiance\b"
    r"|\bvotre\s+avis\b|\bton\s+avis\b|\bqu['’]en\s+penses[\s-]tu\b|\baide[\s-]moi\s+[àa]\s+(?:choisir|d[ée]cider|trouver)\b"
    r"|\b(?:quel(?:le)?s?|lequel|laquelle|which|what)\b[^.?!]{0,35}\b(?:meilleur(?:e|s)?|mieux|best|better|ideal|idéale?)\b"
    r"|\bwhere\s+(?:should|would|do\s+you\s+suggest)\b|\b(?:i\s+)?trust\s+you\b|\byour\s+call\b|\bwhichever\s+you\b|\bany\s+(?:suggestions?|ideas?|advice|recommendations?)\b"
    r"|\bhelp\s+me\s+(?:choose|pick|decide|find)\b|\bwhat\s+do\s+you\s+think\b"
    r"|شوف\s+(?:إنت|انت|انتي|إنتي)|وين\s+(?:تقلي|تقولي|تنصح)|(?:شنوة|شنو|ما)\s+(?:رأيك|رايك)|رأيك|رايك|نصيحتك|تنصحني|بماذا\s+تنصح|"
    r"(?:أحسن|احسن|أفضل|افضل)\s+(?:ولاية|بلاصة|منطقة|جهة|مكان)|نثق\s+فيك|نتيق\s+فيك|اختر\s+(?:لي|إنت|انت)",
    re.I,
)


def advice_requested(message: str) -> bool:
    """The visitor asks Dalila to suggest / advise / choose for them (any language, any spelling)."""
    text = message or ""
    if _ADVICE_PHRASE_RE.search(text) or _ADVICE_ARABIC_RE.search(text):
        return True
    tokens = re.findall(r"[a-z0-9éèàçù]+", text.casefold())
    return any(_ADVICE_TOKEN_RE.match(tok) for tok in tokens if 3 <= len(tok) <= 14)


# "No preferred place, advise me" — only consulted while the location question is pending.
_NO_PLACE_PREFERENCE = re.compile(
    r"\b(?:kif\s*kif|kifkif|win\s+ma\s+(?:ykoun|tji|t7eb)|ma\s*3andi(?:ch|sh)(?:\s+(?:blasa|wilaya|jiha|préférence|preference|fekra))?|"
    r"(?:a|e|ena)?9tar[a7]+(?:li|lna|ili)|(?:a|e)?9tare7(?:li)?|n9tar[a7]+(?:li|lek)?|enti\s+(?:a3ref|5ayer|9arrer|ikhtar|e5tar)|"
    r"a3tini\s+(?:nasi7a|nasa2e7|nasy7a|ra2y|fekra)|nasa7ni|choufli\s+enti|"
    r"(?:pas\s+de\s+pr[ée]f[ée]rence|peu\s+importe|n.?importe\s+(?:o[uù]|quelle\s+r[ée]gion)|conseill?e[sz]?[- ]moi|sugg[ée]re[sz]?[- ]moi|proposez[- ]moi|à\s+vous\s+de\s+(?:voir|choisir)|"
    r"no\s+preference|doesn.?t\s+matter|anywhere|you\s+(?:choose|decide|pick)|advise\s+me|suggest(?:\s+(?:some|regions?|zones?|places?))?|up\s+to\s+you|i.?m\s+open))\b"
    r"|ما\s*عنديش|ماعنديش|كيف\s*كيف|وين\s+ما\s+يكون|اقترح(?:ي)?\s*(?:عليا|عليّ|علي|لي)|انصحني|نصيحة|لا\s+يهم|أي\s+مكان",
    re.I,
)
_BOTH = re.compile(r'\b(?:both|les deux|zouz|beide|entrambi|ambos|ikisi)\b|الزوز|كليهما', re.I)

# A project is an intention, not evidence of an activity, place or required plot size.
# Match business concepts across supported languages, rather than complete sentences.
_PROJECT_INTRO = re.compile(
    r"\b(?:project|projects|projet|projets|projekt|proje|proyecto|progetto|machrou3|mashrou3|business\s+idea|start\s+(?:a\s+)?business|factory|usine|activit[eé]\s+industrielle|investir|invest)\b|مشروع|فكرة\s+مشروع|نحب\s+نستثمر",
    re.I,
)
_RESTART = re.compile(
    r"\b(?:start\s+(?:over|again|afresh)|different\s+project|reset\s+(?:the\s+)?(?:search|project)|recommen[çc]ons|repartir\s+de\s+z[eé]ro|nouveau\s+projet|projet\s+diff[eé]rent)\b|مشروع\s+(?:آخر|اخر|جديد)|(?:نعاود|نبداو)\s+من\s+(?:جديد|الأول|الاول)",
    re.I,
)
_BROWSE = re.compile(
    r"\b(?:show|list|browse|view|see|affich\w*|voir|montre\w*|lister)\b.{0,45}\b(?:all|any|tous|toutes|partout|options)\b|\b(?:all|tous|toutes)\b.{0,30}\b(?:zones?|plots?|terrains?|lots?|r[eé]gions?)\b|وريني\s+(?:الكل|كل)|كل\s+(?:المناطق|الجهات)",
    re.I,
)


def project_introduction(message: str) -> bool:
    return bool(_PROJECT_INTRO.search(message))


def restart_requested(message: str) -> bool:
    return bool(_RESTART.search(message))


def browsing_requested(message: str) -> bool:
    return bool(_BROWSE.search(message))


def tentative_location(message: str) -> bool:
    """An expressly undecided location must remain a candidate, not a requirement."""
    return bool(re.search(
        r"\b(?:might|maybe|perhaps|could\s+work|haven['’]t\s+decided|not\s+(?:yet\s+)?decided|peut[- ]être|pas\s+encore\s+d[eé]cid[eé])\b|ممكن|ما\s*قررتش",
        message, re.I,
    ))

def business_signals(message: str, profile: dict[str, Any]) -> dict[str, Any]:
    """Only explicit business statements; no inferred wealth or demographic attributes."""
    patch: dict[str, Any] = {}
    if re.search(r'\b(?:anywhere|any region|all regions|open to (?:any|all|several) regions|peu importe la région|n.?importe quelle région|win ma ykoun)\b|أي جهة|اي جهة|أي ولاية', message, re.I):
        patch['open_regions'] = True
    if profile.get('pending_question') == 'market' and re.fullmatch(r'\s*(?:local|locally|ma7alli|محلي|محلية|localement)\s*[.!?؟]*', message, re.I):
        patch.update(export_oriented=False, market='local')
    if _NEG_EXPORT.search(message) or re.search(r'(?:ال|لل)سوق\s+المحلي[ةه]?', message):
        patch.update(export_oriented=False, market='local')
    elif _BOTH.search(message) and (profile.get('pending_question') == 'market' or _EXPORT.search(message)):
        patch.update(export_oriented=True, market='both')
    elif _EXPORT.search(message):
        patch.update(export_oriented=True, market='export')
    low = message.casefold()
    if re.search(r'\b(?:still exploring|just exploring|researching|encore en réflexion|je me renseigne|mazelt nchouf)\b|مازلت نشوف|أستكشف', low):
        patch['project_stage'] = 'exploring'
    if re.search(r'\b(?:ready to buy|ready to purchase|prêt à acheter|prete a acheter|jah(e)?z nechri)\b|جاهز للشراء|جاهز نشري', low):
        patch['project_stage'] = 'ready_to_buy'
    if re.search(r'\b(?:too expensive|over (?:my )?budget|trop cher|hors budget|ghali barcha|غالي)\b|غالي|باهظ', low):
        patch['objection'] = 'price'
    if re.search(r'\b(?:need financing|need a loan|besoin de financement|n7eb financement)\b|نحتاج تمويل|نحب تمويل', low):
        patch['objection'] = 'financing'
    if re.search(r'\b(?:i decide|i am the decision maker|je suis le décideur|je décide)\b|أنا صاحب القرار', low):
        patch['decision_role'] = 'decision_maker'
    match = re.search(r'(?:within|in|under|dans|sous|fi|خلال|في)\s*(\d{1,2})\s*(?:months?|mois|chhour|شهر|أشهر|شهور)', low)
    if match and 0 < int(match[1]) <= 60:
        patch['timeline_months'] = int(match[1])
    elif re.search(r'within (?:a|one) year|dans (?:un|1) an|fi 3am|خلال سنة|في عام', low):
        patch['timeline_months'] = 12
    elif re.search(r'خلال ثلاثة أشهر|في ثلاثة شهور|within three months|dans trois mois', low):
        patch['timeline_months'] = 3
    return patch

def consume_answer(message: str, profile: dict[str, Any]) -> tuple[str, bool]:
    """Interpret a short answer ONLY against the question actually asked. Returns parser text, handled."""
    pending = profile.get('pending_question')
    patch = business_signals(message, profile)
    profile.update(patch)
    if pending == 'location' and (
        re.fullmatch(r'\s*(?:no|non|la|lé|lee|لا|no preference|pas de préférence|ma 3andich préférence|conseille[sz][- ]moi|suggest regions)\s*[.!?؟]*', message, re.I)
        or (len(message.split()) <= 9 and _NO_PLACE_PREFERENCE.search(message))
        or (len(message.split()) <= 12 and advice_requested(message))
    ):
        profile['open_regions'] = True
        profile['pending_question'] = None
        return message, True
    if pending == 'widen':
        profile['pending_question'] = None
        if _WIDEN_YES.search(message.strip()) or _NO_PLACE_PREFERENCE.search(message):
            profile['widen_accepted'] = True
            profile['open_regions'] = True
            return message, True
        if _WIDEN_NO.search(message.strip()):
            return message, True
        return message, False
    if pending and _SKIP.fullmatch(message.strip()):
        declined = profile.setdefault('declined_questions', [])
        if pending not in declined:
            declined.append(pending)
        profile['pending_question'] = None
        return message, True
    if (pending == 'market' and patch.get('market') is not None) or (pending == 'timeline' and (patch.get('timeline_months') is not None or patch.get('project_stage') == 'exploring')) or (pending == 'location' and patch.get('open_regions')):
        profile['pending_question'] = None
        return message, True
    bare = _BARE.fullmatch(message)
    if bare and pending in ('surface', 'budget'):
        number = bare[1].strip()
        profile['pending_question'] = None
        return (f'{number} m²' if pending == 'surface' else f'budget {number} DT'), True
    return message, False

def choose_question(profile: dict[str, Any], slots: dict[str, Any], lang: str, script: str) -> tuple[str | None, str | None]:
    known = {
        'location': bool(slots.get('governorate') or slots.get('zone_name') or profile.get('preferred_governorates') or profile.get('open_regions')),
        'project': bool(slots.get('sector')),
        'surface': slots.get('surface', slots.get('surface_m2')) is not None,
        'budget': slots.get('total_budget_dt') is not None,
        'market': profile.get('market') is not None or profile.get('export_oriented') is not None,
        'timeline': profile.get('timeline_months') is not None or profile.get('project_stage') == 'exploring',
    }
    declined = profile.setdefault('declined_questions', [])
    pending = profile.get('pending_question')
    if pending and (known.get(pending) or pending in declined):
        profile['pending_question'] = None
        pending = None
    order = ('project', 'location', 'surface', 'budget', 'market', 'timeline') if profile.get('discovery_mode') else tuple(known)
    key = pending or next((k for k in order if not known[k] and k not in declined), None)
    if key is None:
        return None, None
    profile['pending_question'] = key
    asked = profile.setdefault('asked_questions', [])
    if key not in asked:
        asked.append(key)
    return copy(lang, script, key), key

def ambiguous_reply(message: str, profile: dict[str, Any], lang: str, script: str) -> str | None:
    if _BARE.fullmatch(message.strip()):
        # Only consume_answer may supply units, against a pending area/budget question.
        pending = profile.get('pending_question')
        return copy(lang, script, pending if pending in KEYS or pending == 'tradeoff' else 'unknown')
    if _YESNO.fullmatch(message.strip()):
        pending = profile.get('pending_question')
        return copy(lang, script, pending if pending in KEYS or pending == 'tradeoff' else 'unknown')
    if len(message.split()) <= 12 and _REFERENCE.search(message) and not re.search(r'\d|sfax|mghira|sousse|ariana|terrain|plot|land', message, re.I):
        return copy(lang, script, 'reference')
    return None

_ROUTING_ALIASES = {
    'de': [(r'\b(?:industriegrundstück\w*|grundstück\w*|industriegebiet\w*)\b', 'terrain industriel'), (r'\b(?:preis|kosten)\b', 'prix'), (r'\b(?:hallo|guten tag)\b', 'bonjour')],
    'tr': [(r'\b(?:arsa\w*|arazi\w*)\b', 'terrain industriel'), (r'\b(?:fiyat|maliyet)\b', 'prix'), (r'\bmerhaba\b', 'bonjour')],
    'es': [(r'\b(?:terreno\w*|parcela\w*)\b', 'terrain industriel'), (r'\b(?:precio|coste|cuesta)\b', 'prix'), (r'\bhola\b', 'bonjour')],
    'it': [(r'\b(?:terreno|terreni|lotto)\b', 'terrain industriel'), (r'\b(?:prezzo|costo)\b', 'prix'), (r'\b(?:ciao|buongiorno)\b', 'bonjour')],
}
_ROUTING_ALIASES['de'] += [(r'\btextil\w*\b', 'textile'), (r'\b(?:lager\w*|logistik)\b', 'logistique')]
_ROUTING_ALIASES['tr'] += [(r'\btekstil\w*\b', 'textile'), (r'\bdepolama\b', 'logistique')]
_ROUTING_ALIASES['es'] += [(r'\btextil\w*\b', 'textile'), (r'\balmacenamiento\b', 'logistique')]
_ROUTING_ALIASES['it'] += [(r'\btessil\w*\b', 'textile'), (r'\bmagazzino\b', 'logistique')]

def routing_text(message: str, lang: str) -> str:
    result = message
    for pattern, replacement in _ROUTING_ALIASES.get(lang, []):
        result = re.sub(pattern, replacement, result, flags=re.I)
    return result
