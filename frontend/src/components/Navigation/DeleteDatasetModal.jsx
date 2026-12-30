import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertCircle, AlertTriangle, Database, Loader2, Trash2, X } from 'lucide-react';

/**
 * Format a dataset row/col integer for display in the confirmation dialog.
 */
function formatCount(value) {
  const num = Number(value);
  if (!Number.isFinite(num) || num < 0) return '0';
  return Math.trunc(num).toLocaleString();
}

/**
 * Format timestamp into a concise localized date-time label.
 */
function formatTimestamp(timestamp) {
  if (!timestamp) return null;
  try {
    const parsed = new Date(timestamp);
    if (Number.isNaN(parsed.getTime())) return null;
    return parsed.toLocaleString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return null;
  }
}

/**
 * Format a short, disambiguating suffix for duplicate-filename protection.
 */
function formatShortId(datasetId) {
  const raw = String(datasetId || '').trim();
  if (!raw) return 'unknown';
  return raw.length > 8 ? `...${raw.slice(-8)}` : raw;
}

/**
 * Accessible confirmation modal for permanent dataset deletion.
 * Requires exact "DELETE" text entry before enabling the destructive action.
 */
export default function DeleteDatasetModal({
  isOpen,
  dataset,
  isDeleting = false,
  error = null,
  onConfirm,
  onCancel,
}) {
  const [confirmText, setConfirmText] = useState('');
  const dialogRef = useRef(null);
  const inputRef = useRef(null);

  const datasetId = dataset?.dataset_id || '';
  const filename = dataset?.filename || 'Untitled dataset';
  const rowCount = dataset?.row_count ?? dataset?.rows ?? 0;
  const colCount = dataset?.column_count ?? dataset?.cols ?? 0;
  const formattedDate = formatTimestamp(dataset?.created_at);
  const shortId = formatShortId(datasetId);
  const canConfirm = Boolean(datasetId) && confirmText === 'DELETE' && !isDeleting;

  // Reset confirmation text and move focus to input when modal opens or dataset changes.
  useEffect(() => {
    if (!isOpen) return;
    setConfirmText('');
    const raf = typeof requestAnimationFrame === 'function'
      ? requestAnimationFrame(() => inputRef.current?.focus())
      : setTimeout(() => inputRef.current?.focus(), 0);
    return () => {
      if (typeof cancelAnimationFrame === 'function' && typeof raf === 'number') {
        cancelAnimationFrame(raf);
      } else {
        clearTimeout(raf);
      }
    };
  }, [isOpen, datasetId]);

  // Keyboard handling: Escape to cancel (unless deleting) and focus trap within dialog.
  useEffect(() => {
    if (!isOpen) return undefined;

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        if (!isDeleting && onCancel) {
          e.preventDefault();
          e.stopPropagation();
          onCancel();
        }
        return;
      }

      if (e.key === 'Tab' && dialogRef.current) {
        const focusable = Array.from(
          dialogRef.current.querySelectorAll(
            'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])'
          )
        ).filter((el) => el.offsetParent !== null || el === document.activeElement);

        if (focusable.length === 0) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];

        if (e.shiftKey) {
          if (document.activeElement === first || !dialogRef.current.contains(document.activeElement)) {
            e.preventDefault();
            last.focus();
          }
        } else if (document.activeElement === last || !dialogRef.current.contains(document.activeElement)) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown, true);
    return () => window.removeEventListener('keydown', handleKeyDown, true);
  }, [isOpen, isDeleting, onCancel]);

  if (!isOpen || !dataset) {
    return null;
  }

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!canConfirm || !onConfirm) return;
    onConfirm();
  };

  const modalContent = (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm"
      data-testid="delete-dataset-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget && !isDeleting && onCancel) {
          onCancel();
        }
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-dataset-modal-title"
        aria-describedby="delete-dataset-modal-desc"
        data-testid="delete-dataset-modal"
        className="w-full max-w-md rounded-2xl border border-surface-border bg-surface-card shadow-2xl p-5 sm:p-6 space-y-4 text-left"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-surface-border/60 pb-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="p-2 rounded-xl bg-rose-500/15 text-rose-400 border border-rose-500/30 shrink-0">
              <AlertTriangle className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <h3
                id="delete-dataset-modal-title"
                className="text-sm font-semibold text-content-primary"
              >
                Delete Dataset?
              </h3>
              <p className="text-[11px] text-content-muted">
                Permanent removal across workspace, storage, and AI index
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onCancel}
            disabled={isDeleting}
            aria-label="Close delete dialog"
            className="p-1.5 rounded-lg text-content-muted hover:text-content-primary hover:bg-surface-elevated transition-colors disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Dataset Identification Box (disambiguates identical filenames) */}
          <div className="p-3 rounded-xl bg-surface-elevated/70 border border-surface-border/70 space-y-1.5 text-xs">
            <div className="flex items-center gap-2 min-w-0">
              <Database className="w-3.5 h-3.5 text-rose-400 shrink-0" />
              <span
                className="font-semibold text-content-primary break-all"
                title={filename}
                data-testid="delete-modal-filename"
              >
                {filename}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pl-5 text-[11px] text-content-muted font-mono">
              <span data-testid="delete-modal-dimensions">
                {formatCount(rowCount)} rows · {formatCount(colCount)} cols
              </span>
              {formattedDate && (
                <span data-testid="delete-modal-date">{formattedDate}</span>
              )}
              <span
                className="px-1.5 py-0.2 rounded bg-surface-card border border-surface-border/60 text-content-secondary"
                title={`Dataset ID: ${datasetId}`}
                data-dataset-id={datasetId}
                data-testid="delete-modal-dataset-id"
              >
                ID: {shortId}
              </span>
            </div>
          </div>

          {/* Permanent Warning */}
          <div
            id="delete-dataset-modal-desc"
            className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/25 text-xs text-content-secondary space-y-1.5 leading-relaxed"
          >
            <p className="font-semibold text-rose-300">
              This action is permanent and cannot be undone.
            </p>
            <p>
              Deleting this dataset permanently removes its database record, stored dataset files, indexed AI search vectors, associated chat conversations, processing jobs, and trained ML models. Saved reports remain intact with their dataset link cleared.
            </p>
          </div>

          {/* Inline Error Alert */}
          {error && (
            <div
              role="alert"
              data-testid="delete-modal-error"
              className="p-2.5 rounded-xl bg-rose-500/15 border border-rose-500/40 text-rose-300 text-xs flex items-start gap-2"
            >
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span className="break-words">{error}</span>
            </div>
          )}

          {/* Confirmation Phrase Input */}
          <div className="space-y-1.5">
            <label
              htmlFor="delete-confirm-phrase-input"
              className="block text-xs font-medium text-content-secondary"
            >
              Type <span className="font-mono font-semibold text-rose-400">DELETE</span> to confirm permanent deletion
            </label>
            <input
              id="delete-confirm-phrase-input"
              ref={inputRef}
              type="text"
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              disabled={isDeleting}
              autoComplete="off"
              spellCheck={false}
              placeholder="DELETE"
              aria-label="Type DELETE to confirm"
              data-testid="delete-confirm-input"
              className="w-full px-3 py-2 rounded-lg bg-surface-bg border border-surface-border text-xs font-mono text-content-primary placeholder:text-content-muted/50 focus:outline-none focus:ring-2 focus:ring-rose-500/60 focus:border-rose-500 disabled:opacity-60"
            />
          </div>

          {/* Actions */}
          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onCancel}
              disabled={isDeleting}
              data-testid="delete-cancel-button"
              className="px-3.5 py-2 rounded-lg text-xs font-medium border border-surface-border bg-surface-elevated text-content-secondary hover:text-content-primary hover:bg-surface-elevated/80 transition-colors disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!canConfirm}
              data-testid="delete-confirm-button"
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold border border-rose-500/50 bg-rose-600 text-white hover:bg-rose-500 transition-colors disabled:opacity-45 disabled:cursor-not-allowed disabled:hover:bg-rose-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400"
            >
              {isDeleting ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>Deleting…</span>
                </>
              ) : (
                <>
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>Permanently Delete</span>
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );

  if (typeof document !== 'undefined' && document.body) {
    return createPortal(modalContent, document.body);
  }
  return modalContent;
}
