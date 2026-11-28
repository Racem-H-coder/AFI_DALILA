// The 8 languages of the cahier des charges (section IV.3).
// `code` is the value sent as `lang` to POST /carte/chatbot.
// `speech` is the BCP-47 code used for recognition/synthesis (Web Speech API).
// `ttsFallback` is used when the browser has no voice for the dialect (BF8).
export const LANGUAGES = [
  { code: 'tn', label: 'Tounsi', native: 'تونسي', speech: 'ar-TN', ttsFallback: 'ar-SA', dir: 'rtl', flag: 'TN' },
  { code: 'fr', label: 'Français', native: 'Français', speech: 'fr-FR', dir: 'ltr', flag: 'FR' },
  { code: 'en', label: 'English', native: 'English', speech: 'en-US', dir: 'ltr', flag: 'EN' },
  { code: 'ar', label: 'العربية', native: 'العربية', speech: 'ar-SA', dir: 'rtl', flag: 'AR' },
  { code: 'dz', label: 'Dziri', native: 'دزيري', speech: 'ar-DZ', ttsFallback: 'ar-SA', dir: 'rtl', flag: 'DZ' },
  { code: 'ly', label: 'Libi', native: 'ليبي', speech: 'ar-LY', ttsFallback: 'ar-SA', dir: 'rtl', flag: 'LY' },
  { code: 'de', label: 'Deutsch', native: 'Deutsch', speech: 'de-DE', dir: 'ltr', flag: 'DE' },
  { code: 'tr', label: 'Türkçe', native: 'Türkçe', speech: 'tr-TR', dir: 'ltr', flag: 'TR' },
];

export const LANG_BY_CODE = Object.fromEntries(LANGUAGES.map((l) => [l.code, l]));

export function isRtl(code) {
  return LANG_BY_CODE[code]?.dir === 'rtl';
}
