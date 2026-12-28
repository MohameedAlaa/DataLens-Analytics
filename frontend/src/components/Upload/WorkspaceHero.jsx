import React, { useState, useRef, useEffect } from 'react';
import gsap from 'gsap';
import { useDataset } from '../../hooks/useDataset';
import DataConstellationCanvas from '../Brand/DataConstellationCanvas';
import ErrorRecoveryCard from '../Common/ErrorRecoveryCard';
import {
  Upload as UploadIcon, FileSpreadsheet, Sparkles,
  BarChart3, ShieldCheck, Zap, RefreshCw,
  ArrowRight, FileText,
} from 'lucide-react';

export default function WorkspaceHero() {
  const { handleUpload, loading, error, clearError } = useDataset();
  const [isDragOver, setIsDragOver] = useState(false);
  const inputRef = useRef(null);
  const heroRef = useRef(null);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof document === 'undefined') return undefined;
    const prefersReducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (prefersReducedMotion || !heroRef.current) return undefined;

    const ctx = gsap.context(() => {
      gsap.from('[data-hero-stagger]', {
        y: 14,
        opacity: 0,
        duration: 0.48,
        stagger: 0.05,
        ease: 'power3.out',
        clearProps: 'transform,opacity',
      });
    }, heroRef);

    return () => ctx.revert();
  }, []);

  const sampleDatasets = [
    {
      name: 'Global Sales & Operations',
      filename: 'sample_sales_analytics.csv',
      rows: '4 rows • 5 columns',
      data: `country,product,sales,customers,date
USA,Laptop,1200,10,2026-01-01
USA,Phone,800,8,2026-01-02
Egypt,Laptop,900,7,2026-01-03
Egypt,Phone,600,6,2026-01-04`,
    },
    {
      name: 'Enterprise Revenue & Tiers',
      filename: 'sample_enterprise_tiers.csv',
      rows: '4 rows • 5 columns',
      data: `region,tier,revenue,units,quarter
North,Enterprise,5000,20,Q1
South,SMB,3000,15,Q2
East,Mid-Market,4200,18,Q1
West,Enterprise,6100,25,Q2`,
    },
  ];

  const handleFileChange = async (e) => {
    const file = e.target.files?.[0];
    if (file) {
      await handleUpload(file);
    }
    if (e.target) e.target.value = '';
  };

  const handleDrop = async (e) => {
    e.preventDefault();
    setIsDragOver(false);
    if (loading) return;
    const file = e.dataTransfer.files?.[0];
    if (file) {
      await handleUpload(file);
    }
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    if (!isDragOver) setIsDragOver(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    setIsDragOver(false);
  };

  const loadSampleDataset = async (sample) => {
    if (loading) return;
    const blob = new Blob([sample.data], { type: 'text/csv' });
    const file = new File([blob], sample.filename, { type: 'text/csv' });
    await handleUpload(file);
  };

  return (
    <div
      ref={heroRef}
      className="relative py-5 sm:py-8 max-w-4xl mx-auto"
    >
      {/* ── Quantitative Observatory Stage Frame ───────────────────────── */}
      <div className="relative overflow-hidden rounded-2xl border border-white/[0.09] bg-[#111215] px-5 py-7 sm:px-9 sm:py-10 shadow-elevated space-y-8">
        {/* Three.js 3D Vector-Space Lattice Backdrop */}
        <DataConstellationCanvas variant="hero" className="absolute inset-0 z-0" />

        {/* Contrast-Preserving Dark Vignette Overlay (>= 7:1 Text Readability) */}
        <div
          className="absolute inset-0 z-[1] pointer-events-none"
          style={{
            background:
              'radial-gradient(ellipse 74% 48% at 50% 14%, rgba(17,18,21,0.16) 0%, rgba(17,18,21,0.68) 64%, rgba(17,18,21,0.92) 100%)',
          }}
          aria-hidden="true"
        />

        {/* Top Specular Edge */}
        <div
          className="absolute top-0 left-12 right-12 h-px z-[2] bg-gradient-to-r from-transparent via-brand-400/45 to-transparent pointer-events-none"
          aria-hidden="true"
        />

        {/* ── Brand Header & Value Proposition ─────────────────── */}
        <div className="relative z-10 text-center space-y-3.5">
          <div
            data-hero-stagger
            className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#181a1f]/90 border border-brand-400/25 text-brand-300 text-xs font-medium backdrop-blur-sm"
          >
            <Sparkles className="w-3.5 h-3.5 text-brand-400" />
            <span>Intelligent Multi-Dimensional Analytics</span>
          </div>

          <h1
            data-hero-stagger
            className="text-2xl sm:text-4xl font-extrabold tracking-tight text-content-primary"
          >
            Turn Raw Datasets into{' '}
            <span className="text-brand-400">
              Actionable Intelligence
            </span>
          </h1>

          <p
            data-hero-stagger
            className="text-sm sm:text-base text-content-secondary max-w-2xl mx-auto leading-relaxed"
          >
            Upload any CSV or Excel file to unlock automated health checks, distribution curves,
            correlation matrices, and conversational queries powered by Google Gemini 2.5 Flash.
          </p>
        </div>

        {/* ── Interactive Drag & Drop Area ──────────────────────── */}
        <div
          data-hero-stagger
          onDrop={handleDrop}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onClick={() => !loading && inputRef.current?.click()}
          className={`
            relative z-10 group rounded-xl p-8 sm:p-10 text-center cursor-pointer transition-all duration-150
            border-2 border-dashed backdrop-blur-md
            ${isDragOver
              ? 'border-brand-400 bg-[#1a1f16]/92 shadow-glow-brand'
              : 'border-white/[0.14] hover:border-brand-400/55 bg-[#16181e]/90 hover:bg-[#1a1d25]/92'
            }
            focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 focus-visible:ring-offset-2 focus-visible:ring-offset-surface-bg
          `}
          role="button"
          tabIndex={0}
          aria-label="Upload dataset dropzone"
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
        >
          {/* Corner Precision Reticles */}
          <span
            className={`pointer-events-none absolute top-2.5 left-2.5 w-2.5 h-2.5 border-t-2 border-l-2 rounded-tl-[2px] transition-colors ${
              isDragOver ? 'border-brand-400' : 'border-brand-400/35 group-hover:border-brand-400/70'
            }`}
            aria-hidden="true"
          />
          <span
            className={`pointer-events-none absolute top-2.5 right-2.5 w-2.5 h-2.5 border-t-2 border-r-2 rounded-tr-[2px] transition-colors ${
              isDragOver ? 'border-brand-400' : 'border-brand-400/35 group-hover:border-brand-400/70'
            }`}
            aria-hidden="true"
          />
          <span
            className={`pointer-events-none absolute bottom-2.5 left-2.5 w-2.5 h-2.5 border-b-2 border-l-2 rounded-bl-[2px] transition-colors ${
              isDragOver ? 'border-brand-400' : 'border-brand-400/35 group-hover:border-brand-400/70'
            }`}
            aria-hidden="true"
          />
          <span
            className={`pointer-events-none absolute bottom-2.5 right-2.5 w-2.5 h-2.5 border-b-2 border-r-2 rounded-br-[2px] transition-colors ${
              isDragOver ? 'border-brand-400' : 'border-brand-400/35 group-hover:border-brand-400/70'
            }`}
            aria-hidden="true"
          />

          <input
            type="file"
            ref={inputRef}
            accept=".csv,.xlsx,.xls"
            onChange={handleFileChange}
            className="hidden"
            aria-hidden="true"
          />

          <div className="flex flex-col items-center gap-4">
            <div className={`
              w-16 h-16 rounded-2xl flex items-center justify-center transition-all duration-200
              ${loading
                ? 'bg-brand-500/20 text-brand-400 animate-pulse'
                : 'bg-brand-500/10 border border-brand-500/25 text-brand-400 shadow-inner'
              }
            `}>
              {loading ? (
                <RefreshCw className="w-8 h-8 animate-spin" />
              ) : (
                <UploadIcon className="w-8 h-8 transition-transform group-hover:-translate-y-1" />
              )}
            </div>

            <div className="space-y-1.5">
              <h2 className="text-base sm:text-lg font-bold text-content-primary">
                {loading ? 'Processing & Vectorizing Dataset…' : 'Drop your dataset file here, or click to browse'}
              </h2>
              <p className="body-xs text-content-secondary max-w-md mx-auto">
                Supports standard tabular formats: <span className="font-semibold text-content-primary">CSV</span>,{' '}
                <span className="font-semibold text-content-primary">Excel (.xlsx, .xls)</span> up to 50MB
              </p>
            </div>

            {/* Supported Format Pills */}
            <div className="flex flex-wrap items-center justify-center gap-2 pt-2">
              <span className="px-2.5 py-1 rounded-lg bg-surface-elevated/90 border border-surface-border body-xs text-content-secondary flex items-center gap-1.5">
                <FileText className="w-3.5 h-3.5 text-brand-400" /> CSV
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-surface-elevated/90 border border-surface-border body-xs text-content-secondary flex items-center gap-1.5">
                <FileSpreadsheet className="w-3.5 h-3.5 text-brand-400" /> Excel
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-surface-elevated/90 border border-surface-border body-xs text-content-secondary flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-terracotta-400" /> Isolated &amp; Secure
              </span>
            </div>

            <button
              type="button"
              disabled={loading}
              className="btn-primary mt-3 px-6 py-2.5 text-sm shadow-sm shadow-brand-400/20"
            >
              {loading ? (
                <>
                  <RefreshCw className="w-4 h-4 animate-spin" />
                  <span>Ingesting Data…</span>
                </>
              ) : (
                <>
                  <UploadIcon className="w-4 h-4" />
                  <span>Select File from Computer</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* ── Actionable Error Recovery Card (WP 6.4 / DL-GAP-08) ── */}
        {error && (
          <div className="relative z-10">
            <ErrorRecoveryCard
              error={error}
              onAction={(action) => {
                if (action === 'switch_sample') {
                  loadSampleDataset(sampleDatasets[0]);
                } else if (action === 'select_file') {
                  inputRef.current?.click();
                }
              }}
              onDismiss={clearError}
              isRetrying={loading}
            />
          </div>
        )}

        {/* ── One-Click Sample Datasets ─────────────────────────── */}
        <div data-hero-stagger className="relative z-10 space-y-3 pt-1">
          <div className="flex items-center justify-between">
            <p className="label-caps">Or explore with curated sample datasets</p>
            <span className="text-[11px] font-mono text-content-muted">Instant 1-Click Load</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            {sampleDatasets.map((sample) => (
              <button
                key={sample.name}
                type="button"
                disabled={loading}
                onClick={(e) => {
                  e.stopPropagation();
                  loadSampleDataset(sample);
                }}
                className="p-4 rounded-xl border border-white/[0.09] bg-[#16181e]/90 backdrop-blur-sm hover:bg-surface-elevated/90
                           hover:border-brand-400/40 text-left transition-all duration-150 active:scale-[0.98] group flex items-center justify-between
                           focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <FileText className="w-4 h-4 text-brand-400 shrink-0" />
                    <span className="text-xs font-bold text-content-primary group-hover:text-brand-300 transition-colors">
                      {sample.name}
                    </span>
                  </div>
                  <p className="text-[11px] font-mono text-content-muted">{sample.rows}</p>
                </div>
                <div className="p-2 rounded-xl bg-surface-elevated text-content-muted group-hover:text-brand-400 group-hover:bg-brand-500/10 transition-colors">
                  <ArrowRight className="w-4 h-4 transition-transform group-hover:translate-x-0.5" />
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* ── Feature Highlights Grid ───────────────────────────── */}
        <div className="relative z-10 grid grid-cols-1 md:grid-cols-3 gap-4 pt-4 border-t border-white/[0.08]">
          <div
            data-hero-stagger
            className="p-4 rounded-xl bg-[#16181e]/90 backdrop-blur-sm border border-white/[0.09] space-y-2 transition-colors hover:border-brand-400/30"
          >
            <div className="flex items-center justify-between">
              <div className="w-8 h-8 rounded-lg bg-brand-500/10 border border-brand-500/25 flex items-center justify-center text-brand-400">
                <BarChart3 className="w-4 h-4" />
              </div>
              <span className="font-mono text-[10px] tracking-wider text-content-muted">01 / EXACT</span>
            </div>
            <h3 className="text-xs font-bold text-content-primary">Deterministic Math</h3>
            <p className="text-[11px] text-content-secondary leading-relaxed">
              Exact mathematical aggregates, variance calculations, and outlier bounds computed with zero hallucination.
            </p>
          </div>

          <div
            data-hero-stagger
            className="p-4 rounded-xl bg-[#16181e]/90 backdrop-blur-sm border border-white/[0.09] space-y-2 transition-colors hover:border-terracotta-400/30"
          >
            <div className="flex items-center justify-between">
              <div className="w-8 h-8 rounded-lg bg-terracotta-500/10 border border-terracotta-500/25 flex items-center justify-center text-terracotta-400">
                <Zap className="w-4 h-4" />
              </div>
              <span className="font-mono text-[10px] tracking-wider text-content-muted">02 / RAG</span>
            </div>
            <h3 className="text-xs font-bold text-content-primary">ChromaDB Vector RAG</h3>
            <p className="text-[11px] text-content-secondary leading-relaxed">
              Semantic row indexing with Google Gemini embeddings and verifiable row-level citations for every insight.
            </p>
          </div>

          <div
            data-hero-stagger
            className="p-4 rounded-xl bg-[#16181e]/90 backdrop-blur-sm border border-white/[0.09] space-y-2 transition-colors hover:border-brand-400/30"
          >
            <div className="flex items-center justify-between">
              <div className="w-8 h-8 rounded-lg bg-brand-500/10 border border-brand-500/25 flex items-center justify-center text-brand-400">
                <ShieldCheck className="w-4 h-4" />
              </div>
              <span className="font-mono text-[10px] tracking-wider text-content-muted">03 / SAFE</span>
            </div>
            <h3 className="text-xs font-bold text-content-primary">Dataset Isolation</h3>
            <p className="text-[11px] text-content-secondary leading-relaxed">
              Strict session encapsulation guarantees zero cross-dataset leakage between uploads or model turns.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
