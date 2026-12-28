import React, { useState, useId } from 'react';
import {
  ChevronRight,
  Zap,
  Copy,
  Check,
  FileCode,
  Table
} from 'lucide-react';
import {
  isValidCalculationTrace,
  formatTraceValue,
  formatAppliedFiltersList
} from '../../utils/calculationTraceValidator';

export { isValidCalculationTrace };

/**
 * CalculationTransparencyDrawer component for DL-GAP-03 (Phase 07: Advanced AI Copilot).
 *
 * Implements accessible disclosure for verified server-side calculation provenance:
 * - Collapsed: "View Calculation & Logic" button with acid lime icon.
 * - Expanded:
 *   1. Calculation Result (operation, target/secondary/group columns, formatted value).
 *   2. Formula Representation (exact human-readable formula).
 *   3. Equivalent Pandas Logic (monospace expression with clipboard copy).
 *   4. Calculation Scope (total rows, filtered rows, valid observations, excluded nulls).
 *   5. Applied Filters Snapshot (active dataset filter constraints).
 *   6. Technical Execution Details (latency, UTC timestamp, schema rev, trace ID).
 * - Interactive table navigation via established 'datalens:highlight-column' event.
 */
export default function CalculationTransparencyDrawer({ calculationTrace, datasetId }) {
  const [isExpanded, setIsExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState(false);

  const buttonId = useId();
  const contentId = useId();

  // Strict validation gate: render nothing if trace is invalid or mismatched
  if (!isValidCalculationTrace(calculationTrace, datasetId)) {
    return null;
  }

  const trace = calculationTrace;
  const isGroupedMap = Boolean(
    trace.value && typeof trace.value === 'object' && !Array.isArray(trace.value)
  );
  const formattedValue = isGroupedMap
    ? `${Object.keys(trace.value).length} ${Object.keys(trace.value).length === 1 ? 'group' : 'groups'}`
    : formatTraceValue(trace);
  const filtersList = formatAppliedFiltersList(trace.applied_filters);

  // Dispatch existing datalens:highlight-column custom event
  const handleColumnClick = (columnName) => {
    if (!columnName || !trace.dataset_id) return;
    if (datasetId && trace.dataset_id !== datasetId) return;

    window.dispatchEvent(
      new CustomEvent('datalens:highlight-column', {
        detail: {
          columnName,
          datasetId: trace.dataset_id,
          source: 'calculation-drawer',
        },
      })
    );
  };

  // Safe clipboard copying (never evaluate with eval or exec)
  const handleCopyExpression = async (e) => {
    e.stopPropagation();
    if (!trace.equivalent_pandas_expression) return;
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(trace.equivalent_pandas_expression);
        setCopied(true);
        setCopyError(false);
        setTimeout(() => setCopied(false), 2000);
      } else {
        throw new Error('Clipboard API unavailable');
      }
    } catch {
      setCopyError(true);
      setTimeout(() => setCopyError(false), 2500);
    }
  };

  return (
    <div
      data-testid="calculation-transparency-drawer"
      className="mt-2.5 pt-1 text-xs select-none"
    >
      {/* ── Collapsed State / Disclosure Control ── */}
      <button
        type="button"
        id={buttonId}
        aria-expanded={isExpanded}
        aria-controls={contentId}
        data-testid="calculation-transparency-trigger"
        onClick={() => setIsExpanded((prev) => !prev)}
        className="w-full inline-flex items-center justify-between px-3 py-1.5 rounded-xl bg-surface-elevated/70 hover:bg-surface-elevated border border-surface-border hover:border-[#d4f237]/40 text-[11px] font-medium text-content-primary transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#d4f237] group select-none cursor-pointer"
      >
        <span className="inline-flex items-center gap-1.5 text-content-secondary group-hover:text-content-primary">
          <Zap className="w-3.5 h-3.5 text-[#d4f237] shrink-0" aria-hidden="true" />
          <span className="font-semibold text-content-primary">View Calculation & Logic</span>
          <span className="text-[10px] font-mono text-content-muted">
            ({trace.operation_label || trace.operation})
          </span>
        </span>
        <ChevronRight
          className={`w-3.5 h-3.5 text-content-muted transition-transform duration-200 motion-reduce:transition-none ${
            isExpanded ? 'rotate-90 text-[#d4f237]' : 'group-hover:text-content-primary'
          }`}
          aria-hidden="true"
        />
      </button>

      {/* ── Expanded State / Transparency Drawer ── */}
      {isExpanded && (
        <div
          id={contentId}
          role="region"
          aria-labelledby={buttonId}
          data-testid="calculation-transparency-drawer-content"
          className="mt-2 p-3 rounded-xl bg-surface-card border border-surface-border space-y-3 text-xs"
        >
          {/* Section A: Calculation Result & Target Columns */}
          <div className="space-y-1.5 pb-2 border-b border-surface-border/50">
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs font-semibold text-content-primary flex items-center gap-1.5">
                <span>{trace.operation_label || trace.operation}</span>
                {trace.target_column && (
                  <span className="text-content-muted font-normal text-[11px]">
                    on column
                  </span>
                )}
              </div>
              <div
                className="font-mono text-sm font-bold text-[#d4f237]"
                data-testid="calculation-result-value"
              >
                {formattedValue}
              </div>
            </div>

            {/* Grouped Breakdown Table (EXP-11) */}
            {trace.value && typeof trace.value === 'object' && !Array.isArray(trace.value) && (
              <div
                data-testid="calculation-grouped-values"
                className="mt-2 rounded-lg border border-surface-border bg-surface-elevated/40 overflow-hidden"
              >
                <div className="max-h-40 overflow-y-auto custom-scrollbar divide-y divide-surface-border/40 font-mono text-[11px]">
                  {Object.entries(trace.value).map(([grpLabel, grpVal]) => (
                    <div key={grpLabel} className="flex items-center justify-between px-2.5 py-1.5 gap-3">
                      <span className="text-content-secondary truncate" title={grpLabel}>
                        {grpLabel}
                      </span>
                      <span className="font-semibold text-[#d4f237] shrink-0">
                        {typeof grpVal === 'number'
                          ? grpVal.toLocaleString(undefined, { maximumFractionDigits: 4 })
                          : String(grpVal ?? 'N/A')}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Column references with navigation events */}
            <div className="flex flex-wrap items-center gap-1.5 text-[11px] pt-0.5">
              {trace.target_column && (
                <div className="flex items-center gap-1">
                  <span className="text-content-muted">Target:</span>
                  <button
                    type="button"
                    data-testid="calculation-target-column-button"
                    onClick={() => handleColumnClick(trace.target_column)}
                    title={`Click to scroll to and highlight '${trace.target_column}' in table`}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md font-mono text-[11px] font-medium bg-[#d4f237]/15 hover:bg-[#d4f237]/25 text-[#d4f237] border border-[#d4f237]/35 transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#d4f237] cursor-pointer"
                  >
                    <Table className="w-3 h-3 shrink-0" aria-hidden="true" />
                    <span>{trace.target_column}</span>
                  </button>
                </div>
              )}

              {trace.secondary_column && (
                <div className="flex items-center gap-1">
                  <span className="text-content-muted">Secondary:</span>
                  <button
                    type="button"
                    data-testid="calculation-secondary-column-button"
                    onClick={() => handleColumnClick(trace.secondary_column)}
                    title={`Click to scroll to and highlight '${trace.secondary_column}' in table`}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md font-mono text-[11px] font-medium bg-[#d4f237]/15 hover:bg-[#d4f237]/25 text-[#d4f237] border border-[#d4f237]/35 transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#d4f237] cursor-pointer"
                  >
                    <Table className="w-3 h-3 shrink-0" aria-hidden="true" />
                    <span>{trace.secondary_column}</span>
                  </button>
                </div>
              )}

              {trace.group_by_column && (
                <div className="flex items-center gap-1">
                  <span className="text-content-muted">Group By:</span>
                  <button
                    type="button"
                    data-testid="calculation-groupby-column-button"
                    onClick={() => handleColumnClick(trace.group_by_column)}
                    title={`Click to scroll to and highlight '${trace.group_by_column}' in table`}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md font-mono text-[11px] font-medium bg-surface-elevated hover:bg-surface-elevated/80 text-content-primary border border-surface-border transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#d4f237] cursor-pointer"
                  >
                    <Table className="w-3 h-3 shrink-0" aria-hidden="true" />
                    <span>{trace.group_by_column}</span>
                  </button>
                </div>
              )}

              {trace.group_value !== undefined && trace.group_value !== null && (
                <div className="flex items-center gap-1">
                  <span className="text-content-muted">Group:</span>
                  <span className="px-1.5 py-0.5 rounded bg-surface-elevated border border-surface-border font-mono text-[10.5px] text-content-secondary">
                    {String(trace.group_value)}
                  </span>
                </div>
              )}

              {trace.target_value !== undefined && trace.target_value !== null && (
                <div className="flex items-center gap-1">
                  <span className="text-content-muted">Matching:</span>
                  <span className="px-1.5 py-0.5 rounded bg-surface-elevated border border-surface-border font-mono text-[10.5px] text-content-secondary">
                    {String(trace.target_value)}
                  </span>
                </div>
              )}
            </div>
          </div>

          {/* Section B: Calculation Formula */}
          <div className="space-y-1">
            <div className="text-[11px] text-content-secondary font-medium">
              Formula Representation
            </div>
            <div
              data-testid="calculation-formula-text"
              className="p-2 rounded-lg bg-surface-elevated/50 border border-surface-border text-content-primary font-mono text-[11px] leading-relaxed break-words"
            >
              {trace.formula}
            </div>
          </div>

          {/* Section C: Equivalent Pandas Logic */}
          <div className="space-y-1">
            <div className="flex items-center justify-between text-[11px] text-content-secondary font-medium">
              <span className="flex items-center gap-1.5">
                <FileCode className="w-3.5 h-3.5 text-content-muted" aria-hidden="true" />
                <span>Equivalent Pandas Logic</span>
              </span>
              <button
                type="button"
                data-testid="copy-pandas-expression-button"
                onClick={handleCopyExpression}
                aria-label="Copy equivalent Pandas expression"
                title="Copy equivalent Pandas expression"
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10.5px] font-medium text-content-secondary hover:text-content-primary hover:bg-surface-elevated border border-surface-border transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#d4f237] cursor-pointer"
              >
                {copied ? (
                  <>
                    <Check className="w-3 h-3 text-[#d4f237]" aria-hidden="true" />
                    <span className="text-[#d4f237]">Copied!</span>
                  </>
                ) : copyError ? (
                  <span className="text-rose-400">Copy Failed</span>
                ) : (
                  <>
                    <Copy className="w-3 h-3" aria-hidden="true" />
                    <span>Copy</span>
                  </>
                )}
              </button>
            </div>
            <div
              data-testid="calculation-pandas-expression"
              className="p-2.5 rounded-lg bg-[#111215] border border-surface-border text-content-primary font-mono text-[11px] leading-relaxed overflow-x-auto custom-scrollbar select-all"
            >
              <code>{trace.equivalent_pandas_expression}</code>
            </div>
          </div>

          {/* Section D: Calculation Scope & Observation Counts */}
          <div className="space-y-1.5">
            <div className="text-[11px] text-content-secondary font-medium">
              Calculation Scope & Observations
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
              {trace.total_row_count !== undefined && trace.total_row_count !== null && (
                <div className="p-2 rounded-lg bg-surface-elevated/60 border border-surface-border">
                  <div className="text-[9.5px] font-mono uppercase tracking-wider text-content-muted">
                    Total Rows
                  </div>
                  <div
                    className="text-xs font-mono font-semibold text-content-primary mt-0.5"
                    data-testid="scope-total-rows"
                  >
                    {Number(trace.total_row_count).toLocaleString()}
                  </div>
                </div>
              )}
              {trace.filter_row_count !== undefined && trace.filter_row_count !== null && (
                <div className="p-2 rounded-lg bg-surface-elevated/60 border border-surface-border">
                  <div className="text-[9.5px] font-mono uppercase tracking-wider text-content-muted">
                    Filtered Rows
                  </div>
                  <div
                    className="text-xs font-mono font-semibold text-content-primary mt-0.5"
                    data-testid="scope-filtered-rows"
                  >
                    {Number(trace.filter_row_count).toLocaleString()}
                  </div>
                </div>
              )}
              {trace.sample_size_valid !== undefined && trace.sample_size_valid !== null && (
                <div className="p-2 rounded-lg bg-surface-elevated/60 border border-surface-border">
                  <div className="text-[9.5px] font-mono uppercase tracking-wider text-content-muted">
                    Valid Observations
                  </div>
                  <div
                    className="text-xs font-mono font-semibold text-[#d4f237] mt-0.5"
                    data-testid="scope-valid-observations"
                  >
                    {Number(trace.sample_size_valid).toLocaleString()}
                  </div>
                </div>
              )}
              {trace.null_count_excluded !== undefined && trace.null_count_excluded !== null && (
                <div className="p-2 rounded-lg bg-surface-elevated/60 border border-surface-border">
                  <div className="text-[9.5px] font-mono uppercase tracking-wider text-content-muted">
                    Nulls Excluded
                  </div>
                  <div
                    className="text-xs font-mono font-semibold text-content-secondary mt-0.5"
                    data-testid="scope-nulls-excluded"
                  >
                    {Number(trace.null_count_excluded).toLocaleString()}
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Section E: Applied Filters Snapshot */}
          <div className="space-y-1">
            <div className="text-[11px] text-content-secondary font-medium">
              Active Filters Context
            </div>
            <div
              data-testid="calculation-applied-filters"
              className="p-2 rounded-lg bg-surface-elevated/40 border border-surface-border text-xs"
            >
              {filtersList.length === 0 ? (
                <span className="text-[11px] font-mono text-content-muted">
                  No active filters (calculated over full dataset)
                </span>
              ) : (
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {filtersList.map((f) => (
                    <span
                      key={f.column}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-surface-elevated border border-surface-border font-mono text-[10.5px] text-content-secondary max-w-full break-all"
                    >
                      <span className="text-content-primary font-medium">{f.column}:</span>
                      <span className="text-brand-300">{f.text}</span>
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Section F: Technical Execution Details */}
          <div className="pt-2 border-t border-surface-border/50 text-[10px] font-mono text-content-muted flex flex-wrap items-center justify-between gap-y-1 gap-x-3">
            <div>
              <span>Latency: </span>
              <span className="text-content-secondary font-semibold" data-testid="trace-duration">
                {typeof trace.duration_ms === 'number'
                  ? `${trace.duration_ms.toFixed(2)} ms`
                  : `${trace.duration_ms} ms`}
              </span>
            </div>
            <div>
              <span>Timestamp: </span>
              <span className="text-content-secondary" data-testid="trace-timestamp">
                {trace.execution_timestamp
                  ? trace.execution_timestamp.replace('T', ' ').slice(0, 19) + ' UTC'
                  : 'N/A'}
              </span>
            </div>
            <div>
              <span>Schema: </span>
              <span className="text-content-secondary" data-testid="trace-schema-version">
                {trace.schema_version}
              </span>
            </div>
            {trace.dataset_version && (
              <div>
                <span>Dataset Rev: </span>
                <span className="text-content-secondary" data-testid="trace-dataset-version">
                  {trace.dataset_version}
                </span>
              </div>
            )}
            <div className="truncate max-w-[180px]" title={trace.trace_id}>
              <span>ID: </span>
              <span className="text-content-secondary" data-testid="trace-id">
                {trace.trace_id ? `${trace.trace_id.slice(0, 8)}…` : 'N/A'}
              </span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
