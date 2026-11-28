// Dalila's answers → a sequence for the 3D signing avatar (dalila-sign-avatar.js).
//
// "Key signs + fingerspelling", built to never mislead:
// - A word gets a whole-word sign only when it really has that meaning
//   (strict list below, French / English / Arabic). No word is turned into a
//   sign of another meaning ("zone", "gouvernorat" are not "TERRAIN").
// - Negation is signed NON only inside a real negation ("n'avez pas").
// - Names are fingerspelled: proper names, acronyms (AFI, APII) and the 24
//   governorates wherever they are in the sentence.
// - Every number is signed, digit by digit.
// - A question ends with the QUESTION sign.
// - Words with no sign are not signed; the captions always show the full text.
// Each sign keeps the index of its word, so the captions follow the hands.
//
// The manual alphabet and the number handshapes must be validated by an LSF
// signer (the kit's alphabet is labelled SGB-FSS, the Swiss-German one).

import { SGB_ALPHABET, SIGN_GLOSSES, OPEN_PALM, REST_L, makePose } from './dalila-sign-avatar.js';

const strip = (s) => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '');
const lower = (s) => strip(s).toLowerCase();

// Whole-word signs of the kit, with the words that really mean them.
const SIGN_WORDS = {
  BONJOUR: ['bonjour', 'bonsoir', 'salut', 'hello', 'hi', 'marhba', 'ahla', 'aslema', 'مرحبا', 'اهلا', 'أهلا', 'السلام'],
  BIENVENUE: ['bienvenue', 'welcome', 'بكم'],
  JE: ['je', "j'", 'j’', 'moi', 'i', 'me', 'انا', 'أنا'],
  VOUS: ['vous', 'tu', 'toi', 'you', 'انت', 'أنت', 'انتم', 'أنتم'],
  OUI: ['oui', 'yes', 'نعم', 'ايه', 'إيه'],
  NON: ['non', 'no', 'jamais', 'aucun', 'aucune', 'never', 'لا'],
  MERCI: ['merci', 'thanks', 'thank', 'شكرا', 'شكراً', 'يعيشك'],
  AIDE: ['aide', 'aides', 'aider', 'subvention', 'subventions', 'prime', 'primes', 'help', 'subsidy', 'subsidies', 'مساعدة', 'منحة', 'منح'],
  TERRAIN: ['terrain', 'terrains', 'parcelle', 'parcelles', 'land', 'plot', 'plots', 'أرض', 'ارض', 'الأرض', 'الارض', 'أراضي', 'اراضي', 'الأراضي', 'الاراضي'],
  TRAVAIL: ['travail', 'travailler', 'work', 'عمل', 'العمل'],
  PRIX: ['prix', 'tarif', 'tarifs', 'cout', 'couts', 'price', 'prices', 'cost', 'costs', 'سعر', 'السعر', 'الأسعار', 'الاسعار', 'ثمن'],
  DOSSIER: ['dossier', 'dossiers', 'document', 'documents', 'file', 'files', 'ملف', 'الملف', 'وثائق', 'الوثائق'],
  COMPRENDRE: ['comprendre', 'comprends', 'comprend', 'compris', 'understand', 'افهم', 'أفهم', 'فهمت'],
  DISPONIBLE: ['disponible', 'disponibles', 'available', 'متاح', 'متاحة', 'متوفر', 'متوفرة'],
  QUESTION: ['question', 'questions', 'سؤال'],
};
const WORD_TO_SIGN = new Map();
for (const [gloss, words] of Object.entries(SIGN_WORDS)) words.forEach((w) => WORD_TO_SIGN.set(lower(w), gloss));

