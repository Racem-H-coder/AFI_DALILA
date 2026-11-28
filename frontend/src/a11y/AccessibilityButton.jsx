import React from 'react';
import { Accessibility } from 'lucide-react';
import { useA11y } from './A11yContext';

// Header entry to the accessibility center, next to the language selector.
// Same look as the language button; a badge counts the active options.
const AccessibilityButton = React.forwardRef(function AccessibilityButton(_, ref) {
  const { t, panelOpen, setPanelOpen, activeCount } = useA11y();
  const label = activeCount ? t('btn.active', { n: activeCount }) : t('btn');
  return (
    <button
      ref={ref}
      id="a11y-btn"
      type="button"
      onClick={() => setPanelOpen((o) => !o)}
      aria-expanded={panelOpen}
      aria-haspopup="dialog"
      aria-label={label}
      title={`${label} (Alt+Shift+A)`}
      className={`relative flex items-center gap-1.5 rounded-xl border px-2.5 py-2 text-sm font-semibold transition-colors ${
        panelOpen ? 'border-afi-deep bg-afi-deep text-white' : 'border-afi-mist bg-white text-afi-deep hover:bg-afi-ice'
      }`}
    >
      <Accessibility size={18} aria-hidden />
      <span className="hidden xl:inline">{t('btn')}</span>
      {activeCount > 0 && (
        <span className="absolute -end-1.5 -top-1.5 grid h-5 min-w-5 place-items-center rounded-full bg-afi-orange px-1 text-[11px] font-bold leading-none text-white" aria-hidden>
          {activeCount}
        </span>
      )}
    </button>
  );
});

export default AccessibilityButton;
