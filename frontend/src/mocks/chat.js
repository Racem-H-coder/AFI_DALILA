// ============================================================
// DEMO chat responder — imitates the response contract of
// POST /carte/chatbot (backend/services/agent.py::handle_chat)
// so the interface can be demonstrated without the backend.
// It is NOT the AI: it recognises a handful of demo intents only.
// ============================================================
import { DEMO_ZONES } from './zones';

const ARABIZI = /\b\w*[379]\w*\b/;
const AR_SCRIPT = /[؀-ۿ]/;
const TN_WORDS = /(n7eb|nheb|3andi|9rib|chnowa|chneya|barcha|ya3tik|famma|bech|7aja|نحب|برشا|شنوة|شنوّة|فمّا|باش|توّة|البنكة)/i;

export function detectLang(text, forced) {
  const t = text || '';
  const tn = TN_WORDS.test(t);
  if (forced && forced !== 'auto') {
    const script = AR_SCRIPT.test(t) ? 'arabic' : forced === 'tn' && ARABIZI.test(t) ? 'arabizi' : 'latin';
    return { lang: forced, script };
  }
  if (AR_SCRIPT.test(t)) return { lang: tn ? 'tn' : 'ar', script: 'arabic' };
  if (tn || (ARABIZI.test(t) && /[a-z]/i.test(t) && /\d[a-z]|[a-z]\d/i.test(t))) return { lang: 'tn', script: 'arabizi' };
  if (/[çğışöü]/i.test(t) && /\b(ve|bir|için|arsa|liman)\b/i.test(t)) return { lang: 'tr', script: 'latin' };
  if (/\b(ich|und|nicht|grundstück|hafen|bitte|suche)\b/i.test(t)) return { lang: 'de', script: 'latin' };
  if (/\b(the|i|need|land|near|what|how|my|loan)\b/i.test(t)) return { lang: 'en', script: 'latin' };
  return { lang: 'fr', script: 'latin' };
}

