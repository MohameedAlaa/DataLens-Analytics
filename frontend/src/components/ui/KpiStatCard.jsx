import React from 'react';

const HYGIENE_ACCENT = {
  success: 'border-emerald-500/35 hover:border-emerald-400/60',
  teal: 'border-teal-500/35 hover:border-teal-400/60',
  warning: 'border-amber-500/35 hover:border-amber-400/60',
  danger: 'border-red-500/35 hover:border-red-400/60',
  neutral: 'border-surface-border hover:border-surface-borderStrong',
};

const VALUE_COLOR = {
  success: 'text-emerald-400',
  teal: 'text-teal-300',
  warning: 'text-amber-400',
  danger: 'text-red-400',
  neutral: 'text-content-primary',
};

/**
 * Standardized KPI Card supporting neutral data facts and clickable authoritative hygiene states.
 */
export default function KpiStatCard({
  label,
  value,
  subtitle,
  badge,
  variant = 'neutral',
  tone = 'neutral',
  onClick,
  ariaLabel,
  className = '',
  ...props
}) {
  const isHygiene = variant === 'hygiene';
  const borderCls = isHygiene
    ? HYGIENE_ACCENT[tone] || HYGIENE_ACCENT.success
    : HYGIENE_ACCENT[tone] || 'border-surface-border';
  const valueCls = VALUE_COLOR[tone] || VALUE_COLOR.neutral;

  const content = (
    <>
      <div className="flex items-center justify-between gap-2 mb-1.5">
        <span className="text-[11px] font-mono font-semibold uppercase tracking-[0.06em] text-content-muted truncate">
          {label}
        </span>
        {badge && <span className="shrink-0">{badge}</span>}
      </div>
      <div className={`font-mono tabular-nums text-[22px] leading-7 font-semibold tracking-tight ${valueCls}`}>
        {value}
      </div>
      {subtitle && (
        <p className="text-xs text-content-secondary mt-1 truncate" title={typeof subtitle === 'string' ? subtitle : undefined}>
          {subtitle}
        </p>
      )}
    </>
  );

  if (typeof onClick === 'function') {
    return (
      <button
        type="button"
        onClick={onClick}
        aria-label={ariaLabel || `${label}: ${value}`}
        className={`w-full text-left rounded-xl bg-surface-card border p-4 transition-colors duration-150 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${borderCls} ${className}`}
        {...props}
      >
        {content}
      </button>
    );
  }

  return (
    <div
      className={`rounded-xl bg-surface-card border p-4 ${borderCls} ${className}`}
      {...props}
    >
      {content}
    </div>
  );
}
