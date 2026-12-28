import React from 'react';

const VARIANT_CLASSES = {
  primary:
    'bg-brand-400 hover:bg-brand-500 text-[#111215] border border-brand-300/40 font-semibold',
  secondary:
    'bg-surface-overlay hover:bg-surface-elevated text-content-primary border border-surface-border hover:border-surface-borderStrong font-medium',
  ghost:
    'bg-transparent hover:bg-surface-elevated text-content-secondary hover:text-content-primary border border-transparent font-medium',
  danger:
    'bg-red-500/15 hover:bg-red-500/25 text-red-400 border border-red-500/35 font-semibold',
};

const SIZE_CLASSES = {
  sm: 'min-h-[28px] px-2.5 py-1 text-xs rounded-md',
  md: 'min-h-[36px] px-3.5 py-1.5 text-[13px] rounded-lg',
  mobile: 'min-h-[44px] px-4 py-2 text-[13px] rounded-lg',
};

/**
 * Shared Button primitive aligned to Gate C1.1 design tokens and touch-target floors.
 */
export default function Button({
  children,
  variant = 'secondary',
  size = 'md',
  loading = false,
  disabled = false,
  type = 'button',
  className = '',
  ...props
}) {
  const variantCls = VARIANT_CLASSES[variant] || VARIANT_CLASSES.secondary;
  const sizeCls = SIZE_CLASSES[size] || SIZE_CLASSES.md;
  const isDisabled = Boolean(disabled || loading);

  return (
    <button
      type={type}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      className={`inline-flex items-center justify-center gap-2 transition-colors duration-150 active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 focus-visible:ring-offset-2 focus-visible:ring-offset-surface-bg disabled:opacity-50 disabled:cursor-not-allowed disabled:pointer-events-none ${variantCls} ${sizeCls} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}
