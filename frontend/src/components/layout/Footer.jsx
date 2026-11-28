import React from 'react';
import { ExternalLink, MapPin } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { NAV } from './Header';
import { DATA_MODE } from '../../services/api';

export default function Footer() {
  const { t } = useApp();
  return (
    <footer className="mt-20 bg-afi-ink text-slate-300">
      <div className="h-1 w-full bg-gradient-to-r from-afi-deep via-afi-cyan to-afi-green" aria-hidden />
      <div className="container-afi grid gap-10 py-12 md:grid-cols-[1.4fr_1fr_1fr]">
        <div>
          <div className="inline-flex rounded-xl bg-white p-2.5">
            <img src="/assets/logo-afi.png" alt="AFI" className="h-10 w-auto" />
          </div>
          <p className="mt-4 max-w-sm text-sm leading-relaxed">{t('footer.about')}</p>
        </div>
        <div>
          <h2 className="text-sm font-bold uppercase tracking-wider text-white">{t('footer.links')}</h2>
          <ul className="mt-4 space-y-2 text-sm">
            {/* The AFI staff area (#/admin) is intentionally not linked for investors. */}
            {NAV.map((n) => (
              <li key={n.section}>
                <a className="hover:text-afi-cyan" href={`#${n.to}`}>{t(n.key)}</a>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h2 className="text-sm font-bold uppercase tracking-wider text-white">{t('footer.contact')}</h2>
          <ul className="mt-4 space-y-2 text-sm">
            <li>
              <a className="inline-flex items-center gap-2 hover:text-afi-cyan" href="https://www.afi.nat.tn" target="_blank" rel="noreferrer">
                www.afi.nat.tn <ExternalLink size={13} aria-hidden />
              </a>
            </li>
            <li className="inline-flex items-center gap-2">
              <MapPin size={13} aria-hidden /> Agence Foncière Industrielle — Tunis
            </li>
          </ul>
        </div>
      </div>
      <div className="border-t border-white/10">
        <div className="container-afi flex flex-col gap-2 py-5 text-xs text-slate-400 sm:flex-row sm:items-center sm:justify-between">
          <p>© 2026 AFI · ESPRIT × AFI Agentic Hackathon</p>
          <p className="max-w-2xl sm:text-end">
            {DATA_MODE === 'mock' && <span className="demo-badge me-2">{t('common.demo')}</span>}
            {t('footer.disclaimer')}
          </p>
        </div>
      </div>
    </footer>
  );
}
