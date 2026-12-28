import React, { useState, useEffect, useRef, useMemo } from 'react';
import {
  X,
  Hash,
  Type,
  Calendar,
  ToggleLeft,
  Filter,
  AlertCircle,
  BarChart2,
  TrendingDown,
  Check,
  RotateCcw,
  Sparkles
} from 'lucide-react';

/**
 * ColumnIntelligencePopover (DL-GAP-02 / Phase 06 WP 6.3)
 *
 * Inline high-density column intelligence popover triggered from table header action button.
 * Provides precomputed metadata, distribution previews, column filtering, and Tukey outlier inspection.
 */
export default function ColumnIntelligencePopover({
  column,
  anchorRect,
  onClose,
  columnProfile,
  datasetInfo,
  activeFilter,
  onApplyFilter,
  onClearFilter,
  triggerElement,
  fallbackRows = [],
}) {
  const popoverRef = useRef(null);
  const [activeTab, setActiveTab] = useState('distribution'); // 'distribution' | 'filter' | 'outliers'

  // ── Keyboard & Outside Click Handling ─────────────────────────────────────
  useEffect(() => {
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
      // Restore focus to triggering header button on unmount
      if (triggerElement && typeof triggerElement.focus === 'function') {
        triggerElement.focus();
      }
    };
  }, [onClose, triggerElement]);

  // Auto-focus first interactive element on mount
  useEffect(() => {
    if (popoverRef.current) {
      const focusable = popoverRef.current.querySelectorAll(
        'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
      );
      if (focusable.length > 0) {
        focusable[0].focus();
      }
    }
  }, []);

  if (!column || !anchorRect) return null;

  // ── Viewport Clamping ─────────────────────────────────────────────────────
  const popoverWidth = typeof window !== 'undefined' ? Math.min(320, window.innerWidth - 32) : 320;
  const popoverHeight = 380;
  let left = anchorRect.left;
  let top = anchorRect.bottom + 6;

  if (typeof window !== 'undefined') {
    if (left + popoverWidth > window.innerWidth - 16) {
      left = Math.max(16, window.innerWidth - popoverWidth - 16);
    }
    if (top + popoverHeight > window.innerHeight - 16) {
      top = Math.max(16, anchorRect.top - popoverHeight - 6);
    }
    left = Math.max(16, left);
    top = Math.max(16, top);
  }

  // ── Resolve Column Metadata (Authoritative Profile + Graceful Fallbacks) ──
  const inferredType = useMemo(() => {
    if (columnProfile?.inferred_type) return columnProfile.inferred_type;
    if (datasetInfo?.numeric_columns?.includes(column)) return 'numeric';
    if (datasetInfo?.date_columns?.includes(column)) return 'datetime';
    if (datasetInfo?.categorical_columns?.includes(column)) return 'categorical';
    // Fallback based on dtypes
    const dt = String(datasetInfo?.dtypes?.[column] || '').toLowerCase();
    if (dt.includes('int') || dt.includes('float')) return 'numeric';
    if (dt.includes('date') || dt.includes('time')) return 'datetime';
    if (dt.includes('bool')) return 'boolean';
    return 'categorical';
  }, [columnProfile, datasetInfo, column]);

  // Missing values computation
  const totalRows = datasetInfo?.shape?.[0] ?? fallbackRows.length ?? 0;
  const nullCount = columnProfile?.null_count ?? fallbackRows.filter((r) => r[column] == null).length;
  const missingPct = totalRows > 0
    ? (columnProfile?.missing_percentage ?? Number(((nullCount / totalRows) * 100).toFixed(1)))
    : 0;

  // Distinct values computation
  const distinctCount = columnProfile?.unique_count ?? new Set(fallbackRows.map((r) => r[column]).filter((v) => v != null)).size;
  const nonNullRows = Math.max(0, totalRows - nullCount);
  const uniquenessPct = nonNullRows > 0
    ? (columnProfile?.uniqueness_percentage ?? Number(((distinctCount / nonNullRows) * 100).toFixed(1)))
    : 0;

  // ── Missingness Color Coding (WP 6.1 specification) ────────────────────────
  let missingBarColor = 'bg-emerald-400';
  let missingBadgeColor = 'text-emerald-400 bg-emerald-500/10 border-emerald-500/20';
  if (missingPct > 20) {
    missingBarColor = 'bg-[#e06d53]'; // Terracotta
    missingBadgeColor = 'text-[#e06d53] bg-[#e06d53]/10 border-[#e06d53]/20';
  } else if (missingPct >= 5) {
    missingBarColor = 'bg-amber-400'; // Orange
    missingBadgeColor = 'text-amber-400 bg-amber-500/10 border-amber-500/20';
  }

  // ── Filter by Column State ────────────────────────────────────────────────
  const isNumeric = inferredType === 'numeric';
  const isCategorical = inferredType === 'categorical';
  const isDate = inferredType === 'datetime';

  // Numeric filter bounds
  const defaultMin = columnProfile?.distribution?.min ?? '';
  const defaultMax = columnProfile?.distribution?.max ?? '';
  const [filterMin, setFilterMin] = useState(() => {
    if (activeFilter?.range) return String(activeFilter.range[0]);
    if (activeFilter?.['>='] != null) return String(activeFilter['>=']);
    if (activeFilter?.['>'] != null) return String(activeFilter['>']);
    return String(defaultMin);
  });
  const [filterMax, setFilterMax] = useState(() => {
    if (activeFilter?.range) return String(activeFilter.range[1]);
    if (activeFilter?.['<='] != null) return String(activeFilter['<=']);
    if (activeFilter?.['<'] != null) return String(activeFilter['<']);
    return String(defaultMax);
  });

  // Categorical filter selections
  const topCats = columnProfile?.top_categories || [];
  const [selectedCats, setSelectedCats] = useState(
    Array.isArray(activeFilter) ? activeFilter : []
  );

  // Outlier statistics & state
  const iqrOutliers = columnProfile?.outliers?.iqr;
  const hasOutlierStats = isNumeric && iqrOutliers && iqrOutliers.status === 'evaluated';
  const lowerFence = iqrOutliers?.lower_fence;
  const upperFence = iqrOutliers?.upper_fence;
  const outlierCount = iqrOutliers?.outlier_count ?? 0;
  const isOutlierFilterActive = Boolean(
    activeFilter?.outside || activeFilter?.outliers
  );

  // ── Quick Action Handlers ─────────────────────────────────────────────────
  const handleApplyNumericFilter = (e) => {
    e.preventDefault();
    const minVal = filterMin.trim() !== '' ? Number(filterMin) : Number(defaultMin);
    const maxVal = filterMax.trim() !== '' ? Number(filterMax) : Number(defaultMax);
    onApplyFilter({ range: [minVal, maxVal] });
    onClose();
  };

  const handleToggleCat = (val) => {
    setSelectedCats((prev) =>
      prev.includes(val) ? prev.filter((v) => v !== val) : [...prev, val]
    );
  };

  const handleApplyCatFilter = (e) => {
    e.preventDefault();
    if (selectedCats.length > 0) {
      onApplyFilter(selectedCats);
    } else {
      onClearFilter();
    }
    onClose();
  };

  const handleApplyOutlierFilter = () => {
    if (lowerFence != null && upperFence != null) {
      onApplyFilter({ outside: [Number(lowerFence), Number(upperFence)] });
      onClose();
    }
  };

  const handleClearCurrentFilter = () => {
    onClearFilter();
    onClose();
  };

  return (
    <div
      ref={popoverRef}
      role="dialog"
      aria-modal="false"
      aria-label={`Column Intelligence: ${column}`}
      data-testid="column-intelligence-popover"
      className="fixed z-50 w-[min(320px,calc(100vw-32px))] rounded-xl border border-surface-borderStrong bg-[#181a1f] p-3.5 shadow-2xl animate-in fade-in zoom-in-95 duration-100 text-content-primary select-none"
      style={{ left: `${left}px`, top: `${top}px` }}
      onClick={(e) => e.stopPropagation()}
    >
      {/* ── Popover Header ── */}
      <div className="flex items-start justify-between gap-2 border-b border-surface-border pb-2.5">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 mb-1">
            {/* Type Indicator */}
            {isNumeric && (
              <span className="inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-wider px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/25">
                <Hash className="w-2.5 h-2.5" />
                Numeric
              </span>
            )}
            {isCategorical && (
              <span className="inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-wider px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-400 border border-sky-500/25">
                <Type className="w-2.5 h-2.5" />
                Text
              </span>
            )}
            {isDate && (
              <span className="inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-wider px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400 border border-amber-500/25">
                <Calendar className="w-2.5 h-2.5" />
                Date
              </span>
            )}
            {inferredType === 'boolean' && (
              <span className="inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-wider px-1.5 py-0.5 rounded bg-purple-500/15 text-purple-400 border border-purple-500/25">
                <ToggleLeft className="w-2.5 h-2.5" />
                Boolean
              </span>
            )}

            {/* Active filter badge if filtered */}
            {activeFilter && (
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-brand-500/20 text-brand-400 border border-brand-500/30">
                Filtered
              </span>
            )}
          </div>

          <h4 className="text-xs font-semibold font-mono text-content-primary truncate" title={column}>
            {column}
          </h4>
        </div>

        <button
          type="button"
          data-testid="close-column-popover-btn"
          onClick={onClose}
          className="p-1 rounded-lg text-content-muted hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
          aria-label="Close column menu"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      {/* ── Metadata Statistics Cards ── */}
      <div className="grid grid-cols-2 gap-2 my-2.5">
        {/* Missing Values Card */}
        <div className="p-2 rounded-lg bg-surface-elevated border border-surface-border">
          <div className="flex items-center justify-between text-[10px] text-content-secondary mb-1">
            <span>Missing</span>
            <span className={`font-mono px-1 rounded border text-[9px] ${missingBadgeColor}`}>
              {totalRows > 0 ? `${missingPct}%` : 'N/A'}
            </span>
          </div>
          <div className="text-xs font-mono font-semibold text-content-primary">
            {nullCount.toLocaleString()} <span className="text-[10px] text-content-muted font-normal">/ {totalRows.toLocaleString()}</span>
          </div>
          {/* Progress bar */}
          <div className="mt-1.5 w-full h-1 bg-surface-card rounded-full overflow-hidden">
            <div
              className={`h-full ${missingBarColor} transition-all duration-300`}
              style={{ width: `${Math.min(100, Math.max(0, missingPct))}%` }}
            />
          </div>
        </div>

        {/* Distinct Values Card */}
        <div className="p-2 rounded-lg bg-surface-elevated border border-surface-border">
          <div className="flex items-center justify-between text-[10px] text-content-secondary mb-1">
            <span>Distinct</span>
            <span className="font-mono text-[9px] text-content-muted">
              {totalRows > 0 ? `${uniquenessPct}%` : 'N/A'}
            </span>
          </div>
          <div className="text-xs font-mono font-semibold text-content-primary">
            {distinctCount.toLocaleString()}
          </div>
          <div className="mt-1.5 text-[9px] text-content-muted truncate">
            {columnProfile?.is_unique ? 'Unique key' : (columnProfile?.is_constant ? 'Constant value' : 'Cardinality')}
          </div>
        </div>
      </div>

      {/* ── Quick Action Tab Switcher ── */}
      <div className="flex items-center rounded-lg bg-surface-elevated p-0.5 border border-surface-border mb-2.5">
        <button
          type="button"
          data-testid="tab-distribution"
          onClick={() => setActiveTab('distribution')}
          className={`flex-1 flex items-center justify-center gap-1.5 py-1 text-[11px] font-medium rounded-md transition-all ${
            activeTab === 'distribution'
              ? 'bg-surface-card text-brand-400 font-semibold shadow-sm'
              : 'text-content-secondary hover:text-content-primary'
          }`}
        >
          <BarChart2 className="w-3 h-3" />
          <span>Distribution</span>
        </button>

        <button
          type="button"
          data-testid="tab-filter"
          onClick={() => setActiveTab('filter')}
          className={`flex-1 flex items-center justify-center gap-1.5 py-1 text-[11px] font-medium rounded-md transition-all ${
            activeTab === 'filter'
              ? 'bg-surface-card text-brand-400 font-semibold shadow-sm'
              : 'text-content-secondary hover:text-content-primary'
          }`}
        >
          <Filter className="w-3 h-3" />
          <span>Filter</span>
        </button>

        <button
          type="button"
          data-testid="tab-outliers"
          onClick={() => setActiveTab('outliers')}
          className={`flex-1 flex items-center justify-center gap-1.5 py-1 text-[11px] font-medium rounded-md transition-all ${
            activeTab === 'outliers'
              ? 'bg-surface-card text-brand-400 font-semibold shadow-sm'
              : 'text-content-secondary hover:text-content-primary'
          }`}
        >
          <TrendingDown className="w-3 h-3" />
          <span>Outliers</span>
        </button>
      </div>

      {/* ── Tab Content ── */}
      <div className="min-h-[140px] flex flex-col justify-between">
        {/* TAB 1: SHOW DISTRIBUTION */}
        {activeTab === 'distribution' && (
          <div className="space-y-2 text-xs" data-testid="distribution-panel">
            {isNumeric && (
              <div>
                {/* Descriptive Statistics Strip */}
                {columnProfile?.distribution?.mean !== undefined && (
                  <div className="flex items-center justify-between text-[10px] font-mono text-content-secondary border-b border-surface-border/50 pb-1.5 mb-2">
                    <span>Mean: <strong className="text-content-primary">{Number(columnProfile.distribution.mean).toFixed(2)}</strong></span>
                    <span>Med: <strong className="text-content-primary">{Number(columnProfile.distribution.median).toFixed(2)}</strong></span>
                    <span>Std: <strong className="text-content-primary">{Number(columnProfile.distribution.std).toFixed(2)}</strong></span>
                  </div>
                )}

                {/* Precomputed Histogram Mini Sparkline */}
                {columnProfile?.distribution?.histogram?.length ? (
                  <div>
                    <div className="flex items-end gap-1 h-16 w-full pt-2 px-1 bg-surface-elevated/40 rounded-lg border border-surface-border/50">
                      {(() => {
                        const hist = columnProfile.distribution.histogram;
                        const maxCount = Math.max(...hist.map((b) => b.count), 1);
                        return hist.map((bin, bi) => {
                          const heightPct = Math.max(8, Math.round((bin.count / maxCount) * 100));
                          return (
                            <div
                              key={bi}
                              className="flex-1 flex flex-col items-center justify-end h-full group/bin relative cursor-default"
                            >
                              <div
                                style={{ height: `${heightPct}%` }}
                                className="w-full rounded-t bg-brand-400/80 group-hover/bin:bg-brand-400 group-hover/bin:brightness-110 transition-all"
                                title={`Range: ${bin.bin_start} - ${bin.bin_end} (${bin.count} rows)`}
                              />
                            </div>
                          );
                        });
                      })()}
                    </div>
                    {/* Range Labels */}
                    <div className="flex items-center justify-between text-[9px] font-mono text-content-muted mt-1 px-1">
                      <span>{Number(columnProfile.distribution.min ?? 0).toFixed(1)}</span>
                      <span className="text-[8px] uppercase tracking-wider text-content-muted/70">8-Bin Histogram</span>
                      <span>{Number(columnProfile.distribution.max ?? 0).toFixed(1)}</span>
                    </div>
                  </div>
                ) : (
                  <div className="p-3 text-center text-[11px] text-content-muted bg-surface-elevated rounded-lg">
                    Distribution unavailable (insufficient sample or constant column).
                  </div>
                )}
              </div>
            )}

            {/* Categorical Distribution: Top 5 Categories */}
            {isCategorical && (
              <div className="space-y-1.5">
                <p className="text-[10px] uppercase font-mono tracking-wider text-content-muted mb-1">
                  Top Categories (Frequency)
                </p>
                {topCats.length > 0 ? (
                  topCats.slice(0, 5).map((cat, ci) => (
                    <div key={ci} className="space-y-0.5">
                      <div className="flex items-center justify-between text-[10px]">
                        <span className="font-mono text-content-primary truncate max-w-[170px]" title={cat.value}>
                          {cat.value}
                        </span>
                        <span className="font-mono text-content-muted shrink-0">
                          {cat.count} ({cat.percentage}%)
                        </span>
                      </div>
                      <div className="w-full h-1 bg-surface-card rounded-full overflow-hidden">
                        <div
                          className="h-full bg-sky-400/80 rounded-full"
                          style={{ width: `${Math.min(100, Math.max(0, cat.percentage))}%` }}
                        />
                      </div>
                    </div>
                  ))
                ) : (
                  <div className="p-3 text-center text-[11px] text-content-muted bg-surface-elevated rounded-lg">
                    No discrete categories recorded.
                  </div>
                )}
              </div>
            )}

            {/* Datetime Distribution */}
            {isDate && (
              <div className="space-y-1 text-[11px] text-content-secondary">
                <p className="text-[10px] uppercase font-mono tracking-wider text-content-muted mb-1">
                  Temporal Range
                </p>
                {topCats.length > 0 ? (
                  topCats.slice(0, 4).map((d, di) => (
                    <div key={di} className="flex items-center justify-between font-mono text-[10px] p-1 rounded bg-surface-elevated">
                      <span className="truncate">{d.value}</span>
                      <span className="text-content-muted">{d.count} rows</span>
                    </div>
                  ))
                ) : (
                  <div className="p-3 text-center text-[11px] text-content-muted bg-surface-elevated rounded-lg">
                    No date frequencies available.
                  </div>
                )}
              </div>
            )}

            {inferredType === 'boolean' && (
              <div className="space-y-1.5">
                <p className="text-[10px] uppercase font-mono tracking-wider text-content-muted mb-1">
                  Boolean Proportions
                </p>
                {topCats.map((b, bi) => (
                  <div key={bi} className="flex items-center justify-between text-[10px] font-mono p-1 rounded bg-surface-elevated">
                    <span>{b.value}</span>
                    <span>{b.count} ({b.percentage}%)</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB 2: FILTER BY COLUMN */}
        {activeTab === 'filter' && (
          <div className="space-y-2.5 text-xs" data-testid="filter-panel">
            {isNumeric && (
              <form onSubmit={handleApplyNumericFilter} className="space-y-2">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="text-[10px] font-mono text-content-muted block mb-0.5">Min Range</label>
                    <input
                      type="number"
                      step="any"
                      data-testid="numeric-filter-min"
                      value={filterMin}
                      onChange={(e) => setFilterMin(e.target.value)}
                      placeholder={String(defaultMin)}
                      className="w-full px-2 py-1 bg-surface-elevated border border-surface-border rounded-lg font-mono text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                    />
                  </div>
                  <div>
                    <label className="text-[10px] font-mono text-content-muted block mb-0.5">Max Range</label>
                    <input
                      type="number"
                      step="any"
                      data-testid="numeric-filter-max"
                      value={filterMax}
                      onChange={(e) => setFilterMax(e.target.value)}
                      placeholder={String(defaultMax)}
                      className="w-full px-2 py-1 bg-surface-elevated border border-surface-border rounded-lg font-mono text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                    />
                  </div>
                </div>

                <div className="flex items-center gap-1.5 pt-1">
                  <button
                    type="submit"
                    data-testid="apply-column-filter-btn"
                    className="flex-1 px-3 py-1.5 rounded-lg bg-brand-500 text-black font-semibold text-xs hover:bg-brand-400 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                  >
                    Apply Filter
                  </button>
                  {activeFilter && (
                    <button
                      type="button"
                      data-testid="clear-column-filter-btn"
                      onClick={handleClearCurrentFilter}
                      className="px-2.5 py-1.5 rounded-lg border border-surface-border bg-surface-elevated text-content-secondary hover:text-content-primary transition-colors text-xs"
                      title="Clear filter on this column"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              </form>
            )}

            {isCategorical && (
              <form onSubmit={handleApplyCatFilter} className="space-y-2">
                <p className="text-[10px] font-mono text-content-muted">Select values to retain in table:</p>
                <div className="max-h-28 overflow-y-auto custom-scrollbar space-y-1 p-1 bg-surface-elevated rounded-lg border border-surface-border">
                  {topCats.length > 0 ? (
                    topCats.map((cat) => {
                      const checked = selectedCats.includes(cat.value);
                      return (
                        <label
                          key={cat.value}
                          className="flex items-center gap-2 px-1.5 py-0.5 rounded hover:bg-surface-card cursor-pointer text-[11px] font-mono"
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => handleToggleCat(cat.value)}
                            className="rounded border-surface-border text-brand-400 accent-brand-400 focus:ring-0"
                          />
                          <span className="truncate flex-1 text-content-primary">{cat.value}</span>
                          <span className="text-[9px] text-content-muted">{cat.count}</span>
                        </label>
                      );
                    })
                  ) : (
                    <p className="text-[10px] text-content-muted p-2 text-center">No distinct values found.</p>
                  )}
                </div>

                <div className="flex items-center gap-1.5 pt-1">
                  <button
                    type="submit"
                    data-testid="apply-column-filter-btn"
                    className="flex-1 px-3 py-1.5 rounded-lg bg-brand-500 text-black font-semibold text-xs hover:bg-brand-400 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                  >
                    Apply Filter ({selectedCats.length})
                  </button>
                  {activeFilter && (
                    <button
                      type="button"
                      data-testid="clear-column-filter-btn"
                      onClick={handleClearCurrentFilter}
                      className="px-2.5 py-1.5 rounded-lg border border-surface-border bg-surface-elevated text-content-secondary hover:text-content-primary transition-colors text-xs"
                      title="Clear filter on this column"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              </form>
            )}

            {!isNumeric && !isCategorical && (
              <div className="p-3 text-center text-xs text-content-muted bg-surface-elevated rounded-lg">
                Quick filtering is available for numeric and text columns.
              </div>
            )}
          </div>
        )}

        {/* TAB 3: INSPECT OUTLIERS */}
        {activeTab === 'outliers' && (
          <div className="space-y-2 text-xs" data-testid="outliers-panel">
            {hasOutlierStats ? (
              <div className="space-y-2.5">
                <div className="p-2 rounded-lg bg-surface-elevated border border-surface-border space-y-1.5 font-mono text-[10px]">
                  <div className="flex items-center justify-between">
                    <span className="text-content-muted">Tukey Lower Fence:</span>
                    <strong className="text-content-primary">{lowerFence !== undefined ? Number(lowerFence).toFixed(2) : 'N/A'}</strong>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-content-muted">Tukey Upper Fence:</span>
                    <strong className="text-content-primary">{upperFence !== undefined ? Number(upperFence).toFixed(2) : 'N/A'}</strong>
                  </div>
                  <div className="flex items-center justify-between pt-1 border-t border-surface-border/50 text-[11px]">
                    <span className="text-content-secondary">Detected Outliers:</span>
                    <strong className={outlierCount > 0 ? 'text-[#e06d53]' : 'text-emerald-400'}>
                      {outlierCount} row{outlierCount !== 1 ? 's' : ''} ({iqrOutliers.outlier_percentage}%)
                    </strong>
                  </div>
                </div>

                <div className="pt-1">
                  {isOutlierFilterActive ? (
                    <div className="space-y-1.5">
                      <div className="flex items-center gap-1.5 px-2 py-1 rounded bg-[#e06d53]/15 text-[#e06d53] border border-[#e06d53]/30 text-[10px] font-mono">
                        <Check className="w-3 h-3 shrink-0" />
                        <span>Outlier filter active (outside fences)</span>
                      </div>
                      <button
                        type="button"
                        data-testid="clear-outlier-filter-btn"
                        onClick={handleClearCurrentFilter}
                        className="w-full px-3 py-1.5 rounded-lg border border-surface-border bg-surface-elevated text-content-secondary hover:text-content-primary text-xs transition-colors"
                      >
                        Clear Outlier Filter
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      data-testid="filter-outliers-btn"
                      disabled={outlierCount === 0 || lowerFence == null || upperFence == null}
                      onClick={handleApplyOutlierFilter}
                      className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#e06d53] text-white font-semibold text-xs hover:bg-[#d05c42] disabled:opacity-40 disabled:pointer-events-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#e06d53]"
                    >
                      <Filter className="w-3 h-3" />
                      <span>Filter Table to Outliers ({outlierCount})</span>
                    </button>
                  )}
                  <p className="text-[9px] text-content-muted text-center mt-1">
                    Filters table to records strictly beyond standard IQR fences.
                  </p>
                </div>
              </div>
            ) : (
              <div className="p-3 text-center text-[11px] text-content-muted bg-surface-elevated rounded-lg space-y-1">
                <AlertCircle className="w-4 h-4 mx-auto text-content-muted mb-1" />
                <p>
                  {isNumeric
                    ? 'No outlier analysis available (zero variance or insufficient sample).'
                    : 'Tukey outlier inspection is only available for continuous numeric columns.'}
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

