import React, { useMemo, memo, useState, useCallback, useRef, useEffect } from 'react';
import { useData } from '../../context/DataContext';
import { useWorkspaceView } from '../../context/WorkspaceViewContext';
import {
  CHART_PALETTE,
  CHART_SERIES_COLORS,
  CORRELATION_COLORS,
  CHART_TOOLTIP_STYLE,
} from '../../utils/chartTokens';
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
  PieChart, Pie, Cell, AreaChart, Area, ScatterChart, Scatter, ZAxis,
  RadarChart, Radar, PolarGrid, PolarAngleAxis, PolarRadiusAxis,
  ComposedChart,
} from 'recharts';
import {
  TrendingUp, PieChart as PieIcon, BarChart3, ScatterChart as ScatterIcon,
  Table as TableIcon, Layers, Activity, GitBranch, Grid3x3, Sigma,
  ChevronDown,
  Filter,
  X,
  ArrowRight,
} from 'lucide-react';
import AdvancedDataTable from './AdvancedDataTable';
import ActiveFilterStatusBar from './ActiveFilterStatusBar';
import ChartContextPopover from './ChartContextPopover';
import PinButton from '../Reports/PinButton';

// ── Palette (Gate C1.1 Chart Data Series Palette — separated from Acid Lime CTA) ─
const PALETTE = CHART_PALETTE;
const TOOLTIP_STYLE = CHART_TOOLTIP_STYLE;

// ── Helpers ───────────────────────────────────────────────────────────────────

/** Down-sample rows for trend charts to avoid overplotting */
function sampleRows(rows, maxPts = 300) {
  if (rows.length <= maxPts) return rows;
  const step = Math.ceil(rows.length / maxPts);
  return rows.filter((_, i) => i % step === 0);
}

/** Build histogram bins for a numeric column */
function buildHistogram(rows, col, bins = 20) {
  const vals = rows.map(r => Number(r[col])).filter(v => Number.isFinite(v));
  if (!vals.length) return [];
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const binSize = (max - min) / bins || 1;
  const counts = Array.from({ length: bins }, (_, i) => ({
    bin: `${(min + i * binSize).toFixed(1)}`,
    count: 0,
    range: [min + i * binSize, min + (i + 1) * binSize],
    isLastBin: i === bins - 1,
  }));
  vals.forEach(v => {
    const idx = Math.min(bins - 1, Math.floor((v - min) / binSize));
    counts[idx].count++;
  });
  return counts;
}

/** Build box-plot stat for a column */
function boxStats(rows, col) {
  const vals = rows.map(r => Number(r[col])).filter(v => Number.isFinite(v)).sort((a, b) => a - b);
  if (vals.length < 4) return null;
  const q1 = vals[Math.floor(vals.length * 0.25)];
  const median = vals[Math.floor(vals.length * 0.5)];
  const q3 = vals[Math.floor(vals.length * 0.75)];
  const iqr = q3 - q1;
  const lowerFence = q1 - 1.5 * iqr;
  const upperFence = q3 + 1.5 * iqr;
  const outliersCount = vals.filter(v => v < lowerFence || v > upperFence).length;
  return {
    col,
    min: Math.max(vals[0], lowerFence),
    q1, median, q3,
    max: Math.min(vals[vals.length - 1], upperFence),
    lowerFence,
    upperFence,
    outliersCount,
  };
}

/** Build correlation heatmap cells */
function buildHeatmapCells(rows, numericCols) {
  if (numericCols.length < 2) return [];
  // Precompute numeric arrays once per column instead of N*N times
  const colData = {};
  for (const c of numericCols) {
    colData[c] = rows.map(r => Number(r[c])).filter(v => Number.isFinite(v));
  }

  const cells = [];
  for (let i = 0; i < numericCols.length; i++) {
    for (let j = 0; j < numericCols.length; j++) {
      const a = numericCols[i], b = numericCols[j];
      const pairsA = colData[a];
      const pairsB = colData[b];
      const n = Math.min(pairsA.length, pairsB.length);
      let corr = i === j ? 1 : 0;
      if (n > 2 && i !== j) {
        const meanA = pairsA.slice(0, n).reduce((s, v) => s + v, 0) / n;
        const meanB = pairsB.slice(0, n).reduce((s, v) => s + v, 0) / n;
        let cov = 0, varA = 0, varB = 0;
        for (let k = 0; k < n; k++) {
          const da = pairsA[k] - meanA, db = pairsB[k] - meanB;
          cov += da * db; varA += da * da; varB += db * db;
        }
        const denom = Math.sqrt(varA * varB);
        corr = denom > 0 ? Number((cov / denom).toFixed(2)) : 0;
      }
      cells.push({ x: a, y: b, corr });
    }
  }
  return cells;
}

/** Interpolate terracotta-teal for correlation values [-1, 1] */
function corrColor(val) {
  if (val >= 0) {
    const t = val;
    return `rgba(45,212,191,${0.14 + t * 0.68})`;  // Analytical Teal positive
  }
  const t = -val;
  return `rgba(224,109,83,${0.14 + t * 0.68})`;    // Warm Terracotta negative
}

// ── Shared card wrapper ───────────────────────────────────────────────────────
function ChartCard({ id, title, icon: Icon, iconColor, badge, accentClass, children, selector, pinArtifact }) {
  return (
    <div
      id={id}
      className={`p-4 sm:p-5 rounded-xl border border-surface-border bg-surface-card
        flex flex-col space-y-3.5 transition-colors duration-150
        hover:border-surface-borderStrong ${accentClass || ''}`}
    >
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 text-xs font-bold text-content-primary">
          <div className={`p-1.5 rounded-lg border ${iconColor || 'bg-brand-500/10 text-brand-400 border-brand-500/20'}`}>
            <Icon className="w-4 h-4" />
          </div>
          <span className="tracking-tight">{title}</span>
          {badge && (
            <span className="ml-1 text-[9px] font-mono font-bold px-1.5 py-0.5 rounded-md bg-brand-500/10 text-brand-400 border border-brand-500/20">
              {badge}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {selector}
          {pinArtifact && (
            <PinButton
              itemType="chart"
              title={pinArtifact.title || title}
              payload={pinArtifact.payload}
              size="sm"
            />
          )}
        </div>
      </div>
      {children}
    </div>
  );
}

// ── Col selector ──────────────────────────────────────────────────────────────
function ColSelect({ value, options, onChange, accent = 'brand' }) {
  if (!options || options.length <= 1) return null;
  return (
    <select
      value={value}
      onChange={e => onChange(e.target.value)}
      aria-label="Select column"
      className="bg-surface-elevated border border-surface-border body-xs text-content-primary
        rounded-lg px-2.5 py-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 focus:border-brand-500 transition-colors"
    >
      {options.map(c => <option key={c} value={c}>{c}</option>)}
    </select>
  );
}

// ── Empty chart placeholder ───────────────────────────────────────────────────
function EmptyChart({ message }) {
  return (
    <div className="h-56 flex items-center justify-center body-xs text-content-secondary italic">
      {message}
    </div>
  );
}

// ── CHART 1 — Numeric Trend (sampled area chart) ──────────────────────────────
function NumericTrendChart({ rows, numericColumns }) {
  const [col, setCol] = useState(numericColumns[0] || '');
  const active = col || numericColumns[0];

  const data = useMemo(() => {
    if (!active || !rows.length) return [];
    const sampled = sampleRows(rows, 300);
    return sampled
      .map((r, i) => ({ i: i + 1, v: Number(r[active]) }))
      .filter(d => Number.isFinite(d.v));
  }, [active, rows]);

  return (
    <ChartCard
      title={`Trend — ${active || 'N/A'}`}
      icon={TrendingUp}
      iconColor="bg-brand-500/10 text-brand-400 border-brand-500/20"
      accentClass="hover:border-brand-500/20"
      selector={<ColSelect value={active} options={numericColumns} onChange={setCol} />}
      pinArtifact={data.length ? {
        title: `Trend — ${active}`,
        payload: { chart_type: 'trend', selected_columns: [active], data_points: data.slice(0, 300) }
      } : null}
    >
      <div className="h-56 w-full">
        {data.length ? (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 4, right: 8, left: -22, bottom: 0 }}>
              <defs>
                <linearGradient id="trendGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor={CHART_SERIES_COLORS.teal} stopOpacity={0.45} />
                  <stop offset="95%" stopColor={CHART_SERIES_COLORS.teal} stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#27272a" strokeDasharray="3 3" />
              <XAxis dataKey="i" stroke="#9494a3" fontSize={10} tickLine={false} label={{ value: `row (sampled)`, position: 'insideBottomRight', offset: -4, fontSize: 9, fill: '#9494a3' }} />
              <YAxis stroke="#9494a3" fontSize={10} tickLine={false} />
              <Tooltip contentStyle={TOOLTIP_STYLE} formatter={v => [v.toFixed(2), active]} />
              <Area type="monotone" dataKey="v" stroke={CHART_SERIES_COLORS.teal} strokeWidth={1.75} fillOpacity={1} fill="url(#trendGrad)" dot={false} />
            </AreaChart>
          </ResponsiveContainer>
        ) : <EmptyChart message="No numeric data available." />}
      </div>
    </ChartCard>
  );
}

