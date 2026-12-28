import React, { useMemo } from 'react';
import ReactMarkdown from 'react-markdown';
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  ScatterChart,
  Scatter,
  RadarChart,
  Radar,
  PolarGrid,
  PolarAngleAxis,
  PolarRadiusAxis,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from 'recharts';
import {
  TrendingUp,
  BarChart3,
  PieChart as PieIcon,
  ScatterChart as ScatterIcon,
  Sparkles,
  Activity,
  AlertTriangle,
  Lightbulb,
  FileText,
  Sigma,
  GitBranch,
} from 'lucide-react';

const PALETTE = ['#d4f237', '#e06d53', '#f5f4ef', '#f59e0b', '#14b8a6', '#a1a1aa'];

const TOOLTIP_STYLE = {
  backgroundColor: '#181a1f',
  borderColor: 'rgba(255, 255, 255, 0.12)',
  borderRadius: '0.75rem',
  fontSize: '11px',
  color: '#f5f4ef',
  boxShadow: '0 8px 24px rgba(0, 0, 0, 0.7)',
  padding: '6px 10px',
};

export default function ArtifactRenderer({ itemType, payload }) {
  if (!payload || typeof payload !== 'object') {
    return <div className="text-content-muted text-xs italic py-4">No payload available.</div>;
  }

  switch (itemType) {
    case 'chart':
      return <ChartArtifactRenderer payload={payload} />;
    case 'insight':
      return <InsightArtifactRenderer payload={payload} />;
    case 'metric':
      return <MetricArtifactRenderer payload={payload} />;
    case 'text':
      return <TextArtifactRenderer payload={payload} />;
    default:
      return (
        <div className="text-xs text-content-secondary p-3 bg-surface-elevated rounded-xl">
          Unsupported artifact type: {itemType}
        </div>
      );
  }
}

