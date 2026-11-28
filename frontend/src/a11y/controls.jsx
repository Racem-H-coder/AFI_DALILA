import React, { useId } from 'react';
import { Check } from 'lucide-react';

// Reusable controls of the accessibility center. Native semantics first
// (button role="switch", radio inputs, range input) so keyboards and screen
// readers work without extra code; the state is always written in text too,
// never shown by color alone.

/** On/off option: icon, title, description, switch. */
export function SwitchRow({ icon: Icon, title, desc, checked, onChange, onLabel, offLabel }) {
  const id = useId();
  return (
    <div className="flex items-start gap-3 rounded-2xl border border-afi-mist bg-white p-3">
      <span className="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-afi-ice text-afi-deep" aria-hidden>
        <Icon size={18} />
      </span>
      <div className="min-w-0 flex-1">
        <p id={`${id}-t`} className="text-sm font-bold text-afi-ink">{title}</p>
        {desc && <p id={`${id}-d`} className="mt-0.5 text-xs leading-relaxed text-slate-600">{desc}</p>}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-labelledby={`${id}-t`}
        aria-describedby={desc ? `${id}-d` : undefined}
        onClick={() => onChange(!checked)}
        className={`flex shrink-0 items-center gap-2 rounded-full border-2 px-1 py-0.5 text-[11px] font-bold transition-colors ${
          checked ? 'border-afi-green bg-afi-green text-white' : 'border-slate-400 bg-white text-slate-600'
        }`}
      >
        {/* Knob at the start when off, at the end when on; the state is also written. */}
        <span className="order-2 min-w-[3.4rem] text-center">{checked ? onLabel : offLabel}</span>
        <span
          className={`grid h-5 w-5 place-items-center rounded-full border-2 transition-transform ${
            checked ? 'order-3 border-white bg-white text-afi-green' : 'order-1 border-slate-400 bg-slate-100'
          }`}
          aria-hidden
        >
          {checked && <Check size={12} strokeWidth={3} />}
        </span>
      </button>
    </div>
  );
}

/** One choice among several, as cards (native radio inputs). */
export function OptionCards({ legend, desc, icon: Icon, name, value, options, onChange, columns = 2 }) {
  const id = useId();
  return (
    <fieldset className="rounded-2xl border border-afi-mist bg-white p-3" aria-describedby={desc ? `${id}-d` : undefined}>
      <legend className="sr-only">{legend}</legend>
      <div className="mb-2.5 flex items-start gap-3" aria-hidden>
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-afi-ice text-afi-deep">
          <Icon size={18} />
        </span>
        <div>
          <p className="text-sm font-bold text-afi-ink">{legend}</p>
        </div>
      </div>
      {desc && <p id={`${id}-d`} className="-mt-1.5 mb-2.5 ps-12 text-xs leading-relaxed text-slate-600">{desc}</p>}
      <div className={`grid gap-2 ${columns === 3 ? 'grid-cols-3' : 'grid-cols-2'}`}>
        {options.map((o) => {
          const checked = value === o.value;
          return (
            <label
              key={o.value}
              className={`relative flex cursor-pointer flex-col rounded-xl border-2 px-2.5 py-2 text-start transition-colors focus-within:ring-2 focus-within:ring-afi-cyan ${
                checked ? 'border-afi-deep bg-afi-deep/5' : 'border-afi-mist hover:border-afi-cyan'
              }`}
            >
              <input
                type="radio"
                name={`${name}-${id}`}
                value={o.value}
                checked={checked}
                onChange={() => onChange(o.value)}
                className="sr-only"
              />
              <span className="flex items-center gap-1.5 text-xs font-bold text-afi-ink">
                {o.swatch}
                <span className="min-w-0 flex-1">{o.label}</span>
                {checked && <Check size={14} strokeWidth={3} className="shrink-0 text-afi-green" aria-hidden />}
              </span>
              {o.desc && <span className="mt-0.5 text-[11px] leading-snug text-slate-600">{o.desc}</span>}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

/** Slider with − / + buttons and the current value written out. */
export function SliderRow({ icon: Icon, label, value, min, max, step, onChange, format, minusLabel, plusLabel }) {
  const id = useId();
  const clamp = (v) => Math.min(max, Math.max(min, Math.round(v * 100) / 100));
  return (
    <div className="rounded-2xl border border-afi-mist bg-white p-3">
      <div className="mb-2 flex items-center gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-afi-ice text-afi-deep" aria-hidden>
          <Icon size={18} />
        </span>
        <label htmlFor={id} className="flex-1 text-sm font-bold text-afi-ink">{label}</label>
        <output htmlFor={id} className="rounded-lg bg-afi-ice px-2 py-0.5 text-xs font-bold text-afi-deep">{format(value)}</output>
      </div>
      <div className="flex items-center gap-2">
        <button type="button" className="btn-ghost h-9 w-9 shrink-0 p-0 text-lg leading-none" onClick={() => onChange(clamp(value - step))} aria-label={minusLabel} disabled={value <= min}>
          −
        </button>
        <input
          id={id}
          type="range"
          min={min}
          max={max}
          step={step}
          value={value}
          aria-valuetext={format(value)}
          onChange={(e) => onChange(clamp(Number(e.target.value)))}
          className="h-2 flex-1 cursor-pointer accent-afi-deep"
        />
        <button type="button" className="btn-ghost h-9 w-9 shrink-0 p-0 text-lg leading-none" onClick={() => onChange(clamp(value + step))} aria-label={plusLabel} disabled={value >= max}>
          +
        </button>
      </div>
    </div>
  );
}