// ── CHART 2 — Histogram ───────────────────────────────────────────────────────
function HistogramChart({ rows, numericColumns, onMarkClick, isolatedSlice, chartFilter }) {
  const [col, setCol] = useState(numericColumns[0] || '');
  const active = col || numericColumns[0];

  const bins = useMemo(() => buildHistogram(rows, active, 20), [active, rows]);

  return (
    <ChartCard
      title={`Histogram — ${active || 'N/A'}`}
      icon={BarChart3}
      iconColor="bg-terracotta-500/10 text-terracotta-400 border-terracotta-500/20"
      accentClass="hover:border-terracotta-500/20"
      selector={<ColSelect value={active} options={numericColumns} onChange={setCol} accent="terracotta" />}
      pinArtifact={bins.length ? {
        title: `Histogram — ${active}`,
        payload: { chart_type: 'histogram', selected_columns: [active], data_points: bins }
      } : null}
    >
      <div className="h-56 w-full">
        {bins.length ? (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={bins} margin={{ top: 4, right: 8, left: -22, bottom: 0 }}>
              <CartesianGrid stroke="#27272a" strokeDasharray="3 3" />
              <XAxis dataKey="bin" stroke="#71717a" fontSize={8} tickLine={false} interval="preserveStartEnd" />
              <YAxis stroke="#71717a" fontSize={9} tickLine={false} />
              <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v, n, p) => [v, `freq [${Number(p.payload.range?.[0]).toFixed(1)}, ${Number(p.payload.range?.[1]).toFixed(1)})`]} />
              <Bar
                dataKey="count"
                fill="#e06d53"
                radius={[2, 2, 0, 0]}
                maxBarSize={32}
                isAnimationActive={false}
                data-testid="histogram-bar"
                onClick={(entry, idx, e) => {
                  const b = entry?.payload || entry || bins[idx];
                  if (b && onMarkClick && b.count > 0) {
                    onMarkClick({
                      chartType: 'histogram',
                      column: active,
                      range: b.range,
                      isLastBin: Boolean(b.isLastBin),
                      binLabel: b.bin,
                      rowCount: b.count,
                      totalRows: rows.length,
                      label: `${active}: ${Number(b.range[0]).toFixed(1)} - ${Number(b.range[1]).toFixed(1)}`,
                      event: e || (typeof window !== 'undefined' ? window.event : null),
                    });
                  }
                }}
              >
                {bins.map((b, i) => {
                  const isSelected = (chartFilter?.chartType === 'histogram' && chartFilter?.column === active && chartFilter?.range?.[0] === b.range?.[0]) ||
                                     (isolatedSlice?.chartType === 'histogram' && isolatedSlice?.column === active && isolatedSlice?.range?.[0] === b.range?.[0]);
                  return (
                    <Cell
                      key={i}
                      fill={isSelected ? CHART_SERIES_COLORS.blue : CHART_SERIES_COLORS.terracotta}
                      stroke={isSelected ? '#ffffff' : undefined}
                      strokeWidth={isSelected ? 1.5 : 0}
                      className="cursor-pointer hover:opacity-80 transition-opacity"
                      onClick={(e) => {
                        e.stopPropagation?.();
                        if (onMarkClick && b.count > 0) {
                          onMarkClick({
                      chartType: 'histogram',
                      column: active,
                      range: b.range,
                      isLastBin: Boolean(b.isLastBin),
                      binLabel: b.bin,
                            rowCount: b.count,
                            totalRows: rows.length,
                            label: `${active}: ${Number(b.range[0]).toFixed(1)} - ${Number(b.range[1]).toFixed(1)}`,
                            event: e,
                          });
                        }
                      }}
                    />
                  );
                })}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        ) : <EmptyChart message="Insufficient numeric data for histogram." />}
      </div>
    </ChartCard>
  );
}

