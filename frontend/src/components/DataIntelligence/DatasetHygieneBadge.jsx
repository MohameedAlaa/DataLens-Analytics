import React from 'react';
import { ShieldCheck, ShieldAlert, AlertTriangle, Loader2, Sparkles, Info } from 'lucide-react';
import { useData } from '../../context/DataContext';

/**
 * DatasetHygieneBadge (DL-GAP-06 / Phase 06 WP 6.1)
 *
 * Compact hygiene scorecard badge embedded in the workspace header / navbar.
 * Reflects dataset completeness, consistency, uniqueness, and outlier health.
 * Clicking opens the DatasetHygieneSlideOver inspection drawer.
 */
export default function DatasetHygieneBadge({ onOpenSlideOver, isOpen = false, isMobile = false }) {
  const {
    datasetInfo,
    hygieneProfile,
    hygieneLoading,
    fetchHygieneProfile,
  } = useData();

  if (!datasetInfo?.dataset_id) {
    return null;
  }

  const rawScore = hygieneProfile?.quality_scores?.overall ?? datasetInfo.hygiene_score;
  const grade = hygieneProfile?.quality_scores?.grade ?? datasetInfo.hygiene_grade;
  const status = hygieneProfile?.quality_scores?.status ?? datasetInfo.hygiene_status;
  const isInsufficient =
    status === 'insufficient_data' ||
    grade === 'N/A' ||
    (hygieneProfile && (hygieneProfile.total_rows === 0 || hygieneProfile.total_columns === 0));

  const hasScore = typeof rawScore === 'number' && !isNaN(rawScore) && !isInsufficient;
  const score = hasScore ? Math.round(rawScore) : null;

  const handleClick = () => {
    if (onOpenSlideOver) {
      onOpenSlideOver();
    }
    // Eagerly prefetch or re-evaluate if profile not yet loaded
    if (!hygieneProfile) {
      fetchHygieneProfile(datasetInfo.dataset_id);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      handleClick();
    }
  };

  const testIdSuffix = isMobile ? '-mobile' : '';

  // ── Loading / Profiling State ──
  if (hygieneLoading) {
    return (
      <button
        type="button"
        disabled
        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-mono font-medium
                   bg-surface-elevated/70 text-content-secondary border border-surface-border
                   animate-pulse cursor-wait select-none"
        aria-label="Evaluating dataset hygiene"
        data-testid={`dataset-hygiene-badge-loading${testIdSuffix}`}
      >
        <Loader2 className="w-3.5 h-3.5 text-brand-400 animate-spin shrink-0" />
        <span className="hidden sm:inline">Hygiene:</span>
        <span className="text-brand-300">Auditing...</span>
      </button>
    );
  }

  // ── Insufficient Data / Empty Dataset State ──
  if (isInsufficient) {
    return (
      <button
        type="button"
        onClick={handleClick}
        onKeyDown={handleKeyDown}
        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-mono font-medium
                    border transition-all duration-150 ease-out cursor-pointer active:scale-95
                    focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400
                    bg-slate-500/10 text-slate-400 border-slate-500/30 hover:bg-slate-500/20 hover:border-slate-500/50 ${
                      isOpen ? 'ring-2 ring-brand-400/50' : ''
                    }`}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-label="Dataset hygiene score: Insufficient data. Click to view data quality scorecard."
        title="Empty dataset: Insufficient data to evaluate hygiene score"
        data-testid={`dataset-hygiene-badge${testIdSuffix}`}
      >
        <Info className="w-3.5 h-3.5 shrink-0" />
        <span className={isMobile ? 'hidden sm:inline font-semibold' : 'font-semibold'}>Hygiene:</span>
        <span>N/A</span>
        <span className="hidden md:inline px-1 py-0.2 rounded bg-black/30 text-[10px] uppercase font-bold tracking-wider">
          Empty
        </span>
      </button>
    );
  }

  // ── Ready / Computed State ──
  if (hasScore) {
    let colorStyles = 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30 hover:bg-emerald-500/20 hover:border-emerald-500/50';
    let Icon = ShieldCheck;

    if (score < 60 || grade === 'F') {
      colorStyles = 'bg-rose-500/10 text-rose-400 border-rose-500/30 hover:bg-rose-500/20 hover:border-rose-500/50';
      Icon = ShieldAlert;
    } else if (score < 70 || grade === 'D') {
      colorStyles = 'bg-amber-500/10 text-amber-400 border-amber-500/30 hover:bg-amber-500/20 hover:border-amber-500/50';
      Icon = AlertTriangle;
    } else if (score < 80 || grade === 'C') {
      colorStyles = 'bg-amber-500/10 text-amber-300 border-amber-500/30 hover:bg-amber-500/20 hover:border-amber-500/50';
      Icon = AlertTriangle;
    } else if (score < 90 || grade === 'B') {
      colorStyles = 'bg-teal-500/10 text-teal-300 border-teal-500/30 hover:bg-teal-500/20 hover:border-teal-500/50';
      Icon = ShieldCheck;
    }

    return (
      <button
        type="button"
        onClick={handleClick}
        onKeyDown={handleKeyDown}
        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-mono font-medium
                    border transition-all duration-150 ease-out cursor-pointer active:scale-95
                    focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${colorStyles} ${
                      isOpen ? 'ring-2 ring-brand-400/50' : ''
                    }`}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-label={`Dataset hygiene score: ${score}% Clean, Grade ${grade || 'A'}. Click to view data quality scorecard.`}
        title="Click to view dataset hygiene scorecard & quality intelligence"
        data-testid={`dataset-hygiene-badge${testIdSuffix}`}
      >
        <Icon className="w-3.5 h-3.5 shrink-0" />
        <span className={isMobile ? 'hidden sm:inline font-semibold' : 'font-semibold'}>Hygiene:</span>
        <span>
          {score}%<span className={isMobile ? 'hidden sm:inline' : ''}> Clean</span>
        </span>
        {grade && (
          <span className="hidden md:inline px-1 py-0.2 rounded bg-black/30 text-[10px] uppercase font-bold tracking-wider">
            {grade}
          </span>
        )}
        <span className="text-[10px] opacity-75 hidden xs:inline">[✓]</span>
      </button>
    );
  }

  // ── Pending State ──
  return (
    <button
      type="button"
      onClick={handleClick}
      onKeyDown={handleKeyDown}
      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-mono font-medium
                  border border-surface-border bg-surface-card/80 text-content-secondary
                  hover:bg-surface-elevated hover:text-content-primary hover:border-brand-500/40
                  transition-all duration-150 cursor-pointer active:scale-95
                  focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${
                    isOpen ? 'ring-2 ring-brand-400/50' : ''
                  }`}
      aria-haspopup="dialog"
      aria-expanded={isOpen}
      aria-label="Dataset hygiene score pending. Click to audit data quality."
      title="Click to audit dataset hygiene and calculate data quality scorecard"
      data-testid={`dataset-hygiene-badge-pending${testIdSuffix}`}
    >
      <Sparkles className="w-3.5 h-3.5 text-brand-400 shrink-0" />
      <span className={isMobile ? 'hidden sm:inline' : ''}>Hygiene:</span>
      <span className="text-content-muted">Pending</span>
      <span className={`text-[10px] text-brand-400 font-semibold ${isMobile ? 'hidden sm:inline' : ''}`}>[Audit]</span>
    </button>
  );
}
