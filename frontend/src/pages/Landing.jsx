import React, { useEffect, useRef, useState } from 'react';
import gsap from 'gsap';
import {
  ArrowRight, BadgePercent, CheckCircle2, ClipboardCheck, Compass, Languages, MapPinned, Mic, Search, ShieldCheck, Waypoints, Volume2,
} from 'lucide-react';
import { useApp } from '../state/AppContext';
import { LANGUAGES } from '../i18n/languages';
import { getGovernorates, searchZones } from '../services/api';
import ZoneMap from '../components/map/ZoneMap';
import ZoneCard from '../components/property/ZoneCard';
import DalilaAvatar from '../components/chat/DalilaAvatar';
import { paths } from '../lib/router';

// Animations only enhance: content is visible by default and is animated in
// only when the page is actually on screen (never stuck invisible).
const canAnimate = () =>
  document.visibilityState === 'visible' && !window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// Safety net: whatever the frame rate (slow device, throttled tab), an entrance
// animation is forced to its end after 1.6 s so content is never left hidden.
function enter(target, vars) {
  const tw = gsap.from(target, { ...vars, clearProps: 'all' });
  setTimeout(() => tw.progress(1), 1600);
  return tw;
}

function useReveal() {
  const ref = useRef(null);
  useEffect(() => {
    const root = ref.current;
    if (!root) return undefined;
    const items = root.querySelectorAll('[data-reveal]');
    const io = new IntersectionObserver(
      (entries) =>
        entries.forEach((e) => {
          if (e.isIntersecting) {
            if (canAnimate()) enter(e.target, { autoAlpha: 0, y: 28, duration: 0.7, ease: 'power3.out' });
            io.unobserve(e.target);
          }
        }),
      { threshold: 0.15 }
    );
    items.forEach((i) => io.observe(i));
    return () => io.disconnect();
  }, []);
  return ref;
}

