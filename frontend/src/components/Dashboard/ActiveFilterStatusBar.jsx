import React, { useMemo, useCallback, useRef, useState, useLayoutEffect } from 'react';
import PropTypes from 'prop-types';
import { Filter, X, RotateCcw, BarChart2, Calendar, Hash, Tag, Layers } from 'lucide-react';
import { formatFilterValue } from '../../utils/filterFormatters';

export default function ActiveFilterStatusBar({
  filters = {},
  datasetInfo = null,
  chartFilter = null,
  onClearChartFilter = null,
  onApplyFilters,
  onClearAllFilters,
  loading = false,
}) {
  const [liveAnnouncement, setLiveAnnouncement] = useState('');
  const pendingFocusRef = useRef(null);
  const pillButtonsRef = useRef({});

  // 1. Normalize active filters into individual pill descriptors
  const pills = useMemo(() => {
    if (!filters || typeof filters !== 'object') return [];
    const result = [];

    // Identify columns governed by an active chartFilter
    const isChartScatter = chartFilter?.chartType === 'scatter';
    const chartCols = isChartScatter
      ? [chartFilter.columnX, chartFilter.columnY]
      : chartFilter?.column ? [chartFilter.column] : [];

    // If chart filter is active, add ONE combined, atomic pill representing the chart drilldown
    if (chartFilter) {
      const displayCol = isChartScatter
        ? `${chartFilter.columnX} & ${chartFilter.columnY}`
        : chartFilter.column;
      result.push({
        id: `chart-${chartFilter.chartType}-${chartCols.join('-')}`,
        type: 'chart',
        isChart: true,
        displayColumn: displayCol,
        displayValue: chartFilter.label || 'Chart Drilldown',
        tooltip: `Chart Drilldown: ${chartFilter.label || displayCol}`,
      });
    }

    // Process all other filters in centralized `filters`
    Object.entries(filters).forEach(([col, val]) => {
      if (val === undefined || val === null) return;

      // Skip columns that are currently represented by the active chartFilter
      if (chartCols.includes(col)) {
        return;
      }

      const isCat = datasetInfo?.categorical_columns?.includes(col);
      const isNum = datasetInfo?.numeric_columns?.includes(col);
      const isDate = datasetInfo?.date_columns?.includes(col);

      // Categorical array -> individual pill per selected value
      if (Array.isArray(val)) {
        val.forEach((item) => {
          result.push({
            id: `cat-${col}-${item}`,
            type: 'categorical',
            column: col,
            value: item,
            displayColumn: col,
            displayValue: String(item),
            removeType: 'array-item',
          });
        });
        return;
      }

      // Range, operator, or scalar object
      result.push({
        id: `col-${col}`,
        type: isNum ? 'numeric' : isDate ? 'date' : 'operator',
        column: col,
        value: val,
        displayColumn: col,
        displayValue: formatFilterValue(val),
        removeType: 'column-key',
      });
    });

    return result;
  }, [filters, datasetInfo, chartFilter]);

  // 2. Deterministic WCAG Focus Management after render
  useLayoutEffect(() => {
    if (!pendingFocusRef.current) return;
    const { action, targetId, index } = pendingFocusRef.current;
    pendingFocusRef.current = null;

    if (action === 'dismiss-pill') {
      const btn = pillButtonsRef.current[targetId] ||
                  pillButtonsRef.current[pills[index]?.id] ||
                  pillButtonsRef.current[pills[index - 1]?.id];
      if (btn && typeof btn.focus === 'function') {
        btn.focus();
      } else {
        // Final pill was removed, focus primary persistent control
        const fallback = document.querySelector('[aria-label="Toggle Dataset Filters Section"]');
        if (fallback && typeof fallback.focus === 'function') {
          fallback.focus();
        }
      }
    } else if (action === 'clear-all') {
      const fallback = document.getElementById('analytics-overview-header') ||
                       document.querySelector('[aria-label="Toggle Dataset Filters Section"]');
      if (fallback && typeof fallback.focus === 'function') {
        fallback.focus();
      }
    }
  }, [pills]);

  // 3. Pill Dismissal Handler
  const handleDismissPill = useCallback((pill, index) => {
    // Record expected focus destination before state changes
    const nextPill = pills[index + 1] || pills[index - 1];
    pendingFocusRef.current = {
      action: 'dismiss-pill',
      targetId: nextPill?.id,
      index,
    };

    // Calculate remaining count for audible announcement
    const remaining = pills.length - 1;
    if (remaining === 0) {
      setLiveAnnouncement(`Removed filter for ${pill.displayColumn}: ${pill.displayValue}. All filters removed. Showing all dataset rows.`);
    } else {
      setLiveAnnouncement(`Removed filter for ${pill.displayColumn}: ${pill.displayValue}. ${remaining} active filter${remaining === 1 ? '' : 's'} remain.`);
    }

    // If dismissing chart pill, delegate to chart clear handler
    if (pill.isChart) {
      if (typeof onClearChartFilter === 'function') {
        onClearChartFilter();
      }
      return;
    }

    if (!onApplyFilters) return;
    const nextFilters = { ...filters };

    if (pill.removeType === 'array-item') {
      const currentList = Array.isArray(nextFilters[pill.column]) ? nextFilters[pill.column] : [];
      const updatedList = currentList.filter((v) => String(v) !== String(pill.value));
      if (updatedList.length > 0) {
        nextFilters[pill.column] = updatedList;
      } else {
        delete nextFilters[pill.column];
      }
    } else {
      delete nextFilters[pill.column];
    }

    onApplyFilters(nextFilters);
  }, [pills, filters, onApplyFilters, onClearChartFilter]);

  // 4. Clear All Handler
  const handleClearAll = useCallback(() => {
    pendingFocusRef.current = { action: 'clear-all' };
    setLiveAnnouncement('All active filters and visual isolation cleared. Full dataset view restored.');
    if (typeof onClearAllFilters === 'function') {
      onClearAllFilters();
    }
  }, [onClearAllFilters]);

  return (
    <>
      {/* Permanent Live Region: ALWAYS present in DOM to guarantee announcements */}
      <div
        data-testid="active-filter-live-region"
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="sr-only"
      >
        {liveAnnouncement}
      </div>

      {pills.length > 0 && (
        <div
          data-testid="active-filter-status-bar"
          role="region"
          aria-label="Active Filters Bar"
          className="flex flex-wrap items-center justify-between gap-2.5 px-4 py-2.5 rounded-2xl border border-surface-border bg-surface-card/90 shadow-card backdrop-blur-sm transition-all duration-200"
        >
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-content-secondary mr-1">
              <Filter className="w-3.5 h-3.5 text-brand-400 shrink-0" />
              <span>Active Filters:</span>
              <span
                data-testid="active-filter-count"
                className="px-1.5 py-0.2 rounded-full bg-brand-500/10 text-brand-400 border border-brand-500/20 text-[10px] font-mono"
              >
                {pills.length}
              </span>
            </div>

            <ul className="flex flex-wrap items-center gap-1.5" role="list">
              {pills.map((pill, idx) => {
                const Icon = pill.isChart
                  ? BarChart2
                  : pill.type === 'numeric'
                  ? Hash
                  : pill.type === 'date'
                  ? Calendar
                  : Tag;

                return (
                  <li key={pill.id}>
                    <span
                      data-testid={`active-filter-pill-${pill.id}`}
                      className={`inline-flex items-center gap-1.5 pl-2.5 pr-1 py-1 rounded-xl text-xs border font-medium transition-all duration-150 ${
                        pill.isChart
                          ? 'border-brand-400/40 bg-brand-500/15 text-brand-300'
                          : 'border-brand-500/30 bg-brand-500/10 text-brand-200'
                      }`}
                    >
                      <Icon className="w-3 h-3 text-brand-400 shrink-0" aria-hidden="true" />
                      <span className="text-content-muted font-normal">{pill.displayColumn}:</span>
                      <span className="font-mono font-semibold text-white truncate max-w-[220px]" title={pill.displayValue}>
                        {pill.displayValue}
                      </span>
                      <button
                        ref={(el) => {
                          if (el) pillButtonsRef.current[pill.id] = el;
                          else delete pillButtonsRef.current[pill.id];
                        }}
                        type="button"
                        data-testid={`dismiss-pill-btn-${pill.id}`}
                        onClick={() => handleDismissPill(pill, idx)}
                        disabled={loading}
                        className="p-0.5 rounded-lg text-brand-400/80 hover:text-white hover:bg-brand-500/20 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-brand-400 transition-colors disabled:opacity-50"
                        aria-label={`Remove filter for ${pill.displayColumn} equals ${pill.displayValue}`}
                        title={`Remove filter: ${pill.displayColumn}`}
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              data-testid="clear-all-filters-btn"
              onClick={handleClearAll}
              disabled={loading}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-medium text-content-secondary hover:text-white hover:bg-surface-elevated border border-surface-border hover:border-surface-border-strong transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 disabled:opacity-50"
              aria-label="Clear all active filters"
            >
              <RotateCcw className="w-3 h-3 text-content-muted" />
              <span>Clear all filters</span>
            </button>
          </div>
        </div>
      )}
    </>
  );
}

ActiveFilterStatusBar.propTypes = {
  filters: PropTypes.object,
  datasetInfo: PropTypes.object,
  chartFilter: PropTypes.object,
  onClearChartFilter: PropTypes.func,
  onApplyFilters: PropTypes.func.isRequired,
  onClearAllFilters: PropTypes.func.isRequired,
  loading: PropTypes.bool,
};