const GOVERNORATES = new Set(
  ['tunis', 'ariana', 'ben arous', 'manouba', 'nabeul', 'zaghouan', 'bizerte', 'beja', 'jendouba', 'kef', 'siliana', 'sousse',
    'monastir', 'mahdia', 'sfax', 'kairouan', 'kasserine', 'sidi', 'bouzid', 'gabes', 'medenine', 'tataouine', 'gafsa', 'tozeur', 'kebili']
);
const ROMAN = { I: 1, II: 2, III: 3, IV: 4, V: 5, VI: 6, VII: 7, VIII: 8, IX: 9, X: 10 };
const NEGATION_START =/^(ne|n['’]|not|don['’]t|doesn['’]t|isn['’]t)$/i;

// ---------- hands ----------
const RIGHT_POS = [-0.24, 0.02, 0.56];
const LEFT_POS = [0.24, 0.02, 0.56];
const mirrorRot = ([x, y, z]) => [x, -y, -z];
const THUMB_OUT = [0.02, 0.02, 0.02, 0.68, 0.15];
const STRAIGHT = (spread) => [0.02, 0.02, 0.02, spread];

// Number handshapes, counting from the thumb as in LSF (to be validated by a signer).
const DIGIT_HANDS = {
  0: { rot: SGB_ALPHABET.O.rot, pose: SGB_ALPHABET.O.pose },
  1: { rot: [0.0, -0.08, 0.0], pose: makePose({ t: THUMB_OUT }) },
  2: { rot: [0.0, -0.08, 0.0], pose: makePose({ t: THUMB_OUT, i: STRAIGHT(0.05) }) },
  3: { rot: [0.0, -0.08, 0.0], pose: makePose({ t: THUMB_OUT, i: STRAIGHT(0.12), m: STRAIGHT(-0.06) }) },
  4: { rot: [0.0, -0.08, 0.0], pose: makePose({ t: SGB_ALPHABET.B.pose.t, i: STRAIGHT(0.2), m: STRAIGHT(0.06), r: STRAIGHT(-0.06), p: STRAIGHT(-0.2) }) },
  5: { rot: [0.0, -0.08, 0.0], pose: OPEN_PALM },
};

function digitFrames(digits) {
  return digits.map((d, k) => {
    const n = Number(d);
    const head = [0.012 * (k % 2 ? 1 : -1), 0.01, 0.01];
    if (n <= 5) {
      const h = DIGIT_HANDS[n];
      return { dur: 560, letter: d, li: k, r: { pos: RIGHT_POS, rot: h.rot, pose: h.pose }, l: REST_L, head };
    }
    // 6..9: five on one hand, the rest on the other.
    const h = DIGIT_HANDS[n - 5];
    return {
      dur: 640,
      li: k,
      letter: d,
      r: { pos: RIGHT_POS, rot: h.rot, pose: h.pose },
      l: { pos: LEFT_POS, rot: mirrorRot(DIGIT_HANDS[5].rot), pose: OPEN_PALM },
      head,
    };
  });
}

function spellFrames(letters) {
  const frames = [];
  [...letters].forEach((ch, i) => {
    const spec = SGB_ALPHABET[ch];
    if (!spec) return;
    const pos = [RIGHT_POS[0] - (i % 2) * 0.012, RIGHT_POS[1], RIGHT_POS[2]];
    const head = [0.015 * (i % 2 ? 1 : -1), 0.01, 0.015];
    if (spec.motion) {
      spec.motion.forEach((step) =>
        frames.push({
          dur: 280,
          li: i,
          letter: ch,
          r: {
            pos: [pos[0] + step.dPos[0], pos[1] + step.dPos[1], pos[2] + step.dPos[2]],
            rot: [spec.rot[0] + step.dRot[0], spec.rot[1] + step.dRot[1], spec.rot[2] + step.dRot[2]],
            pose: spec.pose,
          },
          l: REST_L,
          head,
        })
      );
    } else frames.push({ dur: 480, letter: ch, li: i, r: { pos, rot: spec.rot, pose: spec.pose }, l: REST_L, head });
  });
  return frames;
}

