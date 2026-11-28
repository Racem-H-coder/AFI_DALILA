import React, { useEffect } from 'react';
import { CheckCircle2, X } from 'lucide-react';
import { useApp } from '../../state/AppContext';

// Short confirmation after an action (announced to screen readers).
export default function Toast() {
  const { toast, hideToast, t } = useApp();
  useEffect(() => {
    if (!toast) return undefined;
    const id = setTimeout(hideToast, 4500);
    return () => clearTimeout(id);
  }, [toast, hideToast]);
  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-0 top-20 z-[1300] flex justify-center px-4">
      {toast && (
        <div key={toast.id} role="status" className="pointer-events-auto flex max-w-md items-center gap-3 rounded-2xl bg-afi-ink px-4 py-3 text-sm text-white shadow-lift">
          <CheckCircle2 size={18} className="shrink-0 text-afi-cyan" aria-hidden />
          <span className="flex-1">{toast.message}</span>
          {toast.action && (
            <a href={toast.action.href} onClick={hideToast} className="shrink-0 font-bold text-afi-cyan hover:underline">
              {toast.action.label}
            </a>
          )}
          <button type="button" onClick={hideToast} className="shrink-0 rounded p-0.5 text-white/60 hover:text-white" aria-label={t('common.close')}>
            <X size={15} />
          </button>
        </div>
      )}
    </div>
  );
}
