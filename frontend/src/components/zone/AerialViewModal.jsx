import React, { useEffect, useRef } from 'react';
import { X } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import AFIPropertyExplorer from '../explorer/AFIPropertyExplorer';

// The cinematic explorer, now opened on demand ("Vue aérienne") instead of
// standing between the visitor and the zone's facts.
export default function AerialViewModal({ open, onClose, property, properties, onSelect }) {
  const { t } = useApp();
  const closeRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    closeRef.current?.focus();
    const onKey = (e) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = prev;
      document.removeEventListener('keydown', onKey);
    };
  }, [open, onClose]);

  if (!open || !property) return null;
  return (
    <div role="dialog" aria-modal="true" aria-label={t('zone.aerial')} className="fixed inset-0 z-[1150] flex flex-col bg-afi-ink/80 p-2 backdrop-blur-sm sm:p-4">
      <div className="mb-2 flex items-center justify-between text-white">
        <p className="truncate text-sm font-semibold">{t('zone.aerial')} — {property.name}</p>
        <button ref={closeRef} type="button" onClick={onClose} className="btn-glass px-3 py-1.5">
          <X size={16} aria-hidden /> {t('common.close')}
        </button>
      </div>
      <div className="min-h-0 flex-1">
        <AFIPropertyExplorer property={property} properties={properties} onSelect={onSelect} onDetails={onClose} height="h-full" />
      </div>
    </div>
  );
}
