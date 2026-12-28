import React, { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import { Edit3, Check, X, RefreshCw, MessageSquare } from 'lucide-react';

export default function AnnotationEditor({
  title,
  caption,
  onSave,
  disabled = false,
}) {
  const [isEditing, setIsEditing] = useState(false);
  const [draftTitle, setDraftTitle] = useState(title || '');
  const [draftCaption, setDraftCaption] = useState(caption || '');
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);

  const handleStartEdit = () => {
    setDraftTitle(title || '');
    setDraftCaption(caption || '');
    setError(null);
    setIsEditing(true);
  };

  const handleCancel = () => {
    setIsEditing(false);
    setError(null);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setSaving(true);
    try {
      await onSave({
        title: draftTitle.trim() || null,
        caption: draftCaption.trim() || null,
      });
      setIsEditing(false);
    } catch (err) {
      setError(err.message || 'Failed to save annotation.');
    } finally {
      setSaving(false);
    }
  };

  if (!isEditing) {
    const hasAnnotation = Boolean(title || caption);

    return (
      <div className="pt-3 border-t border-surface-border/70 group/annotation report-annotation-container">
        <div className="flex items-start justify-between gap-2">
          <div className="flex-1 min-w-0">
            {title && (
              <h4 className="no-print text-xs font-semibold text-content-primary mb-1">
                {title}
              </h4>
            )}
            {caption ? (
              <div className="report-annotation-box prose prose-invert prose-xs text-content-secondary leading-relaxed max-w-none">
                <ReactMarkdown>{caption}</ReactMarkdown>
              </div>
            ) : (
              !title && (
                <span className="no-print text-[11px] text-content-muted italic flex items-center gap-1.5">
                  <MessageSquare className="w-3 h-3" />
                  No annotations added yet.
                </span>
              )
            )}
          </div>

          <button
            type="button"
            onClick={handleStartEdit}
            disabled={disabled}
            className="no-print p-1.5 rounded-lg border border-transparent text-content-muted hover:text-brand-400 hover:border-surface-border hover:bg-surface-elevated transition-colors text-xs flex items-center gap-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            title={hasAnnotation ? 'Edit Annotation' : 'Add Annotation'}
            aria-label={hasAnnotation ? 'Edit Annotation' : 'Add Annotation'}
          >
            <Edit3 className="w-3.5 h-3.5" />
            <span className="text-[11px] hidden sm:inline">{hasAnnotation ? 'Edit' : 'Add Note'}</span>
          </button>
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="pt-3 border-t border-surface-border space-y-2.5">
      {error && (
        <div className="p-2 rounded-lg bg-red-500/10 border border-red-500/30 text-red-400 text-xs">
          {error}
        </div>
      )}

      <div>
        <label className="block text-[10px] font-mono uppercase text-content-muted mb-1">
          Card Title (optional, max 255 chars)
        </label>
        <input
          type="text"
          value={draftTitle}
          onChange={(e) => setDraftTitle(e.target.value)}
          maxLength={255}
          placeholder="e.g. Q4 Revenue Breakout"
          className="w-full px-2.5 py-1.5 rounded-lg bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 focus:border-brand-500"
        />
      </div>

      <div>
        <div className="flex items-center justify-between mb-1">
          <label className="text-[10px] font-mono uppercase text-content-muted">
            Commentary / Notes (Markdown supported, max 5,000 chars)
          </label>
          <span className="text-[10px] font-mono text-content-muted">
            {draftCaption.length} / 5000
          </span>
        </div>
        <textarea
          rows={3}
          value={draftCaption}
          onChange={(e) => setDraftCaption(e.target.value)}
          maxLength={5000}
          placeholder="Add analytical notes, key takeaways, or business implications..."
          className="w-full px-2.5 py-1.5 rounded-lg bg-surface-elevated border border-surface-border text-xs text-content-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 focus:border-brand-500 custom-scrollbar resize-y"
        />
      </div>

      <div className="flex items-center justify-end gap-2 pt-1">
        <button
          type="button"
          onClick={handleCancel}
          disabled={saving}
          className="px-2.5 py-1 rounded-lg border border-surface-border text-xs text-content-secondary hover:text-content-primary hover:bg-surface-elevated transition-colors"
        >
          <X className="w-3.5 h-3.5 inline mr-1" />
          Cancel
        </button>
        <button
          type="submit"
          disabled={saving}
          className="btn-primary py-1 px-3 text-xs"
        >
          {saving ? (
            <>
              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
              <span>Saving…</span>
            </>
          ) : (
            <>
              <Check className="w-3.5 h-3.5" />
              <span>Save Annotation</span>
            </>
          )}
        </button>
      </div>
    </form>
  );
}

