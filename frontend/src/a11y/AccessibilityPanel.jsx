import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle, AlignJustify, AudioLines, BookOpen, CaseSensitive, Check, Contrast, Eye, Focus, Gauge, Heading,
  Headphones, Keyboard, Link, MousePointer2, MousePointerClick, Palette, Pause, Play, RotateCcw, Square,
  TextSelect, Type, Volume2, X,
} from 'lucide-react';
import { useA11y } from './A11yContext';
import { OptionCards, SliderRow, SwitchRow } from './controls';
import DalilaAssistant from './DalilaAssistant';
import { RATE_MAX, RATE_MIN, TEXT_MAX, TEXT_MIN, TEXT_PRESETS } from './settings';
import { autoVoice, ttsSupported, subscribe } from './speech';
import { DATA_MODE } from '../services/api';

// The accessibility center: a side panel (bottom sheet on phones) that does not
// block the page, so every change is visible right away. Dalila's assistant on
// top, then two tabs: visual and audio accessibility.

const TAB_KEY = 'dalila.a11y.tab';

function Swatch({ colors }) {
  return (
    <span className="flex shrink-0 overflow-hidden rounded border border-slate-400" aria-hidden>
      {colors.map((c) => (
        <span key={c} className="h-3.5 w-2.5" style={{ background: c }} />
      ))}
    </span>
  );
}

const VOICE_LANGS = [
  { code: 'fr', label: 'Français' },
  { code: 'en', label: 'English' },
  { code: 'ar', label: 'العربية' },
];

