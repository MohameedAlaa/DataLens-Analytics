import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  CheckCircle2,
  Database,
  ChevronDown,
  ChevronUp,
  Loader2,
  MoreVertical,
  Trash2,
} from 'lucide-react';
import { useData } from '../../context/DataContext';
import DeleteDatasetModal from './DeleteDatasetModal';

/**
 * Format row/col count in a concise, readable format.
 */
function formatNumber(num) {
  if (num === null || num === undefined || isNaN(Number(num))) return '0';
  const val = Number(num);
  if (val >= 1_000_000) return `${(val / 1_000_000).toFixed(1)}M`;
  if (val >= 1_000) return `${(val / 1_000).toFixed(1)}k`;
  return String(val);
}

/**
 * Format timestamp into concise date string.
 */
function formatDate(timestamp) {
  if (!timestamp) return '';
  try {
    const d = new Date(timestamp);
    if (isNaN(d.getTime())) return '';
    return d.toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return '';
  }
}

const MENU_WIDTH = 176;
const MENU_HEIGHT = 48;
const VIEWPORT_PADDING = 8;

/**
 * Multi-Dataset Workspace Navigator (WP 5.1 / DL-GAP-12 + Phase B Permanent Deletion)
 *
 * Allows users to view all uploaded datasets, switch active dataset context cleanly,
 * and permanently delete datasets via a three-dot menu and typed confirmation dialog.
 */
