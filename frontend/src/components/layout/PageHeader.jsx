import React from 'react';
import { useApp } from '../../state/AppContext';
import { DATA_MODE } from '../../services/api';

export default function PageHeader({ title, subtitle, children }) {
  const { t } = useApp();
  return (
    <section className="relative overflow-hidden bg-gradient-to-r from-afi-deep to-afi-blue text-white">
      <div className="absolute -end-24 -top-24 h-72 w-72 rounded-full bg-afi-cyan/30 blur-3xl" aria-hidden />
      <div className="container-afi relative py-10">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-3xl font-bold tracking-tight">{title}</h1>
          {DATA_MODE === 'mock' && <span className="demo-badge">{t('common.demo')}</span>}
        </div>
        {subtitle && <p className="mt-2 max-w-3xl text-white/80">{subtitle}</p>}
        {children}
      </div>
    </section>
  );
}