// Short reply templates per language. Facts (zones, prices) are injected
// from the demo dataset, never written by the template.
const T = {
  zonesIntro: {
    fr: (n, place) => `Voici ${n} zone(s) adaptée(s)${place ? ` près de ${place}` : ''} :`,
    en: (n, place) => `Here are ${n} suitable zone(s)${place ? ` near ${place}` : ''}:`,
    ar: (n, place) => `إليك ${n} منطقة مناسبة${place ? ` قرب ${place}` : ''}:`,
    tn: (n, place) => `هاو ${n} مناطق تنجم تنفعك${place ? ` قريب من ${place}` : ''}:`,
    tnz: (n, place) => `Haw ${n} zone(s) tnajem tnaf3ek${place ? ` 9rib men ${place}` : ''}:`,
    dz: (n, place) => `هاذو ${n} مناطق يصلحولك${place ? ` قريب من ${place}` : ''}:`,
    ly: (n, place) => `هذي ${n} مناطق تنفعك${place ? ` قريب من ${place}` : ''}:`,
    de: (n, place) => `Hier sind ${n} passende Zone(n)${place ? ` bei ${place}` : ''}:`,
    tr: (n, place) => `${place ? `${place} yakınında ` : ''}uygun ${n} bölge:`,
  },
  drNote: {
    fr: "Les zones marquées « DR » sont en développement régional : une aide de l'État réduit le prix du terrain. Voulez-vous la liste des pièces ?",
    en: 'Zones marked “DR” are regional development zones: a state subsidy reduces the land price. Would you like the list of documents?',
    ar: 'المناطق المشار إليها بـ«DR» هي مناطق تنمية جهوية: منحة الدولة تخفّض سعر الأرض. هل تريد قائمة الوثائق؟',
    tn: 'المناطق اللي عليهم «DR» في التنمية الجهوية: الدولة تعاون في سوم الأرض. تحب ليستة الأوراق؟',
    tnz: 'Les zones "DR" fi développement régional: dawla t3awen fi soum l ardh. T7eb liste mta3 l wra9?',
    dz: 'المناطق اللي فيهم «DR» راهم في التنمية الجهوية: الدولة تعاون في سومة الأرض. حاب ليستة الوراق؟',
    ly: 'المناطق اللي عليها «DR» تنمية جهوية: الدولة تعاون في سعر الأرض. تبي قائمة الأوراق؟',
    de: 'Mit „DR“ markierte Zonen sind Regionalförderzonen: ein staatlicher Zuschuss senkt den Grundstückspreis. Möchten Sie die Liste der Unterlagen?',
    tr: '“DR” işaretli bölgeler bölgesel kalkınma bölgeleridir: devlet desteği arsa fiyatını düşürür. Belge listesini ister misiniz?',
  },
  yesDocs: { fr: 'Oui, la liste des pièces', en: 'Yes, the documents', ar: 'نعم، قائمة الوثائق', tn: 'إيه، ليستة الأوراق', tnz: 'Ey, liste l wra9', dz: 'إيه، ليستة الوراق', ly: 'إيه، قائمة الأوراق', de: 'Ja, die Unterlagen', tr: 'Evet, belgeler' },
  compareBtn: { fr: 'Comparer ces zones', en: 'Compare these zones', ar: 'قارن هذه المناطق', tn: 'قارن المناطق هاذي', tnz: '9aren les zones', dz: 'قارن هاذ المناطق', ly: 'قارن المناطق هذي', de: 'Zonen vergleichen', tr: 'Bölgeleri karşılaştır' },
  serviceAsk: {
    fr: 'Plusieurs services de l’AFI peuvent correspondre. Lequel décrit votre besoin ?',
    en: 'Several AFI services could match. Which one describes your need?',
    ar: 'قد تناسب طلبك عدة خدمات. أيّها يصف حاجتك؟',
    tn: 'فمّا برشا خدمات تنجم تنفعك. شنيّة اللي تحتاجها؟',
    tnz: 'Famma barcha khadamet AFI. Chniya eli t7tajha?',
    dz: 'كاين بزاف خدمات. واش هي اللي تحتاجها؟',
    ly: 'فيه عدة خدمات. شن هي اللي تحتاجها؟',
    de: 'Mehrere AFI-Dienste kommen in Frage. Welcher beschreibt Ihr Anliegen?',
    tr: 'Birkaç AFI hizmeti uygun olabilir. Hangisi ihtiyacınızı tanımlıyor?',
  },
  mortgage: {
    fr: "Pour un prêt bancaire, il vous faut l'**attestation d'insertion d'hypothèque** (fiche 19). Conditions, pièces, frais et lieu de dépôt viennent de la fiche officielle — en mode démonstration, ils ne sont pas affichés pour ne rien inventer.",
    en: 'For a bank loan you need the **mortgage registration certificate** (sheet 19). Conditions, documents, fees and filing office come from the official sheet — in demo mode they are not shown so nothing is made up.',
    ar: 'للحصول على قرض بنكي تحتاج إلى **شهادة إدراج رهن** (البطاقة 19). الشروط والوثائق والمعاليم ومكان الإيداع مصدرها البطاقة الرسمية — في الوضع التجريبي لا تُعرض حتى لا نختلق شيئًا.',
    tn: 'باش تاخذ كريدي من البنكة تلزمك **شهادة إدراج رهن** (البطاقة 19). الشروط والأوراق والمعاليم جايين من البطاقة الرسمية — في الديمو ما نورّيهمش باش ما نخترع شي.',
    tnz: "Bech te5ou crédit mel banka yelzmek **attestation d'insertion d'hypothèque** (fiche 19). Les conditions w l wra9 jeyin mel fiche officielle — fel démo ma nwarrihomch.",
    dz: 'باش تدي كريدي من البنكة لازمك **شهادة إدراج رهن** (البطاقة 19). الشروط والوراق جايين من البطاقة الرسمية.',
    ly: 'عشان القرض من المصرف يلزمك **شهادة إدراج رهن** (البطاقة 19). الشروط والأوراق من البطاقة الرسمية.',
    de: 'Für einen Bankkredit benötigen Sie die **Bescheinigung über die Eintragung einer Hypothek** (Blatt 19). Bedingungen, Unterlagen und Gebühren stammen aus dem offiziellen Blatt.',
    tr: 'Banka kredisi için **ipotek tescil belgesi** (form 19) gerekir. Koşullar, belgeler ve ücretler resmî formdan gelir.',
  },
  docs: {
    fr: "En zone de développement régional, vous disposez de **4 mois** après la lettre d'affectation : pièces, paiement, piquetage, puis contrat. La liste exacte des pièces vient de la fiche officielle « Acquisition d'un lot » (fiches 12 à 17).",
    en: 'In a regional development zone you have **4 months** after the allocation letter: documents, payment, staking, then contract. The exact list comes from the official “Lot acquisition” sheets (12 to 17).',
    ar: 'في منطقة التنمية الجهوية لديك **4 أشهر** بعد رسالة التخصيص: الوثائق، الدفع، التحديد، ثم العقد. القائمة الدقيقة من البطاقات الرسمية «اقتناء مقسم» (12 إلى 17).',
    tn: 'في التنمية الجهوية عندك **4 شهر** بعد جواب التخصيص: الأوراق، الخلاص، التحديد، وبعد العقد. الليستة الكاملة في البطاقات الرسمية «اقتناء مقسم» (12 لـ 17).',
    tnz: "Fel développement régional 3andek **4 chhor** ba3d lettre d'affectation: l wra9, el 5las, piquetage, ba3d el contrat.",
    dz: 'في التنمية الجهوية عندك **4 شهور** بعد رسالة التخصيص: الوراق، الخلاص، التحديد، ومن بعد العقد.',
    ly: 'في التنمية الجهوية عندك **4 شهور** بعد رسالة التخصيص: الأوراق، الدفع، التحديد، وبعدين العقد.',
    de: 'In einer Regionalförderzone haben Sie **4 Monate** nach dem Zuteilungsschreiben: Unterlagen, Zahlung, Absteckung, dann Vertrag.',
    tr: 'Bölgesel kalkınma bölgesinde tahsis yazısından sonra **4 ayınız** vardır: belgeler, ödeme, aplikasyon, ardından sözleşme.',
  },
  unknown: {
    fr: "Je n'ai pas cette information dans les données de l'AFI. Je préfère ne rien inventer : contactez l'AFI ou précisez votre demande.",
    en: "I don't have this information in AFI data. I'd rather not make anything up: contact AFI or rephrase your request.",
    ar: 'لا تتوفر لديّ هذه المعلومة في بيانات الوكالة. لا أريد أن أختلق شيئًا: اتصل بالوكالة أو وضّح طلبك.',
    tn: 'المعلومة هاذي موش عندي في داتا الوكالة. ما نحبش نخترع: عيّط للوكالة ولا وضّحلي شنوّة تحب.',
    tnz: "El ma3louma hedhi mouch 3andi fel data mta3 AFI. Ma n7ebech nkhtare3: 3ayet lel AFI walla wadha7li.",
    dz: 'هاذ المعلومة ما عنديش في داتا الوكالة. ما نحبش نخترع: اتصل بالوكالة ولا وضّحلي.',
    ly: 'المعلومة هذي ما عنديش في بيانات الوكالة. ما نبيش نخترع: كلّم الوكالة ولا وضّحلي.',
    de: 'Diese Information liegt in den AFI-Daten nicht vor. Ich erfinde nichts: Kontaktieren Sie die AFI oder präzisieren Sie Ihre Anfrage.',
    tr: 'Bu bilgi AFI verilerinde yok. Bir şey uydurmak istemem: AFI ile iletişime geçin veya talebinizi netleştirin.',
  },
  menu: {
    fr: ['Chercher un terrain', 'Proximité d’un port', 'Services de l’AFI', 'Avantages fiscaux'],
    en: ['Find land', 'Near a port', 'AFI services', 'Tax benefits'],
    ar: ['البحث عن أرض', 'قرب ميناء', 'خدمات الوكالة', 'الامتيازات الجبائية'],
    tn: ['نلوّج على أرض', 'قريب للبور', 'خدمات الوكالة', 'الامتيازات'],
    tnz: ['Nlawej 3la ardh', '9rib lel port', 'Khadamet AFI', 'Les avantages'],
    dz: ['نحوّس على أرض', 'قريب للبور', 'خدمات الوكالة', 'الامتيازات'],
    ly: ['ندوّر على أرض', 'قريب من الميناء', 'خدمات الوكالة', 'الامتيازات'],
    de: ['Grundstück suchen', 'Nähe Hafen', 'AFI-Dienste', 'Steuervorteile'],
    tr: ['Arsa bul', 'Limana yakın', 'AFI hizmetleri', 'Vergi avantajları'],
  },
  services: {
    fr: ["Attestation d'insertion d'hypothèque", 'Attestation de mainlevée', 'Attestation de situation foncière'],
    en: ['Mortgage registration certificate', 'Release certificate', 'Land status certificate'],
    ar: ['شهادة إدراج رهن', 'شهادة رفع اليد', 'شهادة في الوضعية العقارية'],
    tn: ['شهادة إدراج رهن', 'شهادة رفع اليد', 'شهادة الوضعية العقارية'],
    tnz: ['Attestation hypothèque', 'Attestation mainlevée', 'Situation foncière'],
    dz: ['شهادة إدراج رهن', 'شهادة رفع اليد', 'شهادة الوضعية العقارية'],
    ly: ['شهادة إدراج رهن', 'شهادة رفع اليد', 'شهادة الوضعية العقارية'],
    de: ['Hypothekenbescheinigung', 'Löschungsbescheinigung', 'Grundbuchstatus'],
    tr: ['İpotek tescil belgesi', 'İpotek fek belgesi', 'Tapu durum belgesi'],
  },
};