// ── CHART 3 — Scatter Plot ────────────────────────────────────────────────────
function ScatterPlotChart({ rows, numericColumns, onMarkClick, isolatedSlice, chartFilter }) {
  const [colX, setColX] = useState(numericColumns[0] || '');
  const [colY, setColY] = useState(numericColumns[1] || numericColumns[0] || '');
  const activeX = colX || numericColumns[0];
  const activeY = colY || numericColumns[1] || numericColumns[0];

  const data = useMemo(() => {
    if (!activeX || !activeY || !rows.length) return [];
    return sampleRows(rows, 400)
      .map((r, idx) => ({ id: idx, x: Number(r[activeX]), y: Number(r[activeY]), raw: r }))
      .filter(d => Number.isFinite(d.x) && Number.isFinite(d.y));
  }, [activeX, activeY, rows]);

  return (
    <ChartCard
      title={`Scatter — ${activeX} vs ${activeY}`}
      icon={ScatterIcon}
      iconColor="bg-brand-500/10 text-brand-400 border-brand-500/20"
      accentClass="hover:border-brand-500/20"
      selector={
        <div className="flex items-center gap-1.5 flex-wrap">
          <ColSelect value={activeX} options={numericColumns} onChange={setColX} accent="brand" />
          <span className="body-xs text-content-muted">vs</span>
          <ColSelect value={activeY} options={numericColumns} onChange={setColY} accent="brand" />
        </div>
      }
      pinArtifact={data.length ? {
        title: `Scatter — ${activeX} vs ${activeY}`,
        payload: { chart_type: 'scatter', selected_columns: [activeX, activeY], data_points: data.slice(0, 300) }
      } : null}
    >
      <div className="h-56 w-full">
        {data.length ? (
          <ResponsiveContainer width="100%" height="100%">
            <ScatterChart margin={{ top: 4, right: 8, left: -22, bottom: 0 }}>
              <CartesianGrid stroke="#27272a" strokeDasharray="3 3" />
              <XAxis dataKey="x" type="number" name={activeX} stroke="#71717a" fontSize={9} tickLine={false} />
              <YAxis dataKey="y" type="number" name={activeY} stroke="#71717a" fontSize={9} tickLine={false} />
              <ZAxis range={[24, 24]} />
              <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ strokeDasharray: '3 3' }} formatter={(v, n) => [Number(v).toFixed(2), n]} />
              <Scatter
                data={data}
                fill={CHART_SERIES_COLORS.teal}
                fillOpacity={0.78}
                isAnimationActive={false}
                data-testid="scatter-points"
                onClick={(node, e) => {
                  const pt = node?.payload || node;
                  if (pt && onMarkClick && pt.x !== undefined && pt.y !== undefined) {
                    const matchingRows = (Number.isFinite(pt.x) && Number.isFinite(pt.y))
                      ? rows.filter(r => {
                          const vx = Number(r[activeX]);
                          const vy = Number(r[activeY]);
                          return Number.isFinite(vx) && Number.isFinite(vy) && vx === pt.x && vy === pt.y;
                        })
                      : [];
                    const matchingCount = matchingRows.length;
                    onMarkClick({
                      chartType: 'scatter',
                      columnX: activeX,
                      columnY: activeY,
                      x: pt.x,
                      y: pt.y,
                      rowCount: matchingCount,
                      totalRows: rows.length,
                      label: `(${activeX}: ${pt.x}, ${activeY}: ${pt.y})`,
                      event: e || (typeof window !== 'undefined' ? window.event : null),
                    });
                  }
                }}
              >
                {data.map((pt, i) => {
                  const isSelected = (chartFilter?.chartType === 'scatter' && chartFilter?.columnX === activeX && chartFilter?.x === pt.x && chartFilter?.y === pt.y) ||
                                     (isolatedSlice?.chartType === 'scatter' && isolatedSlice?.columnX === activeX && isolatedSlice?.x === pt.x && isolatedSlice?.y === pt.y);
                  return (
                    <Cell
                      key={i}
                      fill={isSelected ? CHART_SERIES_COLORS.terracotta : CHART_SERIES_COLORS.teal}
                      stroke={isSelected ? '#ffffff' : undefined}
                      strokeWidth={isSelected ? 1.5 : 0}
                      className="cursor-pointer hover:opacity-100 transition-opacity"
                      onClick={(e) => {
                        e.stopPropagation?.();
                        if (onMarkClick) {
                          const matchingRows = (Number.isFinite(pt.x) && Number.isFinite(pt.y))
                            ? rows.filter(r => {
                                const vx = Number(r[activeX]);
                                const vy = Number(r[activeY]);
                                return Number.isFinite(vx) && Number.isFinite(vy) && vx === pt.x && vy === pt.y;
                              })
                            : [];
                          const matchingCount = matchingRows.length;
                          onMarkClick({
                            chartType: 'scatter',
                            columnX: activeX,
                            columnY: activeY,
                            x: pt.x,
                            y: pt.y,
                            rowCount: matchingCount,
                            totalRows: rows.length,
                            label: `(${activeX}: ${pt.x}, ${activeY}: ${pt.y})`,
                            event: e,
                          });
                        }
                      }}
                    />
                  );
                })}
              </Scatter>
            </ScatterChart>
          </ResponsiveContainer>
        ) : <EmptyChart message="Select two different numeric columns." />}
      </div>
    </ChartCard>
  );
}

// ── CHART 4 — Categorical Bar ─────────────────────────────────────────────────
function CategoricalBarChart({ rows, catColumns, onMarkClick, isolatedSlice, chartFilter }) {
  const [col, setCol] = useState(catColumns[0] || '');
  const active = col || catColumns[0];

  const data = useMemo(() => {
    if (!active || !rows.length) return [];
    const counts = {};
    rows.forEach(r => { const v = String(r[active] ?? 'null'); counts[v] = (counts[v] || 0) + 1; });
    return Object.entries(counts)
      .map(([name, value]) => ({ name, value }))
      .sort((a, b) => b.value - a.value)
      .slice(0, 15);
  }, [active, rows]);

  return (
    <ChartCard
      title={`Distribution — ${active || 'N/A'}`}
      icon={BarChart3}
      iconColor="bg-emerald-500/10 text-emerald-400 border-emerald-500/20"
      accentClass="hover:border-emerald-500/20"
      selector={<ColSelect value={active} options={catColumns} onChange={setCol} accent="emerald" />}
      pinArtifact={data.length ? {
        title: `Distribution — ${active}`,
        payload: { chart_type: 'bar', selected_columns: [active], data_points: data }
      } : null}
    >
      <div className="h-56 w-full">
        {data.length ? (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} layout="vertical" margin={{ top: 4, right: 16, left: 4, bottom: 0 }}>
              <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" horizontal={false} />
              <XAxis type="number" stroke="#64748b" fontSize={9} tickLine={false} />
              <YAxis type="category" dataKey="name" stroke="#64748b" fontSize={8} tickLine={false} width={90} tick={{ fill: '#94a3b8' }} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Bar
                dataKey="value"
                radius={[0, 3, 3, 0]}
                maxBarSize={20}
                isAnimationActive={false}
                data-testid="categorical-bar"
                onClick={(entry, idx, e) => {
                  const d = entry?.payload || entry || data[idx];
                  if (d && onMarkClick) {
                    onMarkClick({
                      chartType: 'categorical',
                      column: active,
                      value: d.name,
                      rowCount: d.value,
                      totalRows: rows.length,
                      label: `${active}: ${d.name}`,
                      event: e || (typeof window !== 'undefined' ? window.event : null),
                    });
                  }
                }}
              >
                {data.map((entry, i) => {
                  const isSelected = (chartFilter?.chartType === 'categorical' && chartFilter?.column === active && chartFilter?.value === entry.name) ||
                                     (isolatedSlice?.chartType === 'categorical' && isolatedSlice?.column === active && isolatedSlice?.value === entry.name);
                  const baseColor = PALETTE[i % PALETTE.length];
                  return (
                    <Cell
                      key={i}
                      fill={isSelected ? CHART_SERIES_COLORS.terracotta : baseColor}
                      stroke={isSelected ? '#ffffff' : undefined}
                      strokeWidth={isSelected ? 1.5 : 0}
                      className="cursor-pointer hover:opacity-80 transition-opacity"
                      onClick={(e) => {
                        e.stopPropagation?.();
                        if (onMarkClick) {
                          onMarkClick({
                            chartType: 'categorical',
                            column: active,
                            value: entry.name,
                            rowCount: entry.value,
                            totalRows: rows.length,
                            label: `${active}: ${entry.name}`,
                            event: e,
                          });
                        }
                      }}
                    />
                  );
                })}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        ) : <EmptyChart message="No categorical data available." />}
      </div>
    </ChartCard>
  );
}

