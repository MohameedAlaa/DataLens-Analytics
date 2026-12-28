import React, { useState, useEffect, useRef, useMemo } from 'react';
import { BarChart2, Filter, Calendar, Tag } from 'lucide-react';

/**
 * QueryAutocomplete component for DL-GAP-09.
 * Provides schema-grounded query autocomplete adhering to WAI-ARIA Combobox 1.2.
 * Renders suggestions for measures, dimensions, dates, and cached top categorical values.
 */
export default function QueryAutocomplete({
  inputRef,
  datasetInfo,
  hygieneProfile,
  onSelectSuggestion,
  onKeyDown: parentOnKeyDown,
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [suggestions, setSuggestions] = useState([]);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [activeWordInfo, setActiveWordInfo] = useState(null);
  const containerRef = useRef(null);

  // Extract catalog of schema entities
  const catalog = useMemo(() => {
    if (!datasetInfo) return [];

    const items = [];
    const allCols = Array.isArray(datasetInfo.columns) ? datasetInfo.columns : [];
    const numCols = new Set(Array.isArray(datasetInfo.numeric_columns) ? datasetInfo.numeric_columns : []);
    const dateCols = new Set(Array.isArray(datasetInfo.date_columns) ? datasetInfo.date_columns : []);

    for (const col of allCols) {
      if (numCols.has(col)) {
        items.push({
          type: 'measure',
          label: col,
          value: col,
          detail: 'Numeric Measure',
          icon: BarChart2,
          color: 'text-[#d4f237]',
        });
      } else if (dateCols.has(col)) {
        items.push({
          type: 'temporal',
          label: col,
          value: col,
          detail: 'Date Column',
          icon: Calendar,
          color: 'text-zinc-400',
        });
      } else {
        items.push({
          type: 'dimension',
          label: col,
          value: col,
          detail: 'Dimension',
          icon: Filter,
          color: 'text-sky-400',
        });
      }
    }

    // Add cached categorical values from hygiene profile if available
    if (hygieneProfile?.columns && Array.isArray(hygieneProfile.columns)) {
      for (const colProfile of hygieneProfile.columns) {
        if (colProfile.top_categories && Array.isArray(colProfile.top_categories)) {
          for (const cat of colProfile.top_categories) {
            const catVal = String(cat.value || cat);
            if (catVal && catVal.trim()) {
              items.push({
                type: 'value',
                label: catVal,
                value: `'${catVal}'`,
                detail: `Value in ${colProfile.name}`,
                column: colProfile.name,
                icon: Tag,
                color: 'text-emerald-400',
              });
            }
          }
        }
      }
    }

    return items;
  }, [datasetInfo, hygieneProfile]);

  // Listen to input changes on inputRef
  const handleInputChange = () => {
    const input = inputRef.current;
    if (!input) return;

    const text = input.value || '';
    const cursor = input.selectionStart || text.length;

    // Find the word currently under or immediately before cursor
    const textBeforeCursor = text.slice(0, cursor);
    const lastWordMatch = textBeforeCursor.match(/([a-zA-Z0-9_'-]+)$/);

    if (!lastWordMatch) {
      setIsOpen(false);
      setSuggestions([]);
      setActiveIndex(-1);
      return;
    }

    const currentWord = lastWordMatch[1].replace(/^['"]/, '').toLowerCase();
    const wordStartIndex = cursor - lastWordMatch[1].length;

    if (currentWord.length < 2) {
      setIsOpen(false);
      setSuggestions([]);
      setActiveIndex(-1);
      return;
    }

    // Filter and rank suggestions
    // Prefix matches ranked higher than substring matches
    // Measures ranked before dimensions within same tier
    const prefixMatches = [];
    const substringMatches = [];

    for (const item of catalog) {
      const lowerLabel = item.label.toLowerCase();
      // Skip exact no-op matches so typing a complete column name does not hijack Enter submission
      if (item.value.toLowerCase() === currentWord) {
        continue;
      }
      if (lowerLabel.startsWith(currentWord)) {
        prefixMatches.push(item);
      } else if (lowerLabel.includes(currentWord) || item.label.toLowerCase().replace(/_/g, ' ').includes(currentWord)) {
        substringMatches.push(item);
      }
    }

    const typeWeight = { measure: 1, dimension: 2, temporal: 3, value: 4 };
    const sortFn = (a, b) => (typeWeight[a.type] || 5) - (typeWeight[b.type] || 5);

    prefixMatches.sort(sortFn);
    substringMatches.sort(sortFn);

    const merged = [...prefixMatches, ...substringMatches].slice(0, 6);

    if (merged.length > 0) {
      setSuggestions(merged);
      setActiveWordInfo({
        word: lastWordMatch[1],
        startIndex: wordStartIndex,
        endIndex: cursor,
      });
      setIsOpen(true);
      setActiveIndex(0);
    } else {
      setIsOpen(false);
      setSuggestions([]);
      setActiveIndex(-1);
    }
  };

  const applySuggestion = (item) => {
    const input = inputRef.current;
    if (!input || !activeWordInfo) return;

    const fullText = input.value || '';
    const before = fullText.slice(0, activeWordInfo.startIndex);
    const after = fullText.slice(activeWordInfo.endIndex);
    const inserted = item.value + ' ';
    const nextText = before + inserted + after;

    input.value = nextText;
    const nextCursor = before.length + inserted.length;
    input.setSelectionRange(nextCursor, nextCursor);
    input.focus();

    setIsOpen(false);
    setSuggestions([]);
    setActiveIndex(-1);

    if (onSelectSuggestion) {
      onSelectSuggestion(item);
    }
  };

  const handleKeyDown = (e) => {
    if (parentOnKeyDown) {
      parentOnKeyDown(e);
    }

    if (!isOpen || suggestions.length === 0) return;

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex((prev) => (prev + 1) % suggestions.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex((prev) => (prev - 1 + suggestions.length) % suggestions.length);
    } else if (e.key === 'Enter') {
      if (activeIndex >= 0 && activeIndex < suggestions.length) {
        e.preventDefault();
        applySuggestion(suggestions[activeIndex]);
      }
    } else if (e.key === 'Escape') {
      e.preventDefault();
      setIsOpen(false);
      setActiveIndex(-1);
    } else if (e.key === 'Tab') {
      // WAI-ARIA Combobox rule: Tab must NOT select suggestion; closes dropdown naturally
      setIsOpen(false);
      setActiveIndex(-1);
    }
  };

  // Wire events to inputRef element
  useEffect(() => {
    const input = inputRef.current;
    if (!input) return;

    input.addEventListener('input', handleInputChange);
    input.addEventListener('keydown', handleKeyDown);

    // Apply WAI-ARIA Combobox 1.2 attributes
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    input.setAttribute('aria-controls', 'copilot-autocomplete-listbox');
    if (isOpen && activeIndex >= 0) {
      input.setAttribute('aria-activedescendant', `copilot-autocomplete-opt-${activeIndex}`);
    } else {
      input.removeAttribute('aria-activedescendant');
    }

    return () => {
      input.removeEventListener('input', handleInputChange);
      input.removeEventListener('keydown', handleKeyDown);
    };
  }, [isOpen, activeIndex, suggestions, activeWordInfo, catalog]);

  if (!isOpen || suggestions.length === 0) return null;

  return (
    <div
      ref={containerRef}
      id="copilot-autocomplete-listbox"
      role="listbox"
      aria-label="Query suggestions"
      data-testid="copilot-autocomplete-listbox"
      className="absolute bottom-full left-0 right-0 mb-1.5 bg-surface-elevated border border-surface-border rounded-xl shadow-2xl p-1.5 z-40 max-h-56 overflow-y-auto custom-scrollbar animate-fadeIn"
    >
      <div className="px-2 py-1 text-[10px] font-mono text-content-muted uppercase tracking-wider flex items-center justify-between border-b border-surface-border/50 mb-1">
        <span>Suggested schema entities</span>
        <span>↑↓ to navigate · Enter to select</span>
      </div>
      {suggestions.map((item, idx) => {
        const Icon = item.icon;
        const isSelected = activeIndex === idx;
        return (
          <div
            key={`${item.type}-${item.label}-${idx}`}
            id={`copilot-autocomplete-opt-${idx}`}
            role="option"
            aria-selected={isSelected}
            data-testid={`autocomplete-option-${idx}`}
            onMouseDown={(e) => {
              e.preventDefault(); // prevent input blur
              applySuggestion(item);
            }}
            onMouseEnter={() => setActiveIndex(idx)}
            className={`flex items-center justify-between px-2.5 py-1.5 rounded-lg text-xs cursor-pointer transition-colors ${
              isSelected
                ? 'bg-brand-500/15 text-brand-300 font-medium'
                : 'text-content-secondary hover:bg-surface-card hover:text-content-primary'
            }`}
          >
            <div className="flex items-center gap-2 min-w-0">
              <Icon className={`w-3.5 h-3.5 flex-shrink-0 ${item.color}`} />
              <span className="font-mono text-xs truncate">{item.label}</span>
            </div>
            <span className="text-[10px] text-content-muted font-sans flex-shrink-0 ml-2">
              {item.detail}
            </span>
          </div>
        );
      })}
    </div>
  );
}

