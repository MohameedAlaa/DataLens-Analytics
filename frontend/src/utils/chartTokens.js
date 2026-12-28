/**
 * Approved Gate C1.1 Chart Data Series Palette.
 * Decouples categorical/statistical data encoding from Concept B Acid Lime (#D4F237),
 * reserving Acid Lime strictly for brand emphasis, active navigation, focus rings,
 * and primary CTAs.
 */

export const CHART_SERIES_COLORS = {
  teal: '#2DD4BF',
  blue: '#60A5FA',
  ivory: '#E2E0D8',
  terracotta: '#E06D53',
  slate: '#64748B',
};

export const CHART_PALETTE = [
  CHART_SERIES_COLORS.teal,
  CHART_SERIES_COLORS.blue,
  CHART_SERIES_COLORS.ivory,
  CHART_SERIES_COLORS.terracotta,
  CHART_SERIES_COLORS.slate,
  '#14B8A6',
  '#94A3B8',
  '#F59E0B',
];

export const CORRELATION_COLORS = {
  positive: CHART_SERIES_COLORS.teal,
  negative: CHART_SERIES_COLORS.terracotta,
  neutral: CHART_SERIES_COLORS.slate,
};

export const CHART_AXIS_TICK = {
  fill: '#9494A3',
  fontSize: 11,
};

export const CHART_GRID_STROKE = 'rgba(255, 255, 255, 0.06)';

export const CHART_TOOLTIP_STYLE = {
  backgroundColor: '#181A1F',
  borderColor: '#2E3440',
  borderRadius: '8px',
  fontSize: '12px',
  color: '#F5F4EF',
  padding: '8px 12px',
};