// ---------------------------------------------------------------------------
// 1. Chart Artifact Renderer
// ---------------------------------------------------------------------------
function ChartArtifactRenderer({ payload }) {
  const chartType = (payload.chart_type || '').toLowerCase();
  const dataPoints = Array.isArray(payload.data_points) ? payload.data_points : [];
  const selectedColumns = Array.isArray(payload.selected_columns) ? payload.selected_columns : [];

  if (!dataPoints.length && chartType !== 'heatmap' && chartType !== 'box') {
    return (
      <div className="h-44 flex items-center justify-center text-xs text-content-muted italic">
        No chart data points recorded in snapshot.
      </div>
    );
  }

  // A. Trend / Line / Area Chart
  if (chartType === 'trend' || chartType === 'line' || chartType === 'area') {
    return (
      <div className="h-48 sm:h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={dataPoints} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
            <defs>
              <linearGradient id="pinAreaGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#d4f237" stopOpacity={0.35} />
                <stop offset="95%" stopColor="#d4f237" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="#27272a" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="i" tick={{ fill: '#71717a', fontSize: 9 }} tickLine={false} />
            <YAxis tick={{ fill: '#71717a', fontSize: 9 }} tickLine={false} />
            <Tooltip contentStyle={TOOLTIP_STYLE} />
            <Area type="monotone" dataKey="v" stroke="#d4f237" strokeWidth={2} fill="url(#pinAreaGrad)" dot={false} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    );
  }

  // B. Histogram / Bar Chart
  if (chartType === 'histogram' || chartType === 'bar') {
    const isHist = chartType === 'histogram';
    const xKey = isHist ? 'bin' : 'name';
    const yKey = isHist ? 'count' : 'count';

    return (
      <div className="h-48 sm:h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={dataPoints} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
            <CartesianGrid stroke="#27272a" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey={xKey} tick={{ fill: '#71717a', fontSize: 9 }} tickLine={false} />
            <YAxis tick={{ fill: '#71717a', fontSize: 9 }} tickLine={false} />
            <Tooltip contentStyle={TOOLTIP_STYLE} />
            <Bar dataKey={yKey} fill="#d4f237" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    );
  }

  // C. Donut / Pie Chart
  if (chartType === 'donut' || chartType === 'pie') {
    return (
      <div className="h-48 sm:h-56 w-full flex items-center justify-center">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={dataPoints}
              dataKey="value"
              nameKey="name"
              cx="50%"
              cy="50%"
              innerRadius={chartType === 'donut' ? 45 : 0}
              outerRadius={75}
              paddingAngle={2}
            >
              {dataPoints.map((entry, index) => (
                <Cell key={`cell-${index}`} fill={PALETTE[index % PALETTE.length]} />
              ))}
            </Pie>
            <Tooltip contentStyle={TOOLTIP_STYLE} />
          </PieChart>
        </ResponsiveContainer>
      </div>
    );
  }

  // D. Scatter Plot
  if (chartType === 'scatter') {
    return (
      <div className="h-48 sm:h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
            <CartesianGrid stroke="#27272a" strokeDasharray="3 3" />
            <XAxis dataKey="x" tick={{ fill: '#71717a', fontSize: 9 }} tickLine={false} name={selectedColumns[0] || 'X'} />
            <YAxis dataKey="y" tick={{ fill: '#71717a', fontSize: 9 }} tickLine={false} name={selectedColumns[1] || 'Y'} />
            <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ strokeDasharray: '3 3' }} />
            <Scatter name="Points" data={dataPoints} fill="#d4f237" opacity={0.7} />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    );
  }

  // E. Radar Profile
  if (chartType === 'radar') {
    return (
      <div className="h-48 sm:h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <RadarChart data={dataPoints}>
            <PolarGrid stroke="#27272a" />
            <PolarAngleAxis dataKey="col" tick={{ fill: '#71717a', fontSize: 9 }} />
            <PolarRadiusAxis angle={30} domain={[0, 100]} tick={{ fill: '#71717a', fontSize: 8 }} />
            <Radar name="Mean %" dataKey="pct" stroke="#d4f237" fill="#d4f237" fillOpacity={0.25} strokeWidth={2} />
            <Tooltip contentStyle={TOOLTIP_STYLE} />
          </RadarChart>
        </ResponsiveContainer>
      </div>
    );
  }

  // F. Heatmap fallback
  if (chartType === 'heatmap') {
    return (
      <div className="p-3 bg-surface-elevated/50 rounded-xl space-y-2 text-xs">
        <div className="flex items-center gap-2 text-brand-400 font-semibold">
          <GitBranch className="w-3.5 h-3.5" />
          <span>Correlation Matrix Snapshot</span>
        </div>
        <p className="text-content-secondary">
          Analyzed columns: {selectedColumns.join(', ') || 'Numeric features'}
        </p>
        <div className="flex flex-wrap gap-1.5 pt-1">
          {dataPoints.slice(0, 12).map((pt, i) => (
            <span key={i} className="px-2 py-0.5 rounded bg-surface-card border border-surface-border text-[10px] font-mono">
              {pt.x} × {pt.y}: <strong className="text-brand-400">{Number(pt.corr).toFixed(2)}</strong>
            </span>
          ))}
        </div>
      </div>
    );
  }

  // Fallback generic data representation
  return (
    <div className="p-3 bg-surface-elevated rounded-xl space-y-1 text-xs">
      <span className="font-semibold text-content-primary">Chart snapshot ({chartType})</span>
      <p className="text-content-muted">{dataPoints.length} data points recorded.</p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 2. Insight Artifact Renderer
// ---------------------------------------------------------------------------
function InsightArtifactRenderer({ payload }) {
  const insightType = (payload.insight_type || 'general').toLowerCase();
  const summary = payload.summary || '';
  const details = payload.details;
  const score = payload.score;

  const getInsightMeta = () => {
    switch (insightType) {
      case 'health_score':
        return {
          icon: Activity,
          badge: 'Data Health',
          color: 'text-brand-400 bg-brand-500/10 border-brand-500/20',
        };
      case 'correlation':
        return {
          icon: TrendingUp,
          badge: 'Correlation',
          color: 'text-emerald-400 bg-emerald-500/10 border-emerald-500/20',
        };
      case 'outlier':
        return {
          icon: AlertTriangle,
          badge: 'Outlier Anomaly',
          color: 'text-amber-400 bg-amber-500/10 border-amber-500/20',
        };
      case 'distribution':
        return {
          icon: Sigma,
          badge: 'Distribution',
          color: 'text-cyan-400 bg-cyan-500/10 border-cyan-500/20',
        };
      case 'question':
        return {
          icon: Lightbulb,
          badge: 'Exploration',
          color: 'text-terracotta-400 bg-terracotta-500/10 border-terracotta-500/20',
        };
      default:
        return {
          icon: Sparkles,
          badge: 'AI Insight',
          color: 'text-brand-400 bg-brand-500/10 border-brand-500/20',
        };
    }
  };

  const meta = getInsightMeta();
  const Icon = meta.icon;

  return (
    <div className="rounded-xl border border-surface-border bg-surface-card p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className={`p-1.5 rounded-lg border ${meta.color}`}>
            <Icon className="w-3.5 h-3.5" />
          </div>
          <span className="text-[11px] font-mono font-bold uppercase tracking-wider text-content-secondary">
            {meta.badge}
          </span>
        </div>
        {score !== undefined && score !== null && (
          <span className="px-2 py-0.5 rounded-full text-xs font-bold font-mono bg-brand-400 text-[#111215]">
            {score}/100
          </span>
        )}
      </div>

      <p className="text-xs leading-relaxed text-content-primary font-medium">{summary}</p>

      {details && typeof details === 'object' && Object.keys(details).length > 0 && (
        <div className="pt-2 border-t border-surface-border/60 grid grid-cols-2 gap-2 text-[11px]">
          {Object.entries(details).slice(0, 6).map(([k, v]) => (
            <div key={k} className="p-1.5 rounded bg-surface-elevated/70">
              <span className="text-content-muted block capitalize">{k.replace(/_/g, ' ')}:</span>
              <span className="font-mono text-content-primary font-semibold truncate block">
                {typeof v === 'object' ? JSON.stringify(v) : String(v)}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 3. Metric Artifact Renderer
// ---------------------------------------------------------------------------
function MetricArtifactRenderer({ payload }) {
  const label = payload.label || 'Metric';
  const val = payload.value !== undefined ? payload.value : '—';
  const unit = payload.unit || '';
  const changePct = payload.change_pct;
  const benchmark = payload.benchmark;

  return (
    <div className="rounded-xl border border-surface-border bg-surface-card p-4 flex flex-col justify-between space-y-2">
      <span className="text-[11px] font-mono uppercase tracking-wider text-content-secondary">
        {label}
      </span>
      <div className="flex items-baseline gap-1.5">
        <span className="text-2xl sm:text-3xl font-bold font-mono tracking-tight text-content-primary">
          {typeof val === 'number' ? val.toLocaleString() : String(val)}
        </span>
        {unit && <span className="text-sm font-mono text-content-secondary">{unit}</span>}
      </div>

      <div className="flex items-center gap-2 pt-1">
        {changePct !== undefined && changePct !== null && (
          <span
            className={`text-xs font-mono font-bold px-1.5 py-0.5 rounded ${
              changePct >= 0 ? 'bg-emerald-500/10 text-emerald-400' : 'bg-red-500/10 text-red-400'
            }`}
          >
            {changePct >= 0 ? `+${changePct}%` : `${changePct}%`}
          </span>
        )}
        {benchmark && <span className="text-[10px] text-content-muted italic">vs {benchmark}</span>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 4. Text / Narrative Artifact Renderer
// ---------------------------------------------------------------------------
function TextArtifactRenderer({ payload }) {
  const content = payload.content || '';

  return (
    <div className="rounded-xl border border-surface-border bg-surface-card p-4">
      <div className="prose prose-invert prose-xs max-w-none text-content-primary leading-relaxed">
        <ReactMarkdown>{content}</ReactMarkdown>
      </div>
    </div>
  );
}

