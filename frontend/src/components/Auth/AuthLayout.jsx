import React from 'react';
import DataLensLogo from '../Brand/DataLensLogo';
import { ShieldCheck, Cpu, Database, Sparkles, CheckCircle2 } from 'lucide-react';

/**
 * High-craft Architectural Auth Layout
 *
 * Implements a cohesive Technical Precision aesthetic stance:
 * - Desktop: Two-column split layout with live product intelligence showcase,
 *   telemetry indicators, and architectural data grid motif.
 * - Mobile: Fluid, focused single-column view with compact brand badge and
 *   elevated form surface, meeting touch target and contrast mandates.
 */
export default function AuthLayout({
  children,
  title,
  subtitle,
  badgeText = 'SECURE PLATFORM',
}) {
  return (
    <div className="min-h-screen w-full bg-surface-bg text-content-primary flex flex-col lg:flex-row relative overflow-hidden">
      {/* ── Left Stage: Product Intelligence & Heritage (Desktop >= lg) ── */}
      <aside
        className="hidden lg:flex lg:w-1/2 xl:w-5/12 flex-col justify-between p-12 xl:p-16 border-r border-surface-border relative z-10 bg-surface-card/40"
      >
        {/* Subtle Architectural Grid Overlay */}
        <div
          className="absolute inset-0 opacity-[0.03] pointer-events-none"
          style={{
            backgroundImage: 'radial-gradient(circle at 1px 1px, #f5f4ef 1px, transparent 0)',
            backgroundSize: '24px 24px',
          }}
          aria-hidden="true"
        />

        {/* Top: Brand Identity & Version Tag */}
        <div className="relative z-10">
          <div className="flex items-center justify-between">
            <DataLensLogo size="lg" variant="full" />
            <span className="px-2.5 py-1 rounded-md bg-brand-400/10 border border-brand-400/25 text-brand-400 text-[10px] font-mono font-bold uppercase tracking-wider">
              v2.0 PROD
            </span>
          </div>

          <div className="mt-12 space-y-4">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-surface-elevated/80 border border-surface-border">
              <span className="w-1.5 h-1.5 rounded-full bg-brand-400" />
              <span className="label-caps !text-content-secondary tracking-widest">
                DATA INTELLIGENCE PLATFORM
              </span>
            </div>

            <h2 className="text-3xl xl:text-4xl font-extrabold tracking-tight text-content-primary leading-[1.15]">
              Deterministic data analysis meets{' '}
              <span className="text-transparent bg-clip-text bg-gradient-to-r from-brand-300 via-brand-400 to-brand-500">
                grounded AI intelligence.
              </span>
            </h2>

            <p className="body-sm text-content-secondary max-w-md">
              Upload complex datasets, compute exact quantile distributions without statistical drift,
              and query data with precise row-level citations.
            </p>
          </div>
        </div>

        {/* Middle: Live Technical Capability Cards */}
        <div className="my-10 space-y-3.5 relative z-10">
          <div className="p-4 rounded-xl bg-surface-elevated/50 border border-surface-border backdrop-blur-sm transition-all hover:border-surface-borderStrong">
            <div className="flex items-start gap-3.5">
              <div className="p-2 rounded-lg bg-brand-400/10 border border-brand-400/20 text-brand-400 shrink-0 mt-0.5">
                <Database className="w-4 h-4" />
              </div>
              <div>
                <h3 className="heading-xs text-content-primary">Deterministic In-Memory Engine</h3>
                <p className="body-xs text-content-muted mt-0.5">
                  Instant statistical distributions, cardinality detection, and outlier analysis verified on disk.
                </p>
              </div>
            </div>
          </div>

          <div className="p-4 rounded-xl bg-surface-elevated/50 border border-surface-border backdrop-blur-sm transition-all hover:border-surface-borderStrong">
            <div className="flex items-start gap-3.5">
              <div className="p-2 rounded-lg bg-terracotta-500/10 border border-terracotta-500/20 text-terracotta-400 shrink-0 mt-0.5">
                <Sparkles className="w-4 h-4" />
              </div>
              <div>
                <h3 className="heading-xs text-content-primary">Grounded Vector RAG with Citations</h3>
                <p className="body-xs text-content-muted mt-0.5">
                  Semantic chat retrieval bounded strictly to active filters with 1-based data row boundaries.
                </p>
              </div>
            </div>
          </div>

          <div className="p-4 rounded-xl bg-surface-elevated/50 border border-surface-border backdrop-blur-sm transition-all hover:border-surface-borderStrong">
            <div className="flex items-start gap-3.5">
              <div className="p-2 rounded-lg bg-brand-400/10 border border-brand-400/20 text-brand-400 shrink-0 mt-0.5">
                <ShieldCheck className="w-4 h-4" />
              </div>
              <div>
                <h3 className="heading-xs text-content-primary">Argon2id & Rotating Session Security</h3>
                <p className="body-xs text-content-muted mt-0.5">
                  Argon2id password hashing, single-use HMAC OTP tokens, and secure rotating HTTP-only cookies.
                </p>
              </div>
            </div>
          </div>
        </div>

        {/* Bottom: Technical Telemetry Bar */}
        <div className="pt-6 border-t border-surface-border/60 flex items-center justify-between text-content-muted relative z-10">
          <div className="flex items-center gap-2">
            <Cpu className="w-3.5 h-3.5 text-brand-400" />
            <span className="font-mono text-[11px] tracking-tight">ARCHITECTURE: POSTGRESQL 18.6</span>
          </div>
          <div className="flex items-center gap-4 text-[11px] font-mono">
            <span>SESSION: ROTATING JWT</span>
            <span className="text-brand-400 flex items-center gap-1">
              <CheckCircle2 className="w-3 h-3" /> SECURE
            </span>
          </div>
        </div>
      </aside>

      {/* ── Right Stage: Interactive Form Stage ─────────────────────────── */}
      <main className="w-full lg:w-1/2 xl:w-7/12 flex-1 flex flex-col justify-center items-center p-4 sm:p-8 md:p-12 relative z-10 overflow-y-auto">
        {/* Mobile Header (< lg) */}
        <header className="lg:hidden w-full max-w-md mb-8 flex flex-col items-center text-center">
          <DataLensLogo size="lg" variant="full" />
          <div className="mt-3 inline-flex items-center gap-2 px-3 py-0.5 rounded-full bg-surface-elevated border border-surface-border">
            <span className="w-1.5 h-1.5 rounded-full bg-brand-400" />
            <span className="label-caps !text-content-secondary tracking-widest">
              {badgeText}
            </span>
          </div>
        </header>

        {/* Form Container Card */}
        <div className="w-full max-w-md p-6 sm:p-9 rounded-xl bg-surface-card border border-surface-border shadow-card relative transition-colors duration-200">
          {/* Subtle Top Accent Highlight Line */}
          <div
            className="absolute top-0 left-8 right-8 h-px bg-gradient-to-r from-transparent via-brand-400/40 to-transparent"
            aria-hidden="true"
          />

          {/* Heading Section */}
          <div className="mb-6">
            <h1 className="text-xl sm:text-2xl font-extrabold text-content-primary tracking-tight">
              {title}
            </h1>
            {subtitle && (
              <p className="body-xs text-content-secondary mt-1.5">
                {subtitle}
              </p>
            )}
          </div>

          {/* Form Content */}
          {children}
        </div>

        {/* Footer Notice */}
        <footer className="mt-8 text-center text-[11px] text-content-muted font-mono max-w-md">
          <p>
            Protected by DataLens Enterprise Identity • Zero Plain-Text Tokens
          </p>
        </footer>
      </main>
    </div>
  );
}
