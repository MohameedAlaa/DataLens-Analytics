import React, { useState, useCallback, useRef, useEffect } from 'react';
import {
  ArrowLeft,
  Edit3,
  Check,
  X,
  Plus,
  FileText,
  Database,
  Trash2,
  RefreshCw,
  AlertCircle,
  Clock,
  Layers,
  FileDown,
  Printer,
} from 'lucide-react';
import { useReports } from '../../context/ReportContext';
import ReportItemCard from './ReportItemCard';
import {
  generateMarkdownReport,
  generateReportFilename,
  downloadMarkdownFile,
  triggerPrintReport,
} from '../../utils/reportExport';

export default function ReportBuilderCanvas({ report, onBack }) {
  const {
    updateReport,
    deleteReport,
    updateReportItem,
    reorderReportItems,
    deleteReportItem,
    pinArtifact,
    isSubmitting,
  } = useReports();

  // Report metadata inline edit state
  const [isEditingMeta, setIsEditingMeta] = useState(false);
  const [metaTitle, setMetaTitle] = useState(report?.title || '');
  const [metaDesc, setMetaDesc] = useState(report?.description || '');
  const [metaError, setMetaError] = useState(null);

  // Add narrative text modal state
  const [isAddTextOpen, setIsAddTextOpen] = useState(false);
  const [textTitle, setTextTitle] = useState('');
  const [textContent, setTextContent] = useState('');
  const [textError, setTextError] = useState(null);

  // Drag and drop state
  const [draggedIndex, setDraggedIndex] = useState(null);
  const [reorderError, setReorderError] = useState(null);

  const items = report?.items || [];

  // Export notification & execution state (WP 5.4)
  const [exportNotice, setExportNotice] = useState(null); // { type: 'success' | 'warning' | 'error' | 'info', message: string }
  const [isExporting, setIsExporting] = useState(false);
  const noticeTimerRef = useRef(null);

  useEffect(() => {
    return () => {
      if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
    };
  }, []);

  const showExportNotice = useCallback((type, message, durationMs = 3500) => {
    if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
    setExportNotice({ type, message });
    noticeTimerRef.current = setTimeout(() => {
      setExportNotice(null);
    }, durationMs);
  }, []);

  // 1. Export Markdown Handler (WP 5.4)
  const handleExportMarkdown = useCallback(() => {
    if (isExporting) return;
    setIsExporting(true);

    try {
      if (!items || items.length === 0) {
        showExportNotice(
          'warning',
          'Cannot export an empty report. Please pin analytical artifacts or add narrative notes first.'
        );
        return;
      }

      const markdownContent = generateMarkdownReport(report);
      const filename = generateReportFilename(report?.title, 'md');
      downloadMarkdownFile(filename, markdownContent);

      showExportNotice(
        'success',
        `Markdown document "${filename}" successfully generated and downloaded.`
      );
    } catch (err) {
      showExportNotice('error', err.message || 'Failed to export Markdown report.');
    } finally {
      setIsExporting(false);
    }
  }, [report, items, isExporting, showExportNotice]);

  // 2. Export PDF / Print Handler (WP 5.4)
  const handleExportPDF = useCallback(() => {
    if (isExporting) return;
    setIsExporting(true);

    try {
      if (!items || items.length === 0) {
        showExportNotice(
          'warning',
          'Cannot print an empty report. Please pin analytical artifacts or add narrative notes first.'
        );
        return;
      }

      showExportNotice('info', 'Opening system print dialog for high-fidelity PDF output...', 2000);
      triggerPrintReport();
    } catch (err) {
      showExportNotice('error', err.message || 'Failed to initiate report printing.');
    } finally {
      setTimeout(() => setIsExporting(false), 500);
    }
  }, [items, isExporting, showExportNotice]);

  // Metadata Save
  const handleSaveMeta = async (e) => {
    e.preventDefault();
    setMetaError(null);
    try {
      await updateReport(report.id, {
        title: metaTitle,
        description: metaDesc,
      });
      setIsEditingMeta(false);
    } catch (err) {
      setMetaError(err.message || 'Failed to update report metadata.');
    }
  };

  // Add narrative note
  const handleAddText = async (e) => {
    e.preventDefault();
    if (!textContent.trim()) {
      setTextError('Note content cannot be empty.');
      return;
    }
    setTextError(null);
    try {
      await pinArtifact({
        reportId: report.id,
        itemType: 'text',
        title: textTitle.trim() || 'Narrative Section',
        caption: null,
        artifactPayload: { content: textContent.trim() },
      });
      setTextTitle('');
      setTextContent('');
      setIsAddTextOpen(false);
    } catch (err) {
      setTextError(err.message || 'Failed to add narrative note.');
    }
  };

  // Accessible Move Up / Down
  const handleMove = useCallback(
    async (fromIndex, toIndex) => {
      if (toIndex < 0 || toIndex >= items.length || fromIndex === toIndex) return;
      const nextItems = [...items];
      const [moved] = nextItems.splice(fromIndex, 1);
      nextItems.splice(toIndex, 0, moved);

      const orderedIds = nextItems.map((it) => it.id);
      try {
        await reorderReportItems(report.id, orderedIds);
      } catch (err) {
        setReorderError(err.message || 'Failed to reorder items.');
      }
    },
    [items, report.id, reorderReportItems]
  );

  // Drag and Drop handlers
  const handleDragStart = (e, index) => {
    setDraggedIndex(index);
    e.dataTransfer.effectAllowed = 'move';
  };

  const handleDragOver = (e, index) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
  };

  const handleDrop = async (e, targetIndex) => {
    e.preventDefault();
    if (draggedIndex === null || draggedIndex === targetIndex) return;

    const nextItems = [...items];
    const [moved] = nextItems.splice(draggedIndex, 1);
    nextItems.splice(targetIndex, 0, moved);
    setDraggedIndex(null);

    const orderedIds = nextItems.map((it) => it.id);
    try {
      await reorderReportItems(report.id, orderedIds);
    } catch (err) {
      setReorderError(err.message || 'Failed to reorder items.');
    }
  };

  const handleDragEnd = () => {
    setDraggedIndex(null);
  };

  // Delete item with confirm
  const handleDeleteItem = async (itemId) => {
    if (window.confirm('Are you sure you want to remove this item from the report?')) {
      try {
        await deleteReportItem(report.id, itemId);
      } catch (err) {
        alert(err.message || 'Failed to delete item.');
      }
    }
  };

  // Delete entire report with confirm
  const handleDeleteReport = async () => {
    if (
      window.confirm(
        `Are you sure you want to permanently delete the report "${report.title}" and all its pinned items?`
      )
    ) {
      try {
        await deleteReport(report.id);
        onBack();
      } catch (err) {
        alert(err.message || 'Failed to delete report.');
      }
    }
  };

  return (
    <div className="report-print-canvas space-y-5 max-w-5xl mx-auto pb-12">
      {/* ── Top Navigation & Export Action Bar (Hidden in Print) ── */}
      <div className="no-print flex items-center justify-between gap-3 flex-wrap">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-surface-border bg-surface-card hover:bg-surface-elevated text-content-secondary hover:text-content-primary transition-colors text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          <span>All Reports</span>
        </button>

        <div className="flex items-center gap-2 flex-wrap">
          {/* Export Markdown Button (WP 5.4) */}
          <button
            type="button"
            onClick={handleExportMarkdown}
            disabled={isExporting || isSubmitting}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-surface-border bg-surface-card hover:bg-surface-elevated text-xs font-semibold text-content-primary hover:text-brand-400 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 disabled:opacity-50 active:scale-[0.98]"
            title="Download report as a clean, structured Markdown document (.md)"
            aria-label="Export Markdown Report"
          >
            <FileDown className="w-3.5 h-3.5 text-brand-400" />
            <span>Export Markdown</span>
          </button>

          {/* Export PDF / Print Button (WP 5.4) */}
          <button
            type="button"
            onClick={handleExportPDF}
            disabled={isExporting || isSubmitting}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-surface-border bg-surface-card hover:bg-surface-elevated text-xs font-semibold text-content-primary hover:text-brand-400 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 disabled:opacity-50 active:scale-[0.98]"
            title="Print or Save as High-Fidelity PDF with optimized print styles"
            aria-label="Print or Save Report as PDF"
          >
            <Printer className="w-3.5 h-3.5 text-brand-400" />
            <span>Print / PDF</span>
          </button>

          <div className="hidden sm:block h-4 w-px bg-surface-border mx-0.5" />

          {/* Add Narrative Note */}
          <button
            type="button"
            onClick={() => setIsAddTextOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-surface-border bg-surface-card hover:bg-surface-elevated text-xs font-semibold text-content-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
          >
            <Plus className="w-3.5 h-3.5 text-brand-400" />
            <span>Add Narrative Note</span>
          </button>

          {/* Delete Report */}
          <button
            type="button"
            onClick={handleDeleteReport}
            className="p-1.5 rounded-xl border border-surface-border bg-surface-card hover:bg-red-500/10 hover:border-red-500/30 text-content-muted hover:text-red-400 transition-colors"
            title="Delete this report"
            aria-label="Delete this report"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* ── Export Notification Banner (WP 5.4) ─────────────── */}
      {exportNotice && (
        <div
          role="status"
          aria-live="polite"
          className={`no-print p-3 rounded-xl border text-xs flex items-center justify-between transition-all duration-200 ${
            exportNotice.type === 'success'
              ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
              : exportNotice.type === 'warning'
              ? 'bg-amber-500/10 border-amber-500/30 text-amber-300'
              : exportNotice.type === 'info'
              ? 'bg-brand-500/10 border-brand-500/30 text-brand-300'
              : 'bg-red-500/10 border-red-500/30 text-red-300'
          }`}
        >
          <div className="flex items-center gap-2">
            {exportNotice.type === 'success' && <Check className="w-4 h-4 text-emerald-400 shrink-0" />}
            {exportNotice.type === 'warning' && <AlertCircle className="w-4 h-4 text-amber-400 shrink-0" />}
            {exportNotice.type === 'error' && <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />}
            {exportNotice.type === 'info' && <RefreshCw className="w-4 h-4 text-brand-400 animate-spin shrink-0" />}
            <span>{exportNotice.message}</span>
          </div>
          <button
            type="button"
            onClick={() => setExportNotice(null)}
            className="p-1 rounded text-content-muted hover:text-content-primary"
            aria-label="Dismiss notice"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {reorderError && (
        <div className="no-print p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-red-400 text-xs flex items-center justify-between">
          <span>{reorderError}</span>
          <button type="button" onClick={() => setReorderError(null)}>
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* ── Report Metadata Header Card ─────────────────────── */}
      <div className="report-meta-card rounded-2xl border border-surface-border bg-surface-card/90 p-5 sm:p-6 shadow-card space-y-3">
        {/* Print-Only Watermark Header (WP 5.4) */}
        <div className="hidden print:block print-only-watermark">
          <div className="flex items-center justify-between text-[9pt] font-mono border-b border-slate-300 pb-2 mb-3">
            <span>DATALENS ANALYTICS &bull; EXECUTIVE REPORT</span>
            <span>DATASET: {report.dataset_name || 'ARCHIVED'}</span>
          </div>
        </div>

        {isEditingMeta ? (
          <form onSubmit={handleSaveMeta} className="no-print space-y-3">
            {metaError && (
              <div className="p-2 rounded-lg bg-red-500/10 text-red-400 text-xs">{metaError}</div>
            )}
            <div>
              <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
                Report Title *
              </label>
              <input
                type="text"
                value={metaTitle}
                onChange={(e) => setMetaTitle(e.target.value)}
                required
                className="w-full px-3 py-1.5 rounded-lg bg-surface-elevated border border-surface-border text-sm font-semibold text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              />
            </div>
            <div>
              <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
                Executive Summary / Description
              </label>
              <textarea
                rows={2}
                value={metaDesc}
                onChange={(e) => setMetaDesc(e.target.value)}
                placeholder="High-level overview of this analytical report..."
                className="w-full px-3 py-1.5 rounded-lg bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 resize-none"
              />
            </div>
            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setIsEditingMeta(false)}
                className="px-3 py-1 rounded-lg border border-surface-border text-xs text-content-secondary hover:text-content-primary"
              >
                Cancel
              </button>
              <button type="submit" disabled={isSubmitting} className="btn-primary py-1 px-3 text-xs">
                Save Details
              </button>
            </div>
          </form>
        ) : (
          <div>
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <h1 className="text-lg sm:text-xl font-bold tracking-tight text-content-primary">
                    {report.title}
                  </h1>
                  <button
                    type="button"
                    onClick={() => {
                      setMetaTitle(report.title);
                      setMetaDesc(report.description || '');
                      setIsEditingMeta(true);
                    }}
                    className="no-print p-1 text-content-muted hover:text-brand-400 rounded-md"
                    title="Edit report title and description"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                  </button>
                </div>
                {report.description && (
                  <p className="text-xs text-content-secondary leading-relaxed max-w-2xl">
                    {report.description}
                  </p>
                )}
              </div>

              {/* Status and count badge */}
              <div className="shrink-0 text-right">
                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-brand-500/10 border border-brand-500/20 text-brand-400 text-xs font-mono font-semibold">
                  <Layers className="w-3.5 h-3.5" />
                  <span>{items.length} item{items.length !== 1 ? 's' : ''}</span>
                </span>
              </div>
            </div>

            {/* Sub-meta tags */}
            <div className="flex items-center gap-4 text-[11px] text-content-muted pt-3 border-t border-surface-border/50 flex-wrap">
              <div className="flex items-center gap-1.5">
                <Database className="w-3 h-3 text-brand-400" />
                <span>
                  Source: <strong>{report.dataset_name || 'Archived Dataset'}</strong>
                </span>
              </div>
              <div className="flex items-center gap-1.5">
                <Clock className="w-3 h-3" />
                <span>
                  Created:{' '}
                  {report.created_at ? new Date(report.created_at).toLocaleDateString() : 'N/A'}
                </span>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* ── Report Items Canvas Grid ────────────────────────── */}
      {items.length === 0 ? (
        <div className="p-10 rounded-2xl border border-dashed border-surface-border bg-surface-card/40 text-center space-y-3">
          <Layers className="w-10 h-10 text-brand-400 mx-auto opacity-40" />
          <h3 className="text-sm font-semibold text-content-primary">Report Canvas is Empty</h3>
          <p className="text-xs text-content-secondary max-w-md mx-auto">
            You haven't pinned any items to this report yet. Return to the{' '}
            <strong className="text-brand-400">Overview</strong> or{' '}
            <strong className="text-brand-400">Visualizations</strong> tabs and click the{' '}
            <strong>Pin</strong> button on any chart or insight, or add a narrative section below.
          </p>
          <button
            type="button"
            onClick={() => setIsAddTextOpen(true)}
            className="btn-primary text-xs py-1.5 px-3.5"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Add Narrative Section</span>
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="no-print flex items-center justify-between text-xs text-content-muted px-1">
            <span>Arrange cards by dragging handles or using arrow controls</span>
            <span className="font-mono">{items.length} pinned item{items.length !== 1 ? 's' : ''}</span>
          </div>

          <div className="grid grid-cols-1 gap-4">
            {items.map((item, idx) => (
              <ReportItemCard
                key={item.id}
                item={item}
                index={idx}
                totalItems={items.length}
                onMoveUp={() => handleMove(idx, idx - 1)}
                onMoveDown={() => handleMove(idx, idx + 1)}
                onUpdateAnnotation={(id, data) => updateReportItem(report.id, id, data)}
                onDelete={() => handleDeleteItem(item.id)}
                onDragStart={handleDragStart}
                onDragOver={handleDragOver}
                onDrop={handleDrop}
                onDragEnd={handleDragEnd}
                isDragging={draggedIndex === idx}
              />
            ))}
          </div>
        </div>
      )}

      {/* ── Add Narrative Modal ─────────────────────────────── */}
      {isAddTextOpen && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm"
        >
          <div className="w-full max-w-lg rounded-2xl border border-surface-border bg-surface-card p-5 sm:p-6 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-surface-border/60 pb-3">
              <div className="flex items-center gap-2">
                <FileText className="w-4 h-4 text-brand-400" />
                <h3 className="text-sm font-bold text-content-primary">Add Narrative Section</h3>
              </div>
              <button
                type="button"
                onClick={() => setIsAddTextOpen(false)}
                className="p-1 rounded text-content-muted hover:text-content-primary"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {textError && (
              <div className="p-2 rounded-lg bg-red-500/10 text-red-400 text-xs">{textError}</div>
            )}

            <form onSubmit={handleAddText} className="space-y-3">
              <div>
                <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
                  Section Title
                </label>
                <input
                  type="text"
                  value={textTitle}
                  onChange={(e) => setTextTitle(e.target.value)}
                  placeholder="e.g. Methodology & Findings"
                  className="w-full px-3 py-1.5 rounded-lg bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                />
              </div>

              <div>
                <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
                  Narrative Content (Markdown supported) *
                </label>
                <textarea
                  rows={5}
                  value={textContent}
                  onChange={(e) => setTextContent(e.target.value)}
                  placeholder="Enter detailed commentary, conclusions, or executive analysis..."
                  required
                  className="w-full px-3 py-2 rounded-lg bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 resize-y"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-surface-border/60">
                <button
                  type="button"
                  onClick={() => setIsAddTextOpen(false)}
                  className="px-3 py-1.5 rounded-lg border border-surface-border text-xs text-content-secondary hover:text-content-primary"
                >
                  Cancel
                </button>
                <button type="submit" disabled={isSubmitting} className="btn-primary text-xs py-1.5 px-3.5">
                  Add to Report
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

