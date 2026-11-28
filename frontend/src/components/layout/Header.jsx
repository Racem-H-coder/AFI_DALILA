import React, { useEffect, useState } from 'react';
import { BadgePercent, ClipboardList, GitCompare, MapPinned, Menu, X } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { paths } from '../../lib/router';
import LanguageSelector from './LanguageSelector';
import AccessibilityButton from '../../a11y/AccessibilityButton';

// Main navigation: 4 investor sections. "Proximité" and the zone explorer
// live inside "Trouver un terrain" (see LandTabs). The staff area (#/admin)
// is deliberately not linked here. Dalila is opened from the floating launcher
// present on every page (no header button).
export const NAV = [
  { section: 'terrains', to: paths.search(), key: 'nav.findLand', icon: MapPinned },
  { section: 'avantages', to: paths.advantages(), key: 'nav.advantages', icon: BadgePercent },
  { section: 'demarches', to: paths.services(), key: 'nav.procedures', icon: ClipboardList },
  { section: 'comparer', to: paths.compare(), key: 'nav.compare', icon: GitCompare, badge: true },
];

function CountBadge({ n }) {
  if (!n) return null;
  return <span className="ms-1.5 rounded-full bg-afi-orange px-1.5 text-[11px] font-bold leading-4 text-white">{n}</span>;
}

export default function Header() {
  const { t, route, compare } = useApp();
  const [mobile, setMobile] = useState(false);
  useEffect(() => setMobile(false), [route.path]);

  return (
    <header className="sticky top-0 z-[1000] border-b border-afi-mist/70 bg-white/95 backdrop-blur-md">
      <div className="container-afi flex h-16 items-center gap-3 xl:gap-5">
        {/* Logo top-left (charter: web logo always top-left, never distorted) */}
        <a href={`#${paths.home()}`} className="flex shrink-0 items-center" aria-label={`AFI — ${t('nav.home')}`}>
          <img src="/assets/logo-afi.png" alt="AFI — Agence Foncière Industrielle" className="h-11 w-auto object-contain" />
        </a>

        <nav aria-label={t('nav.menu')} className="hidden flex-1 items-center gap-0.5 lg:flex">
          {NAV.map((n) => {
            const active = route.section === n.section;
            const Icon = n.icon;
            return (
              <a
                key={n.section}
                href={`#${n.to}`}
                aria-current={active ? 'page' : undefined}
                className={`relative flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 py-2 text-sm font-semibold transition-colors xl:px-3 ${
                  active ? 'text-afi-deep' : 'text-slate-600 hover:bg-afi-ice hover:text-afi-deep'
                }`}
              >
                <Icon size={16} aria-hidden className={active ? 'text-afi-cyan' : 'text-slate-400'} />
                {t(n.key)}
                {n.badge && <CountBadge n={compare.length} />}
                {active && <span className="absolute inset-x-2.5 -bottom-[13px] h-[3px] rounded-full bg-afi-cyan" aria-hidden />}
              </a>
            );
          })}
        </nav>

        <div className="ms-auto flex items-center gap-2">
          {/* Accessibility center (♿), next to the language selector. */}
          <AccessibilityButton />
          <LanguageSelector />
          <button
            type="button"
            className="btn-ghost px-2.5 lg:hidden"
            aria-label={t('nav.menu')}
            aria-expanded={mobile}
            onClick={() => setMobile((m) => !m)}
          >
            {mobile ? <X size={18} /> : <Menu size={18} />}
            <span className="hidden sm:inline">{t('nav.menu')}</span>
          </button>
        </div>
      </div>

      {mobile && (
        <nav aria-label={t('nav.menu')} className="border-t border-afi-mist bg-white lg:hidden">
          <div className="container-afi grid gap-1 py-3">
            {NAV.map((n) => {
              const Icon = n.icon;
              return (
                <a
                  key={n.section}
                  href={`#${n.to}`}
                  aria-current={route.section === n.section ? 'page' : undefined}
                  className={`flex items-center gap-2.5 rounded-lg px-3 py-3 text-sm font-semibold ${
                    route.section === n.section ? 'bg-afi-ice text-afi-deep' : 'text-slate-700'
                  }`}
                >
                  <Icon size={17} aria-hidden className="text-afi-teal" />
                  {t(n.key)}
                  {n.badge && <CountBadge n={compare.length} />}
                </a>
              );
            })}
          </div>
        </nav>
      )}
    </header>
  );
}