export default function Landing() {
  const { t, openChat, navigate, setLang, lang } = useApp();
  const [zones, setZones] = useState([]);
  const [govCount, setGovCount] = useState(null);
  const root = useReveal();
  const hero = useRef(null);

  useEffect(() => {
    searchZones({ limit: 200 }).then((r) => setZones(r.zones)).catch(() => setZones([]));
    getGovernorates().then((g) => setGovCount(g.filter((x) => x.zones > 0).length)).catch(() => {});
  }, []);

  useEffect(() => {
    if (!hero.current || !canAnimate()) return;
    enter(hero.current.querySelectorAll('[data-hero]'), { autoAlpha: 0, y: 30, duration: 0.8, stagger: 0.1, ease: 'power3.out' });
    enter(hero.current.querySelector('[data-mascot]'), { autoAlpha: 0, x: 40, duration: 1, delay: 0.2, ease: 'power3.out' });
  }, []);

  const caps = [
    { icon: Languages, k: 'lang' },
    { icon: Mic, k: 'voice' },
    { icon: Search, k: 'search' },
    { icon: Waypoints, k: 'agent' },
    { icon: ClipboardCheck, k: 'services' },
    { icon: ShieldCheck, k: 'truth' },
  ];
  // Each pillar is an entry to its section of the site.
  const pillars = [
    { icon: MapPinned, n: 1, color: 'bg-afi-blue', to: paths.search() },
    { icon: BadgePercent, n: 2, color: 'bg-afi-green', to: paths.advantages() },
    { icon: ClipboardCheck, n: 3, color: 'bg-afi-orange', to: paths.services() },
  ];
  const opportunities = zones
    .filter((z) => z.available_lots_count > 0 && z.gps?.lat != null && z.prix_m2_dt != null)
    .slice(0, 3);

  return (
    <div ref={root}>
      {/* ================= HERO ================= */}
      <section ref={hero} className="relative overflow-hidden bg-gradient-to-br from-afi-deep via-afi-blue to-afi-teal text-white">
        <div className="pointer-events-none absolute inset-0 opacity-35 mix-blend-luminosity" aria-hidden>
          <ZoneMap zones={zones} interactive={false} initial={{ center: [34.6, 10.6], zoom: 6 }} />
        </div>
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-r from-afi-deep via-afi-deep/85 to-afi-deep/20 rtl:bg-gradient-to-l" aria-hidden />
        <div className="container-afi relative grid items-center gap-8 py-14 lg:grid-cols-[1.15fr_.85fr] lg:py-20">
          <div>
            <p data-hero className="inline-flex items-center gap-2 rounded-full bg-white/15 px-3 py-1.5 text-xs font-bold uppercase tracking-wider backdrop-blur">
              <span className="h-2 w-2 rounded-full bg-afi-yellow" aria-hidden /> {t('hero.kicker')}
            </p>
            <h1 data-hero className="mt-5 text-4xl font-bold leading-[1.1] tracking-tight sm:text-5xl lg:text-6xl">{t('hero.title')}</h1>
            <p data-hero className="mt-5 max-w-xl text-base leading-relaxed text-white/85 sm:text-lg">{t('hero.subtitle')}</p>
            <div data-hero className="mt-8 flex flex-wrap gap-3">
              <button type="button" className="btn-accent px-6 py-3.5 text-base" onClick={() => openChat()}>
                {t('hero.cta')} <ArrowRight size={18} className="rtl:-scale-x-100" aria-hidden />
              </button>
              <button type="button" className="btn-glass px-6 py-3.5 text-base" onClick={() => navigate(paths.search())}>
                <Compass size={18} aria-hidden /> {t('hero.secondary')}
              </button>
            </div>
            <dl data-hero className="mt-10 grid max-w-md grid-cols-3 gap-4 border-t border-white/20 pt-6">
              {[
                [zones.length || '—', 'hero.stat.zones'],
                [govCount ?? '—', 'hero.stat.govs'],
                [8, 'hero.stat.langs'],
              ].map(([n, k]) => (
                <div key={k}>
                  <dt className="sr-only">{t(k)}</dt>
                  <dd className="text-3xl font-bold">{n}</dd>
                  <p className="text-xs text-white/70">{t(k)}</p>
                </div>
              ))}
            </dl>
          </div>
          <div data-mascot className="relative mx-auto hidden h-[520px] w-full max-w-sm lg:block">
            <div className="absolute inset-x-6 bottom-0 top-16 rounded-[2.5rem] bg-white/10 backdrop-blur-sm" aria-hidden />
            <img
              src="/assets/dalila-mascot.png"
              alt="Dalila, conseillère IA de l'AFI"
              className="relative mx-auto h-full w-auto object-contain drop-shadow-2xl"
            />
            <div className="glass absolute -start-6 top-24 max-w-[230px] rounded-2xl rounded-es-md p-3 text-sm shadow-lift">
              « n7eb terrain f Sfax » → <strong>{t('cap.lang.t')}</strong>
            </div>
          </div>
        </div>
      </section>

      {/* ================= PILLARS ================= */}
      <section className="container-afi -mt-8 relative z-10">
        <div className="grid gap-4 md:grid-cols-3">
          {pillars.map(({ icon: Icon, n, color, to }) => (
            <a key={n} href={`#${to}`} data-reveal className="card group flex flex-col p-6 transition hover:-translate-y-0.5 hover:border-afi-cyan hover:shadow-lift">
              <span className={`grid h-11 w-11 place-items-center rounded-xl text-white ${color}`}>
                <Icon size={22} aria-hidden />
              </span>
              <h3 className="mt-4 text-lg font-bold text-afi-deep">{t(`pillar.${n}.t`)}</h3>
              <p className="mt-2 flex-1 text-sm leading-relaxed text-slate-600">{t(`pillar.${n}.d`)}</p>
              <span className="mt-4 inline-flex items-center gap-1.5 text-sm font-bold text-afi-blue group-hover:underline">
                {t(`pillar.${n}.cta`)} <ArrowRight size={15} className="rtl:-scale-x-100" aria-hidden />
              </span>
            </a>
          ))}
        </div>
      </section>

      {/* ================= CAPABILITIES + EXAMPLE ================= */}
      <section className="container-afi mt-20 grid gap-10 lg:grid-cols-[1fr_1fr]">
        <div data-reveal>
          <h2 className="section-title">{t('landing.capTitle')}</h2>
          <ul className="mt-6 grid gap-4 sm:grid-cols-2">
            {caps.map(({ icon: Icon, k }) => (
              <li key={k} className="flex gap-3">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-afi-cyan/10 text-afi-blue">
                  <Icon size={18} aria-hidden />
                </span>
                <div>
                  <h3 className="text-sm font-bold text-afi-ink">{t(`cap.${k}.t`)}</h3>
                  <p className="mt-1 text-sm leading-relaxed text-slate-600">{t(`cap.${k}.d`)}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>

        {/* Expected exchange (DALILA.pptx slide 10) */}
        <div data-reveal className="card bg-gradient-to-b from-white to-afi-ice/60 p-5 sm:p-6">
          <p className="mb-4 text-xs font-bold uppercase tracking-wider text-slate-500">{t('landing.exampleTitle')}</p>
          {/* Example from DALILA.pptx slide 10, translated in the interface language. */}
          <div className="space-y-3 text-sm">
            <div dir="auto" className="ms-auto max-w-[85%] rounded-2xl rounded-se-md bg-afi-deep px-4 py-3 text-white">{t('ex.q1')}</div>
            <div className="flex items-start gap-2.5">
              <DalilaAvatar size={34} ring={false} />
              <div dir="auto" className="max-w-[85%] rounded-2xl rounded-ss-md border border-afi-mist bg-white px-4 py-3">{t('ex.a1')}</div>
            </div>
            <div dir="auto" className="ms-auto max-w-[85%] rounded-2xl rounded-se-md bg-afi-deep px-4 py-3 text-white">{t('ex.q2')}</div>
            <div className="flex items-start gap-2.5">
              <DalilaAvatar size={34} ring={false} />
              <div dir="auto" className="max-w-[85%] rounded-2xl rounded-ss-md border border-afi-mist bg-white px-4 py-3">{t('ex.a2')}</div>
            </div>
          </div>
          <ul className="mt-5 grid grid-cols-2 gap-2 text-xs text-slate-600 sm:grid-cols-3">
            {[1, 2, 3, 4, 5].map((i) => (
              <li key={i} className="flex items-center gap-1.5">
                <CheckCircle2 size={14} className="text-afi-green" aria-hidden /> {t(`ex.check.${i}`)}
              </li>
            ))}
          </ul>
          <button type="button" className="btn-primary mt-5" onClick={() => openChat({ prefill: t('ex.q1') })}>
            {t('ex.try')} <ArrowRight size={15} className="rtl:-scale-x-100" aria-hidden />
          </button>
        </div>
      </section>

      {/* ================= LANGUAGES & VOICE ================= */}
      <section className="mt-20 bg-white py-16">
        <div className="container-afi grid gap-10 lg:grid-cols-2">
          <div data-reveal>
            <h2 className="section-title">{t('landing.langsTitle')}</h2>
            <p className="mt-3 max-w-lg text-slate-600">{t('landing.langsText')}</p>
            <div className="mt-6 grid grid-cols-2 gap-2 sm:grid-cols-4">
              {LANGUAGES.map((l) => (
                <button
                  key={l.code}
                  type="button"
                  dir={l.dir}
                  onClick={() => setLang(l.code)}
                  aria-pressed={lang === l.code}
                  className={`rounded-xl border px-3 py-3 text-start transition ${
                    lang === l.code ? 'border-afi-cyan bg-afi-cyan/10' : 'border-afi-mist hover:border-afi-cyan'
                  }`}
                >
                  <span className="block text-[10px] font-bold uppercase tracking-wider text-afi-teal">{l.code}</span>
                  <span className="block text-sm font-bold text-afi-ink">{l.native}</span>
                </button>
              ))}
            </div>
          </div>
          <div data-reveal className="relative overflow-hidden rounded-3xl bg-afi-ink p-8 text-white">
            <div className="absolute -end-16 -top-16 h-56 w-56 rounded-full bg-afi-cyan/25 blur-3xl" aria-hidden />
            <span className="relative grid h-14 w-14 place-items-center rounded-2xl bg-afi-orange">
              <Mic size={26} aria-hidden />
              <span className="absolute inset-0 animate-pulse-ring rounded-2xl bg-afi-orange/60" aria-hidden />
            </span>
            <h2 className="mt-6 text-2xl font-bold">{t('landing.voiceTitle')}</h2>
            <p className="mt-3 max-w-md leading-relaxed text-white/80">{t('landing.voiceText')}</p>
            <p className="mt-4 flex items-center gap-2 text-sm font-semibold text-afi-cyan">
              <ShieldCheck size={16} aria-hidden /> {t('landing.voiceNote')}
            </p>
            <div className="mt-6 flex flex-wrap gap-2">
              <button type="button" className="btn-accent" onClick={() => openChat()}>
                <Mic size={16} aria-hidden /> {t('chat.mic')}
              </button>
              <span className="chip bg-white/10 text-white">
                <Volume2 size={13} aria-hidden /> ar-TN · fr-FR · en-US · de-DE · tr-TR
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* ================= OPPORTUNITIES ================= */}
      <section className="container-afi mt-16">
        <div data-reveal className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="section-title">{t('landing.oppTitle')}</h2>
            <p className="mt-2 text-slate-600">{t('landing.oppText')}</p>
          </div>
          <a href={`#${paths.search()}`} className="btn-ghost">
            {t('nav.search')} <ArrowRight size={16} className="rtl:-scale-x-100" aria-hidden />
          </a>
        </div>
        <div className="mt-6 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {opportunities.map((z) => (
            <div key={z.code_zone} data-reveal>
              <ZoneCard zone={z} />
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
