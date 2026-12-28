/**
 * Calculation Trace Validator & Formatter Utilities for DL-GAP-03.
 *
 * Implements strict runtime validation and formatting for the CalculationTrace contract:
 * - Supported schema_version: "1.0.0"
 * - Rejection of null, undefined, primitive, or unsupported schema inputs
 * - Finite numeric checks (strict rejection of NaN, +Infinity, -Infinity)
 * - Dataset-scoped thread isolation
 * - Percentage-specific formatting without assumed units or currencies
 */

/**
 * Validates whether a calculationTrace object conforms strictly to the DL-GAP-03 contract.
 *
 * @param {object} trace - calculationTrace payload from API
 * @param {string} [activeDatasetId] - currently active dataset ID in Copilot
 * @returns {boolean} true if valid and safe to render
 */
export function isValidCalculationTrace(trace, activeDatasetId) {
  if (!trace || typeof trace !== 'object' || Array.isArray(trace)) return false;
  if (trace.schema_version !== '1.0.0') return false;
  if (!trace.operation || typeof trace.operation !== 'string') return false;
  if (!trace.dataset_id || typeof trace.dataset_id !== 'string') return false;

  // Enforce dataset-scoped isolation when activeDatasetId is provided
  if (activeDatasetId && trace.dataset_id !== activeDatasetId) return false;

  // Result must be present and finite if numeric (or a non-empty map of finite numbers for grouped breakdowns)
  if (trace.value === null || trace.value === undefined) return false;
  if (typeof trace.value === 'number') {
    if (!Number.isFinite(trace.value)) return false;
  } else if (typeof trace.value === 'object') {
    if (Array.isArray(trace.value)) return false;
    const entries = Object.entries(trace.value);
    if (entries.length === 0) return false;
    for (const [, v] of entries) {
      if (typeof v === 'number' && !Number.isFinite(v)) return false;
    }
  }

  // Formula and equivalent_pandas_expression must be non-empty strings
  if (!trace.formula || typeof trace.formula !== 'string' || !trace.formula.trim()) return false;
  if (
    !trace.equivalent_pandas_expression ||
    typeof trace.equivalent_pandas_expression !== 'string' ||
    !trace.equivalent_pandas_expression.trim()
  ) {
    return false;
  }

  return true;
}

/**
 * Formats a verified calculation trace value for display.
 * Applies percentage symbol ONLY when the operation is percentage.
 * Does not infer units or currencies from column names.
 *
 * @param {object} trace - verified calculationTrace
 * @returns {string} display string
 */
export function formatTraceValue(trace) {
  if (!trace || trace.value === null || trace.value === undefined) return 'None';
  if (typeof trace.value === 'number') {
    if (trace.operation === 'percentage') {
      return `${trace.value.toLocaleString(undefined, { maximumFractionDigits: 2 })}%`;
    }
    return trace.value.toLocaleString(undefined, { maximumFractionDigits: 4 });
  }
  if (typeof trace.value === 'object') {
    return JSON.stringify(trace.value);
  }
  return String(trace.value);
}

/**
 * Normalizes applied filters snapshot into array of { column, text } for UI rendering.
 *
 * @param {object} appliedFilters - applied_filters dict from trace
 * @returns {Array<{ column: string, text: string }>} formatted filter list
 */
export function formatAppliedFiltersList(appliedFilters) {
  if (
    !appliedFilters ||
    typeof appliedFilters !== 'object' ||
    Array.isArray(appliedFilters) ||
    Object.keys(appliedFilters).length === 0
  ) {
    return [];
  }

  return Object.entries(appliedFilters).map(([col, condition]) => {
    let text = '';
    if (Array.isArray(condition)) {
      text = condition.join(', ');
    } else if (typeof condition === 'object' && condition !== null) {
      if (condition.range) {
        text = `[${condition.range[0]} – ${condition.range[1]}]`;
      } else {
        text = JSON.stringify(condition);
      }
    } else {
      text = String(condition);
    }
    return { column: col, text };
  });
}

