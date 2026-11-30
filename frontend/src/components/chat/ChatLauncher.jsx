import React from 'react';
import { ChevronRight } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import DalilaAvatar from './DalilaAvatar';

// The single entry point to Dalila, shown on every page
// (as on the existing public map: "Dalila, déjà sur la carte").
export default function ChatLauncher() {
  const { t, openChat, route } = useApp();
  const onClick = () => {
    // On the full-page chat, Dalila is already open: focus her input instead of opening a second panel.
    if (route.name === 'chat') {
      document.querySelector('#main textarea')?.focus();
      return;
    }
    openChat();
  };
  return (
    <button
      type="button"
      onClick={onClick}
      // max-md: on phones the label is hidden, so the button shrinks to the avatar alone.
      className="group fixed bottom-5 end-5 z-[1250] flex items-center gap-3 rounded-full bg-afi-orange py-2 pe-2 ps-5 text-white shadow-lift transition hover:bg-afi-warm max-md:bottom-3 max-md:end-3 max-md:gap-0 max-md:p-1 max-md:ps-1 max-md:pe-1"
      aria-label={t('chat.open')}
    >
      <span className="hidden text-sm font-bold sm:inline">{t('chat.open')}</span>
      <ChevronRight size={16} className="hidden transition group-hover:translate-x-0.5 rtl:-scale-x-100 sm:inline" aria-hidden />
      <span className="rounded-full bg-white p-0.5">
        <DalilaAvatar size={48} ring={false} status animated />
      </span>
    </button>
  );
}
