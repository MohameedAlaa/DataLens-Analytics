import React from 'react';
import Button from './Button';

/**
 * Contextual EmptyState primitive.
 * Renders optional primary and secondary actions supplied by the owning consumer,
 * with zero hardcoded default labels or actions.
 */
export default function EmptyState({
  icon: Icon,
  title,
  description,
  action = null,
  secondaryAction = null,
  className = '',
  ...props
}) {
  const hasActions = Boolean(action || secondaryAction);

  return (
    <div
      className={`rounded-xl border border-dashed border-surface-border bg-surface-card/70 px-6 py-8 text-center flex flex-col items-center justify-center gap-3 ${className}`}
      {...props}
    >
      {Icon && (
        <div className="w-10 h-10 rounded-xl bg-surface-elevated border border-surface-border flex items-center justify-center text-content-muted">
          <Icon className="w-5 h-5" />
        </div>
      )}
      {title && (
        <h3 className="text-[15px] font-semibold text-content-primary">{title}</h3>
      )}
      {description && (
        <p className="text-[13px] text-content-secondary max-w-md leading-relaxed">
          {description}
        </p>
      )}
      {hasActions && (
        <div className="flex flex-wrap items-center justify-center gap-2.5 pt-1">
          {action && (
            <Button
              variant={action.variant || 'primary'}
              size={action.size || 'md'}
              onClick={action.onClick}
              disabled={action.disabled}
            >
              {action.label}
            </Button>
          )}
          {secondaryAction && (
            <Button
              variant={secondaryAction.variant || 'secondary'}
              size={secondaryAction.size || 'md'}
              onClick={secondaryAction.onClick}
              disabled={secondaryAction.disabled}
            >
              {secondaryAction.label}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
