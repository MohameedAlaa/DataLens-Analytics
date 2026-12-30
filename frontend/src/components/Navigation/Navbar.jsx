import React, { useState, useRef } from 'react';
import { Link } from 'react-router-dom';
import { useData } from '../../context/DataContext';
import { useAuth } from '../../context/AuthContext';
import { useDataset } from '../../hooks/useDataset';
import DataLensLogo from '../Brand/DataLensLogo';
import ErrorBoundary from '../ErrorBoundary';
import DatasetHygieneBadge from '../DataIntelligence/DatasetHygieneBadge';
import DatasetHygieneSlideOver from '../DataIntelligence/DatasetHygieneSlideOver';
import { Database, Filter, Upload, RefreshCw, Menu, Bot, X, LogOut, Settings, Shield } from 'lucide-react';

export default function Navbar({
  activeTab, // eslint-disable-line no-unused-vars
  setActiveTab, // eslint-disable-line no-unused-vars
  onToggleMobileSidebar,
  onToggleCopilot,
  onToggleMobileCopilot,
  isCopilotOpen = false,
  isHygieneOpen: controlledHygieneOpen,
  onOpenHygiene,
  onCloseHygiene
}) {
  const { datasetInfo, filters, clearDataset } = useData();
  const { user, logout } = useAuth();
  const { handleUpload, loading } = useDataset();
  const fileInputRef = useRef(null);
  const [internalHygieneOpen, setInternalHygieneOpen] = useState(false);
  const isHygieneOpen = controlledHygieneOpen !== undefined ? controlledHygieneOpen : internalHygieneOpen;
  const openHygieneModal = onOpenHygiene || (() => setInternalHygieneOpen(true));
  const closeHygieneModal = onCloseHygiene || (() => setInternalHygieneOpen(false));

  const toggleCopilot = onToggleCopilot || onToggleMobileCopilot;
  const activeFilterCount = filters ? Object.keys(filters).length : 0;

  const onFileSelect = async (e) => {
    const file = e.target.files?.[0];
    if (file) {
      await handleUpload(file);
    }
    // Reset input so same file can be re-uploaded
    if (e.target) {
      e.target.value = '';
    }
  };

  return (
    <>
      <header
        className="sticky top-0 z-40 h-16 w-full shrink-0
                   border-b border-surface-border bg-surface-bg/95 backdrop-blur-md
                   px-2.5 sm:px-6 flex items-center gap-1.5 sm:gap-4 overflow-x-clip"
      >
      {/* ── Mobile Menu Toggle Button (< md) ── */}
      <button
        type="button"
        onClick={onToggleMobileSidebar}
        className="md:hidden p-2 rounded-xl border border-surface-border bg-surface-card/80 text-content-secondary hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
        aria-label="Toggle navigation menu"
      >
        <Menu className="w-4 h-4" />
      </button>

      {/* ── Brand Identity Logo ────────────────────────── */}
      <div className="shrink-0">
        <DataLensLogo size="md" variant="full" compactMobile />
      </div>

      {/* ── Divider ────────────────────────────────────── */}
      <div className="hidden md:block h-6 w-px bg-surface-border/80 shrink-0 mx-1" />

      {/* ── Dataset Pill / Active Context Indicator ────── */}
      <div className="hidden sm:flex items-center gap-2.5 min-w-0 max-w-md flex-1
                      px-3.5 py-1.5 rounded-xl bg-surface-card/70 border border-surface-border shadow-inner">
        <Database className={`w-3.5 h-3.5 shrink-0 ${datasetInfo ? 'text-brand-400' : 'text-content-muted'}`} />
        {datasetInfo ? (
          <>
            <span className="body-xs font-medium text-content-primary truncate select-all" title={datasetInfo.filename}>
              {datasetInfo.filename}
            </span>
            <div className="ml-auto flex items-center gap-1.5 shrink-0">
              <span className="hidden lg:inline-block px-2 py-0.5 text-[11px] font-mono font-semibold
                               bg-surface-elevated text-content-secondary rounded-md border border-surface-border">
                {(datasetInfo.shape?.[0] ?? 0).toLocaleString()} rows • {datasetInfo.shape?.[1] ?? 0} cols
              </span>
              <button
                type="button"
                onClick={clearDataset}
                title="Clear current dataset"
                aria-label="Clear current dataset"
                className="p-1 rounded-md text-content-muted hover:text-red-400 hover:bg-red-500/10 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <X className="w-3 h-3" />
              </button>
            </div>
          </>
        ) : (
          <span className="body-xs text-content-muted truncate">
            No dataset loaded • <span className="text-content-secondary">Upload CSV or Excel</span>
          </span>
        )}
      </div>

      {/* ── Dataset Hygiene Scorecard Badge (DL-GAP-06 / Phase 06 WP 6.1) ── */}
      {datasetInfo && (
        <div className="hidden md:flex shrink-0">
          <DatasetHygieneBadge
            onOpenSlideOver={openHygieneModal}
            isOpen={isHygieneOpen}
          />
        </div>
      )}

      {/* ── Right Action Controls ──────────────────────── */}
      <div className="flex items-center gap-1.5 sm:gap-2.5 shrink-0 ml-auto min-w-0">
        {/* Mobile Dataset Hygiene Badge */}
        {datasetInfo && (
          <div className="md:hidden">
            <DatasetHygieneBadge
              onOpenSlideOver={openHygieneModal}
              isOpen={isHygieneOpen}
              isMobile
            />
          </div>
        )}

        {activeFilterCount > 0 && (
          <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg
                           bg-brand-500/10 border border-brand-500/25 body-xs text-brand-400 font-semibold font-mono">
            <Filter className="w-3 h-3" />
            {activeFilterCount} active filter{activeFilterCount > 1 ? 's' : ''}
          </span>
        )}

        {/* AI Copilot Toggle Button */}
        {toggleCopilot && (
          <button
            type="button"
            onClick={toggleCopilot}
            aria-label="Toggle AI Copilot"
            aria-pressed={isCopilotOpen}
            className={`inline-flex items-center gap-1.5 min-h-[34px] px-2.5 sm:px-3 py-1.5 text-xs font-semibold rounded-lg
                        border transition-colors active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${
                          isCopilotOpen
                            ? 'bg-brand-400/15 text-brand-400 border-brand-400/50'
                            : 'border-surface-border bg-surface-overlay text-content-primary hover:border-brand-400/40 hover:text-brand-400'
                        }`}
          >
            <Bot className="w-4 h-4" />
            <span className="hidden lg:inline">{isCopilotOpen ? 'Copilot · Open' : 'Copilot'}</span>
          </button>
        )}

        {/* Hidden File Input */}
        <input
          type="file"
          ref={fileInputRef}
          className="hidden"
          accept=".csv,.xlsx,.xls"
          aria-label="Upload dataset file input"
          onChange={onFileSelect}
        />

        {/* Upload Action Button */}
        <button
          onClick={() => fileInputRef.current?.click()}
          disabled={loading}
          aria-label="Upload Dataset"
          title="Upload Dataset"
          className={`${isCopilotOpen ? 'btn-secondary' : 'btn-primary'} !px-2.5 sm:!px-3.5`}
        >
          {loading ? (
            <>
              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
              <span className="hidden sm:inline">Uploading…</span>
            </>
          ) : (
            <>
              <Upload className="w-3.5 h-3.5" />
              <span className="hidden lg:inline">Upload Dataset</span>
            </>
          )}
        </button>

        {/* User Profile, Settings, Admin & Logout */}
        {user && (
          <div className="flex items-center gap-1.5 sm:gap-2 pl-1 sm:pl-2 border-l border-surface-border">
            <Link
              to="/settings"
              className="hidden xl:flex items-center gap-2 px-2.5 py-1 rounded-xl bg-surface-card/80 border border-surface-border hover:border-brand-500/40 transition-colors"
              title={`Account Settings (${user.email})`}
            >
              <div className="w-5 h-5 rounded-full bg-brand-500/20 text-brand-300 flex items-center justify-center text-[10px] font-semibold">
                {(user.full_name || user.email || 'U').charAt(0).toUpperCase()}
              </div>
              <span className="text-xs text-content-secondary max-w-[110px] truncate">
                {user.full_name || user.email}
              </span>
            </Link>

            {user.role === 'admin' && (
              <Link
                to="/admin"
                title="Platform Admin Console"
                aria-label="Platform Admin Console"
                className="p-2 rounded-xl border border-brand-500/30 bg-brand-400/10 text-brand-400 hover:bg-brand-400/20 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <Shield className="w-4 h-4" />
              </Link>
            )}

            <Link
              to="/settings"
              title="Account Settings"
              aria-label="Account Settings"
              className="p-2 rounded-xl border border-surface-border bg-surface-card/80 text-content-muted hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            >
              <Settings className="w-4 h-4" />
            </Link>

            <button
              type="button"
              onClick={logout}
              title="Sign out of DataLens"
              aria-label="Sign out of DataLens"
              className="p-2 rounded-xl border border-surface-border bg-surface-card/80 text-content-muted hover:text-red-400 hover:bg-red-500/10 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>
      </header>

      {/* ── Dataset Hygiene Slide-Over Inspection Drawer (DL-GAP-06 / Phase 06 WP 6.1) ── */}
      {/* Rendered as sibling outside <header>'s backdrop-blur-md so fixed inset-0 spans the full viewport */}
      {isHygieneOpen && (
        <ErrorBoundary
          title="Dataset Hygiene Scorecard"
          onReset={closeHygieneModal}
          fallback={
            <div
              className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4"
              role="alert"
              data-testid="hygiene-error-boundary-fallback"
            >
              <div className="p-6 rounded-2xl border border-red-500/20 bg-surface-card text-center space-y-3 max-w-md w-full shadow-2xl">
                <h3 className="text-sm font-semibold text-red-400">Dataset Hygiene Scorecard Unavailable</h3>
                <p className="text-xs text-content-secondary">
                  The hygiene scorecard encountered an unexpected error and could not be displayed. Your workspace and dataset remain safe.
                </p>
                <button
                  type="button"
                  onClick={closeHygieneModal}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl border border-surface-border bg-surface-elevated text-content-primary text-xs font-semibold hover:bg-surface-bg transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                >
                  Close Scorecard
                </button>
              </div>
            </div>
          }
        >
          <DatasetHygieneSlideOver
            isOpen={isHygieneOpen}
            onClose={closeHygieneModal}
          />
        </ErrorBoundary>
      )}
    </>
  );
}