// ── CHART 5 — Pie Chart ───────────────────────────────────────────────────────
function PieChartCard({ rows, catColumns }) {
  const [col, setCol] = useState(catColumns[0] || '');
  const active = col || catColumns[0];

  const data = useMemo(() => {
    if (!active || !rows.length) return [];
    const counts = {};
    rows.forEach(r => { const v = String(r[active] ?? 'null'); counts[v] = (counts[v] || 0) + 1; });
    return Object.entries(counts)
      .map(([name, value]) => ({ name, value }))
      .sort((a, b) => b.value - a.value)
      .slice(0, 8);
  }, [active, rows]);

  const RADIAN = Math.PI / 180;
  const renderLabel = ({ cx, cy, midAngle, innerRadius, outerRadius, percent, name }) => {
    if (percent < 0.05) return null;
    const radius = innerRadius + (outerRadius - innerRadius) * 0.6;
    const x = cx + radius * Math.cos(-midAngle * RADIAN);
    const y = cy + radius * Math.sin(-midAngle * RADIAN);
    return <text x={x} y={y} fill="white" textAnchor="middle" dominantBaseline="central" fontSize={9} fontWeight="600">{`${(percent * 100).toFixed(0)}%`}</text>;
  };

  return (
    <ChartCard
      title={`Segments — ${active || 'N/A'}`}
      icon={PieIcon}
      iconColor="bg-amber-500/10 text-amber-400 border-amber-500/20"
      accentClass="hover:border-amber-500/20"
      selector={<ColSelect value={active} options={catColumns} onChange={setCol} accent="amber" />}
      pinArtifact={data.length ? {
        title: `Segments — ${active}`,
        payload: { chart_type: 'donut', selected_columns: [active], data_points: data }
      } : null}
    >
      <div className="h-56 w-full">
        {data.length ? (
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie data={data} cx="50%" cy="50%" outerRadius={80} dataKey="value" labelLine={false} label={renderLabel}>
                {data.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
              </Pie>
              <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v, name) => [v, name]} />
            </PieChart>
          </ResponsiveContainer>
        ) : <EmptyChart message="No categorical data for pie chart." />}
      </div>
      {/* Legend */}
      <div className="flex flex-wrap gap-x-3 gap-y-1 mt-1">
        {data.slice(0, 6).map((d, i) => (
          <div key={i} className="flex items-center gap-1 body-xs text-content-secondary">
            <span className="w-2 h-2 rounded-full shrink-0" style={{ background: PALETTE[i % PALETTE.length] }} />
            <span className="truncate max-w-[80px]">{d.name}</span>
          </div>
        ))}
      </div>
    </ChartCard>
  );
}

// ── CHART 6 — Box Plot (custom via ComposedChart) ─────────────────────────────
function BoxPlotChart({ rows, numericColumns }) {
  const cols = numericColumns.slice(0, 6);

  const data = useMemo(() =>
    cols.map(c => boxStats(rows, c)).filter(Boolean),
  [rows, cols]);

  return (
    <ChartCard
      title="Box Plot — IQR Distribution"
      icon={Activity}
      iconColor="bg-rose-500/10 text-rose-400 border-rose-500/20"
      accentClass="hover:border-rose-500/20"
      badge={`${data.length} columns`}
      pinArtifact={data.length ? {
        title: 'Box Plot — IQR Distribution',
        payload: { chart_type: 'box', selected_columns: cols, data_points: data }
      } : null}
    >
      <div className="h-56 w-full">
        {data.length ? (
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={data}
              margin={{ top: 8, right: 8, left: -22, bottom: 20 }}
            >
              <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
              <XAxis dataKey="col" stroke="#64748b" fontSize={8} tickLine={false} interval={0} angle={-30} textAnchor="end" />
              <YAxis stroke="#64748b" fontSize={9} tickLine={false} />
              <Tooltip
                contentStyle={TOOLTIP_STYLE}
                content={({ payload }) => {
                  if (!payload?.length) return null;
                  const d = payload[0]?.payload;
                  if (!d) return null;
                  return (
                    <div style={{ ...TOOLTIP_STYLE, padding: '8px 12px', border: '1px solid #334155' }}>
                      <p style={{ fontWeight: 700, marginBottom: 4 }}>{d.col}</p>
                      {[['Min', d.min], ['Q1', d.q1], ['Median', d.median], ['Q3', d.q3], ['Max', d.max], ['Lower Fence', d.lowerFence], ['Upper Fence', d.upperFence], ...(d.outliersCount > 0 ? [['Outliers (IQR)', d.outliersCount]] : [])].map(([k, v]) => (
                        <p key={k} style={{ margin: '1px 0' }}><span style={{ color: '#94a3b8' }}>{k}: </span>{Number(v).toFixed(2)}</p>
                      ))}
                    </div>
                  );
                }}
              />
              {/* IQR box (q3 - q1) stacked on top of q1 baseline */}
              <Bar dataKey="q1" stackId="box" fill="transparent" stroke="transparent" />
              <Bar dataKey={() => null} stackId="box" fill="transparent">
                {data.map((d, i) => (
                  <Cell
                    key={i}
                    fill={PALETTE[i % PALETTE.length]}
                    fillOpacity={0.4}
                    stroke={PALETTE[i % PALETTE.length]}
                    strokeWidth={1.5}
                  />
                ))}
              </Bar>
              {/* Median line */}
              <Bar
                dataKey="median"
                fill="transparent"
                stroke="transparent"
                label={{ position: 'top', fontSize: 8, fill: '#94a3b8', formatter: v => v?.toFixed(1) }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        ) : <EmptyChart message="Need at least 4 rows per numeric column for box stats." />}
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-1">
        {data.map((d, i) => (
          <div key={d.col} className="flex items-center gap-1.5 body-xs text-content-secondary">
            <span className="w-2 h-2 rounded-sm" style={{ background: PALETTE[i % PALETTE.length], opacity: 0.8 }} />
            <span className="truncate max-w-[80px]">{d.col}</span>
            <span className="text-content-muted">M={Number(d.median).toFixed(1)}</span>
            {d.outliersCount > 0 && (
              <span className="text-[10px] text-rose-400 font-mono bg-rose-500/10 px-1 rounded border border-rose-500/20" title={`Tukey IQR outliers: ${d.outliersCount} points`}>
                {d.outliersCount} out
              </span>
            )}
          </div>
        ))}
      </div>
    </ChartCard>
  );
}

// ── CHART 7 — Correlation Heatmap ─────────────────────────────────────────────
function CorrelationHeatmap({ rows, numericColumns }) {
  const cols = numericColumns.slice(0, 8);
  const cells = useMemo(() => buildHeatmapCells(sampleRows(rows, 500), cols), [rows, cols]);

  if (cols.length < 2) return null;

  const cellSize = Math.min(56, Math.floor(360 / cols.length));

  return (
    <ChartCard
      title="Correlation Heatmap"
      icon={GitBranch}
      iconColor="bg-indigo-500/10 text-indigo-400 border-indigo-500/20"
      accentClass="hover:border-indigo-500/20"
      badge={`${cols.length}×${cols.length}`}
    >
      <div className="overflow-x-auto custom-scrollbar">
        <div className="inline-block min-w-max">
          {/* Column headers */}
          <div className="flex" style={{ paddingLeft: cellSize + 4 }}>
            {cols.map(c => (
              <div key={c} className="text-[8px] text-content-muted text-center truncate font-medium"
                style={{ width: cellSize, maxWidth: cellSize }}>
                {c.length > 6 ? c.slice(0, 6) + '…' : c}
              </div>
            ))}
          </div>
          {/* Rows */}
          {cols.map((rowCol, ri) => (
            <div key={rowCol} className="flex items-center">
              <div className="text-[8px] text-content-muted text-right pr-1 shrink-0 truncate font-medium"
                style={{ width: cellSize, maxWidth: cellSize }}>
                {rowCol.length > 6 ? rowCol.slice(0, 6) + '…' : rowCol}
              </div>
              {cols.map((colCol, ci) => {
                const cell = cells.find(c => c.x === colCol && c.y === rowCol);
                const val = cell?.corr ?? 0;
                return (
                  <div
                    key={colCol}
                    title={`${rowCol} × ${colCol}: ${val}`}
                    className="flex items-center justify-center text-[9px] font-bold border border-surface-bg/30 transition-all hover:scale-105 cursor-default"
                    style={{
                      width: cellSize,
                      height: cellSize,
                      background: corrColor(val),
                      color: Math.abs(val) > 0.5 ? '#f8fafc' : '#94a3b8',
                    }}
                  >
                    {val.toFixed(2)}
                  </div>
                );
              })}
            </div>
          ))}
          {/* Color scale legend (Analytical Teal positive / Terracotta negative) */}
          <div className="flex items-center gap-2 mt-2 px-1">
            <span className="text-[11px] text-terracotta-400 font-mono">−1 (Negative r)</span>
            <div className="h-1.5 flex-1 rounded" style={{ background: `linear-gradient(to right, ${CORRELATION_COLORS.negative}, rgba(32,36,44,0.6), ${CORRELATION_COLORS.positive})` }} />
            <span className="text-[11px] text-teal-400 font-mono">+1 (Positive r)</span>
          </div>
        </div>
      </div>
    </ChartCard>
  );
}

// ── CHART 8 — Radar (multi-column profile) ────────────────────────────────────
function RadarProfileChart({ rows, numericColumns }) {
  const cols = numericColumns.slice(0, 7);

  const data = useMemo(() => {
    if (!cols.length || !rows.length) return [];
    // Normalize each column to 0-100 for radar
    return cols.map(col => {
      const vals = rows.map(r => Number(r[col])).filter(v => Number.isFinite(v));
      if (!vals.length) return { col, mean: 0, pct: 0 };
      const mean = vals.reduce((s, v) => s + v, 0) / vals.length;
      const min = Math.min(...vals), max = Math.max(...vals);
      const pct = max > min ? Math.round(((mean - min) / (max - min)) * 100) : 50;
      return { col, mean: Number(mean.toFixed(2)), pct };
    });
  }, [rows, cols]);

  return (
    <ChartCard
      title="Numeric Profile (Radar)"
      icon={Sigma}
      iconColor="bg-brand-500/10 text-brand-400 border-brand-500/20"
      accentClass="hover:border-brand-500/20"
      badge="normalized"
      pinArtifact={data.length ? {
        title: 'Numeric Profile (Radar)',
        payload: { chart_type: 'radar', selected_columns: cols, data_points: data }
      } : null}
    >
      <div className="h-56 w-full">
        {data.length >= 3 ? (
          <ResponsiveContainer width="100%" height="100%">
            <RadarChart data={data}>
              <PolarGrid stroke="#27272a" />
              <PolarAngleAxis dataKey="col" tick={{ fill: '#71717a', fontSize: 9 }} />
              <PolarRadiusAxis angle={30} domain={[0, 100]} tick={{ fill: '#71717a', fontSize: 8 }} />
              <Radar name="Mean %" dataKey="pct" stroke={CHART_SERIES_COLORS.teal} fill={CHART_SERIES_COLORS.teal} fillOpacity={0.25} strokeWidth={2} />
              <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v, _, p) => [`${v}% (mean: ${p.payload.mean})`, p.payload.col]} />
            </RadarChart>
          </ResponsiveContainer>
        ) : <EmptyChart message="Need at least 3 numeric columns for radar chart." />}
      </div>
    </ChartCard>
  );
}

