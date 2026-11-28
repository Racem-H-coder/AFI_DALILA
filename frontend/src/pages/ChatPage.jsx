import React from 'react';
import { useApp } from '../state/AppContext';
import ChatPanel from '../components/chat/ChatPanel';

export default function ChatPage() {
  const { t } = useApp();
  return (
    <div className="container-afi grid gap-8 py-8 lg:grid-cols-[1fr_320px]">
      <ChatPanel variant="page" />
      <aside className="hidden lg:block">
        <div className="sticky top-24 overflow-hidden rounded-3xl bg-gradient-to-b from-afi-softcyan/60 to-white">
          <img src="/assets/dalila-mascot.png" alt="Dalila" className="mx-auto h-[420px] w-auto object-contain" />
          <div className="p-5">
            <h2 className="font-bold text-afi-deep">{t('landing.capTitle')}</h2>
            <ul className="mt-3 space-y-2 text-sm text-slate-600">
              {['lang', 'voice', 'search', 'services', 'truth'].map((k) => (
                <li key={k} className="flex gap-2">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-afi-cyan" aria-hidden />
                  {t(`cap.${k}.t`)}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </aside>
    </div>
  );
}
