import React from 'react';
import { ArrowRight, Building, FileCheck2, FileSignature, Files, Gavel, Landmark, LifeBuoy, Unlock, Copy } from 'lucide-react';
import { useApp } from '../state/AppContext';
import PageHeader from '../components/layout/PageHeader';

// The 8 services of cahier des charges §IV.6 with their knowledge-base sheets.
// Conditions, documents, fees and filing office are NOT written here: they
// come from the backend (get_afi_service) so nothing is estimated (BF23).
const SERVICES = [
  { k: 'acquisition', icon: Building, fiches: '12–17' },
  { k: 'enchere', icon: Gavel, fiches: '24, 25' },
  { k: 'situation', icon: FileCheck2, fiches: '18' },
  { k: 'hypotheque', icon: Landmark, fiches: '19' },
  { k: 'mainlevee', icon: Unlock, fiches: '23' },
  { k: 'precision', icon: FileSignature, fiches: '20' },
  { k: 'leasing', icon: Files, fiches: '21' },
  { k: 'copie', icon: Copy, fiches: '22' },
];

export default function Services() {
  const { t, openChat } = useApp();
  return (
    <>
      <PageHeader title={t('services.title')} subtitle={t('services.subtitle')} />
      <div className="container-afi mt-8">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {SERVICES.map(({ k, icon: Icon, fiches }) => (
            <article key={k} className="card flex flex-col p-5">
              <span className="grid h-11 w-11 place-items-center rounded-xl bg-afi-deep/10 text-afi-deep">
                <Icon size={22} aria-hidden />
              </span>
              <h2 className="mt-4 font-bold leading-snug text-afi-deep">{t(`svc.${k}`)}</h2>
              <p className="mt-1 flex-1 text-sm text-slate-600">
                <span className="font-semibold text-slate-500">{t('services.need')} : </span>
                {t(`svc.${k}.need`)}
              </p>
              <p className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-slate-400">{t('services.fiches', { f: fiches })}</p>
              <button type="button" className="btn-ghost mt-3 justify-between" onClick={() => openChat({ prefill: t(`svc.${k}.need`) })}>
                {t('common.askDalila')} <ArrowRight size={15} className="rtl:-scale-x-100" aria-hidden />
              </button>
            </article>
          ))}
        </div>
        <div className="card mt-6 flex flex-col items-start gap-4 bg-afi-sage/60 p-5 sm:flex-row sm:items-center">
          <LifeBuoy size={24} className="shrink-0 text-afi-green" aria-hidden />
          <p className="flex-1 text-sm font-medium text-afi-ink">{t('services.notCovered')}</p>
          <button type="button" className="btn-primary" onClick={() => openChat({ prefill: t('sugg.3') })}>
            {t('nav.chat')}
          </button>
        </div>
      </div>
    </>
  );
}
