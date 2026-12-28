import React, { useEffect, useRef } from 'react';
import { Table, Sparkles, Layers, X } from 'lucide-react';

/**
 * ChartContextPopover
 * Contextual popover displayed when clicking on a chart mark (bar, bin, scatter point).
 * Provides 3 distinct actions:
 * 1. Filter table to this segment
 * 2. Ask Copilot about this segment
 * 3. Isolate this slice
 */
export default function ChartContextPopover({
  isOpen,
  anchorPosition,
  selection,
  onFilterTable,
  onAskCopilot,
  onIsolateSlice,
  onClose,
}) {
  const popoverRef = useRef(null);
  const firstActionRef = useRef(null);
  const prevFocusRef = useRef(null);

  // Capture previous active element and auto-focus first action when opened
  useEffect(() => {
    if (isOpen) {
      prevFocusRef.current = document.activeElement;
      // Focus first action button on the next animation frame
      const timer = setTimeout(() => {
        if (firstActionRef.current) {
          firstActionRef.current.focus();
        }
      }, 50);
      return () => clearTimeout(timer);
    } else if (prevFocusRef.current && typeof prevFocusRef.current.focus === 'function') {
      try {
        prevFocusRef.current.focus();
      } catch {
        // Element may no longer exist in DOM
      }
    }
  }, [isOpen]);

  // Close on Escape or click outside
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        onClose();
      }
    };

    const handlePointerDown = (e) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target)) {
        onClose();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    document.addEventListener('pointerdown', handlePointerDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('pointerdown', handlePointerDown);
    };
  }, [isOpen, onClose]);

  if (!isOpen || !selection || !anchorPosition) return null;

  // Calculate bounded coordinates
  const popoverWidth = typeof window !== 'undefined' ? Math.min(290, window.innerWidth - 32) : 290;
  const popoverHeight = 250;
  let left = anchorPosition.x + 8;
  let top = anchorPosition.y + 8;

  if (typeof window !== 'undefined') {
    if (left + popoverWidth > window.innerWidth - 16) {
      left = Math.max(16, anchorPosition.x - popoverWidth - 8);
    }
    if (top + popoverHeight > window.innerHeight - 16) {
      top = Math.max(16, anchorPosition.y - popoverHeight - 8);
    }
    left = Math.max(16, Math.min(left, window.innerWidth - popoverWidth - 16));
    top = Math.max(16, Math.min(top, window.innerHeight - popoverHeight - 16));
  }

  const { chartType, label, rowCount = 0, totalRows = 0 } = selection;
  const pct = totalRows > 0 ? ((rowCount / totalRows) * 100).toFixed(1) : 0;

  return (
    <div
      ref={popoverRef}
      role="dialog"
      aria-modal="false"
      aria-label="Chart Drill-Down Options"
      data-testid="chart-context-popover"
      className="fixed z-50 w-[min(290px,calc(100vw-32px))] rounded-xl border border-surface-borderStrong bg-[#181a1f] p-3.5 shadow-2xl animate-in fade-in zoom-in-95 duration-100 text-content-primary select-none"
      style={{ left: `${left}px`, top: `${top}px` }}
      onClick={(e) => e.stopPropagation()}
    >
      {/* Header */}
      <div className="flex items-start justify-between gap-2 border-b border-surface-border pb-2.5">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 mb-1">
            <span className="text-[10px] font-mono uppercase tracking-wider px-1.5 py-0.5 rounded bg-brand-500/15 text-brand-400 border border-brand-500/25">
              {chartType}
            </span>
            <span className="text-[11px] text-content-secondary font-mono truncate">
              {rowCount.toLocaleString()} {rowCount === 1 ? 'row' : 'rows'} ({pct}%)
            </span>
          </div>
          <p className="text-xs font-semibold font-mono text-content-primary truncate" title={label}>
            {label}
          </p>
        </div>
        <button
          type="button"
          data-testid="close-popover-btn"
          onClick={onClose}
          className="p-1 rounded-lg text-content-muted hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
          aria-label="Close popover"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      {/* Actions */}
      <div className="mt-2.5 space-y-1.5">
        {/* Action 1: Filter Table */}
        <button
          ref={firstActionRef}
          type="button"
          data-testid="action-filter-table"
          onClick={() => {
            onFilterTable(selection);
            onClose();
          }}
          className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-xs font-medium text-content-secondary hover:text-content-primary hover:bg-brand-500/10 hover:border-brand-500/30 border border-transparent transition-all group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
        >
          <div className="p-1.5 rounded-md bg-surface-elevated group-hover:bg-brand-500/20 text-brand-400 transition-colors shrink-0">
            <Table className="w-3.5 h-3.5" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-content-primary group-hover:text-brand-300 font-semibold text-[11px]">
              Filter table to this segment
            </div>
            <div className="text-[10px] text-content-muted truncate">
              Scrolls to matching records in table
            </div>
          </div>
        </button>

        {/* Action 2: Ask Copilot */}
        <button
          type="button"
          data-testid="action-ask-copilot"
          onClick={() => {
            onAskCopilot(selection);
            onClose();
          }}
          className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-xs font-medium text-content-secondary hover:text-content-primary hover:bg-brand-500/10 hover:border-brand-500/30 border border-transparent transition-all group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
        >
          <div className="p-1.5 rounded-md bg-surface-elevated group-hover:bg-brand-500/20 text-brand-400 transition-colors shrink-0">
            <Sparkles className="w-3.5 h-3.5" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-content-primary group-hover:text-brand-300 font-semibold text-[11px]">
              Ask Copilot about this segment
            </div>
            <div className="text-[10px] text-content-muted truncate">
              Prefills prompt with segment context
            </div>
          </div>
        </button>

        {/* Action 3: Isolate Slice */}
        <button
          type="button"
          data-testid="action-isolate-slice"
          onClick={() => {
            onIsolateSlice(selection);
            onClose();
          }}
          className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-xs font-medium text-content-secondary hover:text-content-primary hover:bg-terracotta-500/10 hover:border-terracotta-500/30 border border-transparent transition-all group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terracotta-400"
        >
          <div className="p-1.5 rounded-md bg-surface-elevated group-hover:bg-terracotta-500/20 text-terracotta-400 transition-colors shrink-0">
            <Layers className="w-3.5 h-3.5" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-content-primary group-hover:text-terracotta-300 font-semibold text-[11px]">
              Isolate this slice
            </div>
            <div className="text-[10px] text-content-muted truncate">
              Temporarily focuses all other charts
            </div>
          </div>
        </button>
      </div>
    </div>
  );
}