export default function DatasetNavigator() {
  const {
    datasetInfo,
    userDatasets = [],
    datasetsLoading,
    isSwitchingDataset,
    switchingId,
    deletingDatasetIds = [],
    switchDataset,
    deleteUserDataset,
  } = useData();

  const [isExpanded, setIsExpanded] = useState(true);
  const [openMenu, setOpenMenu] = useState(null); // { datasetId, top, left }
  const [pendingDeleteDataset, setPendingDeleteDataset] = useState(null);
  const [deleteError, setDeleteError] = useState(null);
  const [statusNotice, setStatusNotice] = useState(null);

  const navigatorRef = useRef(null);
  const headerButtonRef = useRef(null);
  const menuRef = useRef(null);
  const menuFirstItemRef = useRef(null);
  const returnFocusDatasetIdRef = useRef(null);
  const pendingFocusDatasetIdRef = useRef(null);
  const noticeTimerRef = useRef(null);

  const activeDatasetId = datasetInfo?.dataset_id;
  const count = userDatasets?.length || 0;
  const deletingSet = new Set(Array.isArray(deletingDatasetIds) ? deletingDatasetIds : []);
  const isModalOpen = Boolean(pendingDeleteDataset);
  const isModalDeleting = Boolean(
    pendingDeleteDataset && deletingSet.has(pendingDeleteDataset.dataset_id)
  );

  // Clear notice timer cleanly on unmount.
  useEffect(() => {
    return () => {
      if (noticeTimerRef.current) {
        clearTimeout(noticeTimerRef.current);
      }
    };
  }, []);

  const focusTriggerNow = (targetDatasetId) => {
    if (typeof document === 'undefined') return;
    const btn = targetDatasetId
      ? document.querySelector(`[data-testid="dataset-menu-trigger-${targetDatasetId}"]`)
      : null;
    if (btn && typeof btn.focus === 'function') {
      btn.focus();
    } else {
      headerButtonRef.current?.focus();
    }
  };

  // Restore focus deterministically right after React commits menu or modal closure.
  useEffect(() => {
    if (!openMenu && !isModalOpen && pendingFocusDatasetIdRef.current) {
      const targetId = pendingFocusDatasetIdRef.current;
      pendingFocusDatasetIdRef.current = null;
      focusTriggerNow(targetId);
    }
  }, [openMenu, isModalOpen]);

  // Focus first item when three-dot menu opens, and close on outside click / Escape / resize / ancestor scroll.
  useEffect(() => {
    if (!openMenu) return undefined;

    const openedDatasetId = openMenu.datasetId;
    const focusRaf = typeof requestAnimationFrame === 'function'
      ? requestAnimationFrame(() => menuFirstItemRef.current?.focus({ preventScroll: true }))
      : setTimeout(() => menuFirstItemRef.current?.focus({ preventScroll: true }), 0);

    const handlePointerDown = (e) => {
      if (menuRef.current?.contains(e.target)) return;
      if (e.target?.closest?.(`[data-testid="dataset-menu-trigger-${openedDatasetId}"]`)) return;
      setOpenMenu(null);
    };

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        pendingFocusDatasetIdRef.current = openedDatasetId;
        setOpenMenu(null);
      }
    };

    const handleResize = () => {
      setOpenMenu(null);
    };

    const handleAncestorScroll = (e) => {
      const target = e.target;
      if (
        target === document ||
        target === window ||
        (navigatorRef.current && target instanceof Node && target.contains(navigatorRef.current))
      ) {
        setOpenMenu(null);
      }
    };

    document.addEventListener('pointerdown', handlePointerDown, true);
    window.addEventListener('keydown', handleKeyDown, true);
    window.addEventListener('resize', handleResize);
    window.addEventListener('scroll', handleAncestorScroll, true);

    return () => {
      if (typeof cancelAnimationFrame === 'function' && typeof focusRaf === 'number') {
        cancelAnimationFrame(focusRaf);
      } else {
        clearTimeout(focusRaf);
      }
      document.removeEventListener('pointerdown', handlePointerDown, true);
      window.removeEventListener('keydown', handleKeyDown, true);
      window.removeEventListener('resize', handleResize);
      window.removeEventListener('scroll', handleAncestorScroll, true);
    };
  }, [openMenu]);

  const handleSwitch = async (datasetId) => {
    if (datasetId === activeDatasetId || isSwitchingDataset || deletingSet.has(datasetId)) return;
    try {
      await switchDataset(datasetId);
    } catch {
      // Error handled in DataContext
    }
  };

  const handleToggleMenu = (e, ds) => {
    e.stopPropagation();
    if (deletingSet.has(ds.dataset_id) || (isSwitchingDataset && switchingId === ds.dataset_id)) {
      return;
    }
    if (openMenu?.datasetId === ds.dataset_id) {
      setOpenMenu(null);
      return;
    }

    const rect = e.currentTarget.getBoundingClientRect();
    const vw = typeof window !== 'undefined' ? window.innerWidth : 1024;
    const vh = typeof window !== 'undefined' ? window.innerHeight : 768;

    let left = rect.right - MENU_WIDTH;
    left = Math.max(VIEWPORT_PADDING, Math.min(left, vw - MENU_WIDTH - VIEWPORT_PADDING));

    let top = rect.bottom + 4;
    if (top + MENU_HEIGHT > vh - VIEWPORT_PADDING) {
      top = Math.max(VIEWPORT_PADDING, rect.top - MENU_HEIGHT - 4);
    }

    setOpenMenu({ datasetId: ds.dataset_id, top, left });
  };

  const handleOpenDeleteModal = (e, ds) => {
    e.stopPropagation();
    returnFocusDatasetIdRef.current = ds.dataset_id;
    setOpenMenu(null);
    setDeleteError(null);
    setPendingDeleteDataset(ds);
  };

  const handleCancelDelete = () => {
    if (isModalDeleting) return;
    pendingFocusDatasetIdRef.current = returnFocusDatasetIdRef.current;
    setPendingDeleteDataset(null);
    setDeleteError(null);
  };

  const handleConfirmDelete = async () => {
    if (!pendingDeleteDataset || !deleteUserDataset || isModalDeleting) return;
    const target = pendingDeleteDataset;
    setDeleteError(null);
    try {
      const result = await deleteUserDataset(target.dataset_id);
      if (result?.skipped) return;
      setPendingDeleteDataset(null);

      const suffix =
        result?.cleanup_status === 'deferred_to_reconciler'
          ? ' · Background cleanup queued'
          : '';
      setStatusNotice(`Deleted ${target.filename}${suffix}`);
      if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
      noticeTimerRef.current = setTimeout(() => {
        setStatusNotice(null);
      }, 5000);

      headerButtonRef.current?.focus();
    } catch (err) {
      const msg =
        err?.userMessage ||
        err?.response?.data?.detail ||
        err?.message ||
        'Failed to delete dataset. Please try again.';
      setDeleteError(msg);
    }
  };

  const openMenuDataset = openMenu
    ? userDatasets.find((item) => item.dataset_id === openMenu.datasetId) || null
    : null;

  return (
    <div ref={navigatorRef} className="space-y-1.5" data-testid="dataset-navigator">
      {/* ── Section Header ────────────────────────────────────── */}
      <button
        ref={headerButtonRef}
        type="button"
        onClick={() => setIsExpanded(!isExpanded)}
        className="w-full flex items-center justify-between px-2 py-1 rounded-md
                   text-left hover:bg-surface-elevated/40 transition-colors
                   focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
        aria-expanded={isExpanded}
        aria-controls="dataset-navigator-list"
      >
        <span className="flex items-center gap-1.5 min-w-0">
          <Database className="w-3.5 h-3.5 text-brand-400 shrink-0" />
          <span className="label-caps truncate">Datasets</span>
          <span
            data-testid="dataset-navigator-count"
            className="px-1.5 py-0.2 text-[10px] font-mono font-medium rounded-full bg-surface-elevated text-content-secondary border border-surface-border"
          >
            {count}
          </span>
        </span>
        <span className="text-content-muted hover:text-content-primary">
          {isExpanded ? (
            <ChevronUp className="w-3.5 h-3.5" />
          ) : (
            <ChevronDown className="w-3.5 h-3.5" />
          )}
        </span>
      </button>

      {/* Deletion feedback status notice */}
      {statusNotice && (
        <div
          role="status"
          aria-live="polite"
          data-testid="dataset-delete-notice"
          className="px-2.5 py-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-[11px] text-emerald-300 flex items-center gap-1.5 min-w-0"
        >
          <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate">{statusNotice}</span>
        </div>
      )}

      {/* ── Collapsible Content ───────────────────────────────── */}
      {isExpanded && (
        <div id="dataset-navigator-list" className="space-y-1 pt-0.5">
          {/* Loading Skeletons */}
          {datasetsLoading && count === 0 && (
            <div className="space-y-1.5 px-1 py-1">
              <div className="h-10 bg-surface-elevated/50 animate-pulse rounded-lg border border-surface-border/50" />
              <div className="h-10 bg-surface-elevated/30 animate-pulse rounded-lg border border-surface-border/30" />
            </div>
          )}

          {/* Empty State */}
          {!datasetsLoading && count === 0 && (
            <div
              data-testid="dataset-navigator-empty"
              className="px-2.5 py-3 rounded-lg border border-surface-border/50 bg-surface-elevated/20 text-center"
            >
              <p className="text-[11px] text-content-muted">No datasets available</p>
              <p className="text-[10px] text-content-muted/70 mt-0.5">Upload a CSV or Excel file to get started</p>
            </div>
          )}

          {/* Dataset Cards */}
          {userDatasets.map((ds) => {
            const isActive = ds.dataset_id === activeDatasetId;
            const isSwitching = isSwitchingDataset && switchingId === ds.dataset_id;
            const isDeleting = deletingSet.has(ds.dataset_id);
            const isMenuOpen = openMenu?.datasetId === ds.dataset_id;
            const rowCount = ds.row_count ?? ds.rows ?? 0;
            const colCount = ds.column_count ?? ds.cols ?? 0;
            const formattedTime = formatDate(ds.created_at);
            const hasValidScore = typeof ds.hygiene_score === 'number' && !isNaN(ds.hygiene_score);

            return (
              <div
                key={ds.dataset_id}
                className={`
                  group relative flex items-start gap-1 p-2 rounded-lg text-left
                  transition-all duration-150 ease-out
                  ${isActive
                    ? 'bg-brand-500/10 border border-brand-500/40 shadow-sm'
                    : 'bg-surface-elevated/30 hover:bg-surface-elevated/80 border border-surface-border/60 hover:border-surface-border'
                  }
                  ${isSwitching || isDeleting ? 'opacity-70 pointer-events-none' : ''}
                `}
                data-testid={`dataset-card-${ds.dataset_id}`}
              >
                <button
                  type="button"
                  disabled={isSwitching || isDeleting}
                  onClick={() => handleSwitch(ds.dataset_id)}
                  className="flex-1 min-w-0 flex flex-col gap-1 text-left rounded-md cursor-pointer disabled:cursor-default focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                >
                  {/* Top row: Filename & Status */}
                  <div className="flex items-center gap-1.5 min-w-0 w-full">
                    {/* Active Indicator or Switching/Deleting Spinner */}
                    {isSwitching || isDeleting ? (
                      <Loader2 className="w-3 h-3 text-brand-400 animate-spin shrink-0" />
                    ) : isActive ? (
                      <span
                        className="w-2 h-2 rounded-full bg-brand-400 shrink-0 ring-2 ring-brand-400/20"
                        title="Active dataset"
                      />
                    ) : (
                      <span className="w-2 h-2 rounded-full bg-content-muted/30 shrink-0 group-hover:bg-content-muted/60" />
                    )}

                    <span
                      className={`text-xs font-medium truncate ${
                        isActive ? 'text-brand-400 font-semibold' : 'text-content-primary'
                      }`}
                      title={ds.filename}
                    >
                      {ds.filename}
                    </span>
                  </div>

                  {/* Bottom row: Row/Col metadata & Hygiene pill & Timestamp */}
                  <div className="flex items-center justify-between w-full text-[10px] text-content-muted font-mono pl-3.5">
                    <span className="truncate">
                      {formatNumber(rowCount)} rows · {colCount} cols
                    </span>

                    <div className="flex items-center gap-1 shrink-0 ml-1">
                      {/* Hygiene Score indicator (null-safe; explicit Phase 06 pending state) */}
                      {hasValidScore ? (
                        (() => {
                          const s = Math.round(ds.hygiene_score);
                          let badgeCol = 'bg-emerald-500/15 text-emerald-400 border-emerald-500/20';
                          if (s < 70) badgeCol = 'bg-rose-500/15 text-rose-400 border-rose-500/20';
                          else if (s < 90) badgeCol = 'bg-amber-500/15 text-amber-400 border-amber-500/20';
                          return (
                            <span
                              className={`px-1.5 py-0.2 rounded font-semibold text-[9px] border ${badgeCol}`}
                              title={`Data Hygiene Score: ${s}% Clean`}
                            >
                              {s}%
                            </span>
                          );
                        })()
                      ) : ds.hygiene_status === 'insufficient_data' || ds.hygiene_grade === 'N/A' || rowCount === 0 ? (
                        <span
                          className="px-1.5 py-0.2 rounded bg-surface-card text-content-muted text-[9px] border border-surface-border/40"
                          title="Empty dataset: Insufficient data to evaluate hygiene score"
                        >
                          N/A
                        </span>
                      ) : (
                        <span
                          className="px-1.5 py-0.2 rounded bg-surface-card text-content-muted/70 text-[9px] border border-surface-border/40"
                          title="Hygiene score pending autonomous data profiling (Phase 06)"
                        >
                          Pending
                        </span>
                      )}

                      {formattedTime && (
                        <span className="text-[9px] text-content-muted/70 truncate hidden sm:inline">
                          {formattedTime}
                        </span>
                      )}
                    </div>
                  </div>
                </button>

                <button
                  type="button"
                  data-dataset-menu="true"
                  data-testid={`dataset-menu-trigger-${ds.dataset_id}`}
                  aria-label="Dataset options"
                  title={`Actions for ${ds.filename}`}
                  aria-haspopup="menu"
                  aria-expanded={isMenuOpen}
                  aria-controls={`dataset-menu-${ds.dataset_id}`}
                  disabled={isDeleting || isSwitching}
                  onClick={(e) => handleToggleMenu(e, ds)}
                  className={`
                    min-w-[26px] min-h-[26px] p-1 rounded-md shrink-0 inline-flex items-center justify-center
                    text-content-muted hover:text-content-primary hover:bg-surface-elevated
                    transition-opacity duration-150
                    focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400
                    ${isMenuOpen
                      ? 'opacity-100 bg-surface-elevated text-content-primary'
                      : 'opacity-100 md:opacity-75 md:group-hover:opacity-100 md:group-focus-within:opacity-100'
                    }
                  `}
                >
                  <MoreVertical className="w-3.5 h-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      )}

      {/* Viewport-Safe Context Menu Portal */}
      {openMenu && openMenuDataset && typeof document !== 'undefined' && document.body
        ? createPortal(
            <div
              ref={menuRef}
              id={`dataset-menu-${openMenuDataset.dataset_id}`}
              role="menu"
              data-dataset-menu="true"
              data-testid={`dataset-menu-${openMenuDataset.dataset_id}`}
              aria-label={`Actions for ${openMenuDataset.filename}`}
              style={{
                position: 'fixed',
                top: `${openMenu.top}px`,
                left: `${openMenu.left}px`,
                width: `${MENU_WIDTH}px`,
              }}
              className="z-[65] rounded-xl border border-surface-border bg-surface-card shadow-2xl p-1"
            >
              <button
                ref={menuFirstItemRef}
                type="button"
                role="menuitem"
                data-dataset-menu="true"
                data-testid={`dataset-delete-action-${openMenuDataset.dataset_id}`}
                onClick={(e) => handleOpenDeleteModal(e, openMenuDataset)}
                className="w-full flex items-center gap-2 px-2.5 py-2 rounded-lg text-xs font-medium text-rose-400 hover:bg-rose-500/15 hover:text-rose-300 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400"
              >
                <Trash2 className="w-3.5 h-3.5 shrink-0" />
                <span>Delete Dataset</span>
              </button>
            </div>,
            document.body
          )
        : null}

      {/* Permanent Deletion Confirmation Modal (mounted fresh per opened target) */}
      {isModalOpen ? (
        <DeleteDatasetModal
          key={pendingDeleteDataset.dataset_id}
          isOpen
          dataset={pendingDeleteDataset}
          isDeleting={isModalDeleting}
          error={deleteError}
          onConfirm={handleConfirmDelete}
          onCancel={handleCancelDelete}
        />
      ) : null}
    </div>
  );
}
