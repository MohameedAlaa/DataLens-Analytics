import React from 'react';
import {
  GripVertical,
  ChevronUp,
  ChevronDown,
  Trash2,
  BarChart3,
  Sparkles,
  Activity,
  FileText,
} from 'lucide-react';
import ArtifactRenderer from './ArtifactRenderer';
import AnnotationEditor from './AnnotationEditor';

export default function ReportItemCard({
  item,
  index,
  totalItems,
  onMoveUp,
  onMoveDown,
  onUpdateAnnotation,
  onDelete,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
  isDragging = false,
}) {
  const getItemIcon = (type) => {
    switch (type) {
      case 'chart':
        return <BarChart3 className="w-3.5 h-3.5 text-brand-400" />;
      case 'insight':
        return <Sparkles className="w-3.5 h-3.5 text-brand-400" />;
      case 'metric':
        return <Activity className="w-3.5 h-3.5 text-brand-400" />;
      case 'text':
        return <FileText className="w-3.5 h-3.5 text-brand-400" />;
      default:
        return <FileText className="w-3.5 h-3.5 text-content-muted" />;
    }
  };

  return (
    <div
      draggable
      onDragStart={(e) => onDragStart(e, index)}
      onDragOver={(e) => onDragOver(e, index)}
      onDrop={(e) => onDrop(e, index)}
      onDragEnd={onDragEnd}
      className={`report-item-card rounded-2xl border border-surface-border bg-surface-card/95 shadow-card
        p-4 sm:p-5 flex flex-col space-y-3.5 transition-all duration-200
        hover:border-surface-borderStrong hover:shadow-elevated
        ${isDragging ? 'opacity-40 border-dashed border-brand-400 scale-[0.99]' : ''}`}
    >
      {/* ── Card Header ────────────────────────────────────── */}
      <div className="report-item-header flex items-center justify-between gap-2 border-b border-surface-border/60 pb-2.5">
        <div className="flex items-center gap-2">
          {/* Drag Handle */}
          <div
            className="no-print cursor-grab active:cursor-grabbing p-1 rounded hover:bg-surface-elevated text-content-muted hover:text-content-primary"
            title="Drag to reorder card"
            aria-label="Drag to reorder"
          >
            <GripVertical className="w-4 h-4" />
          </div>

          {/* Position Index Badge */}
          <span className="report-item-badge px-1.5 py-0.5 rounded text-[10px] font-mono font-bold bg-surface-elevated border border-surface-border text-content-muted">
            #{index + 1}
          </span>

          {/* Type Badge */}
          <div className="report-item-badge flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-surface-elevated text-content-secondary text-[11px] font-medium border border-surface-border/60">
            {getItemIcon(item.item_type)}
            <span className="capitalize">{item.item_type}</span>
          </div>

          {/* Item Title if specified */}
          {item.title && (
            <span className="text-xs font-semibold text-content-primary truncate max-w-[200px] sm:max-w-xs">
              {item.title}
            </span>
          )}
        </div>

        {/* Action Controls: Move Up, Move Down, Delete (Hidden in Print) */}
        <div className="no-print flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={onMoveUp}
            disabled={index === 0}
            className="p-1 rounded-md text-content-muted hover:text-content-primary hover:bg-surface-elevated disabled:opacity-30 disabled:hover:bg-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            title="Move item up"
            aria-label="Move item up"
          >
            <ChevronUp className="w-4 h-4" />
          </button>

          <button
            type="button"
            onClick={onMoveDown}
            disabled={index === totalItems - 1}
            className="p-1 rounded-md text-content-muted hover:text-content-primary hover:bg-surface-elevated disabled:opacity-30 disabled:hover:bg-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            title="Move item down"
            aria-label="Move item down"
          >
            <ChevronDown className="w-4 h-4" />
          </button>

          <div className="h-4 w-px bg-surface-border mx-1" />

          <button
            type="button"
            onClick={onDelete}
            className="p-1 rounded-md text-content-muted hover:text-red-400 hover:bg-red-500/10 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            title="Remove item from report"
            aria-label="Remove item from report"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* ── Artifact Snapshot Rendering ────────────────────── */}
      <div className="flex-1 min-w-0">
        <ArtifactRenderer itemType={item.item_type} payload={item.artifact_payload} />
      </div>

      {/* ── Annotation Editor & Commentary ─────────────────── */}
      <AnnotationEditor
        title={item.title}
        caption={item.caption}
        onSave={(data) => onUpdateAnnotation(item.id, data)}
      />
    </div>
  );
}

