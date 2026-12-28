import React from 'react';

/**
 * Standardized flat graphite PanelCard primitive.
 * Header supports flex-wrap so badges (e.g. row/column dimensions) never clip on narrow cards.
 */
export default function PanelCard({
  title,
  subtitle,
  action,
  badge,
  children,
  className = '',
  bodyClassName = '',
  headingLevel = 'h2',
  ...props
}) {
  const HeadingTag = headingLevel === 'h3' ? 'h3' : 'h2';
  const hasHeader = Boolean(title || subtitle || badge || action);

  return (
    <section
      className={`rounded-xl bg-surface-card border border-surface-border p-5 flex flex-col ${className}`}
      {...props}
    >
      {hasHeader && (
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div className="min-w-0 flex flex-wrap items-center gap-2">
            {title && (
              <HeadingTag className="text-[15px] font-semibold text-content-primary tracking-tight">
                {title}
              </HeadingTag>
            )}
            {badge && <div className="max-w-full flex flex-wrap items-center gap-1.5">{badge}</div>}
          </div>
          {action && <div className="shrink-0 flex items-center gap-2">{action}</div>}
          {subtitle && (
            <p className="w-full text-xs text-content-secondary leading-relaxed">{subtitle}</p>
          )}
        </div>
      )}
      <div className={bodyClassName}>{children}</div>
    </section>
  );
}