/** Caption words: [{ w, si (sentence), start, end }] and sentences. */
export function tokenizeAnswer(text) {
  const sentences = text.match(/[^.!?؟…\n]+[.!?؟…]*/g)?.map((s) => s.trim()).filter(Boolean) || [text];
  const words = [];
  let offset = 0;
  sentences.forEach((s, si) => {
    const start = text.indexOf(s, offset);
    offset = start + s.length;
    const re = /\S+/g;
    let m;
    while ((m = re.exec(s))) words.push({ w: m[0], si, start: start + m.index, end: start + m.index + m[0].length });
  });
  return { sentences, words };
}

/**
 * Builds the signing sequence for an answer.
 * Returns { sequence: [gloss with { kind, label, wordIndex, frames }], words, sentences, signedWords: Set }.
 */
export function buildSignSequence(text) {
  const { sentences, words } = tokenizeAnswer(text);
  const sequence = [];
  const signedWords = new Set();
  let negation = false;
  let lastSentence = -1;
  let lastKey = '';

  const push = (item) => {
    const key = `${item.kind}:${item.label}`;
    if (key === lastKey && item.kind === 'sign') return; // "terrain terrains": once
    lastKey = key;
    sequence.push(item);
    signedWords.add(item.wordIndex);
  };

  words.forEach((word, idx) => {
    if (word.si !== lastSentence) {
      negation = false;
      lastSentence = word.si;
    }
    const core = word.w.replace(/^[«"“'(\[]+|[»"”')\].,;:!?؟…،؛]+$/g, '').replace(/\(s\)$/i, '');
    const key = lower(core);
    const first = idx === 0 || words[idx - 1].si !== word.si;

    if (NEGATION_START.test(core) || /^n['’]/i.test(core)) negation = true;

    // Roman numerals in names ("Gabes I & II & III"): numbers, not the pronoun "I".
    const prev = idx > 0 ? words[idx - 1].w.replace(/[^\p{L}&]/gu, '') : '';
    const roman = ROMAN[core];
    if (roman && !first && (/^[A-ZÀ-Ý]/.test(prev) || prev === '&' || /^(et|and)$/i.test(prev))) {
      push({ kind: 'number', label: String(roman), wordIndex: idx, frames: digitFrames(String(roman).split('')) });
      return;
    }
    // English "I" is the pronoun only before a lower-case word ("I found").
    if (core === 'I' && !/^[a-z]/.test(words[idx + 1]?.w || '')) return;

    // Numbers: every digit, in order.
    const digits = core.match(/\d/g);
    if (digits) {
      push({ kind: 'number', label: digits.join(''), wordIndex: idx, frames: digitFrames(digits) });
    } else if (WORD_TO_SIGN.has(key)) {
      push({ kind: 'sign', label: WORD_TO_SIGN.get(key), wordIndex: idx, frames: SIGN_GLOSSES[WORD_TO_SIGN.get(key)].frames });
    } else if ((key === 'pas' || key === 'plus') && negation) {
      push({ kind: 'sign', label: 'NON', wordIndex: idx, frames: SIGN_GLOSSES.NON.frames });
      negation = false;
    } else {
      // Names: governorates anywhere; capitalised words (not sentence-initial); acronyms.
      const latin = strip(core).toUpperCase().replace(/[^A-Z]/g, '');
      const isAcronym = /^[A-Z]{2,}$/.test(core);
      const isName = /^[A-ZÀ-Ý][a-zà-ÿ'’-]+$/.test(core) && !first;
      if (latin.length >= 2 && (GOVERNORATES.has(key) || isAcronym || isName)) {
        push({ kind: 'spell', label: latin, wordIndex: idx, frames: spellFrames(latin) });
      }
    }

    // End of a question: the QUESTION sign.
    const last = idx === words.length - 1 || words[idx + 1].si !== word.si;
    if (last && /[?؟]\s*$/.test(sentences[word.si] || '')) {
      push({ kind: 'sign', label: 'QUESTION', wordIndex: idx, frames: SIGN_GLOSSES.QUESTION.frames });
    }
  });

  return { sequence, words, sentences, signedWords };
}
