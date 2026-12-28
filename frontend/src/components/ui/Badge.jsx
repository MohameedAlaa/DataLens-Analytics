import React from 'react';

const BADGE_VARIANTS = {
  neutral: 'bg-slate-400/15 text-content-secondary border-slate-400/30',
  brand: 'bg-brand-400/15 text-brand-400 border-brand-400/40',
  success: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35',
  warning: 'bg-amber-500/15 text-amber-400 border-amber-500/35',
  danger: 'bg-red-500/15 text-red-400 border-red-500/35',
};

/**
 * Compact semantic Badge primitive with accessible text-contrast and full pill radius.
 */
export default function Badge({
  children,
  variant = 'neutral',
  className = '',
  ...props
}) {
  const variantCls = BADGE_VARIANTS[variant] || BADGE_VARIANTS.neutral;
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-mono font-medium border ${variantCls} ${className}`}
      {...props}
    >
      {children}
    </span>
  );
}
