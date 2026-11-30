import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Globe } from 'lucide-react';
import { LANGUAGES, LANG_BY_CODE } from '../../i18n/languages';
import { useApp } from '../../state/AppContext';

// compact: true = always the short code; 'auto' (default) = short code below 1280px, full name above.
export default function LanguageSelector({ compact = 'auto', tone = 'light' }) {
  const { lang, setLang, t } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onDoc = (e) => !ref.current?.contains(e.target) && setOpen(false);
    const onKey = (e) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const current = LANG_BY_CODE[lang] || LANG_BY_CODE.fr;
  const btn =
    tone === 'dark'
      ? 'border-white/30 bg-white/10 text-white hover:bg-white/20'
      : 'border-afi-mist bg-white text-afi-deep hover:bg-afi-ice';

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        className={`flex items-center gap-1.5 rounded-xl border px-3 py-2 text-sm font-semibold ${btn}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={t('common.language')}
        onClick={() => setOpen((o) => !o)}
      >
        <Globe size={16} aria-hidden />
        {compact === true ? (
          <span>{current.flag}</span>
        ) : (
          <>
            <span className="xl:hidden">{current.flag}</span>
            <span className="hidden xl:inline">{current.native}</span>
          </>
        )}
        <ChevronDown size={14} aria-hidden className={`transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <ul
          role="listbox"
          aria-label={t('common.language')}
          className="absolute end-0 z-[1200] mt-2 w-52 overflow-hidden rounded-xl border border-afi-mist bg-white py-1 shadow-lift"
        >
          {LANGUAGES.map((l) => (
            <li key={l.code}>
              <button
                type="button"
                role="option"
                aria-selected={l.code === lang}
                dir={l.dir}
                onClick={() => {
                  setLang(l.code);
                  setOpen(false);
                }}
                className={`flex w-full items-center justify-between gap-3 px-3 py-2 text-sm hover:bg-afi-ice ${
                  l.code === lang ? 'font-bold text-afi-deep' : 'text-afi-ink'
                }`}
              >
                <span className="flex items-center gap-2">
                  <span className="w-7 rounded bg-afi-ice px-1 text-center text-[10px] font-bold text-afi-teal">{l.flag}</span>
                  {l.native}
                </span>
                {l.code === lang && <Check size={15} className="text-afi-green" aria-hidden />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