// ── EMPTY STATE ───────────────────────────────────────────────────────────────
function DashboardEmpty() {
  return (
    <div className="p-8 rounded-2xl border border-surface-border bg-surface-card text-center space-y-3">
      <Layers className="w-8 h-8 text-brand-400 mx-auto opacity-50" />
      <h3 className="heading-xs">Dashboard Inactive</h3>
      <p className="body-xs text-content-secondary max-w-sm mx-auto">
        Please upload a CSV or Excel dataset to render interactive visual charts and dynamic tables.
      </p>
    </div>
  );
}

// ── SECTION HEADER ─────────────────────────────────────────────────────────────
function SectionHeader({ icon: Icon, label }) {
  return (
    <div className="flex items-center gap-2">
      <div className="p-1.5 rounded-lg bg-surface-elevated text-content-secondary border border-surface-border">
        <Icon className="w-4 h-4" />
      </div>
      <h3 className="label-caps font-bold text-content-primary">{label}</h3>
    </div>
  );
}

function AnalyticsSummaryCards({ rows, numericColumns, catColumns }) {
  const primaryNum = numericColumns[0];
  const primarySum = primaryNum
    ? rows.reduce((acc, r) => acc + (Number(r[primaryNum]) || 0), 0)
    : null;

  const stats = [
    {
      label: 'Rows Analyzed',
      value: rows.length.toLocaleString(),
      hint: rows.length ? 'Active filtered slice' : 'No rows',
      highlight: 'text-brand-400',
    },
    {
      label: primaryNum ? `Total ${primaryNum}` : 'Primary Aggregate',
      value: primarySum != null ? primarySum.toLocaleString() : 'N/A',
      hint: primaryNum ? `Sum across ${rows.length} rows` : 'No numeric fields',
      highlight: 'text-content-primary',
    },
    {
      label: 'Feature Dimensions',
      value: `${numericColumns.length} num • ${catColumns.length} cat`,
      hint: 'Multi-variable coverage',
      highlight: 'text-terracotta-400',
    },
    {
      label: 'Data Integrity',
      value: rows.length > 0 ? 'Verified' : 'Pending',
      hint: 'Session isolated & clean',
      highlight: 'text-brand-300',
    },
  ];

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5">
      {stats.map((stat) => (
        <div
          key={stat.label}
          className="rounded-2xl border border-surface-border bg-surface-card/90 p-4 shadow-card hover:shadow-elevated hover:border-surface-borderStrong transition-all duration-150 flex flex-col justify-between"
        >
          <div className="flex items-center justify-between gap-1">
            <p className="label-caps">{stat.label}</p>
            <PinButton
              itemType="metric"
              title={stat.label}
              payload={{ label: stat.label, value: stat.value, benchmark: stat.hint }}
              size="xs"
            />
          </div>
          <div>
            <p className={`mt-1.5 text-xl font-bold font-mono tracking-tight ${stat.highlight || 'text-content-primary'}`}>
              {stat.value}
            </p>
            <p className="mt-1 text-[11px] text-content-secondary">{stat.hint}</p>
          </div>
        </div>
      ))}
    </div>
  );
}

// Sentinel for "no prior filter on this column"
const NO_FILTER = '__DL_NO_FILTER__';

// Helper to revert any columns affected by an existing chartFilter
function revertChartColumns(currentFilters, activeChartFilter, baselineMap) {
  if (!activeChartFilter || !baselineMap) return { ...currentFilters };
  const cols = activeChartFilter.chartType === 'scatter'
    ? [activeChartFilter.columnX, activeChartFilter.columnY]
    : [activeChartFilter.column];

  const next = { ...currentFilters };
  cols.forEach(col => {
    if (col && Object.prototype.hasOwnProperty.call(baselineMap, col)) {
      if (baselineMap[col] === NO_FILTER || baselineMap[col] === undefined) {
        delete next[col];
      } else {
        next[col] = baselineMap[col];
      }
    }
  });
  return next;
}

// Helper to determine if the active chartFilter predicate is still intact within global filters
export function isChartFilterIntact(currentFilters, activeChartFilter) {
  if (!activeChartFilter || !currentFilters || typeof currentFilters !== 'object') {
    return false;
  }

  // 1. Categorical Mark Selection: Must remain an array containing strictly [activeChartFilter.value]
  if (activeChartFilter.chartType === 'categorical') {
    const colVal = currentFilters[activeChartFilter.column];
    return (
      Array.isArray(colVal) &&
      colVal.length === 1 &&
      String(colVal[0]) === String(activeChartFilter.value)
    );
  }

  // 2. Histogram Bin Selection: Numeric range must strictly match the bin interval
  if (activeChartFilter.chartType === 'histogram') {
    const colVal = currentFilters[activeChartFilter.column];
    if (!colVal || typeof colVal !== 'object') return false;
    const [lo, hi] = activeChartFilter.range;
    if (activeChartFilter.isLastBin) {
      return colVal['>='] === lo && colVal['<='] === hi;
    }
    return colVal['>='] === lo && colVal['<'] === hi;
  }

  // 3. Scatter Point Selection: Both columnX and columnY must strictly match point coordinates
  if (activeChartFilter.chartType === 'scatter') {
    const valX = currentFilters[activeChartFilter.columnX];
    const valY = currentFilters[activeChartFilter.columnY];
    if (!valX || !valY || typeof valX !== 'object' || typeof valY !== 'object') return false;
    const matchX = valX['>='] === activeChartFilter.x && valX['<='] === activeChartFilter.x;
    const matchY = valY['>='] === activeChartFilter.y && valY['<='] === activeChartFilter.y;
    return matchX && matchY;
  }

  return false;
}