/** Automatic voice: the language of each text is detected and its best voice used. */
function AutoVoice() {
  const { t, speechState } = useA11y();
  const [, force] = useState(0);
  useEffect(() => subscribe(() => force((n) => n + 1)), []); // voices load asynchronously
  const speakingLang = speechState.status === 'reading' || speechState.status === 'saying' ? speechState.lang : null;
  return (
    <div className="rounded-2xl border border-afi-mist bg-white p-3">
      <div className="flex items-start gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-afi-ice text-afi-deep" aria-hidden>
          <AudioLines size={18} />
        </span>
        <div>
          <p className="text-sm font-bold text-afi-ink">{t('voice.autoTitle')}</p>
          <p className="mt-0.5 text-xs leading-relaxed text-slate-600">{t('voice.autoDesc')}</p>
        </div>
      </div>
      <ul className="mt-2.5 space-y-1.5">
        {VOICE_LANGS.map(({ code, label }) => {
          const v = autoVoice(code);
          const active = speakingLang === code;
          return (
            <li
              key={code}
              className={`flex items-center gap-2 rounded-xl border px-2.5 py-1.5 text-xs ${active ? 'border-afi-green bg-afi-green/10' : 'border-afi-mist'}`}
            >
              <span className="w-16 shrink-0 font-bold text-afi-ink" dir="auto">{label}</span>
              {v ? (
                <span className="flex min-w-0 flex-1 items-center gap-1.5 text-slate-700">
                  <Check size={13} className="shrink-0 text-afi-green" aria-hidden />
                  <span className="truncate" title={v.name}>{v.name.replace(/^Microsoft /, '').replace(/ - .*$/, '')}</span>
                </span>
              ) : DATA_MODE === 'live' ? (
                // No browser voice: the site's own voice service reads this language.
                <span className="flex min-w-0 flex-1 items-center gap-1.5 text-slate-700">
                  <Check size={13} className="shrink-0 text-afi-green" aria-hidden />
                  {t('voice.server')}
                </span>
              ) : (
                <span className="flex min-w-0 flex-1 items-center gap-1.5 font-semibold text-afi-ink">
                  <AlertTriangle size={13} className="shrink-0 text-afi-orange" aria-hidden />
                  {t('voice.none')}
                </span>
              )}
              {active && <span className="shrink-0 rounded-full bg-afi-green px-2 py-0.5 text-[10px] font-bold text-white">{t('voice.now')}</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function VisualTab() {
  const { t, settings: s, set } = useA11y();
  const on = t('on');
  const off = t('off');
  return (
    <div className="space-y-2.5">
      <OptionCards
        legend={t('text.title')}
        desc={t('text.desc')}
        icon={Type}
        name="text"
        columns={3}
        value={TEXT_PRESETS.some((p) => p.value === s.textScale) ? s.textScale : null}
        onChange={(v) => set({ textScale: v })}
        options={TEXT_PRESETS.map((p) => ({ value: p.value, label: `${t(p.key)} · ${p.value}%` }))}
      />
      <SliderRow
        icon={CaseSensitive}
        label={t('text.custom')}
        value={s.textScale}
        min={TEXT_MIN}
        max={TEXT_MAX}
        step={5}
        onChange={(v) => set({ textScale: v })}
        format={(v) => `${Math.round(v)}%`}
        minusLabel={`${t('text.custom')} −`}
        plusLabel={`${t('text.custom')} +`}
      />
      <OptionCards
        legend={t('contrast.title')}
        desc={t('contrast.desc')}
        icon={Contrast}
        name="contrast"
        value={s.contrast}
        onChange={(v) => set({ contrast: v })}
        options={[
          { value: 'none', label: t('contrast.none'), desc: t('contrast.none.d'), swatch: <Swatch colors={['#17598B', '#E6E8F0']} /> },
          { value: 'high', label: t('contrast.high'), desc: t('contrast.high.d'), swatch: <Swatch colors={['#0B2A42', '#ffffff']} /> },
          { value: 'dark', label: t('contrast.dark'), desc: t('contrast.dark.d'), swatch: <Swatch colors={['#000000', '#FFED00']} /> },
          { value: 'light', label: t('contrast.light'), desc: t('contrast.light.d'), swatch: <Swatch colors={['#ffffff', '#000000']} /> },
        ]}
      />
      <SwitchRow icon={Eye} title={t('strongText.title')} desc={t('strongText.desc')} checked={s.strongText} onChange={(v) => set({ strongText: v })} onLabel={on} offLabel={off} />
      <OptionCards
        legend={t('cb.title')}
        desc={t('cb.desc')}
        icon={Palette}
        name="cb"
        value={s.colorBlind}
        onChange={(v) => set({ colorBlind: v })}
        options={['none', 'protanopia', 'deuteranopia', 'tritanopia'].map((m) => ({
          value: m,
          label: t(`cb.${m}`),
          desc: m === 'none' ? undefined : t(`cb.${m}.d`),
        }))}
      />
      <h4 className="px-1 pt-2 text-xs font-bold uppercase tracking-wide text-slate-600">{t('ui.title')}</h4>
      <SwitchRow icon={MousePointer2} title={t('cursor.title')} desc={t('cursor.desc')} checked={s.bigCursor} onChange={(v) => set({ bigCursor: v })} onLabel={on} offLabel={off} />
      <SwitchRow icon={MousePointerClick} title={t('clickables.title')} desc={t('clickables.desc')} checked={s.highlightClickables} onChange={(v) => set({ highlightClickables: v })} onLabel={on} offLabel={off} />
      <SwitchRow icon={Link} title={t('links.title')} desc={t('links.desc')} checked={s.highlightLinks} onChange={(v) => set({ highlightLinks: v })} onLabel={on} offLabel={off} />
      <SwitchRow icon={Type} title={t('font.title')} desc={t('font.desc')} checked={s.readableFont} onChange={(v) => set({ readableFont: v })} onLabel={on} offLabel={off} />
      <SwitchRow icon={AlignJustify} title={t('spacing.title')} desc={t('spacing.desc')} checked={s.lineSpacing} onChange={(v) => set({ lineSpacing: v })} onLabel={on} offLabel={off} />
      <SwitchRow icon={BookOpen} title={t('reading.title')} desc={t('reading.desc')} checked={s.readingMode} onChange={(v) => set({ readingMode: v })} onLabel={on} offLabel={off} />
      <SwitchRow icon={Focus} title={t('focus.title')} desc={t('focus.desc')} checked={s.strongFocus} onChange={(v) => set({ strongFocus: v })} onLabel={on} offLabel={off} />
    </div>
  );
}

function AudioTab() {
  const a = useA11y();
  const { t, settings: s, set, speechState: st } = a;
  const on = t('on');
  const off = t('off');
  const active = st.status === 'reading' || st.status === 'saying';
  return (
    <div className="space-y-2.5">
      <div className="rounded-2xl border border-afi-mist bg-white p-3">
        <div className="mb-2.5 flex items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-afi-ice text-afi-deep" aria-hidden>
            <Headphones size={18} />
          </span>
          <div>
            <p className="text-sm font-bold text-afi-ink">{t('reader.title')}</p>
            <p className="mt-0.5 text-xs text-slate-600">{t('reader.desc')}</p>
          </div>
        </div>
        {!ttsSupported ? (
          <p className="rounded-lg bg-afi-orange/10 px-3 py-2 text-xs font-semibold text-afi-ink" role="alert">{t('reader.unsupported')}</p>
        ) : (
          <>
            <div className="grid grid-cols-3 gap-2">
              <button type="button" className="btn-primary flex-col gap-1 px-2 py-2 text-xs" onClick={a.readPage}>
                <Volume2 size={17} aria-hidden /> {t('reader.page')}
              </button>
              <button type="button" className="btn-ghost flex-col gap-1 px-2 py-2 text-xs" onClick={a.readHeadings}>
                <Heading size={17} aria-hidden /> {t('reader.headings')}
              </button>
              <button
                type="button"
                className="btn-ghost flex-col gap-1 px-2 py-2 text-xs"
                // Keep the page selection: don't let the click clear it first.
                onMouseDown={(e) => e.preventDefault()}
                onClick={a.readSelection}
              >
                <TextSelect size={17} aria-hidden /> {t('reader.selection')}
              </button>
            </div>
            <div className="mt-2 grid grid-cols-2 gap-2">
              {st.status === 'paused' ? (
                <button type="button" data-a11y-noread className="btn-ghost text-xs" onClick={a.resume}>
                  <Play size={15} aria-hidden /> {t('reader.resume')}
                </button>
              ) : (
                <button type="button" data-a11y-noread className="btn-ghost text-xs" onClick={a.pause} disabled={st.status !== 'reading'}>
                  <Pause size={15} aria-hidden /> {t('reader.pause')}
                </button>
              )}
              <button type="button" data-a11y-noread className="btn-ghost text-xs" onClick={a.stop} disabled={!active && st.status !== 'paused'}>
                <Square size={14} aria-hidden /> {t('reader.stop')}
              </button>
            </div>
          </>
        )}
      </div>
      {/* Changing the speed applies to the reading in progress: not read aloud itself. */}
      <div data-a11y-noread>
        <SliderRow
          icon={Gauge}
          label={t('rate.title')}
          value={s.rate}
          min={RATE_MIN}
          max={RATE_MAX}
          step={0.1}
          onChange={a.setRate}
          format={(v) => `×${v.toFixed(1)}`}
          minusLabel={t('rate.slower')}
          plusLabel={t('rate.faster')}
        />
      </div>
      <AutoVoice />
      <SwitchRow icon={MousePointerClick} title={t('clickRead.title')} desc={t('clickRead.desc')} checked={s.clickToRead} onChange={(v) => set({ clickToRead: v })} onLabel={on} offLabel={off} />
      <SwitchRow icon={Volume2} title={t('auto.title')} desc={t('auto.desc')} checked={s.autoRead} onChange={(v) => set({ autoRead: v })} onLabel={on} offLabel={off} />
    </div>
  );
}

export default function AccessibilityPanel() {
  const a = useA11y();
  const { t, panelOpen, setPanelOpen, notice, setNotice } = a;
  const [tab, setTab] = useState(() => localStorage.getItem(TAB_KEY) || 'visual');
  const ref = useRef(null);
  const closeRef = useRef(null);

  useEffect(() => localStorage.setItem(TAB_KEY, tab), [tab]);
  useEffect(() => {
    if (!panelOpen) return undefined;
    const id = setTimeout(() => closeRef.current?.focus(), 30);
    return () => clearTimeout(id);
  }, [panelOpen]);
  useEffect(() => {
    if (!notice) return undefined;
    const id = setTimeout(() => setNotice(null), 9000);
    return () => clearTimeout(id);
  }, [notice, setNotice]);

  if (!panelOpen) return null;

  const close = () => {
    setPanelOpen(false);
    document.getElementById('a11y-btn')?.focus();
  };
  const tabs = [
    { id: 'visual', label: t('sec.visual'), icon: Eye },
    { id: 'audio', label: t('sec.audio'), icon: Headphones },
  ];
  const onTabKey = (e) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
    e.preventDefault();
    const i = tabs.findIndex((x) => x.id === tab);
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : (i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    setTab(tabs[next].id);
    document.getElementById(`a11y-tab-${tabs[next].id}`)?.focus();
  };

  return (
    <aside
      ref={ref}
      role="dialog"
      aria-modal="false"
      aria-labelledby="a11y-title"
      onKeyDown={(e) => e.key === 'Escape' && close()}
      className="a11y-ui a11y-panel-in fixed z-[1150] flex flex-col border border-afi-mist bg-afi-ice shadow-lift max-sm:inset-x-0 max-sm:bottom-0 max-sm:max-h-[88vh] max-sm:rounded-t-3xl sm:bottom-3 sm:end-3 sm:top-[4.75rem] sm:w-[420px] sm:rounded-3xl"
    >
      <header className="flex items-start gap-3 border-b border-afi-mist bg-white px-4 py-3 max-sm:rounded-t-3xl sm:rounded-t-3xl">
        <div className="min-w-0 flex-1">
          <h2 id="a11y-title" className="text-base font-bold text-afi-deep">{t('title')}</h2>
          <p className="mt-0.5 text-xs leading-relaxed text-slate-600">{t('subtitle')}</p>
        </div>
        <button ref={closeRef} type="button" onClick={close} aria-label={t('close')} className="rounded-lg p-2 text-afi-deep hover:bg-afi-ice">
          <X size={18} aria-hidden />
        </button>
      </header>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain p-3">
        <DalilaAssistant />

        {notice && (
          <p className="flex items-start gap-2 rounded-2xl border border-afi-orange/40 bg-white px-3 py-2 text-xs font-semibold text-afi-ink" role="alert">
            <AlertTriangle size={14} className="mt-0.5 shrink-0 text-afi-orange" aria-hidden />
            {notice.text}
          </p>
        )}

        <div role="tablist" aria-label={t('title')} className="grid grid-cols-2 gap-1 rounded-2xl bg-white p-1" onKeyDown={onTabKey}>
          {tabs.map((x) => {
            const Icon = x.icon;
            const sel = tab === x.id;
            return (
              <button
                key={x.id}
                id={`a11y-tab-${x.id}`}
                type="button"
                role="tab"
                aria-selected={sel}
                aria-controls={`a11y-tabpanel-${x.id}`}
                tabIndex={sel ? 0 : -1}
                onClick={() => setTab(x.id)}
                className={`flex items-center justify-center gap-1.5 rounded-xl px-2 py-2 text-xs font-bold transition-colors ${
                  sel ? 'bg-afi-deep text-white' : 'text-afi-deep hover:bg-afi-ice'
                }`}
              >
                <Icon size={15} aria-hidden /> {x.label}
              </button>
            );
          })}
        </div>
        <div id={`a11y-tabpanel-${tab}`} role="tabpanel" aria-labelledby={`a11y-tab-${tab}`}>
          {tab === 'visual' ? <VisualTab /> : <AudioTab />}
        </div>

        <details className="rounded-2xl border border-afi-mist bg-white p-3 text-xs">
          <summary className="flex cursor-pointer items-center gap-2 font-bold text-afi-ink">
            <Keyboard size={15} aria-hidden /> {t('shortcuts')}
          </summary>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5">
            {[
              ['A', 'shortcut.panel'],
              ['D', 'shortcut.talk'],
              ['R', 'shortcut.read'],
              ['S', 'shortcut.stop'],
            ].map(([k, key]) => (
              <React.Fragment key={k}>
                <dt dir="ltr">
                  <kbd className="rounded border border-slate-400 bg-afi-ice px-1.5 py-0.5 font-mono text-[11px]">Alt</kbd>+
                  <kbd className="rounded border border-slate-400 bg-afi-ice px-1.5 py-0.5 font-mono text-[11px]">Shift</kbd>+
                  <kbd className="rounded border border-slate-400 bg-afi-ice px-1.5 py-0.5 font-mono text-[11px]">{k}</kbd>
                </dt>
                <dd className="text-slate-700">{t(key)}</dd>
              </React.Fragment>
            ))}
          </dl>
        </details>
      </div>

      <footer className="border-t border-afi-mist bg-white p-3 max-sm:pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:rounded-b-3xl">
        <button
          type="button"
          className="btn-ghost w-full"
          onClick={() => {
            a.reset();
            a.stop();
            a.announce(t('resetDone'));
          }}
        >
          <RotateCcw size={15} aria-hidden /> {t('reset')}
        </button>
      </footer>
    </aside>
  );
}
