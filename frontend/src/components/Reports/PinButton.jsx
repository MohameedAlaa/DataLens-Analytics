import React, { useState } from 'react';
import { Pin } from 'lucide-react';
import { useReports } from '../../context/ReportContext';

export default function PinButton({
  itemType,
  title,
  caption,
  payload,
  className = '',
  size = 'sm', // 'sm' | 'xs'
}) {
  const { openPinModal } = useReports();
  const [clicked, setClicked] = useState(false);

  const handlePin = (e) => {
    e.stopPropagation();
    if (clicked) return;
    setClicked(true);
    openPinModal({
      item_type: itemType,
      title: title || null,
      caption: caption || null,
      artifact_payload: payload,
    });
    setTimeout(() => setClicked(false), 500);
  };

  const isXs = size === 'xs';

  return (
    <button
      type="button"
      onClick={handlePin}
      title="Pin to Report"
      aria-label={`Pin ${title || itemType} to Report`}
      className={`
        inline-flex items-center gap-1 rounded-lg border border-surface-border/70
        bg-surface-elevated/80 text-content-secondary hover:text-brand-400
        hover:border-brand-500/40 hover:bg-brand-500/10 transition-all duration-150
        active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400
        ${isXs ? 'px-1.5 py-0.5 text-[10px]' : 'px-2 py-1 text-xs'}
        ${className}
      `}
    >
      <Pin className={isXs ? 'w-2.5 h-2.5' : 'w-3 h-3'} />
      <span className="font-medium">Pin</span>
    </button>
  );
}