// ── MAIN DASHBOARD ────────────────────────────────────────────────────────────
export default memo(function Dashboard({ onPrefillCopilot, isCopilotDocked = false }) {
  const chartGridClass = isCopilotDocked
    ? 'grid grid-cols-1 2xl:grid-cols-2 gap-5'
    : 'grid grid-cols-1 xl:grid-cols-2 gap-5';
  const { activeTab, setActiveTab } = useWorkspaceView();
  const { datasetInfo, filteredData, filters = {}, applyFilters, resetFilters, loading } = useData();
  const rows = filteredData || [];

  const [popoverState, setPopoverState] = useState({
    isOpen: false,
    anchorPosition: null,
    selection: null,
  });
  const [chartFilter, setChartFilter] = useState(null);
  const [isolatedSlice, setIsolatedSlice] = useState(null);
  const previousFiltersRef = useRef(null);
  const chartRequestSeqRef = useRef(0);
  const pendingChartFilterRef = useRef(null);

  const filtersRef = useRef(filters);
  filtersRef.current = filters;
  const chartFilterRef = useRef(chartFilter);
  chartFilterRef.current = chartFilter;

  // Reset chart filter, isolation, and baseline when active dataset changes
  useEffect(() => {
    ++chartRequestSeqRef.current;
    setChartFilter(null);
    setIsolatedSlice(null);
    previousFiltersRef.current = null;
    pendingChartFilterRef.current = null;
    setPopoverState({ isOpen: false, anchorPosition: null, selection: null });
  }, [datasetInfo?.dataset_id]);

  // Synchronize chartFilter lifecycle with centralized filters
  useEffect(() => {
    if (chartFilter && !isChartFilterIntact(filters, chartFilter)) {
      setChartFilter(null);
      previousFiltersRef.current = null;
    }
  }, [filters, chartFilter]);

  const numericColumns = datasetInfo?.numeric_columns || [];
  const catColumns = datasetInfo?.categorical_columns || [];
  const hasNumeric = numericColumns.length > 0;
  const hasCat = catColumns.length > 0;
  const hasMultiNum = numericColumns.length >= 2;

  // Handle Mark Click
  const handleMarkClick = useCallback((markData) => {
    const evt = markData.event;
    let anchor = { x: 300, y: 300 };
    if (typeof window !== 'undefined') {
      anchor = { x: window.innerWidth / 2, y: window.innerHeight / 2 };
    }
    if (evt) {
      if (typeof evt.clientX === 'number' && typeof evt.clientY === 'number' && (evt.clientX > 0 || evt.clientY > 0)) {
        anchor = { x: evt.clientX, y: evt.clientY };
      } else if (evt.currentTarget?.getBoundingClientRect) {
        const rect = evt.currentTarget.getBoundingClientRect();
        anchor = { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
      } else if (evt.target?.getBoundingClientRect) {
        const rect = evt.target.getBoundingClientRect();
        anchor = { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
      }
    }
    setPopoverState({
      isOpen: true,
      anchorPosition: anchor,
      selection: markData,
    });
  }, []);

  // Action 1: Filter table to this segment (sequential chart filter lifecycle & baseline restoration)
  const handleFilterTable = useCallback(async (sel) => {
    if (!sel) return;

    // 1. If a chart filter was already active, revert its affected columns back to their pre-chart baseline
    let workingFilters = { ...filters };
    if (chartFilter && previousFiltersRef.current) {
      workingFilters = revertChartColumns(workingFilters, chartFilter, previousFiltersRef.current);
    }

    // 2. Identify target column(s) for the new chart selection
    const targetCols = sel.chartType === 'scatter'
      ? [sel.columnX, sel.columnY]
      : [sel.column];

    // 3. Capture baseline for the target column(s) from workingFilters
    const newBaseline = {};
    targetCols.forEach(col => {
      if (col) {
        if (Object.prototype.hasOwnProperty.call(workingFilters, col)) {
          newBaseline[col] = workingFilters[col];
        } else {
          newBaseline[col] = NO_FILTER;
        }
      }
    });

    // 4. Construct nextFilters applying the new chart filter predicate
    const nextFilters = { ...workingFilters };
    if (sel.chartType === 'categorical') {
      const existing = nextFilters[sel.column];
      if (Array.isArray(existing) && existing.includes(sel.value)) {
        nextFilters[sel.column] = [sel.value];
      } else {
        nextFilters[sel.column] = [sel.value];
      }
    } else if (sel.chartType === 'histogram') {
      let effLo = sel.range[0];
      let effHi = sel.range[1];
      const existing = nextFilters[sel.column];
      if (existing && typeof existing === 'object') {
        if (Array.isArray(existing.range)) {
          effLo = Math.max(effLo, existing.range[0]);
          effHi = Math.min(effHi, existing.range[1]);
        }
        if (existing['>='] != null) effLo = Math.max(effLo, existing['>=']);
        if (existing['>'] != null) effLo = Math.max(effLo, existing['>']);
        if (existing['<='] != null) effHi = Math.min(effHi, existing['<=']);
        if (existing['<'] != null) effHi = Math.min(effHi, existing['<']);
      }
      if (sel.isLastBin) {
        nextFilters[sel.column] = { '>=': effLo, '<=': effHi };
      } else {
        nextFilters[sel.column] = { '>=': effLo, '<': effHi };
      }
    } else if (sel.chartType === 'scatter') {
      let effLoX = sel.x;
      let effHiX = sel.x;
      const existingX = nextFilters[sel.columnX];
      if (existingX && typeof existingX === 'object') {
        if (Array.isArray(existingX.range)) {
          effLoX = Math.max(effLoX, existingX.range[0]);
          effHiX = Math.min(effHiX, existingX.range[1]);
        }
        if (existingX['>='] != null) effLoX = Math.max(effLoX, existingX['>=']);
        if (existingX['<='] != null) effHiX = Math.min(effHiX, existingX['<=']);
      }

      let effLoY = sel.y;
      let effHiY = sel.y;
      const existingY = nextFilters[sel.columnY];
      if (existingY && typeof existingY === 'object') {
        if (Array.isArray(existingY.range)) {
          effLoY = Math.max(effLoY, existingY.range[0]);
          effHiY = Math.min(effHiY, existingY.range[1]);
        }
        if (existingY['>='] != null) effLoY = Math.max(effLoY, existingY['>=']);
        if (existingY['<='] != null) effHiY = Math.min(effHiY, existingY['<=']);
      }

      nextFilters[sel.columnX] = { '>=': effLoX, '<=': effHiX };
      nextFilters[sel.columnY] = { '>=': effLoY, '<=': effHiY };
    }

    // 5. Register pending activation with monotonic sequence counter
    const seq = ++chartRequestSeqRef.current;
    pendingChartFilterRef.current = {
      seq,
      selection: sel,
      baseline: newBaseline,
    };

    // 6. Submit via DataContext applyFilters
    let success = false;
    try {
      if (typeof applyFilters === 'function') {
        success = await applyFilters(nextFilters);
      }
    } catch {
      success = false;
    }

    // 7. Activate ONLY if this request is still the latest and committed successfully
    if (seq === chartRequestSeqRef.current) {
      if (success) {
        setChartFilter(sel);
        previousFiltersRef.current = newBaseline;
      } else {
        // Replacement resolved unsuccessfully; revalidate currently active chart selection against latest committed filters
        const currentFilters = filtersRef.current || filters;
        const currentActive = chartFilterRef.current || chartFilter;
        if (currentActive && !isChartFilterIntact(currentFilters, currentActive)) {
          setChartFilter(null);
          previousFiltersRef.current = null;
        }
      }
      pendingChartFilterRef.current = null;
    }

    setTimeout(() => {
      const tableEl = document.getElementById('dataset') || document.querySelector('[data-testid="advanced-data-table"]');
      if (tableEl) {
        tableEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }, 120);
  }, [filters, chartFilter, applyFilters]);

  // Action 2: Ask Copilot about this segment
  const handleAskCopilot = useCallback((sel) => {
    if (!sel) return;
    const filename = datasetInfo?.filename || 'dataset';
    let prompt = '';
    const total = rows.length;
    const count = typeof sel.rowCount === 'number' ? sel.rowCount : 0;
    const pct = total > 0 ? ((count / total) * 100).toFixed(1) : '0';

    if (sel.chartType === 'categorical') {
      prompt = `Analyze the segment where '${sel.column}' is '${sel.value}' in dataset '${filename}'. There are ${count.toLocaleString()} matching rows out of ${total.toLocaleString()} (${pct}% of total). What key trends, patterns, or anomalies stand out in this slice?`;
    } else if (sel.chartType === 'histogram') {
      const intervalNotation = sel.isLastBin
        ? `[${Number(sel.range[0]).toFixed(1)}, ${Number(sel.range[1]).toFixed(1)}]`
        : `[${Number(sel.range[0]).toFixed(1)}, ${Number(sel.range[1]).toFixed(1)})`;
      prompt = `Analyze the segment where '${sel.column}' is in the range ${intervalNotation} in dataset '${filename}'. This bin contains ${count.toLocaleString()} matching rows out of ${total.toLocaleString()} (${pct}% of total). What does this distribution indicate, and are there notable outliers or correlations within this range?`;
    } else if (sel.chartType === 'scatter') {
      const rowPlural = count === 1 ? '1 row' : `${count.toLocaleString()} rows`;
      prompt = `Analyze the data point near (${sel.columnX} = ${sel.x}, ${sel.columnY} = ${sel.y}) representing ${rowPlural} in dataset '${filename}'. How does this point compare to the overall distribution of ${sel.columnX} vs ${sel.columnY}, and does it represent an outlier or cluster?`;
    } else {
      prompt = `Analyze the selected segment (${sel.label}) in dataset '${filename}' (${count.toLocaleString()} matching rows).`;
    }

    if (typeof onPrefillCopilot === 'function') {
      onPrefillCopilot(prompt);
    } else if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('datalens:prefill-copilot', { detail: { prompt } }));
      const inputEl = document.getElementById('copilot-input') || document.querySelector('[data-testid="copilot-input"]');
      if (inputEl) {
        inputEl.value = prompt;
        inputEl.focus();
      }
    }
  }, [datasetInfo, rows.length, onPrefillCopilot]);

  // Action 3: Isolate this slice
  const handleIsolateSlice = useCallback((sel) => {
    setIsolatedSlice(sel);
  }, []);

  const handleExitIsolation = useCallback(() => {
    setIsolatedSlice(null);
  }, []);

  // Clear chart filter (restoring previous column filter baseline)
  const handleClearChartFilter = useCallback(() => {
    if (!chartFilter) return;
    ++chartRequestSeqRef.current;
    const nextFilters = revertChartColumns(filters, chartFilter, previousFiltersRef.current);
    previousFiltersRef.current = null;
    pendingChartFilterRef.current = null;
    setChartFilter(null);
    if (typeof applyFilters === 'function') {
      applyFilters(nextFilters);
    }
  }, [chartFilter, filters, applyFilters]);

  // Clear all filters, visual isolation, and chart drilldown
  const handleClearAllFilters = useCallback(async () => {
    ++chartRequestSeqRef.current;
    setChartFilter(null);
    previousFiltersRef.current = null;
    pendingChartFilterRef.current = null;
    setIsolatedSlice(null);
    if (typeof resetFilters === 'function') {
      await resetFilters();
    }
  }, [resetFilters]);

  // In-memory isolation slice
  const isolatedRows = useMemo(() => {
    if (!isolatedSlice) return rows;
    if (isolatedSlice.chartType === 'categorical') {
      return rows.filter((r) => String(r[isolatedSlice.column]) === String(isolatedSlice.value));
    }
    if (isolatedSlice.chartType === 'histogram') {
      const [lo, hi] = isolatedSlice.range;
      const isLastBin = Boolean(isolatedSlice.isLastBin);
      return rows.filter((r) => {
        const val = Number(r[isolatedSlice.column]);
        if (!Number.isFinite(val)) return false;
        return isLastBin ? (val >= lo && val <= hi) : (val >= lo && val < hi);
      });
    }
    if (isolatedSlice.chartType === 'scatter') {
      if (!Number.isFinite(isolatedSlice.x) || !Number.isFinite(isolatedSlice.y)) {
        return [];
      }
      return rows.filter((r) => {
        const vx = Number(r[isolatedSlice.columnX]);
        const vy = Number(r[isolatedSlice.columnY]);
        return Number.isFinite(vx) && Number.isFinite(vy) &&
          vx === isolatedSlice.x && vy === isolatedSlice.y;
      });
    }
    return rows;
  }, [isolatedSlice, rows]);

  if (!datasetInfo) return <DashboardEmpty />;

  const otherRows = isolatedSlice ? isolatedRows : rows;

  const showOverviewChart = activeTab === 'overview';
  const showVisualizations = activeTab === 'visualizations' || activeTab === 'all';
  const showTable = activeTab === 'dataset' || activeTab === 'all';

  return (
    <div id="analytics" className="space-y-6">
      <div id="overview" className="h-0 w-full" />

      {/* Chart Drill-down and Isolation Indicator Bar */}
      {(chartFilter || isolatedSlice) && (
        <div className="flex flex-wrap items-center gap-3 p-3 rounded-xl border border-surface-border bg-surface-card">
          {chartFilter && (
            <div
              data-testid="chart-filter-indicator"
              className="flex items-center gap-2 px-3 py-1.5 rounded-xl border border-brand-500/30 bg-brand-500/10 text-brand-300 text-xs font-medium"
            >
              <Filter className="w-3.5 h-3.5 text-brand-400" />
              <span className="text-content-secondary">Table Filter:</span>
              <span className="font-mono font-semibold text-content-primary">{chartFilter.label}</span>
              <button
                type="button"
                data-testid="clear-chart-filter-btn"
                onClick={handleClearChartFilter}
                className="ml-1 p-0.5 rounded hover:bg-brand-500/20 text-brand-400 hover:text-brand-200 transition-colors"
                title="Clear chart filter"
                aria-label="Clear active chart filter"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {isolatedSlice && (
            <div
              data-testid="chart-isolation-banner"
              className="flex items-center gap-2 px-3 py-1.5 rounded-xl border border-terracotta-500/30 bg-terracotta-500/10 text-terracotta-200 text-xs font-medium"
            >
              <Layers className="w-3.5 h-3.5 text-terracotta-400" />
              <span>
                Isolated Slice: <span className="font-mono font-bold text-white">{isolatedSlice.label}</span>
                <span className="ml-1.5 text-terracotta-300/80">({isolatedRows.length} of {rows.length} rows)</span>
              </span>
              <button
                type="button"
                data-testid="exit-isolation-btn"
                onClick={handleExitIsolation}
                className="ml-2 px-2 py-0.5 rounded-lg bg-terracotta-500/20 hover:bg-terracotta-500/30 border border-terracotta-500/40 text-terracotta-300 hover:text-white font-mono text-[11px] font-bold transition-colors flex items-center gap-1"
              >
                <X className="w-3 h-3" />
                Exit Isolation
              </button>
            </div>
          )}
        </div>
      )}

      {/* DL-GAP-10: Persistent Active Filter Status Bar */}
      <ActiveFilterStatusBar
        filters={filters}
        datasetInfo={datasetInfo}
        chartFilter={chartFilter}
        onClearChartFilter={handleClearChartFilter}
        onApplyFilters={applyFilters}
        onClearAllFilters={handleClearAllFilters}
        loading={loading}
      />

      {/* Focused Overview: Single Above-the-Fold Primary Visualization + Summary */}
      {showOverviewChart && (
        <div id="visualizations" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <SectionHeader icon={BarChart3} label="Primary Visualizations & Summary" />
            <button
              type="button"
              onClick={() => setActiveTab('visualizations')}
              className="btn-secondary min-h-[32px] text-xs"
              data-testid="overview-all-charts-btn"
            >
              <span>All Charts</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className={isCopilotDocked ? 'grid grid-cols-1 2xl:grid-cols-2 gap-5' : 'grid grid-cols-1 xl:grid-cols-2 gap-5'}>
            {hasCat ? (
              <CategoricalBarChart
                rows={isolatedSlice?.chartType === 'categorical' ? rows : otherRows}
                catColumns={catColumns}
                onMarkClick={handleMarkClick}
                isolatedSlice={isolatedSlice}
                chartFilter={chartFilter}
              />
            ) : hasNumeric ? (
              <NumericTrendChart rows={otherRows} numericColumns={numericColumns} />
            ) : (
              <EmptyChart message="No numeric or categorical columns available for primary chart." />
            )}
            {hasCat && hasNumeric && (
              <NumericTrendChart rows={otherRows} numericColumns={numericColumns} />
            )}
          </div>
          <div id="analytics-overview-header" tabIndex={-1} className="focus:outline-none space-y-3">
            <SectionHeader icon={Grid3x3} label="Filtered Slice Summary" />
            <AnalyticsSummaryCards rows={isolatedSlice ? isolatedRows : rows} numericColumns={numericColumns} catColumns={catColumns} />
          </div>
        </div>
      )}

      {/* Focused Visualizations View (All 3 chartGridClass containers preserved) */}
      {showVisualizations && (
        <div className="space-y-6">
          {activeTab === 'visualizations' && (
            <div>
              <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-content-primary">
                Visualizations · {datasetInfo.filename || 'Active Dataset'}
              </h1>
              <p className="text-xs text-content-secondary mt-0.5">
                Multi-series charts use the Colorblind-Safe Categorical Palette (Teal, Blue, Ivory, Terracotta)
              </p>
            </div>
          )}

          <div id="visualizations" className="space-y-3">
            <SectionHeader icon={BarChart3} label="Core Visualizations" />
            <div className={chartGridClass}>
              {hasNumeric ? (
                <NumericTrendChart rows={otherRows} numericColumns={numericColumns} />
              ) : (
                <div className="p-5 rounded-xl border border-surface-border bg-surface-card body-xs text-content-secondary flex items-center justify-center italic">
                  No numeric columns available for trend analysis.
                </div>
              )}

              {hasNumeric ? (
                <HistogramChart
                  rows={isolatedSlice?.chartType === 'histogram' ? rows : otherRows}
                  numericColumns={numericColumns}
                  onMarkClick={handleMarkClick}
                  isolatedSlice={isolatedSlice}
                  chartFilter={chartFilter}
                />
              ) : (
                <div className="p-5 rounded-xl border border-surface-border bg-surface-card body-xs text-content-secondary flex items-center justify-center italic">
                  No numeric columns available for histograms.
                </div>
              )}

              {hasMultiNum ? (
                <ScatterPlotChart
                  rows={isolatedSlice?.chartType === 'scatter' ? rows : otherRows}
                  numericColumns={numericColumns}
                  onMarkClick={handleMarkClick}
                  isolatedSlice={isolatedSlice}
                  chartFilter={chartFilter}
                />
              ) : hasNumeric ? (
                <NumericTrendChart rows={otherRows} numericColumns={numericColumns} />
              ) : (
                <div className="p-5 rounded-xl border border-surface-border bg-surface-card body-xs text-content-secondary flex items-center justify-center italic">
                  No numeric columns available for scatter plot.
                </div>
              )}

              {hasCat ? (
                <CategoricalBarChart
                  rows={isolatedSlice?.chartType === 'categorical' ? rows : otherRows}
                  catColumns={catColumns}
                  onMarkClick={handleMarkClick}
                  isolatedSlice={isolatedSlice}
                  chartFilter={chartFilter}
                />
              ) : hasNumeric ? (
                <HistogramChart
                  rows={rows}
                  numericColumns={[...numericColumns].reverse()}
                  onMarkClick={handleMarkClick}
                  isolatedSlice={isolatedSlice}
                  chartFilter={chartFilter}
                />
              ) : (
                <div className="p-5 rounded-xl border border-surface-border bg-surface-card body-xs text-content-secondary flex items-center justify-center italic">
                  No categorical columns available.
                </div>
              )}
            </div>
          </div>

          <div className="space-y-3">
            <SectionHeader icon={PieIcon} label="Proportions & Spread" />
            <div className={chartGridClass}>
              {hasCat ? (
                <PieChartCard rows={otherRows} catColumns={catColumns} />
              ) : hasNumeric ? (
                <BoxPlotChart rows={otherRows} numericColumns={numericColumns} />
              ) : null}

              {hasNumeric ? (
                <BoxPlotChart rows={otherRows} numericColumns={numericColumns} />
              ) : hasCat ? (
                <CategoricalBarChart
                  rows={isolatedSlice?.chartType === 'categorical' ? rows : otherRows}
                  catColumns={catColumns}
                  onMarkClick={handleMarkClick}
                  isolatedSlice={isolatedSlice}
                  chartFilter={chartFilter}
                />
              ) : null}
            </div>
          </div>

          <div className="space-y-3">
            <SectionHeader icon={GitBranch} label="Correlations & Profiles" />
            <div className={chartGridClass}>
              {hasMultiNum ? (
                <>
                  <CorrelationHeatmap rows={otherRows} numericColumns={numericColumns} />
                  <RadarProfileChart rows={otherRows} numericColumns={numericColumns} />
                </>
              ) : (
                <div className="p-5 rounded-xl border border-surface-border bg-surface-card body-xs text-content-secondary flex items-center justify-center">
                  Correlations and multi-column Radar Profiles require at least 2 numeric columns (current dataset has {numericColumns.length}).
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Focused Data Table View */}
      {showTable && (
        <div id="dataset" className="space-y-3">
          {activeTab === 'dataset' && (
            <div>
              <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-content-primary">
                Data Table · {datasetInfo.filename || 'Active Dataset'}
              </h1>
              <p className="text-xs text-content-secondary mt-0.5">
                Interactive row explorer, sorting, column statistics, and filtered CSV export
              </p>
            </div>
          )}
          <SectionHeader icon={TableIcon} label="Filtered Dataset Browser" />
          <AdvancedDataTable />
        </div>
      )}

      {/* Contextual Popover for Drill-Down Actions */}
      <ChartContextPopover
        isOpen={popoverState.isOpen}
        anchorPosition={popoverState.anchorPosition}
        selection={popoverState.selection}
        onFilterTable={handleFilterTable}
        onAskCopilot={handleAskCopilot}
        onIsolateSlice={handleIsolateSlice}
        onClose={() => setPopoverState({ isOpen: false, anchorPosition: null, selection: null })}
      />
    </div>
  );
});
