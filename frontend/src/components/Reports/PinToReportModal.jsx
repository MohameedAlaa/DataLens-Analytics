import React, { useState, useEffect } from 'react';
import { useReports } from '../../context/ReportContext';
import { useData } from '../../context/DataContext';
import {
  Pin,
  X,
  Plus,
  Check,
  RefreshCw,
  FileText,
  Database,
  AlertCircle,
  ExternalLink,
} from 'lucide-react';

export default function PinToReportModal({ onViewReport }) {
  const { isPinModalOpen, pinTarget, closePinModal, reports, fetchReports, createReport, pinArtifact } =
    useReports();
  const { datasetInfo } = useData() || {};

  const [mode, setMode] = useState('existing'); // 'existing' | 'new'
  const [selectedReportId, setSelectedReportId] = useState('');
  const [newReportTitle, setNewReportTitle] = useState('');
  const [newReportDesc, setNewReportDesc] = useState('');
  const [caption, setCaption] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [successReport, setSuccessReport] = useState(null);

  const activeDatasetId = datasetInfo?.dataset_id;

  // Filter reports that match the active dataset
  const datasetReports = React.useMemo(() => {
    if (!activeDatasetId) return [];
    return (reports || []).filter((r) => r.dataset_id === activeDatasetId);
  }, [reports, activeDatasetId]);

  // When modal opens, refresh reports list and set defaults
  useEffect(() => {
    if (isPinModalOpen) {
      setError(null);
      setSuccessReport(null);
      setCaption('');
      if (activeDatasetId) {
        fetchReports(activeDatasetId);
        setNewReportTitle(`Report — ${datasetInfo?.filename || 'Dataset'}`);
      }
    }
  }, [isPinModalOpen, activeDatasetId, datasetInfo?.filename, fetchReports]);

  // Sync selectedReportId when reports change
  useEffect(() => {
    if (datasetReports.length > 0 && !selectedReportId) {
      setSelectedReportId(datasetReports[0].id);
      setMode('existing');
    } else if (datasetReports.length === 0) {
      setMode('new');
    }
  }, [datasetReports, selectedReportId]);

  // Close on ESC
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && isPinModalOpen) {
        closePinModal();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isPinModalOpen, closePinModal]);

  if (!isPinModalOpen) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!pinTarget) return;
    setError(null);
    setLoading(true);

    try {
      let targetReportId = selectedReportId;

      if (mode === 'new') {
        if (!newReportTitle.trim()) {
          throw new Error('Please enter a title for the new report.');
        }
        if (!activeDatasetId) {
          throw new Error('A dataset must be active to create a report.');
        }

        const created = await createReport({
          title: newReportTitle,
          description: newReportDesc,
          dataset_id: activeDatasetId,
        });
        targetReportId = created.id;
      }

      if (!targetReportId) {
        throw new Error('Please select or create a report to pin to.');
      }

      await pinArtifact({
        reportId: targetReportId,
        itemType: pinTarget.item_type,
        title: pinTarget.title || null,
        caption: caption.trim() || null,
        artifactPayload: pinTarget.artifact_payload,
      });

      // Find report for success banner
      const rep = (reports || []).find((r) => r.id === targetReportId) || {
        id: targetReportId,
        title: mode === 'new' ? newReportTitle : 'Report',
      };
      setSuccessReport(rep);

      // Auto close after 1.8s
      setTimeout(() => {
        closePinModal();
      }, 1800);
    } catch (err) {
      setError(err.message || 'Failed to pin artifact.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="pin-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm"
    >
      <div className="w-full max-w-lg rounded-2xl border border-surface-border bg-surface-card shadow-2xl p-5 sm:p-6 space-y-4">
        {/* ── Modal Header ──────────────────────────────────── */}
        <div className="flex items-center justify-between border-b border-surface-border/60 pb-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-brand-500/10 text-brand-400 border border-brand-500/20">
              <Pin className="w-4 h-4" />
            </div>
            <div>
              <h3 id="pin-modal-title" className="text-sm font-bold text-content-primary">
                Pin to Report
              </h3>
              <p className="text-[11px] text-content-muted">
                Save an analytical snapshot to your persistent reports
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={closePinModal}
            className="p-1.5 rounded-lg text-content-muted hover:text-content-primary hover:bg-surface-elevated transition-colors"
            aria-label="Close modal"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* ── Success Banner ─────────────────────────────────── */}
        {successReport ? (
          <div className="p-4 rounded-xl bg-brand-500/10 border border-brand-500/30 text-center space-y-2 py-6">
            <Check className="w-8 h-8 text-brand-400 mx-auto" />
            <p className="text-xs font-semibold text-content-primary">
              Artifact successfully pinned to{' '}
              <span className="text-brand-400 font-bold">{successReport.title}</span>!
            </p>
            {onViewReport && (
              <button
                type="button"
                onClick={() => {
                  closePinModal();
                  onViewReport(successReport.id);
                }}
                className="mt-2 inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-surface-elevated text-xs font-medium text-brand-400 hover:text-brand-300 border border-brand-500/25"
              >
                <span>Open Report in Canvas</span>
                <ExternalLink className="w-3 h-3" />
              </button>
            )}
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            {error && (
              <div className="p-2.5 rounded-xl bg-red-500/10 border border-red-500/30 text-red-400 text-xs flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            {/* ── Active Dataset Context ─────────────────────────── */}
            <div className="p-2.5 rounded-xl bg-surface-elevated/70 border border-surface-border/60 flex items-center justify-between text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <Database className="w-3.5 h-3.5 text-brand-400 shrink-0" />
                <span className="text-content-muted">Dataset:</span>
                <span className="font-medium text-content-primary truncate">
                  {datasetInfo?.filename || 'No Active Dataset'}
                </span>
              </div>
              <span className="text-[10px] font-mono text-brand-400 px-1.5 py-0.5 rounded bg-brand-500/10 border border-brand-500/20">
                Associated
              </span>
            </div>

            {/* ── Artifact Preview Snippet ───────────────────────── */}
            {pinTarget && (
              <div className="p-2.5 rounded-xl bg-surface-elevated/40 border border-surface-border/40 text-xs space-y-1">
                <span className="text-[10px] font-mono uppercase text-content-muted">Target Artifact</span>
                <div className="flex items-center gap-2 font-medium text-content-primary">
                  <span className="px-1.5 py-0.5 rounded bg-brand-500/10 text-brand-400 text-[10px] uppercase font-mono">
                    {pinTarget.item_type}
                  </span>
                  <span className="truncate">{pinTarget.title || 'Untitled Artifact'}</span>
                </div>
              </div>
            )}

            {/* ── Destination Report Selector ────────────────────── */}
            <div className="space-y-2">
              <label className="block text-xs font-semibold text-content-primary">
                Select Destination Report
              </label>

              {datasetReports.length > 0 && (
                <div className="flex gap-2 p-1 rounded-xl bg-surface-elevated border border-surface-border text-xs mb-2">
                  <button
                    type="button"
                    onClick={() => setMode('existing')}
                    className={`flex-1 py-1 rounded-lg font-medium transition-colors ${
                      mode === 'existing'
                        ? 'bg-brand-500/20 text-brand-400 font-semibold'
                        : 'text-content-secondary hover:text-content-primary'
                    }`}
                  >
                    Existing Report ({datasetReports.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setMode('new')}
                    className={`flex-1 py-1 rounded-lg font-medium transition-colors ${
                      mode === 'new'
                        ? 'bg-brand-500/20 text-brand-400 font-semibold'
                        : 'text-content-secondary hover:text-content-primary'
                    }`}
                  >
                    + New Report
                  </button>
                </div>
              )}

              {mode === 'existing' && datasetReports.length > 0 ? (
                <select
                  value={selectedReportId}
                  onChange={(e) => setSelectedReportId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                >
                  {datasetReports.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.title} ({r.item_count || 0} items)
                    </option>
                  ))}
                </select>
              ) : (
                <div className="space-y-2.5">
                  <div>
                    <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
                      New Report Title *
                    </label>
                    <input
                      type="text"
                      value={newReportTitle}
                      onChange={(e) => setNewReportTitle(e.target.value)}
                      placeholder="e.g. Executive Summary Q4"
                      required
                      className="w-full px-3 py-1.5 rounded-xl bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
                      Report Description (optional)
                    </label>
                    <input
                      type="text"
                      value={newReportDesc}
                      onChange={(e) => setNewReportDesc(e.target.value)}
                      placeholder="Brief context or summary"
                      className="w-full px-3 py-1.5 rounded-xl bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                    />
                  </div>
                </div>
              )}
            </div>

            {/* ── Optional Initial Commentary ───────────────────── */}
            <div>
              <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
                Initial Annotation Note (optional)
              </label>
              <textarea
                rows={2}
                value={caption}
                onChange={(e) => setCaption(e.target.value)}
                placeholder="Add commentary or takeaway for this item..."
                className="w-full px-3 py-1.5 rounded-xl bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 resize-none"
              />
            </div>

            {/* ── Form Actions ───────────────────────────────────── */}
            <div className="flex items-center justify-end gap-2 pt-2 border-t border-surface-border/60">
              <button
                type="button"
                onClick={closePinModal}
                disabled={loading}
                className="px-3 py-1.5 rounded-xl border border-surface-border text-xs text-content-secondary hover:text-content-primary hover:bg-surface-elevated transition-colors"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={loading || !activeDatasetId}
                className="btn-primary text-xs py-1.5 px-4"
              >
                {loading ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    <span>Pinning…</span>
                  </>
                ) : (
                  <>
                    <Pin className="w-3.5 h-3.5" />
                    <span>Confirm Pin</span>
                  </>
                )}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

