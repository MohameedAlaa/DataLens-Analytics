import React from 'react';

/**
 * DataLens Brand Identity Logo Component (Concept B: Focused Data)
 *
 * Geometric capital D combining a sweeping Acid Lime optical lens arch
 * with three ascending Warm Ivory data bars, paired with the Inter
 * DataLens Analytics wordmark.
 *
 * @param {'sm' | 'md' | 'lg'} size - Size variant
 * @param {'full' | 'mark' | 'stacked'} variant - Display variant
 * @param {boolean} compactMobile - Hide visible wordmark below Tailwind md (768px) where mobile navbar menu is active
 * @param {string} className - Additional CSS classes
 */
export default function DataLensLogo({ size = 'md', variant = 'full', compactMobile = false, className = '' }) {
  const sizeMap = {
    sm: { mark: 28, text: 'text-sm', gap: 'gap-2' },
    md: { mark: 34, text: 'text-base', gap: 'gap-2.5' },
    lg: { mark: 44, text: 'text-xl', gap: 'gap-3' },
  };

  const config = sizeMap[size] || sizeMap.md;
  const markSize = config.mark;
  const isMarkOnly = variant === 'mark';

  const Mark = (
    <svg
      width={markSize}
      height={markSize}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className="shrink-0 transition-transform duration-200 group-hover:scale-105"
      focusable="false"
      role={isMarkOnly ? 'img' : undefined}
      aria-label={isMarkOnly ? 'DataLens Analytics' : undefined}
      aria-hidden={isMarkOnly ? undefined : 'true'}
    >
      <path
        d="M 9 7 L 32 7 A 25 25 0 0 1 39.6 55.82 L 39.6 45.05 A 16.5 16.5 0 0 0 29.5 15.5 L 7 15.5 L 7 9 Q 7 7 9 7 Z"
        fill="#D4F237"
      />
      <rect x="7" y="28.5" width="7.5" height="28.5" rx="1.35" fill="#F5F4EF" />
      <rect x="18" y="23.5" width="7.5" height="33.5" rx="1.35" fill="#F5F4EF" />
      <rect x="29" y="18.5" width="7.5" height="38.5" rx="1.35" fill="#F5F4EF" />
    </svg>
  );

  if (isMarkOnly) {
    return <div className={`inline-flex items-center ${className}`}>{Mark}</div>;
  }

  return (
    <div className={`group inline-flex items-center ${config.gap} select-none ${className}`}>
      {Mark}
      <div
        className={`${compactMobile ? 'hidden md:inline-flex' : 'inline-flex'} items-baseline gap-1.5 leading-none whitespace-nowrap`}
      >
        <span className={`font-bold text-content-primary tracking-tight ${config.text}`}>DataLens</span>
        <span className={`font-normal text-content-muted tracking-tight ${config.text}`}>Analytics</span>
      </div>
      {compactMobile && <span className="sr-only md:hidden">DataLens Analytics</span>}
    </div>
  );
}
