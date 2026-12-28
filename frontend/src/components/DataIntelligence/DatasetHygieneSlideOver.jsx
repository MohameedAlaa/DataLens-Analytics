import React, { useEffect, useRef } from 'react';
import {
  X,
  ShieldCheck,
  ShieldAlert,
  AlertTriangle,
  RotateCw,
  Loader2,
  FileSpreadsheet,
  Layers,
  Copy,
  Info,
  ExternalLink,
  CheckCircle2,
  AlertOctagon,
  Gauge,
} from 'lucide-react';
import { useData } from '../../context/DataContext';

/**
 * DatasetHygieneSlideOver (DL-GAP-06 / Phase 06 WP 6.1)
 *
 * Slide-over drawer providing comprehensive data quality intelligence:
 * 1. Missing value percentage by column (color-coded: green <5%, orange 5-20%, terracotta >20%).
 * 2. Constant / zero-variance columns flagged.
 * 3. Potential duplicate rows detected.
 * 4. Extreme outlier count via Tukey IQR fences (cross-referencing Dashboard.jsx box plot).
 * 5. Prioritized advisory remediation recommendations.
 */
export default function DatasetHygieneSlideOver({ isOpen, onClose }) {
  const {
    datasetInfo,
    hygieneProfile,
    hygieneLoading,
    hygieneError,
    fetchHygieneProfile,
  } = useData();

  const slideOverRef = useRef(null);

  // Eagerly fetch profile if drawer opened, profile not yet present, and no terminal error
  useEffect(() => {
    if (isOpen && datasetInfo?.dataset_id && !hygieneProfile && !hygieneLoading && !hygieneError) {
      fetchHygieneProfile(datasetInfo.dataset_id);
    }
  }, [isOpen, datasetInfo?.dataset_id, hygieneProfile, hygieneLoading, hygieneError, fetchHygieneProfile]);

  // Handle Escape key to dismiss
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && isOpen) {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  // Focus trap / auto-focus on open
  useEffect(() => {
    if (isOpen && slideOverRef.current) {
      slideOverRef.current.focus();
    }
  }, [isOpen]);

  if (!isOpen) {
    return null;
  }

  const handleRefresh = () => {
    if (datasetInfo?.dataset_id) {
      fetchHygieneProfile(datasetInfo.dataset_id, true);
    }
  };

  const scores = hygieneProfile?.quality_scores;
  const totalRows = hygieneProfile?.total_rows ?? datasetInfo?.shape?.[0] ?? 0;
  const totalCols = hygieneProfile?.total_columns ?? datasetInfo?.shape?.[1] ?? 0;
  const isInsufficientData =
    scores?.status === 'insufficient_data' ||
    scores?.grade === 'N/A' ||
    datasetInfo?.hygiene_status === 'insufficient_data' ||
    Boolean(hygieneProfile && (totalRows === 0 || totalCols === 0));
  const rawOverall = scores?.overall ?? datasetInfo?.hygiene_score;
  const overallScore = typeof rawOverall === 'number' ? rawOverall : null;
  const grade = scores?.grade ?? datasetInfo?.hygiene_grade ?? (isInsufficientData ? 'N/A' : 'Pending');
  const columns = hygieneProfile?.columns || [];
  const recommendations = hygieneProfile?.recommendations || [];
  const duplicateCount = hygieneProfile?.duplicate_rows_count ?? 0;
  const duplicatePct = hygieneProfile?.duplicate_rows_percentage ?? 0;

  // Identify constant columns
  const constantColumns = columns.filter((c) => c.is_constant);

  // Identify numeric columns with IQR outliers
  const outlierColumns = columns.filter(
    (c) => c.inferred_type === 'numeric' && (c.outliers?.iqr?.outlier_count || 0) > 0
  );

  // Grade color theme
  let gradeBadgeColor = 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30';
  if (isInsufficientData || grade === 'N/A') {
    gradeBadgeColor = 'bg-slate-500/15 text-slate-400 border-slate-500/30';
  } else if (overallScore !== null && (overallScore < 60 || grade === 'F')) {
    gradeBadgeColor = 'bg-rose-500/15 text-rose-400 border-rose-500/30';
  } else if (overallScore !== null && (overallScore < 70 || grade === 'D')) {
    gradeBadgeColor = 'bg-amber-500/15 text-amber-400 border-amber-500/30';
  } else if (overallScore !== null && (overallScore < 80 || grade === 'C')) {
    gradeBadgeColor = 'bg-amber-500/15 text-amber-300 border-amber-500/30';
  } else if (overallScore !== null && (overallScore < 90 || grade === 'B')) {
    gradeBadgeColor = 'bg-teal-500/15 text-teal-300 border-teal-500/30';
  }

  return (
    <div
      className="fixed inset-0 z-50 overflow-hidden"
      role="dialog"
      aria-modal="true"
      aria-labelledby="hygiene-slideover-title"
      data-testid="dataset-hygiene-slideover"
    >
      {/* ── Backdrop Overlay ────────────────────────────────────── */}
      <div
        className="fixed inset-0 bg-black/60 backdrop-blur-sm transition-opacity duration-300"
        onClick={onClose}
        aria-hidden="true"
      />

      {/* ── Slide-Over Panel ─────────────────────────────────────── */}
      <div className="fixed inset-y-0 right-0 max-w-full flex pl-10">
        <div
          ref={slideOverRef}
          tabIndex={-1}
          className="w-screen max-w-2xl bg-surface-bg border-l border-surface-border shadow-2xl flex flex-col focus:outline-none"
        >
          {/* ── Header ────────────────────────────────────────────── */}
          <div className="px-6 py-4 border-b border-surface-border bg-surface-card/60 flex items-center justify-between gap-4">
            <div className="min-w-0 flex items-center gap-3">
              <div className="w-9 h-9 rounded-xl bg-brand-500/10 border border-brand-500/20 flex items-center justify-center shrink-0">
                <ShieldCheck className="w-5 h-5 text-brand-400" />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h2
                    id="hygiene-slideover-title"
                    className="text-base font-semibold text-content-primary truncate"
                  >
                    Dataset Hygiene & Quality Scorecard
                  </h2>
                  <span
                    className={`px-2 py-0.5 rounded-full text-xs font-mono font-bold border ${gradeBadgeColor}`}
                    data-testid="hygiene-grade-badge"
                  >
                    {isInsufficientData
                      ? 'Grade N/A · Insufficient Data'
                      : hygieneError && overallScore === null
                        ? 'Audit Unavailable'
                        : overallScore === null
                          ? 'Audit Pending'
                          : `Grade ${grade} · ${Math.round(overallScore)}% Clean`}
                  </span>
                </div>
                <p className="text-xs text-content-secondary truncate font-mono mt-0.5" title={datasetInfo?.filename}>
                  {datasetInfo?.filename || 'dataset'} · {totalRows.toLocaleString()} rows · {totalCols} cols
                  {hygieneProfile?.memory_usage_formatted && ` · ${hygieneProfile.memory_usage_formatted}`}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={handleRefresh}
                disabled={hygieneLoading}
                aria-label="Re-evaluate dataset hygiene"
                title="Re-evaluate dataset hygiene"
                className="min-h-[36px] min-w-[36px] inline-flex items-center justify-center p-2 rounded-lg border border-surface-border bg-surface-elevated/40 text-content-secondary hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 disabled:opacity-50"
              >
                <RotateCw className={`w-4 h-4 ${hygieneLoading ? 'animate-spin text-brand-400' : ''}`} />
              </button>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close hygiene details"
                className="min-h-[36px] min-w-[36px] inline-flex items-center justify-center p-2 rounded-lg border border-surface-border bg-surface-elevated/40 text-content-secondary hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* ── Scrollable Body ───────────────────────────────────── */}
          <div className="flex-1 overflow-y-auto p-6 space-y-6">
            {/* Loading Banner */}
            {hygieneLoading && (
              <div className="p-4 rounded-xl border border-brand-500/20 bg-brand-500/5 flex items-center gap-3">
                <Loader2 className="w-5 h-5 text-brand-400 animate-spin shrink-0" />
                <div className="text-xs">
                  <p className="font-semibold text-content-primary">Evaluating Statistical Distributions...</p>
                  <p className="text-content-secondary mt-0.5">
                    Vectorizing column distributions, calculating Tukey IQR fences, and auditing data contracts.
                  </p>
                </div>
              </div>
            )}

            {/* Error Banner */}
            {hygieneError && (
              <div
                role="alert"
                data-testid="hygiene-error-banner"
                className="p-4 rounded-xl border border-rose-500/30 bg-rose-500/10 flex flex-wrap items-center justify-between gap-3"
              >
                <div className="flex items-start gap-3 min-w-0">
                  <AlertOctagon className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
                  <div className="text-xs text-rose-300">
                    <p className="font-semibold">Hygiene Audit Notice</p>
                    <p className="mt-0.5">{hygieneError}</p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={handleRefresh}
                  disabled={hygieneLoading}
                  data-testid="hygiene-retry-button"
                  className="px-3 py-1.5 rounded-lg text-xs font-semibold border border-rose-400/40 bg-rose-500/20 text-rose-100 hover:bg-rose-500/30 disabled:opacity-50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 shrink-0"
                >
                  {hygieneLoading ? 'Retrying...' : 'Retry Audit'}
                </button>
              </div>
            )}

            {/* ── 1. Quality Dimensions Overview ───────────────────── */}
            {scores && (
              <div className="p-4 rounded-xl border border-surface-border bg-surface-card/40 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Gauge className="w-4 h-4 text-brand-400" />
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-content-secondary">
                      Multi-Dimensional Quality Scores
                    </h3>
                  </div>
                  <span className="text-xs text-content-muted font-mono">
                    Weight: 40% Completeness · 30% Consistency · 30% Uniqueness
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                  {/* Completeness */}
                  <div className="p-3 rounded-lg bg-surface-elevated/40 border border-surface-border/60">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-content-secondary font-medium">Completeness</span>
                      <span className="font-mono font-bold text-content-primary">
                        {scores.completeness !== null && scores.completeness !== undefined ? `${scores.completeness}%` : 'N/A'}
                      </span>
                    </div>
                    <div className="w-full bg-surface-bg rounded-full h-1.5 mt-2 overflow-hidden">
                      <div
                        className="bg-emerald-400 h-1.5 rounded-full transition-all duration-500"
                        style={{ width: `${scores.completeness !== null && scores.completeness !== undefined ? Math.min(100, Math.max(0, scores.completeness)) : 0}%` }}
                      />
                    </div>
                    <p className="text-[11px] text-content-muted mt-1.5">Ratio of non-null populated cells</p>
                  </div>

                  {/* Uniqueness */}
                  <div className="p-3 rounded-lg bg-surface-elevated/40 border border-surface-border/60">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-content-secondary font-medium">Uniqueness</span>
                      <span className="font-mono font-bold text-content-primary">
                        {scores.uniqueness !== null && scores.uniqueness !== undefined ? `${scores.uniqueness}%` : 'N/A'}
                      </span>
                    </div>
                    <div className="w-full bg-surface-bg rounded-full h-1.5 mt-2 overflow-hidden">
                      <div
                        className="bg-brand-400 h-1.5 rounded-full transition-all duration-500"
                        style={{ width: `${scores.uniqueness !== null && scores.uniqueness !== undefined ? Math.min(100, Math.max(0, scores.uniqueness)) : 0}%` }}
                      />
                    </div>
                    <p className="text-[11px] text-content-muted mt-1.5">Free of duplicate rows and keys</p>
                  </div>

                  {/* Consistency */}
                  <div className="p-3 rounded-lg bg-surface-elevated/40 border border-surface-border/60">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-content-secondary font-medium">Consistency</span>
                      <span className="font-mono font-bold text-content-primary">
                        {scores.consistency !== null && scores.consistency !== undefined ? `${scores.consistency}%` : 'N/A'}
                      </span>
                    </div>
                    <div className="w-full bg-surface-bg rounded-full h-1.5 mt-2 overflow-hidden">
                      <div
                        className="bg-cyan-400 h-1.5 rounded-full transition-all duration-500"
                        style={{ width: `${scores.consistency !== null && scores.consistency !== undefined ? Math.min(100, Math.max(0, scores.consistency)) : 0}%` }}
                      />
                    </div>
                    <p className="text-[11px] text-content-muted mt-1.5">Adherence to clean data types</p>
                  </div>
                </div>
              </div>
            )}

            {/* ── 2. Column Missingness Table (Color-Coded Thresholds) */}
            <div className="space-y-3" data-testid="column-missingness-section">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <FileSpreadsheet className="w-4 h-4 text-brand-400" />
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-content-secondary">
                    Column Missing Value Audit · Full Dataset ({totalRows.toLocaleString()} rows)
                  </h3>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
                  <span className="flex items-center gap-1 text-emerald-400">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" /> &lt;5% Clean
                  </span>
                  <span className="flex items-center gap-1 text-amber-400">
                    <span className="w-1.5 h-1.5 rounded-full bg-amber-400" /> 5-20% Warning
                  </span>
                  <span className="flex items-center gap-1 text-rose-400">
                    <span className="w-1.5 h-1.5 rounded-full bg-rose-400" /> &gt;20% Critical
                  </span>
                </div>
              </div>

              <div className="border border-surface-border rounded-xl overflow-hidden bg-surface-card/30">
                <div className="max-h-64 overflow-y-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-surface-elevated/50 text-[11px] font-mono uppercase text-content-muted border-b border-surface-border sticky top-0 backdrop-blur-sm">
                      <tr>
                        <th className="px-3.5 py-2 font-medium">Column</th>
                        <th className="px-3.5 py-2 font-medium">Type</th>
                        <th className="px-3.5 py-2 font-medium text-right">Missing / Total</th>
                        <th className="px-3.5 py-2 font-medium text-right">Missing %</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-surface-border/40 font-mono">
                      {columns.map((col) => {
                        const missingPct = typeof col.missing_percentage === 'number' ? col.missing_percentage : 0;
                        const nullCount = typeof col.null_count === 'number' ? col.null_count : 0;
                        const totalCount = typeof col.total_count === 'number' ? col.total_count : totalRows;
                        let missingPill = 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30';
                        if (missingPct > 20.0) {
                          missingPill = 'bg-rose-500/15 text-rose-400 border-rose-500/30 font-bold';
                        } else if (missingPct >= 5.0) {
                          missingPill = 'bg-amber-500/15 text-amber-400 border-amber-500/30 font-medium';
                        }

                        return (
                          <tr key={col.name} className="hover:bg-surface-elevated/30 transition-colors">
                            <td className="px-3.5 py-2 font-medium text-content-primary truncate max-w-[180px]" title={col.name}>
                              {col.name}
                            </td>
                            <td className="px-3.5 py-2 text-content-muted text-[11px] capitalize">
                              {col.inferred_type || 'unknown'}
                            </td>
                            <td className="px-3.5 py-2 text-right text-content-secondary">
                              {nullCount.toLocaleString()} / {totalCount.toLocaleString()}
                            </td>
                            <td className="px-3.5 py-2 text-right">
                              <span
                                className={`px-2 py-0.5 rounded-md text-[11px] border inline-block ${missingPill}`}
                                data-testid={`missingness-pill-${col.name}`}
                              >
                                {missingPct.toFixed(1)}%
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                      {columns.length === 0 && (
                        <tr>
                          <td colSpan={4} className="px-4 py-6 text-center text-content-muted text-xs">
                            No column metadata available.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            {/* ── 3. Constant / Zero-Variance Columns ───────────────── */}
            <div className="space-y-3" data-testid="constant-columns-section">
              <div className="flex items-center gap-2">
                <Layers className="w-4 h-4 text-brand-400" />
                <h3 className="text-xs font-semibold uppercase tracking-wider text-content-secondary">
                  Zero-Variance & Constant Columns
                </h3>
              </div>

              {constantColumns.length > 0 ? (
                <div className="p-3.5 rounded-xl border border-amber-500/30 bg-amber-500/10 space-y-2">
                  <div className="flex items-center gap-2 text-amber-400 text-xs font-semibold">
                    <AlertTriangle className="w-4 h-4 shrink-0" />
                    <span>{constantColumns.length} Constant Column(s) Detected (Zero Analytical Variance)</span>
                  </div>
                  <p className="text-xs text-amber-300/90 leading-relaxed">
                    These columns have only a single repeated value across all populated rows. They provide zero
                    informational entropy and should typically be excluded from regression and machine learning models:
                  </p>
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {constantColumns.map((col) => (
                      <span
                        key={col.name}
                        className="px-2 py-1 rounded-md bg-black/40 border border-amber-500/40 text-amber-300 font-mono text-xs font-semibold"
                      >
                        {col.name}
                      </span>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="p-3.5 rounded-xl border border-emerald-500/20 bg-emerald-500/5 flex items-center gap-2.5 text-xs text-emerald-400">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  <span>No zero-variance columns detected. All attributes provide analytical variance.</span>
                </div>
              )}
            </div>

            {/* ── 4. Potential Duplicate Rows ──────────────────────── */}
            <div className="space-y-3" data-testid="duplicate-rows-section">
              <div className="flex items-center gap-2">
                <Copy className="w-4 h-4 text-brand-400" />
                <h3 className="text-xs font-semibold uppercase tracking-wider text-content-secondary">
                  Duplicate Records Detection
                </h3>
              </div>

              {duplicateCount > 0 ? (
                <div className="p-3.5 rounded-xl border border-amber-500/30 bg-amber-500/10 space-y-1.5">
                  <div className="flex items-center gap-2 text-amber-400 text-xs font-semibold">
                    <AlertTriangle className="w-4 h-4 shrink-0" />
                    <span>{duplicateCount} Duplicate Row(s) Detected ({duplicatePct}%)</span>
                  </div>
                  <p className="text-xs text-amber-300/90 leading-relaxed">
                    Completely identical row duplicates risk inflating aggregation totals, counts, and sums. Consider
                    deduplicating in your pipeline or applying unique record key constraints.
                  </p>
                </div>
              ) : (
                <div className="p-3.5 rounded-xl border border-emerald-500/20 bg-emerald-500/5 flex items-center gap-2.5 text-xs text-emerald-400">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  <span>No duplicate rows detected. Record uniqueness integrity is 100%.</span>
                </div>
              )}
            </div>

            {/* ── 5. Extreme Outliers via Tukey IQR Method ─────────── */}
            <div className="space-y-3" data-testid="outliers-section">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <AlertOctagon className="w-4 h-4 text-brand-400" />
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-content-secondary">
                    Tukey IQR Outlier Fences
                  </h3>
                </div>
                <span className="text-[11px] text-content-muted font-mono flex items-center gap-1">
                  Cross-referenced with Dashboard Box Plot <ExternalLink className="w-3 h-3" />
                </span>
              </div>

              {outlierColumns.length > 0 ? (
                <div className="space-y-2">
                  {outlierColumns.map((col) => {
                    const iqr = col.outliers.iqr;
                    return (
                      <div
                        key={col.name}
                        className="p-3.5 rounded-xl border border-surface-border bg-surface-card/40 space-y-2 font-mono text-xs"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-content-primary text-sm">{col.name}</span>
                          <span className="px-2 py-0.5 rounded-md bg-rose-500/15 text-rose-400 border border-rose-500/30 text-[11px] font-bold">
                            {iqr.outlier_count} Outlier(s) ({iqr.outlier_percentage}%)
                          </span>
                        </div>

                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px] text-content-secondary pt-1">
                          <div className="p-2 rounded bg-surface-elevated/40 border border-surface-border/50">
                            <span className="text-content-muted block text-[10px]">Lower Fence (1.5 IQR)</span>
                            <span className="font-semibold text-content-primary">{iqr.lower_fence ?? 'N/A'}</span>
                          </div>
                          <div className="p-2 rounded bg-surface-elevated/40 border border-surface-border/50">
                            <span className="text-content-muted block text-[10px]">Upper Fence (1.5 IQR)</span>
                            <span className="font-semibold text-content-primary">{iqr.upper_fence ?? 'N/A'}</span>
                          </div>
                          <div className="p-2 rounded bg-surface-elevated/40 border border-surface-border/50">
                            <span className="text-content-muted block text-[10px]">Extreme Lower (3 IQR)</span>
                            <span className="font-semibold text-content-primary">{iqr.extreme_lower_fence ?? 'N/A'}</span>
                          </div>
                          <div className="p-2 rounded bg-surface-elevated/40 border border-surface-border/50">
                            <span className="text-content-muted block text-[10px]">Extreme Upper (3 IQR)</span>
                            <span className="font-semibold text-content-primary">{iqr.extreme_upper_fence ?? 'N/A'}</span>
                          </div>
                        </div>

                        {iqr.extreme_outlier_count > 0 && (
                          <p className="text-[11px] text-rose-300/90 font-sans">
                            ⚠️ {iqr.extreme_outlier_count} value(s) exceed the extreme 3.0× IQR fence, representing high-probability anomalies.
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="p-3.5 rounded-xl border border-emerald-500/20 bg-emerald-500/5 flex items-center gap-2.5 text-xs text-emerald-400">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  <span>No extreme statistical outliers detected across numeric features.</span>
                </div>
              )}
            </div>

            {/* ── 6. Advisory Remediation Actions ─────────────────── */}
            <div className="space-y-3" data-testid="recommendations-section">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Info className="w-4 h-4 text-brand-400" />
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-content-secondary">
                    Advisory Remediation Recommendations
                  </h3>
                </div>
                <span className="text-[10px] text-content-muted">Non-destructive informational suggestions</span>
              </div>

              {recommendations.length > 0 ? (
                <div className="space-y-2.5">
                  {recommendations.map((rec) => {
                    let borderClass = 'border-brand-500/20 bg-brand-500/5';
                    let badgeClass = 'bg-brand-500/15 text-brand-400 border-brand-500/30';
                    if (rec.severity === 'critical') {
                      borderClass = 'border-rose-500/30 bg-rose-500/5';
                      badgeClass = 'bg-rose-500/15 text-rose-400 border-rose-500/30 font-bold';
                    } else if (rec.severity === 'warning') {
                      borderClass = 'border-amber-500/30 bg-amber-500/5';
                      badgeClass = 'bg-amber-500/15 text-amber-400 border-amber-500/30';
                    }

                    return (
                      <div
                        key={rec.id}
                        className={`p-3.5 rounded-xl border ${borderClass} space-y-1.5`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <h4 className="text-xs font-semibold text-content-primary">{rec.title}</h4>
                          <span className={`px-1.5 py-0.2 rounded text-[10px] uppercase font-mono border ${badgeClass}`}>
                            {rec.severity}
                          </span>
                        </div>
                        <p className="text-xs text-content-secondary leading-relaxed">{rec.message}</p>
                        <div className="pt-1 text-[11px] text-content-muted space-y-1">
                          <p>
                            <span className="font-semibold text-content-primary">Action: </span>
                            {rec.suggested_action}
                          </p>
                          <p>
                            <span className="font-semibold text-content-primary">Impact: </span>
                            {rec.impact}
                          </p>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="p-3.5 rounded-xl border border-emerald-500/20 bg-emerald-500/5 flex items-center gap-2.5 text-xs text-emerald-400">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  <span>No data quality issues identified. Dataset is in excellent analytical hygiene.</span>
                </div>
              )}
            </div>
          </div>

          {/* ── Footer ────────────────────────────────────────────── */}
          <div className="px-6 py-3 border-t border-surface-border bg-surface-card flex items-center justify-between text-xs text-content-muted">
            <span>DataLens Data Quality Engine · Non-destructive full-dataset audit</span>
            <button
              type="button"
              onClick={onClose}
              className="min-h-[36px] px-3.5 py-1.5 rounded-lg border border-surface-border bg-surface-overlay text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            >
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

