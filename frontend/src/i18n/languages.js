// Site languages: Tunisian, French, English and Arabic.
// `code` is the value sent as `lang` to POST /carte/chatbot.
// `speech` is the BCP-47 code used for recognition/synthesis (Web Speech API).
// `ttsFallback` is used when the browser has no voice for the dialect (BF8).
export const LANGUAGES = [
  { code: 'tn', label: 'Tounsi', native: 'تونسي', speech: 'ar-TN', ttsFallback: 'ar-SA', dir: 'rtl', flag: 'TN' },
  { code: 'fr', label: 'Français', native: 'Français', speech: 'fr-FR', dir: 'ltr', flag: 'FR' },
  { code: 'en', label: 'English', native: 'English', speech: 'en-US', dir: 'ltr', flag: 'EN' },
  { code: 'ar', label: 'العربية', native: 'العربية', speech: 'ar-SA', dir: 'rtl', flag: 'AR' },
];

export const LANG_BY_CODE = Object.fromEntries(LANGUAGES.map((l) => [l.code, l]));

export function isRtl(code) {
  return LANG_BY_CODE[code]?.dir === 'rtl';
}
