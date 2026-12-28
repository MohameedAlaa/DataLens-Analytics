import React, { useEffect, useRef } from 'react';
import gsap from 'gsap';
import DataLensLogo from '../Brand/DataLensLogo';
import DataConstellationCanvas from '../Brand/DataConstellationCanvas';
import { ShieldCheck, Cpu, Database, Sparkles, CheckCircle2 } from 'lucide-react';

/**
 * High-craft Architectural Auth Layout
 *
 * Implements the Quantitative Observatory / Precision Data Glass stance:
 * - Full-bleed GPU-friendly Three.js 3D vector-space prism lattice backdrop
 *   behind high-contrast dark-slate precision glass surfaces (>= 7:1 contrast).
 * - Desktop: Two-column split layout with live product intelligence showcase,
 *   telemetry indicators, and GSAP-choreographed entrance stagger.
 * - Mobile: Fluid, focused single-column view with compact brand badge and
 *   elevated form surface, meeting touch target and contrast mandates.
 */
export default function AuthLayout({
  children,
  title,
  subtitle,
  badgeText = 'SECURE PLATFORM',
}) {
  const layoutRef = useRef(null);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof document === 'undefined') return undefined;
    const prefersReducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (prefersReducedMotion || !layoutRef.current) return undefined;

    const ctx = gsap.context(() => {
      gsap.from('[data-auth-stagger]', {
        y: 14,
        opacity: 0,
        duration: 0.48,
        stagger: 0.055,
        ease: 'power3.out',
        clearProps: 'transform,opacity',
      });

      gsap.from('[data-auth-mobile-header]', {
        y: 10,
        opacity: 0,
        duration: 0.44,
        ease: 'power3.out',
        clearProps: 'transform,opacity',
      });

      gsap.from('[data-auth-card]', {
        y: 16,
        scale: 0.988,
        opacity: 0,
        duration: 0.5,
        delay: 0.05,
        ease: 'power3.out',
        clearProps: 'transform,opacity',
      });
    }, layoutRef);

    return () => ctx.revert();
  }, []);

  return (
    <div
      ref={layoutRef}
      className="min-h-screen w-full bg-surface-bg text-content-primary flex flex-col lg:flex-row relative overflow-hidden"
    >
      {/* ── Atmospheric 3D Vector-Space Lattice Backdrop ─────────────────── */}
      <DataConstellationCanvas variant="auth" className="fixed inset-0 z-0" />

      {/* ── Left Stage: Product Intelligence & Observatory (Desktop >= lg) ── */}
      <aside
        className="hidden lg:flex lg:w-1/2 xl:w-5/12 flex-col justify-between p-12 xl:p-16 border-r border-white/[0.09] relative z-10 bg-[#111215]/58 backdrop-blur-[2px]"
      >
        {/* Subtle Precision Hairline Vignette for Guaranteed >= 7:1 Contrast */}
        <div
          className="absolute inset-0 pointer-events-none"
          style={{
            background:
              'linear-gradient(180deg, rgba(17,18,21,0.58) 0%, rgba(17,18,21,0.22) 48%, rgba(17,18,21,0.72) 100%)',
          }}
          aria-hidden="true"
        />

        {/* Top: Brand Identity & Version Tag */}
        <div className="relative z-10">
          <div data-auth-stagger className="flex items-center justify-between">
            <DataLensLogo size="lg" variant="full" />
            <span className="px-2.5 py-1 rounded-md bg-[#181a1f]/90 border border-brand-400/30 text-brand-400 text-[10px] font-mono font-bold uppercase tracking-wider shadow-sm">
              v2.0 PROD
            </span>
          </div>

          <div className="mt-12 space-y-4">
            <div
              data-auth-stagger
              className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#181a1f]/90 border border-white/[0.1] backdrop-blur-sm"
            >
              <span className="w-1.5 h-1.5 rounded-full bg-brand-400 shadow-[0_0_8px_#d4f237]" />
              <span className="label-caps !text-content-secondary tracking-widest">
                QUANTITATIVE OBSERVATORY
              </span>
            </div>

            <h2
              data-auth-stagger
              className="text-3xl xl:text-4xl font-extrabold tracking-tight text-content-primary leading-[1.15]"
            >
              Deterministic data analysis meets{' '}
              <span className="text-transparent bg-clip-text bg-gradient-to-r from-brand-300 via-brand-400 to-brand-500">
                grounded AI intelligence.
              </span>
            </h2>

            <p data-auth-stagger className="body-sm text-content-secondary max-w-md">
              Upload complex datasets, compute exact quantile distributions without statistical drift,
              and query data with precise row-level citations.
            </p>
          </div>
        </div>

        {/* Middle: Live Technical Capability Cards */}
        <div className="my-10 space-y-3.5 relative z-10">
          <div
            data-auth-stagger
            className="p-4 rounded-xl bg-[#16181e]/86 border border-white/[0.09] backdrop-blur-md transition-colors duration-150 hover:border-brand-400/35"
          >
            <div className="flex items-start gap-3.5">
              <div className="p-2 rounded-lg bg-brand-400/10 border border-brand-400/25 text-brand-400 shrink-0 mt-0.5">
                <Database className="w-4 h-4" />
              </div>
              <div>
                <h3 className="heading-xs text-content-primary">Deterministic In-Memory Engine</h3>
                <p className="body-xs text-content-secondary mt-0.5">
                  Instant statistical distributions, cardinality detection, and outlier analysis verified with exact pandas math.
                </p>
              </div>
            </div>
          </div>

          <div
            data-auth-stagger
            className="p-4 rounded-xl bg-[#16181e]/86 border border-white/[0.09] backdrop-blur-md transition-colors duration-150 hover:border-terracotta-400/35"
          >
            <div className="flex items-start gap-3.5">
              <div className="p-2 rounded-lg bg-terracotta-500/10 border border-terracotta-500/25 text-terracotta-400 shrink-0 mt-0.5">
                <Sparkles className="w-4 h-4" />
              </div>
              <div>
                <h3 className="heading-xs text-content-primary">Grounded Vector RAG with Citations</h3>
                <p className="body-xs text-content-secondary mt-0.5">
                  Semantic chat retrieval bounded strictly to active filters with 1-based data row boundaries.
                </p>
              </div>
            </div>
          </div>

          <div
            data-auth-stagger
            className="p-4 rounded-xl bg-[#16181e]/86 border border-white/[0.09] backdrop-blur-md transition-colors duration-150 hover:border-brand-400/35"
          >
            <div className="flex items-start gap-3.5">
              <div className="p-2 rounded-lg bg-brand-400/10 border border-brand-400/25 text-brand-400 shrink-0 mt-0.5">
                <ShieldCheck className="w-4 h-4" />
              </div>
              <div>
                <h3 className="heading-xs text-content-primary">Argon2id &amp; Rotating Session Security</h3>
                <p className="body-xs text-content-secondary mt-0.5">
                  Argon2id password hashing, single-use HMAC OTP tokens, and secure rotating HTTP-only cookies.
                </p>
              </div>
            </div>
          </div>
        </div>

        {/* Bottom: Technical Telemetry Bar */}
        <div
          data-auth-stagger
          className="pt-6 border-t border-white/[0.09] flex items-center justify-between text-content-muted relative z-10"
        >
          <div className="flex items-center gap-2">
            <Cpu className="w-3.5 h-3.5 text-brand-400" />
            <span className="font-mono text-[11px] tracking-tight">768-DIM VECTOR ENGINE</span>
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
      <main
        className="w-full lg:w-1/2 xl:w-7/12 flex-1 flex flex-col justify-center items-center p-4 sm:p-8 md:p-12 relative z-10 overflow-y-auto"
        style={{
          background:
            'radial-gradient(ellipse at center, rgba(17,18,21,0.32) 0%, rgba(17,18,21,0.76) 78%)',
        }}
      >
        {/* Mobile Header (< lg) */}
        <header
          data-auth-mobile-header
          className="lg:hidden w-full max-w-md mb-8 flex flex-col items-center text-center"
        >
          <DataLensLogo size="lg" variant="full" />
          <div className="mt-3 inline-flex items-center gap-2 px-3 py-0.5 rounded-full bg-[#181a1f]/90 border border-white/[0.1] backdrop-blur-sm">
            <span className="w-1.5 h-1.5 rounded-full bg-brand-400 shadow-[0_0_6px_#d4f237]" />
            <span className="label-caps !text-content-secondary tracking-widest">
              {badgeText}
            </span>
          </div>
        </header>

        {/* Form Container Card (Precision Data Glass) */}
        <div
          data-auth-card
          className="w-full max-w-md p-6 sm:p-9 rounded-xl bg-[#16181e]/94 backdrop-blur-md border border-white/[0.11] shadow-elevated relative transition-colors duration-200"
        >
          {/* Subtle Top Accent Specular Line */}
          <div
            className="absolute top-0 left-8 right-8 h-px bg-gradient-to-r from-transparent via-brand-400/55 to-transparent"
            aria-hidden="true"
          />
          {/* Corner Precision Reticles */}
          <span
            className="pointer-events-none absolute top-2.5 left-2.5 w-2 h-2 border-t border-l border-brand-400/40 rounded-tl-[2px]"
            aria-hidden="true"
          />
          <span
            className="pointer-events-none absolute top-2.5 right-2.5 w-2 h-2 border-t border-r border-brand-400/40 rounded-tr-[2px]"
            aria-hidden="true"
          />
          <span
            className="pointer-events-none absolute bottom-2.5 left-2.5 w-2 h-2 border-b border-l border-white/15 rounded-bl-[2px]"
            aria-hidden="true"
          />
          <span
            className="pointer-events-none absolute bottom-2.5 right-2.5 w-2 h-2 border-b border-r border-white/15 rounded-br-[2px]"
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
