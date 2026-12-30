import React from 'react';
import { BarChart2, Filter, Calendar, AlertCircle } from 'lucide-react';

/**
 * QueryTokenChips component for DL-GAP-09.
 * Renders schema-grounded semantic tokens (measures, filters, temporal windows)
 * above Copilot assistant responses.
 * Clicking a column-associated token dispatches a custom event to scroll/highlight
 * that column in the primary data table.
 */
export default function QueryTokenChips({ tokens, datasetId }) {
  if (!tokens) return null;

  const { measures = [], filters = [], temporal_windows = [], unresolved = [] } = tokens;
  const hasTokens = measures.length > 0 || filters.length > 0 || temporal_windows.length > 0 || unresolved.length > 0;

  if (!hasTokens) return null;

  const handleColumnClick = (columnName) => {
    if (!columnName || !datasetId) return;
    window.dispatchEvent(
      new CustomEvent('datalens:highlight-column', {
        detail: {
          columnName,
          datasetId,
          source: 'copilot-chip',
        },
      })
    );
  };

  return (
    <div
      data-testid="query-token-chips-container"
      className="flex flex-wrap items-center gap-2 mb-2.5 pt-1 pb-1 px-0.5 text-xs select-none max-w-full"
      aria-label="Semantic query tokens"
    >
      {/* 1. Measures (Green / Acid Lime AC-1) */}
      {measures.map((m, idx) => {
        const label = m.explicit_aggregation
          ? `${m.display_name || m.column} (${m.explicit_aggregation})`
          : m.display_name || m.column;
        return (
          <button
            key={`measure-${idx}-${m.column}`}
            type="button"
            data-testid={`token-chip-measure-${m.column}`}
            onClick={() => handleColumnClick(m.column)}
            title={`Click to scroll to and highlight '${m.column}' in table`}
            className="inline-flex items-center gap-1 max-w-full px-2.5 py-0.5 rounded-full font-mono text-[11px] font-medium bg-[#d4f237]/15 hover:bg-[#d4f237]/25 text-[#d4f237] border border-[#d4f237]/35 transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#d4f237] break-words"
          >
            <BarChart2 className="w-3 h-3 flex-shrink-0 text-[#d4f237]" />
            <span>{label}</span>
          </button>
        );
      })}

      {/* 2. Categorical / Typed Numeric Filters (Slate-Blue) */}
      {filters.map((f, idx) => {
        const valStr = typeof f.value === 'string' ? `'${f.value}'` : String(f.value);
        return (
          <button
            key={`filter-${idx}-${f.column}`}
            type="button"
            data-testid={`token-chip-filter-${f.column}`}
            onClick={() => handleColumnClick(f.column)}
            title={`Query filter: ${f.column} ${f.operator} ${valStr}. Click to locate column.`}
            className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full font-mono text-[11px] font-medium bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/35 transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-sky-400"
          >
            <Filter className="w-3 h-3 flex-shrink-0 text-sky-400" />
            <span>
              {f.column} {f.operator} {valStr}
            </span>
          </button>
        );
      })}

      {/* 3. Temporal Windows (Neutral Gray or Amber if Ambiguous/Partial) */}
      {temporal_windows.map((t, idx) => {
        const isAmbiguousOrPartial = t.resolution_status === 'ambiguous' || t.resolution_status === 'partial' || t.resolution_status === 'unanchored';
        return (
          <button
            key={`temporal-${idx}-${t.expression}`}
            type="button"
            data-testid={`token-chip-temporal-${idx}`}
            onClick={() => t.column && handleColumnClick(t.column)}
            disabled={!t.column}
            title={
              t.column
                ? `Temporal window: ${t.expression} (bound to ${t.column}). Click to locate.`
                : `Temporal window: ${t.expression} (${t.resolution_status})`
            }
            className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full font-mono text-[11px] font-medium transition-colors ${
              isAmbiguousOrPartial
                ? 'bg-amber-500/10 text-amber-300 border border-amber-500/40 hover:bg-amber-500/20'
                : 'bg-zinc-800/80 hover:bg-zinc-700/80 text-zinc-300 border border-zinc-600/50'
            } ${t.column ? 'cursor-pointer focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-zinc-400' : 'cursor-default'}`}
          >
            <Calendar className={`w-3 h-3 flex-shrink-0 ${isAmbiguousOrPartial ? 'text-amber-400' : 'text-zinc-400'}`} />
            <span>{t.expression}</span>
            {isAmbiguousOrPartial && (
              <span className="text-[11px] text-amber-400/80 capitalize font-sans">({t.resolution_status})</span>
            )}
          </button>
        );
      })}

      {/* 4. Unresolved Entities (Amber Warning Badge) */}
      {unresolved.map((u, idx) => (
        <span
          key={`unresolved-${idx}-${u.term}`}
          data-testid={`token-chip-unresolved-${idx}`}
          title={`Unresolved entity: '${u.term}' (${u.reason.replace(/_/g, ' ')})`}
          className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full font-mono text-[11px] font-medium bg-amber-500/10 text-amber-300 border border-dashed border-amber-500/40"
        >
          <AlertCircle className="w-3 h-3 flex-shrink-0 text-amber-400" />
          <span>{u.term}</span>
        </span>
      ))}
    </div>
  );
}

