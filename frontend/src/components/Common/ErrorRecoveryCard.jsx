import React, { useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Clock,
  FileText,
  RefreshCw,
  Sparkles,
  Timer,
  Upload,
  X,
  ChevronDown,
  ChevronUp,
  HelpCircle,
  Table,
} from 'lucide-react';
import { parseApiError } from '../../utils/apiClient';

/**
 * Actionable Error Recovery Card (WP 6.4 / DL-GAP-08).
 * Provides contextual, plain-English explanations and one-click recovery actions
 * for failed dataset uploads, statistical computations, and AI queries.
 */
export default function ErrorRecoveryCard({
  error,
  onAction,
  onDismiss,
  isRetrying = false,
  compact = false,
  titleOverride = null,
  className = '',
}) {
  const [showFormatGuidance, setShowFormatGuidance] = useState(false);

  if (!error) return null;

  // Normalize error using parseApiError if not already structured
  const structured =
    typeof error === 'object' && error !== null && 'category' in error
      ? error
      : parseApiError(error);

  const {
    title = 'Operation Failed',
    message = 'An unexpected error occurred.',
    category = 'general',
    operation = 'System',
    status = null,
    retryable = false,
    recoveryActions = [],
    requestId = null,
  } = structured;

  const displayTitle = titleOverride || title;

  // Icon and theme selection based on category
  const getTheme = () => {
    switch (category) {
      case 'upload':
        return {
          icon: Upload,
          accentBorder: 'border-terracotta-500/30',
          bgTint: 'bg-terracotta-500/10',
          badgeBg: 'bg-terracotta-500/20 text-terracotta-300 border-terracotta-500/30',
          accentText: 'text-terracotta-400',
        };
      case 'ai_rate_limit':
        return {
          icon: Clock,
          accentBorder: 'border-amber-500/30',
          bgTint: 'bg-amber-500/10',
          badgeBg: 'bg-amber-500/20 text-amber-300 border-amber-500/30',
          accentText: 'text-amber-400',
        };
      case 'timeout':
        return {
          icon: Timer,
          accentBorder: 'border-amber-500/30',
          bgTint: 'bg-amber-500/10',
          badgeBg: 'bg-amber-500/20 text-amber-300 border-amber-500/30',
          accentText: 'text-amber-400',
        };
      case 'calculation':
        return {
          icon: AlertTriangle,
          accentBorder: 'border-rose-500/30',
          bgTint: 'bg-rose-500/10',
          badgeBg: 'bg-rose-500/20 text-rose-300 border-rose-500/30',
          accentText: 'text-rose-400',
        };
      default:
        return {
          icon: AlertCircle,
          accentBorder: 'border-rose-500/30',
          bgTint: 'bg-rose-500/10',
          badgeBg: 'bg-rose-500/20 text-rose-300 border-rose-500/30',
          accentText: 'text-rose-400',
        };
    }
  };

  const theme = getTheme();
  const IconComponent = theme.icon;

  const handleActionClick = (actionName, payload = null) => {
    if (actionName === 'format_guidance') {
      setShowFormatGuidance((prev) => !prev);
      return;
    }
    if (onAction) {
      onAction(actionName, payload);
    }
  };

  return (
    <div
      role="alert"
      aria-live="polite"
      data-testid="error-recovery-card"
      data-category={category}
      className={`
        relative rounded-2xl border ${theme.accentBorder} ${theme.bgTint}
        backdrop-blur-sm p-4 sm:p-5 text-content-primary shadow-lg transition-all duration-200
        focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400
        ${compact ? 'text-xs' : 'text-sm'}
        ${className}
      `}
    >
      {/* ── Top Bar: Badges & Dismiss ────────────────────────── */}
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 px-2.5 py-0.5 rounded-full border text-[11px] font-medium font-mono uppercase tracking-wider bg-surface-card/60 border-surface-border text-content-secondary">
            <IconComponent className={`w-3.5 h-3.5 ${theme.accentText}`} />
            <span>{operation}</span>
          </div>

          {status && (
            <span
              data-testid="error-status-badge"
              className="px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold bg-surface-elevated border border-surface-border text-content-muted"
            >
              HTTP {status}
            </span>
          )}

          {retryable && (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-brand-500/10 border border-brand-500/20 text-brand-300">
              Recoverable
            </span>
          )}
        </div>

        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss error card"
            data-testid="dismiss-error-btn"
            className="p-1 rounded-lg text-content-muted hover:text-content-primary hover:bg-surface-elevated/80 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      {/* ── Title & Plain-English Explanation ────────────────── */}
      <div className="mt-3 space-y-1.5">
        <h3
          data-testid="error-title"
          className="font-bold text-content-primary tracking-tight text-sm sm:text-base flex items-center gap-2"
        >
          <span>{displayTitle}</span>
        </h3>

        <p
          data-testid="error-explanation"
          className="text-xs sm:text-sm text-content-secondary leading-relaxed"
        >
          {message}
        </p>

        {requestId && (
          <p className="text-[10px] font-mono text-content-muted">
            Reference ID: <span className="select-all">{requestId}</span>
          </p>
        )}
      </div>

      {/* ── Expandable CSV Format Guidance ────────────────────── */}
      {showFormatGuidance && (
        <div
          data-testid="csv-format-guidance-panel"
          className="mt-3.5 p-3.5 rounded-xl border border-surface-border bg-surface-card/90 space-y-2.5 text-xs text-content-secondary animate-in fade-in duration-150"
        >
          <div className="flex items-center gap-2 text-content-primary font-semibold">
            <HelpCircle className="w-4 h-4 text-brand-400" />
            <span>Valid Tabular File Guidelines</span>
          </div>

          <ul className="space-y-1.5 list-disc list-inside text-[11px] leading-relaxed text-content-secondary">
            <li>
              <strong className="text-content-primary font-medium">Header Row:</strong> Line 1 must contain column names with no empty or duplicate headers.
            </li>
            <li>
              <strong className="text-content-primary font-medium">Delimiter:</strong> Standard commas (<code className="px-1 py-0.5 rounded bg-surface-elevated font-mono text-brand-300">,</code>) are standard. Quotes must be closed.
            </li>
            <li>
              <strong className="text-content-primary font-medium">Encoding:</strong> UTF-8 or ASCII is required. Avoid corrupted character encoding.
            </li>
            <li>
              <strong className="text-content-primary font-medium">Consistent Width:</strong> Every row should contain the same number of fields as the header.
            </li>
          </ul>
        </div>
      )}

      {/* ── Actionable Recovery Buttons ──────────────────────── */}
      <div
        data-testid="recovery-actions-bar"
        className="mt-4 pt-3 border-t border-surface-border/50 flex flex-wrap items-center gap-2"
      >
        {recoveryActions.map((actionItem) => {
          const actionKey = actionItem.action;
          const label = actionItem.label;

          if (actionKey === 'format_guidance') {
            return (
              <button
                key={actionKey}
                type="button"
                onClick={() => handleActionClick('format_guidance')}
                data-testid="action-format-guidance"
                className="px-3 py-1.5 rounded-xl text-xs font-medium border border-surface-border bg-surface-card/70 hover:bg-surface-elevated text-content-primary flex items-center gap-1.5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <FileText className="w-3.5 h-3.5 text-brand-400" />
                <span>{label}</span>
                {showFormatGuidance ? (
                  <ChevronUp className="w-3 h-3 text-content-muted" />
                ) : (
                  <ChevronDown className="w-3 h-3 text-content-muted" />
                )}
              </button>
            );
          }

          if (actionKey === 'switch_sample') {
            return (
              <button
                key={actionKey}
                type="button"
                disabled={isRetrying}
                onClick={() => handleActionClick('switch_sample')}
                data-testid="action-switch-sample"
                className="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-brand-500/15 hover:bg-brand-500/25 border border-brand-500/30 text-brand-300 flex items-center gap-1.5 transition-all active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <Sparkles className="w-3.5 h-3.5 text-brand-400" />
                <span>{label}</span>
              </button>
            );
          }

          if (actionKey === 'select_file') {
            return (
              <button
                key={actionKey}
                type="button"
                disabled={isRetrying}
                onClick={() => handleActionClick('select_file')}
                data-testid="action-select-file"
                className="px-3 py-1.5 rounded-xl text-xs font-medium border border-surface-border bg-surface-card hover:bg-surface-elevated text-content-primary flex items-center gap-1.5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <Upload className="w-3.5 h-3.5 text-content-secondary" />
                <span>{label}</span>
              </button>
            );
          }

          if (actionKey === 'retry_prompt' || actionKey === 'retry_operation') {
            return (
              <button
                key={actionKey}
                type="button"
                disabled={isRetrying}
                onClick={() => handleActionClick(actionKey)}
                data-testid="action-retry"
                className="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-brand-500 text-surface-bg hover:bg-brand-400 transition-all flex items-center gap-1.5 active:scale-[0.98] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <RefreshCw
                  className={`w-3.5 h-3.5 ${isRetrying ? 'animate-spin' : ''}`}
                />
                <span>{isRetrying ? 'Retrying…' : label}</span>
              </button>
            );
          }

          return (
            <button
              key={actionKey}
              type="button"
              disabled={isRetrying}
              onClick={() => handleActionClick(actionKey)}
              data-testid={`action-${actionKey}`}
              className="px-3 py-1.5 rounded-xl text-xs font-medium border border-surface-border bg-surface-card hover:bg-surface-elevated text-content-primary flex items-center gap-1.5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            >
              <span>{label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