const PLACES = [
  { re: /(sfax|صفاقس|sfe9es|safa9es)/i, gov: 'Sfax' },
  { re: /(gab[eè]s|قابس|9abes)/i, gov: 'Gabès' },
  { re: /(kairouan|القيروان|9ayrawen)/i, gov: 'Kairouan' },
  { re: /(bizerte|بنزرت|benzart)/i, gov: 'Bizerte' },
  { re: /(nabeul|نابل|soliman)/i, gov: 'Nabeul' },
  { re: /(ben arous|بن عروس|mghira)/i, gov: 'Ben Arous' },
  { re: /(kasserine|القصرين)/i, gov: 'Kasserine' },
  { re: /(sidi bouzid|سيدي بوزيد)/i, gov: 'Sidi Bouzid' },
];

function pick(key, lang, script) {
  const tbl = T[key];
  if (lang === 'tn' && script === 'arabizi' && tbl.tnz) return tbl.tnz;
  return tbl[lang] ?? tbl.fr;
}

function surfaceFrom(text) {
  const m = text.replace(/\s/g, '').match(/(\d{3,6})(?:m²|m2|m|متر)?/i);
  return m ? Number(m[1]) : null;
}

let LOG_ID = 1000;

export async function mockChat({ message, history = [], lang = 'auto', contexte = {} }) {
  const t0 = performance.now();
  await new Promise((r) => setTimeout(r, 700 + Math.random() * 700));
  const { lang: dl, script } = detectLang(message, lang);
  const text = message.toLowerCase();
  const rtl = script === 'arabic';
  let lines = [];
  let zones = [];
  let action = 'menu';
  let choices = [];

  const lastBot = [...history].reverse().find((h) => h.role === 'assistant')?.content || '';
  const askedDocs = /(\[\[CHOIX:(Oui, la liste|Yes, the doc|نعم، قائمة|إيه، ليستة|Ey, liste|Ja, die|Evet))/.test(lastBot);

  const place = PLACES.find((p) => p.re.test(message));
  const wantsLand = /(terrain|lot|zone|ardh|أرض|ارض|9at3a|قطعة|مقسم|land|plot|grundst|arsa|m²|m2|\d{3,}|port|بور|ميناء|liman|hafen)/i.test(text);
  const wantsLoan = /(banque|banka|bank|بنك|البنكة|المصرف|prêt|pret|kredi|kredit|crédit|credit|كريدي|قرض|loan|hypoth)/i.test(text);
  const wantsDocs = /(pièces|pieces|wra9|أوراق|الأوراق|وثائق|documents|unterlagen|belge|combien de temps|how long|9addech|قدّاش|oui|yes|نعم|إيه|ey\b|ja\b|evet)/i.test(text);
  const ctxZone = contexte?.property?.zoneId ? DEMO_ZONES.find((z) => z.code_zone === contexte.property.zoneId) : null;

  const wantsCompare = /(compar|9aren|قارن|vergleich|karşılaştır)/i.test(text);
  const prevZoneIds = [...lastBot.matchAll(/\[\[ZONE:(\d+):/g)].map((m) => Number(m[1]));

  if (wantsCompare && prevZoneIds.length > 1) {
    action = 'compare_zones';
    zones = DEMO_ZONES.filter((z) => prevZoneIds.includes(z.code_zone));
    zones.forEach((z) => {
      const port = z.commodities.find((c) => c.type === 'port');
      lines.push(
        `- [[ZONE:${z.code_zone}:${z.zone_name_fr}]] — ${z.prix_m2_dt ?? '—'} DT/m² · ${z.available_lots_count} lots · ${
          port ? `port ${port.distance} km` : 'port —'
        }${z.zone_devReg === 1 ? ' · DR 85 %' : ''}`
      );
    });
    lines.push(`[[CHOIX:${pick('yesDocs', dl, script)}]]`);
  } else if (wantsLoan) {
    action = 'service_clarification';
    if (/hypoth|رهن|ipotek|hypothek|mortgage/i.test(text)) {
      action = 'service_info';
      lines.push(pick('mortgage', dl, script));
      lines.push('[[PDF:https://www.afi.nat.tn:Fiche 19 — source officielle AFI]]');
    } else {
      lines.push(pick('serviceAsk', dl, script));
      choices = pick('services', dl, script);
      choices.forEach((c) => lines.push(`[[CHOIX:${c}]]`));
    }
  } else if (askedDocs || (wantsDocs && !wantsLand)) {
    action = 'acquisition_docs_and_timeline';
    lines.push(pick('docs', dl, script));
    lines.push('[[PDF:/api/dossier/pdf:Pré-dossier investisseur (PDF)]]');
  } else if (wantsLand || ctxZone) {
    action = 'search_lots';
    const surface = surfaceFrom(message);
    const nearPort = /(port|بور|ميناء|liman|hafen)/i.test(text);
    zones = DEMO_ZONES.filter((z) => !place || z.governorate_fr === place.gov)
      .filter((z) => !surface || z.lots.some((l) => l.surface_m2 >= surface * 0.9) || (z.max_available_surface_m2 || 0) * 2 >= surface)
      .filter((z) => !nearPort || z.commodities.some((c) => c.type === 'port' && c.distance != null && c.distance <= 30));
    if (ctxZone && !place && !surface) zones = [ctxZone];
    if (nearPort) zones.sort((a, b) => (a.prix_m2_dt ?? 1e9) - (b.prix_m2_dt ?? 1e9));
    zones = zones.slice(0, 3);
    if (!zones.length) {
      action = 'out_of_scope';
      lines.push(pick('unknown', dl, script));
    } else {
      lines.push(pick('zonesIntro', dl, script)(zones.length, place?.gov));
      zones.forEach((z) => {
        const prix = z.prix_m2_dt != null ? `${z.prix_m2_dt} DT/m²` : '— DT/m²';
        lines.push(`- [[ZONE:${z.code_zone}:${z.zone_name_fr}]] — ${prix}, ${z.available_lots_count} lots${z.zone_devReg === 1 ? ' · DR' : ''}`);
        const lot = surface ? z.lots.find((l) => l.surface_m2 >= surface * 0.9) : z.lots[0];
        // Same format as backend agent.py: [[LOT:lot_num:label]], zone = preceding ZONE tag
        if (lot) lines.push(`  [[LOT:${lot.lot_num}:Lot ${lot.lot_num} (${lot.surface_m2} m², ${lot.lot_status})]]`);
      });
      if (zones.some((z) => z.zone_devReg === 1)) lines.push(pick('drNote', dl, script));
      choices = [pick('yesDocs', dl, script), pick('compareBtn', dl, script)];
      choices.forEach((c) => lines.push(`[[CHOIX:${c}]]`));
    }
  } else {
    lines.push(pick('unknown', dl, script));
    choices = pick('menu', dl, script);
    choices.forEach((c) => lines.push(`[[CHOIX:${c}]]`));
  }

  return {
    message: lines.join('\n'),
    detected_lang: dl,
    script,
    rtl,
    zones,
    lots: [],
    comparison: null,
    cost_estimate: null,
    activity_check: null,
    choices,
    sources: [{ title: 'Données de démonstration (front-end)', url: '' }],
    ontology_reasoning: {},
    provider: 'mock',
    routed_model: 'demo-frontend',
    routing_reason: 'demo',
    latency_ms: Math.round(performance.now() - t0),
    log_id: ++LOG_ID,
    action,
  };
}
