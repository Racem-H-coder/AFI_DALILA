import React, { useId, useMemo, useState } from 'react';
import { Check, EyeOff, Plus, Search as SearchIcon } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { zoneItem, zoneKey } from '../../lib/compareItems';

const norm = (s) => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

// Search box over every AFI zone (including those off the public map) to add
// zones to the comparison. Keyboard: ↑ ↓ to move, Enter to add, Esc to close.
export default function AddItemSearch({ zones }) {
  const { t, isCompared, toggleCompare } = useApp();
  const [q, setQ] = useState('');
  const [open, setOpen] = useState(false);
  const [idx, setIdx] = useState(0);
  const listId = useId();

  const matches = useMemo(() => {
    const n = norm(q);
    const list = zones.filter((z) => !n || [z.zone_name_fr, z.zone_name_ar, z.governorate_fr].some((v) => norm(v).includes(n)));
    return list.sort((a, b) => a.zone_name_fr.localeCompare(b.zone_name_fr)).slice(0, 40);
  }, [zones, q]);

  const add = (z) => {
    if (!isCompared(zoneKey(z.code_zone))) toggleCompare(zoneItem(z));
    setQ('');
    setIdx(0);
  };

  const onKey = (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setOpen(true);
      setIdx((i) => Math.min(i + 1, matches.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setIdx((i) => Math.max(i - 1, 0));
    } else if (e.key === 'Enter' && open && matches[idx]) {
      e.preventDefault();
      add(matches[idx]);
    } else if (e.key === 'Escape') setOpen(false);
  };

  return (
    <div className="relative z-40 w-full max-w-md">
      <label className="relative block">
        <span className="sr-only">{t('compare.add')}</span>
        <SearchIcon size={16} className="pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden />
        <input
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={open && matches[idx] ? `${listId}-${idx}` : undefined}
          className="input ps-9"
          placeholder={t('compare.addPh', { n: zones.length })}
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setOpen(true);
            setIdx(0);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={onKey}
        />
      </label>
      {open && (
        <ul id={listId} role="listbox" className="absolute start-0 top-full z-50 mt-1 max-h-72 w-full overflow-y-auto overscroll-contain rounded-xl border border-afi-mist bg-white py-1 shadow-lift">
          {matches.map((z, i) => {
            const inCmp = isCompared(zoneKey(z.code_zone));
            return (
              <li
                key={z.code_zone}
                id={`${listId}-${i}`}
                role="option"
                aria-selected={i === idx}
                onMouseDown={(e) => {
                  e.preventDefault();
                  add(z);
                }}
                onMouseEnter={() => setIdx(i)}
                className={`flex cursor-pointer items-center gap-2 px-3 py-2 text-sm ${i === idx ? 'bg-afi-ice' : ''}`}
              >
                {inCmp ? <Check size={14} className="text-afi-green" aria-hidden /> : <Plus size={14} className="text-afi-teal" aria-hidden />}
                <span className="min-w-0 flex-1 truncate font-semibold">{z.zone_name_fr}</span>
                <span className="text-xs text-slate-500">{z.governorate_fr}</span>
                {z.zone_show === 0 && <EyeOff size={12} className="text-slate-400" aria-label={t('compare.hidden')} />}
              </li>
            );
          })}
          {matches.length === 0 && <li className="px-3 py-2 text-sm italic text-slate-500">{t('common.noResults')}</li>}
        </ul>
      )}
    </div>
  );
}
