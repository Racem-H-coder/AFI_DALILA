import React, { useEffect, useRef } from 'react';
import { Mic, ShieldCheck } from 'lucide-react';
import { useApp } from '../../state/AppContext';

// BNF8: consent before using the microphone; audio not kept.
export default function MicConsent({ onAccept, onDecline }) {
  const { t } = useApp();
  const yes = useRef(null);
  useEffect(() => yes.current?.focus(), []);
  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="mic-consent-title"
      className="absolute inset-0 z-20 grid place-items-center bg-afi-ink/50 p-5 backdrop-blur-sm"
      onKeyDown={(e) => e.key === 'Escape' && onDecline()}
    >
      <div className="w-full max-w-sm rounded-2xl bg-white p-5 shadow-lift">
        <div className="flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-full bg-afi-cyan/15 text-afi-blue">
            <Mic size={20} aria-hidden />
          </span>
          <h3 id="mic-consent-title" className="text-base font-bold text-afi-deep">{t('chat.consentTitle')}</h3>
        </div>
        <p className="mt-3 text-sm leading-relaxed text-slate-600">{t('chat.consentText')}</p>
        <p className="mt-3 flex items-center gap-2 text-xs font-semibold text-afi-green">
          <ShieldCheck size={14} aria-hidden /> {t('landing.voiceNote')}
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" className="btn-ghost" onClick={onDecline}>{t('chat.consentNo')}</button>
          <button type="button" ref={yes} className="btn-primary" onClick={onAccept}>{t('chat.consentYes')}</button>
        </div>
      </div>
    </div>
  );
}
