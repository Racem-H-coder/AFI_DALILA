// Local recognition of Dalila's predefined commands (French, English, Arabic).
// These never go to the AI backend: they are matched here and run in the
// frontend. Anything else returns null and goes to the existing chatbot.
// Patterns are written on a normalized text: lower case, no accents, no
// punctuation, Arabic without diacritics, and without the wake word "Dalila".

export function normalize(text) {
  return String(text || '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '') // Latin accents
    .normalize('NFC') // recompose Arabic letters with hamza (NFD splits them)
    .replace(/ئ/g, 'ي')
    .replace(/ؤ/g, 'و')
    .replace(/[ً-ٕـ]/g, '') // Arabic diacritics, hamza marks and tatweel
    .replace(/[أإآ]/g, 'ا')
    .replace(/ى/g, 'ي')
    .replace(/ة(?=\s|$)/g, 'ه')
    .replace(/[’'`]/g, ' ')
    .replace(/[^\p{L}\p{N}\s-]/gu, ' ')
    .replace(/\b(dalila|dalilah|delila|dalida)\b/g, ' ')
    .replace(/دليله|دليلا/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

const any = (...res) => (s) => res.some((r) => r.test(s));
const none = (...res) => (s) => !res.some((r) => r.test(s));

const OFF = /\b(desactiv\w*|enleve\w*|retire\w*|supprim\w*|coupe\w*|eteins|eteindre|arrete\w* le|annule\w*|disable|turn off|switch off|deactivate|remove|no more)\b|(الغ|اوقف|عطل|ازل|اطف|اقطع|بلا|بدون)/;
// Words naming a setting: "arrête le contraste" is a setting, not "stop reading".
const FEATURE = /\b(contraste|contrast|texte|text|curseur|cursor|liens|links|police|font|interligne|spacing|daltoni\w*|focus|mode lecture|reading mode|lecture automatique|automatic reading|boutons|buttons)\b|(تباين|النص|الموشر|الروابط|الخط|وضع القراءه|القراءه التلقائيه)/;
const TEXT = /\b(texte|textes|ecriture|police|caracteres|lettres|text|font|letters|writing)\b|(النص|الخط|الكتابه|الحروف)/;

// Order matters: the first match wins (specific before general).
const RULES = [
  // --- panel / reset / help ---
  // "réinitialiser le texte" is handled by textReset below.
  { action: 'reset', test: (s) => !TEXT.test(s) && /\b(reinitialis\w*|remet\w* tout|reset)\b|(اعاده الضبط|اعيدي الضبط|اعد الضبط|ارجع الاعدادات)/.test(s) },
  { action: 'closePanel', test: any(/\b(ferme|fermer|cache|close|hide)\b.*\b(accessibilite|panneau|accessibility|panel)\b/, /(اغلق|اغلقي|سكر).*(الوصول|اللوحه)/) },
  { action: 'openPanel', test: any(/\b(ouvr\w*|affiche\w*|montre\w*|open|show)\b.*\b(accessibilite|accessibility)\b/, /(افتح|افتحي).*(الوصول)/) },

  // --- reading (before navigation: "lis cette page" is not "open the page") ---
  { action: 'pause', test: any(/\bpause\b/, /توقف موقت|وقفه|ايقاف موقت/) },
  { action: 'resume', test: any(/\b(repren\w*|continu\w*|poursui\w*|resume|continue|keep reading|go on)\b/, /(استانف|استانفي|واصل|واصلي|كمل|كملي|استمر|استمري)/) },
  { action: 'stop', test: (s) => !FEATURE.test(s) && any(/\b(arret\w*|stop\w*|cess\w*|tais toi|tais-toi|silence|be quiet|shut up|quiet)\b/, /(توقف|توقفي|اسكت|اسكتي|اوقف القراءه|بركا)/)(s) },
  { action: 'slower', test: any(/\b(plus lent\w*|moins vite|ralenti\w*|lentement|doucement|slower|slow down|more slowly)\b/, /(ابطا|ببطء|بشويه|بالشوي|على مهلك)/) },
  { action: 'faster', test: any(/\b(plus vite|plus rapide\w*|accelere\w*|faster|speed up|quicker)\b/, /(اسرع|بسرعه|فيسع)/) },
  { action: 'readHeadings', test: any(/\b(lis|lire|lit|read)\b.*\b(titres|headings|titles)\b/, /(اقرا|اقري).*(العناوين)/) },
  { action: 'readSelection', test: any(/\b(lis|lire|lit|read)\b.*\b(selection|selectionne|selected)\b/, /(اقرا|اقري).*(المحدد|التحديد)/) },
  { action: 'read', test: any(/\b(lis|lire|lisez|lit|lecture de|lis moi|read|read aloud|read out)\b.*\b(page|contenu|tout|ecran|content|screen|everything|this)\b/, /^(lis moi|lis|read|read it|read to me)$/, /(اقرا|اقري|اقراي|قرا|قراي).*(الصفحه|المحتوي|كل شي|هذا)|^(اقرا|اقري)$/) },
  { action: 'autoOn', test: (s) => /\b(lecture automatique|automatic reading|auto read)\b|القراءه التلقائيه/.test(s) && none(OFF)(s) },
  { action: 'autoOff', test: (s) => /\b(lecture automatique|automatic reading|auto read)\b|القراءه التلقائيه/.test(s) && OFF.test(s) },

  // --- text size ---
  { action: 'textReset', test: (s) => TEXT.test(s) && /\b(normal\w*|origine|initial\w*|reinitialis\w*|defaut|default|reset)\b|(عادي|الاصلي)/.test(s) },
  { action: 'textDown', test: (s) => (TEXT.test(s) || /\b(dezoom\w*|zoom out)\b/.test(s)) && /\b(redui\w*|diminu\w*|rapetiss\w*|plus petit\w*|moins grand|smaller|decrease|reduce|shrink|zoom out|dezoom\w*)\b|(صغر|صغري|تصغير|قلل|قللي|نقص|انقص|اصغر)/.test(s) },
  { action: 'textUp', test: (s) => (TEXT.test(s) || /\b(zoom\w*)\b/.test(s)) && /\b(agrandi\w*|augment\w*|grossi\w*|plus grand\w*|plus gros\w*|bigger|larger|increase|enlarge|zoom\w*|grand\w*|big|large)\b|(كبر|كبري|تكبير|زيد|زيدي|زياده|اكبر|كبير)/.test(s) },

  // --- contrast ---
  { action: 'contrastOff', test: (s) => /\b(contraste|contrast)\b|تباين/.test(s) && (OFF.test(s) || /\b(normal|standard)\b|عادي/.test(s)) },
  { action: 'contrastDark', test: (s) => /\b(contraste|contrast|mode)\b.*\b(sombre|noir|fonce|dark|black)\b|\b(dark|sombre) (mode|contrast)\b|(تباين|الوضع).*(داكن|مظلم|اسود|ليلي)/.test(s) },
  { action: 'contrastLight', test: (s) => /\b(contraste|contrast)\b.*\b(clair|blanc|light|white)\b|تباين.*(فاتح|ابيض)/.test(s) },
  { action: 'contrastHigh', test: any(/\b(contraste|contrast)\b/, /تباين/) },

  // --- color blindness ---
  { action: 'cbOff', test: (s) => /\b(daltoni\w*|color ?blind\w*|correction des couleurs|color correction)\b|عمى الالوان|تصحيح الالوان/.test(s) && OFF.test(s) },
  { action: 'cb:protanopia', test: any(/\bprotan\w*\b/, /عمى الاحمر/) },
  { action: 'cb:deuteranopia', test: any(/\bdeuteran\w*\b/, /عمى الاخضر/) },
  { action: 'cb:tritanopia', test: any(/\btritan\w*\b/, /عمى الازرق/) },

  // --- interface ---
  { action: 'readingOff', test: (s) => /\b(mode lecture|lecture simplifiee|reading mode|simplified reading)\b|وضع القراءه/.test(s) && OFF.test(s) },
  { action: 'readingOn', test: any(/\b(mode lecture|lecture simplifiee|reading mode|simplified reading)\b/, /وضع القراءه/) },
  { action: 'cursorOff', test: (s) => /\b(curseur|cursor|pointeur|pointer)\b|الموشر/.test(s) && (OFF.test(s) || /\b(normal|redui\w*|plus petit|smaller)\b|(عادي|صغر)/.test(s)) },
  { action: 'cursorOn', test: any(/\b(curseur|cursor|pointeur|pointer)\b/, /الموشر/) },
  { action: 'linksOff', test: (s) => /\b(liens|links)\b|الروابط/.test(s) && OFF.test(s) },
  { action: 'linksOn', test: any(/\b(surlign\w*|souligne\w*|met\w* en evidence|highlight)\b.*\b(liens|links)\b/, /(ابرز|ابرزي).*(الروابط)/) },
  { action: 'clickablesOff', test: (s) => /\b(boutons|cliquables|buttons|clickable)\b/.test(s) && OFF.test(s) },
  { action: 'clickablesOn', test: any(/\b(surlign\w*|met\w* en evidence|highlight)\b.*\b(boutons|cliquables|buttons|clickable)\b/, /(ابرز|ابرزي).*(الازرار|العناصر)/) },
  { action: 'spacingOff', test: (s) => /\b(interligne|espace\w*|spacing)\b|تباعد/.test(s) && (OFF.test(s) || /\b(normal|redui\w*)\b/.test(s)) },
  { action: 'spacingOn', test: any(/\binterligne\b|\bespac\w* (entre )?(les )?lignes\b|\bline spacing\b|\bspace between lines\b/, /تباعد الاسطر/) },
  { action: 'fontOff', test: (s) => /\b(police lisible|readable font)\b|الخط السهل/.test(s) && OFF.test(s) },
  { action: 'fontOn', test: any(/\b(police lisible|police plus lisible|readable font|dyslexi\w*)\b/, /الخط السهل/) },
  { action: 'focusOn', test: any(/\bfocus\b/, /التركيز/) },

  // --- navigation ---
  { action: 'back', test: any(/\b(page precedente|reviens en arriere|retour en arriere|go back|previous page|back)\b/, /(الصفحه السابقه|ارجع للخلف|ارجعي للخلف)/) },
  { action: 'scrollDown', test: any(/\b(descend\w*|defil\w* vers le bas|plus bas|scroll down|go down)\b/, /(انزل|انزلي|لتحت)/) },
  { action: 'scrollUp', test: any(/\b(monte\w*|remont\w*|defil\w* vers le haut|plus haut|scroll up|go up)\b/, /(اطلع|اطلعي|اصعد|اصعدي|لفوق)/) },
];

// Help is checked first: "aide-moi à naviguer" must not open the "aides" (advantages) page.
const HELP = /\b(aide|aider|aidez)\b.*\bnavig\w*|\bque (peux|pouvez|sais) tu faire\b|\bque peux-tu faire\b|\b(liste des |quelles )?commandes\b|\bcomment naviguer\b|\bhelp me (navigate|move)\b|^help$|\bwhat can you do\b|\bcommands\b|(ساعد|ساعديني|عاوني).*(تنقل|التنقل)|ماذا يمكنك|شنوه تنجم|الاوامر/;
const NAV_VERB = /\b(va|vas|aller|allez|allons|ouvr\w*|affich\w*|montre\w*|retourn\w*|reviens|revenir|emmene\w*|amene\w*|navigu\w*|direction|go|open|take me|show|bring me|back to|return)\b|(اذهب|اذهبي|افتح|افتحي|ارجع|ارجعي|روح|روحي|خذني|وريني|اعرض|اعرضي|انتقل|انتقلي)/;
const NAV_TARGETS = [
  { page: 'home', re: /\b(accueil|page d accueil|home|homepage|start page|debut)\b|(رييسيه|بدايه)/ },
  // "Zones" alone is not enough: "montre-moi les zones à Sfax" is a question for the chatbot.
  { page: 'search', re: /\b(zones? industrielles?|page des (zones|terrains)|page (de )?recherche|trouver un terrain|recherche de terrain|industrial zones?|find land|land page|zones page|search page)\b|(مناطق الصناعيه|منطقه الصناعيه|صفحه المناطق|صفحه البحث|بحث عن ارض)/ },
  { page: 'advantages', re: /\b(avantages?|incitations?|advantages?|incentives?|benefits)\b|(امتيازات|حوافز|امتياز)/ },
  { page: 'services', re: /\b(demarches?|procedures?|services?|formalites)\b|(اجراءات|خدمات)/ },
  { page: 'compare', re: /\b(compar\w*)\b|(مقارنه|قارن)/ },
  { page: 'chat', re: /\b(chat|discussion|conversation|discuter|parler a|talk to)\b|(محادثه|دردشه)/ },
];

/** { action, arg } for a predefined command, or null (→ existing chatbot). */
export function parseCommand(text) {
  const s = normalize(text);
  if (!s) return null;
  if (HELP.test(s)) return { action: 'help' };
  // Navigation needs a verb ("ouvre", "va à", "retourne"…) and a page name, so a
  // question like "quelles zones industrielles à Sfax ?" still goes to the chatbot.
  if (NAV_VERB.test(s) && !/\b(lis|lire|read)\b|اقرا/.test(s)) {
    const target = NAV_TARGETS.find((n) => n.re.test(s));
    if (target && !/\b(contraste|contrast|texte|curseur|cursor|accessibilite|accessibility)\b|(تباين|النص|المؤشر|الوصول)/.test(s)) {
      return { action: 'nav', arg: target.page };
    }
  }
  // A long sentence is a question for the chatbot, not a command.
  if (s.split(' ').length > 9) return null;
  for (const r of RULES) {
    if (r.test(s)) {
      const [action, arg] = r.action.split(':');
      return { action, arg };
    }
  }
  return null;
}

/** Example commands shown (and clickable) in the panel. */
export const EXAMPLES = {
  fr: ['Dalila, agrandir le texte', 'Dalila, activer le contraste élevé', 'Dalila, lis cette page', 'Dalila, parle plus lentement', 'Dalila, ouvre la page des zones industrielles', 'Dalila, aide-moi à naviguer'],
  en: ['Dalila, bigger text', 'Dalila, turn on high contrast', 'Dalila, read this page', 'Dalila, slower', 'Dalila, open the industrial zones page', 'Dalila, help me navigate'],
  ar: ['دليلة، كبّري النص', 'دليلة، فعّلي التباين', 'دليلة، اقرئي الصفحة', 'دليلة، تكلمي ببطء', 'دليلة، افتحي صفحة المناطق الصناعية', 'دليلة، ساعديني في التنقل'],
};
