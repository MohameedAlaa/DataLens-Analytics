import React, { useState, useEffect, useCallback } from 'react';
import {
  FileText,
  Plus,
  Database,
  Layers,
  Clock,
  ArrowRight,
  Trash2,
  RefreshCw,
  AlertCircle,
  FolderOpen,
} from 'lucide-react';
import { useReports } from '../../context/ReportContext';
import { useData } from '../../context/DataContext';
import { useWorkspaceView } from '../../context/WorkspaceViewContext';
import EmptyState from '../ui/EmptyState';
import Button from '../ui/Button';
import ReportBuilderCanvas from './ReportBuilderCanvas';

export default function ReportsView({ initialReportId = null }) {
  const {
    reports,
    reportsLoading,
    reportsError,
    activeReport,
    activeReportLoading,
    activeReportError,
    fetchReports,
    fetchReport,
    createReport,
    deleteReport,
    setActiveReport,
  } = useReports();
  const { datasetInfo, userDatasets = [] } = useData() || {};
  const { setActiveTab } = useWorkspaceView();

  const resolveDatasetName = useCallback(
    (report) => {
      if (report?.dataset_name) return report.dataset_name;
      if (report?.dataset_id && Array.isArray(userDatasets)) {
        const match = userDatasets.find(
          (d) => String(d.dataset_id) === String(report.dataset_id)
        );
        if (match) return match.filename || match.name || match.dataset_name;
      }
      if (datasetInfo?.dataset_id && String(datasetInfo.dataset_id) === String(report?.dataset_id)) {
        return datasetInfo.filename || datasetInfo.name || 'Active Dataset';
      }
      return report?.dataset_id ? `Dataset #${report.dataset_id}` : 'Unassigned Dataset';
    },
    [userDatasets, datasetInfo]
  );

  const [activeReportId, setActiveReportId] = useState(initialReportId);
  const [filterMode, setFilterMode] = useState('current'); // 'current' | 'all'
  const [isCreatingReport, setIsCreatingReport] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [createError, setCreateError] = useState(null);

  const activeDatasetId = datasetInfo?.dataset_id;

  // Sync initialReportId if provided
  useEffect(() => {
    if (initialReportId) {
      setActiveReportId(initialReportId);
    }
  }, [initialReportId]);

  // Load active report details when activeReportId changes
  useEffect(() => {
    if (activeReportId) {
      fetchReport(activeReportId);
    } else {
      setActiveReport(null);
    }
  }, [activeReportId, fetchReport, setActiveReport]);

  // Load reports list when view mounts or dataset changes
  const loadReportsList = useCallback(() => {
    if (filterMode === 'current' && activeDatasetId) {
      fetchReports(activeDatasetId);
    } else {
      fetchReports(null);
    }
  }, [filterMode, activeDatasetId, fetchReports]);

  useEffect(() => {
    loadReportsList();
  }, [loadReportsList]);

  // Filtered reports list based on toggle
  const displayedReports = React.useMemo(() => {
    if (filterMode === 'current' && activeDatasetId) {
      return (reports || []).filter((r) => r.dataset_id === activeDatasetId);
    }
    return reports || [];
  }, [reports, filterMode, activeDatasetId]);

  // Create report handler
  const handleCreate = async (e) => {
    e.preventDefault();
    if (!newTitle.trim()) {
      setCreateError('Report title is required.');
      return;
    }
    if (!activeDatasetId) {
      setCreateError('A dataset must be active to associate the new report.');
      return;
    }

    setCreateError(null);
    try {
      const created = await createReport({
        title: newTitle,
        description: newDesc,
        dataset_id: activeDatasetId,
      });
      setNewTitle('');
      setNewDesc('');
      setIsCreatingReport(false);
      // Immediately open newly created report in canvas
      setActiveReportId(created.id);
    } catch (err) {
      setCreateError(err.message || 'Failed to create report.');
    }
  };

  // If viewing a single report canvas
  if (activeReportId) {
    if (activeReportLoading) {
      return (
        <div className="h-64 flex flex-col items-center justify-center gap-3 text-content-muted">
          <RefreshCw className="w-6 h-6 animate-spin text-brand-400" />
          <span className="text-xs">Loading analytical report canvas…</span>
        </div>
      );
    }

    if (activeReportError || !activeReport) {
      return (
        <div className="p-8 rounded-2xl border border-red-500/30 bg-red-500/10 text-center space-y-3 max-w-lg mx-auto">
          <AlertCircle className="w-8 h-8 text-red-400 mx-auto" />
          <h3 className="text-sm font-semibold text-content-primary">Failed to Load Report</h3>
          <p className="text-xs text-red-300">{activeReportError || 'Report not found.'}</p>
          <button
            type="button"
            onClick={() => setActiveReportId(null)}
            className="btn-primary text-xs py-1.5 px-3"
          >
            Back to Reports List
          </button>
        </div>
      );
    }

    return (
      <ReportBuilderCanvas
        report={activeReport}
        onBack={() => setActiveReportId(null)}
      />
    );
  }

  // Reports List View
  return (
    <div className="space-y-6 max-w-5xl mx-auto pb-12">
      {/* ── View Header ────────────────────────────────────── */}
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-brand-500/10 text-brand-400 border border-brand-500/20">
              <FileText className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-lg sm:text-xl font-bold tracking-tight text-content-primary">
                Analytical Reports
              </h2>
              <p className="text-xs text-content-secondary">
                Curate, organize, and annotate persistent analytical findings
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          {/* Dataset Filter Toggle */}
          {activeDatasetId && (
            <div className="flex items-center p-1 rounded-xl bg-surface-card border border-surface-border text-xs">
              <button
                type="button"
                onClick={() => setFilterMode('current')}
                className={`px-2.5 py-1 rounded-lg font-medium transition-colors ${
                  filterMode === 'current'
                    ? 'bg-brand-500/15 text-brand-400 font-semibold border border-brand-500/30'
                    : 'text-content-secondary hover:text-content-primary'
                }`}
              >
                Current Dataset
              </button>
              <button
                type="button"
                onClick={() => setFilterMode('all')}
                className={`px-2.5 py-1 rounded-lg font-medium transition-colors ${
                  filterMode === 'all'
                    ? 'bg-brand-500/15 text-brand-400 font-semibold border border-brand-500/30'
                    : 'text-content-secondary hover:text-content-primary'
                }`}
              >
                All Reports
              </button>
            </div>
          )}

          <button
            type="button"
            onClick={() => setIsCreatingReport(true)}
            disabled={!activeDatasetId}
            className="btn-primary text-xs py-1.5 px-3.5"
            title={!activeDatasetId ? 'Upload a dataset to create a report' : 'Create new report'}
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New Report</span>
          </button>
        </div>
      </div>

      {reportsError && (
        <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-red-400 text-xs flex items-center justify-between">
          <span>{reportsError}</span>
          <button type="button" onClick={() => loadReportsList()}>
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* ── Create Report Inline Form Modal ─────────────────── */}
      {isCreatingReport && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm"
        >
          <div className="w-full max-w-md rounded-2xl border border-surface-border bg-surface-card p-5 sm:p-6 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-surface-border/60 pb-3">
              <div className="flex items-center gap-2">
                <Plus className="w-4 h-4 text-brand-400" />
                <h3 className="text-sm font-bold text-content-primary">Create Analytical Report</h3>
              </div>
              <button
                type="button"
                onClick={() => setIsCreatingReport(false)}
                className="p-1 rounded text-content-muted hover:text-content-primary"
              >
                &times;
              </button>
            </div>

            {createError && (
              <div className="p-2 rounded-lg bg-red-500/10 text-red-400 text-xs">{createError}</div>
            )}

            <form onSubmit={handleCreate} className="space-y-3">
              <div className="p-2 rounded-lg bg-surface-elevated/70 border border-surface-border text-xs flex items-center gap-2 text-content-secondary">
                <Database className="w-3.5 h-3.5 text-brand-400" />
                <span>
                  Associating with: <strong>{datasetInfo?.filename}</strong>
                </span>
              </div>

              <div>
                <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
                  Report Title *
                </label>
                <input
                  type="text"
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="e.g. Q4 Growth Analysis"
                  required
                  className="w-full px-3 py-1.5 rounded-lg bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                />
              </div>

              <div>
                <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
                  Description (optional)
                </label>
                <textarea
                  rows={2}
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="Summary or objectives of this report..."
                  className="w-full px-3 py-1.5 rounded-lg bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 resize-none"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-surface-border/60">
                <button
                  type="button"
                  onClick={() => setIsCreatingReport(false)}
                  className="px-3 py-1.5 rounded-lg border border-surface-border text-xs text-content-secondary hover:text-content-primary"
                >
                  Cancel
                </button>
                <button type="submit" className="btn-primary text-xs py-1.5 px-3.5">
                  Create & Open
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ── Reports Grid / List ─────────────────────────────── */}
      {reportsLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <div
              key={i}
              className="p-5 rounded-2xl border border-surface-border bg-surface-card/50 h-36 animate-pulse"
            />
          ))}
        </div>
      ) : displayedReports.length === 0 ? (
        <EmptyState
          icon={FolderOpen}
          title="No Reports Found"
          description={
            activeDatasetId
              ? 'No reports have been created for this dataset yet. Pin charts or insights from Overview or Visualizations, or create your first report above.'
              : 'Select or upload a dataset from the Overview workspace to create and manage analytical reports.'
          }
          action={
            activeDatasetId ? (
              <Button variant="primary" size="sm" onClick={() => setIsCreatingReport(true)}>
                <Plus className="w-3.5 h-3.5" />
                <span>Create First Report</span>
              </Button>
            ) : (
              <Button variant="secondary" size="sm" onClick={() => setActiveTab('overview')}>
                <Database className="w-3.5 h-3.5" />
                <span>Return to Overview</span>
              </Button>
            )
          }
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {displayedReports.map((report) => (
            <div
              key={report.id}
              onClick={() => setActiveReportId(report.id)}
              className="rounded-2xl border border-surface-border bg-surface-card/90 p-5 shadow-card hover:border-brand-500/40 hover:shadow-elevated transition-all duration-200 cursor-pointer flex flex-col justify-between space-y-3 group"
            >
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded-full bg-brand-500/10 text-brand-400 border border-brand-500/20">
                    {report.item_count || 0} pinned item{(report.item_count || 0) !== 1 ? 's' : ''}
                  </span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      if (
                        window.confirm(`Permanently delete the report "${report.title}"?`)
                      ) {
                        deleteReport(report.id);
                      }
                    }}
                    className="p-1 rounded text-content-muted hover:text-red-400 transition-colors opacity-0 group-hover:opacity-100"
                    title="Delete report"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>

                <h3 className="text-sm font-bold text-content-primary group-hover:text-brand-400 transition-colors line-clamp-1">
                  {report.title}
                </h3>

                {report.description ? (
                  <p className="text-xs text-content-secondary line-clamp-2 leading-relaxed">
                    {report.description}
                  </p>
                ) : (
                  <p className="text-xs text-content-muted italic">No description provided</p>
                )}
              </div>

              <div className="pt-2 border-t border-surface-border/50 flex items-center justify-between text-[11px] text-content-muted">
                {(() => {
                  const datasetLabel = resolveDatasetName(report);
                  return (
                    <div className="flex items-center gap-1.5 truncate max-w-[170px]" title={datasetLabel}>
                      <Database className="w-3 h-3 text-brand-400 shrink-0" />
                      <span className="truncate">{datasetLabel}</span>
                    </div>
                  );
                })()}
                <div className="flex items-center gap-1 text-brand-400 font-medium shrink-0 group-hover:translate-x-0.5 transition-transform">
                  <span>Open</span>
                  <ArrowRight className="w-3 h-3" />
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

