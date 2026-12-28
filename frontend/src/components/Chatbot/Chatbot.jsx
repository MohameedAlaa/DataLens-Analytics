import React, { useState, useRef, useEffect, useMemo, useCallback } from 'react';
import { useChat } from '../../hooks/useChat';
import ErrorRecoveryCard from '../Common/ErrorRecoveryCard';
import { useData } from '../../context/DataContext';
import ReactMarkdown from 'react-markdown';
import QueryTokenChips from './QueryTokenChips';
import QueryAutocomplete from './QueryAutocomplete';
import CalculationTransparencyDrawer, { isValidCalculationTrace } from './CalculationTransparencyDrawer';
import { formatCitationLabel, formatCitationExcerpt, formatCitationSource } from '../../utils/citationFormatter';
import {
  estimateHistoryTokens,
  formatTokenEstimate,
  formatScopeRowCount
} from '../../utils/tokenEstimator';

import {
  Bot,
  Send,
  Trash2,
  Sparkles,
  HelpCircle,
  FileText,
  Database,
  ChevronRight,
  RefreshCw,
  Zap,
  Activity,
  Layers,
  X,
  AlertCircle,
  MessageSquare,
  CornerDownLeft,
  AppWindow,
  PanelRight,
  Plus,
  ChevronDown,
  Check
} from 'lucide-react';

export default function Chatbot({
  isOpen,
  onToggle,
  onClose,
  externalPrompt,
  prefilledPrompt,
  isOpenMobile, // backward compatibility
  onCloseMobile, // backward compatibility
  layoutPreference = 'floating',
  effectiveLayoutMode = 'floating',
  isDesktopWide = false,
  onToggleLayoutPreference
}) {
  const {
    messages,
    activeThreadId,
    activeThreadTitle,
    threads,
    createThread,
    switchThread,
    deleteTurn,
    resetActiveThread,
    resetChat,
    sendMessage,
    retryLastMessage,
    loading,
    error,
    clearError
  } = useChat();

  const dataContext = useData();
  const datasetInfo = dataContext?.datasetInfo;
  const hygieneProfile = dataContext?.hygieneProfile;
  const filters = dataContext?.filters || {};
  const filteredTotal = dataContext?.filteredTotal ?? null;
  const dataLoading = dataContext?.loading ?? false;

  const [internalOpen, setInternalOpen] = useState(false);
  const [announcement, setAnnouncement] = useState('');
  const [isThreadDropdownOpen, setIsThreadDropdownOpen] = useState(false);

  const inputRef = useRef(null);
  const scrollRef = useRef(null);
  const chatPanelRef = useRef(null);
  const fabRef = useRef(null);
  const openerRef = useRef(null);
  const threadDropdownRef = useRef(null);

  // Controlled vs uncontrolled open state
  const isChatOpen = isOpen !== undefined ? isOpen : (isOpenMobile !== undefined ? isOpenMobile : internalOpen);
  const prevOpenRef = useRef(isChatOpen);
  const prevModeRef = useRef(effectiveLayoutMode);

  const handleToggle = useCallback((e) => {
    if (e && e.currentTarget) {
      openerRef.current = e.currentTarget;
    }
    if (onToggle) {
      onToggle();
    } else {
      setInternalOpen((prev) => !prev);
    }
  }, [onToggle]);

  const handleClose = useCallback(() => {
    setIsThreadDropdownOpen(false);
    const closeFn = onClose || onCloseMobile || (() => setInternalOpen(false));
    closeFn();
    requestAnimationFrame(() => {
      const target = openerRef.current || fabRef.current;
      if (target && typeof target.focus === 'function' && typeof document !== 'undefined' && document.contains(target)) {
        target.focus();
      }
    });
  }, [onClose, onCloseMobile]);

  // Focus management: focus entry upon open & focus restoration upon close
  useEffect(() => {
    if (isChatOpen && !prevOpenRef.current) {
      if (!openerRef.current && typeof document !== 'undefined' && document.activeElement && document.activeElement !== document.body) {
        openerRef.current = document.activeElement;
      }
      const focusTimer = setTimeout(() => {
        if (inputRef.current) inputRef.current.focus();
      }, 50);
      return () => clearTimeout(focusTimer);
    } else if (!isChatOpen && prevOpenRef.current) {
      const target = openerRef.current || fabRef.current;
      if (target && typeof target.focus === 'function' && typeof document !== 'undefined' && document.contains(target)) {
        requestAnimationFrame(() => {
          target.focus();
        });
      }
    }
    prevOpenRef.current = isChatOpen;
  }, [isChatOpen]);

  // Screen reader announcements for layout mode changes
  useEffect(() => {
    if (prevModeRef.current !== effectiveLayoutMode) {
      if (effectiveLayoutMode === 'docked') {
        setAnnouncement('AI Copilot docked to workspace sidebar');
      } else {
        if (layoutPreference === 'docked' && !isDesktopWide) {
          setAnnouncement('Screen width below 1280px: AI Copilot switched to floating overlay');
        } else {
          setAnnouncement('AI Copilot switched to floating overlay');
        }
      }
      prevModeRef.current = effectiveLayoutMode;
    }
  }, [effectiveLayoutMode, layoutPreference, isDesktopWide]);

  // Close thread dropdown when clicking outside
  useEffect(() => {
    if (!isThreadDropdownOpen) return;
    const handleClickOutside = (e) => {
      if (threadDropdownRef.current && !threadDropdownRef.current.contains(e.target)) {
        setIsThreadDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isThreadDropdownOpen]);

  // Escape key closes the chat
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && isChatOpen) {
        if (isThreadDropdownOpen) {
          setIsThreadDropdownOpen(false);
          return;
        }
        handleClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isThreadDropdownOpen, isChatOpen, handleClose]);

  // Auto-send external prompt (e.g. clicked from AI Insights)
  useEffect(() => {
    if (!externalPrompt) return;
    if (!isChatOpen) {
      if (onToggle) onToggle();
      else setInternalOpen(true);
    }
    const timer = setTimeout(() => {
      if (inputRef.current) {
        inputRef.current.value = externalPrompt;
        handleSend();
      }
    }, 120);
    return () => clearTimeout(timer);
  }, [externalPrompt]); // eslint-disable-line react-hooks/exhaustive-deps

  // Prefill prompt without auto-sending (e.g. from chart drill-down)
  useEffect(() => {
    if (!prefilledPrompt) return;
    if (!isChatOpen) {
      if (onToggle) onToggle();
      else setInternalOpen(true);
    }
    const timer = setTimeout(() => {
      if (inputRef.current) {
        inputRef.current.value = prefilledPrompt;
        inputRef.current.focus();
      }
    }, 150);
    return () => clearTimeout(timer);
  }, [prefilledPrompt]); // eslint-disable-line react-hooks/exhaustive-deps

  // Scroll to bottom on new messages
  useEffect(() => {
    if (isChatOpen && scrollRef.current) {
      scrollRef.current.scrollTo({
        top: scrollRef.current.scrollHeight,
        behavior: 'smooth'
      });
    }
  }, [messages, loading, isChatOpen]);

  // Focus input when opened
  useEffect(() => {
    if (isChatOpen) {
      const focusTimer = setTimeout(() => {
        if (inputRef.current) inputRef.current.focus();
      }, 150);
      return () => clearTimeout(focusTimer);
    }
  }, [isChatOpen]);

  const handleSend = async (e) => {
    if (e?.preventDefault) e.preventDefault();
    const text = inputRef.current?.value?.trim();
    if (!text || loading) return;
    inputRef.current.value = '';
    await sendMessage(text);
  };

  // Context-aware dynamic suggested questions
  const suggestedQuestions = useMemo(() => {
    if (!datasetInfo) return [];
    const questions = [];
    const numCols = Array.isArray(datasetInfo?.numeric_columns) ? datasetInfo.numeric_columns : [];
    const catCols = Array.isArray(datasetInfo?.categorical_columns) ? datasetInfo.categorical_columns : [];
    const dateCols = Array.isArray(datasetInfo?.date_columns) ? datasetInfo.date_columns : [];

    questions.push({
      text: `Give me an executive summary of ${datasetInfo?.filename || 'the dataset'}.`,
      icon: Sparkles
    });

    if (numCols.length > 0) {
      questions.push({
        text: `What are the average, min, and max values of ${numCols[0]}?`,
        icon: Activity
      });
    }
    if (numCols.length >= 2) {
      questions.push({
        text: `Is there any correlation between ${numCols[0]} and ${numCols[1]}?`,
        icon: Zap
      });
    } else if (catCols.length > 0) {
      questions.push({
        text: `How are records distributed across ${catCols[0]}?`,
        icon: Layers
      });
    }

    if (dateCols.length > 0) {
      questions.push({
        text: `What trend is visible across ${dateCols[0]}?`,
        icon: Activity
      });
    }

    return questions.slice(0, 4);
  }, [datasetInfo]);

  return (
    <>
      {/* ── Compact AI Copilot Trigger Button ──────────────── */}
      {(!isChatOpen || effectiveLayoutMode === 'floating') && (
        <div className="fixed bottom-4 right-4 sm:bottom-5 sm:right-5 z-40">
          <button
            ref={fabRef}
            type="button"
            onClick={handleToggle}
            aria-expanded={isChatOpen}
            aria-label="Toggle AI Copilot"
            data-testid="copilot-fab-trigger"
            title="AI Copilot (Gemini 2.5)"
            className={`
              relative group flex items-center justify-center
              w-11 h-11 rounded-xl
              border transition-colors duration-150 shadow-lg motion-reduce:transition-none
              focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 focus-visible:ring-offset-2 focus-visible:ring-offset-surface-bg
              ${isChatOpen
                ? 'bg-brand-400 text-[#111215] border-brand-300'
                : 'bg-surface-card text-brand-400 border-surface-border hover:border-brand-400/50 hover:bg-surface-elevated'
              }
            `}
          >
            <div className="relative flex items-center justify-center">
              {isChatOpen ? (
                <X className="w-5 h-5 text-[#111215] transition-transform duration-200" />
              ) : (
                <Bot className="w-5 h-5 transition-transform duration-200 group-hover:scale-110" />
              )}
              {/* Live status dot */}
              <span
                className="absolute -top-1 -right-1 w-2.5 h-2.5 rounded-full bg-brand-400 border-2 border-surface-card"
                title="Gemini 2.5 Online"
                aria-hidden="true"
              />
            </div>

            {/* Hover Tooltip */}
            {!isChatOpen && (
              <span
                className="pointer-events-none absolute right-full mr-3 px-3 py-1.5 rounded-xl
                           bg-surface-card/95 backdrop-blur-md border border-surface-border text-xs font-medium text-content-primary
                           shadow-xl whitespace-nowrap opacity-0 group-hover:opacity-100 transition-opacity duration-150 hidden sm:flex items-center gap-1.5"
              >
                <span>AI Copilot</span>
                <span className="w-1 h-1 rounded-full bg-content-muted" />
                <span className="text-[10px] text-brand-400 font-mono font-semibold">Gemini 2.5</span>
              </span>
            )}
          </button>
        </div>
      )}

      {/* ── Copilot Panel (Floating Overlay or Docked Sidebar) ───────────── */}
      {isChatOpen && (
        <aside
          ref={chatPanelRef}
          role={effectiveLayoutMode === 'docked' ? 'complementary' : 'dialog'}
          aria-modal={effectiveLayoutMode === 'floating' ? 'false' : undefined}
          aria-label={effectiveLayoutMode === 'docked' ? 'DataLens AI Copilot Sidebar' : 'DataLens AI Copilot'}
          data-testid={effectiveLayoutMode === 'docked' ? 'copilot-docked-sidebar' : 'copilot-floating-modal'}
          className={
            effectiveLayoutMode === 'docked'
              ? 'relative z-20 w-[400px] shrink-0 h-full border-l border-surface-border bg-surface-card flex flex-col overflow-hidden motion-reduce:transition-none'
              : 'fixed z-50 flex flex-col overflow-hidden inset-0 rounded-none sm:inset-auto sm:bottom-20 sm:right-5 sm:w-[400px] sm:h-[580px] sm:max-h-[calc(100vh-7.5rem)] bg-surface-card border border-surface-border sm:rounded-xl shadow-2xl transition-all duration-150 motion-reduce:transition-none'
          }
        >
          {/* ── Header ── */}
          <div className="px-4 py-3 border-b border-surface-border flex items-center justify-between shrink-0 bg-surface-card">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="p-1.5 rounded-lg bg-brand-400/10 text-brand-400 border border-brand-400/25 shrink-0">
                <Bot className="w-4 h-4" />
              </div>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <h2 className="text-xs font-bold text-content-primary tracking-tight whitespace-nowrap">AI Copilot</h2>
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[11px] font-mono font-medium bg-brand-400/10 text-brand-400 border border-brand-400/25 whitespace-nowrap shrink-0">
                    <span className="w-1.5 h-1.5 rounded-full bg-brand-400 shrink-0" />
                    Gemini 2.5
                  </span>

                  {layoutPreference === 'docked' && !isDesktopWide && (
                    <span
                      data-testid="copilot-docked-fallback-badge"
                      className="inline-flex items-center px-1.5 py-0.5 rounded-full text-[11px] font-mono font-medium bg-amber-500/10 text-amber-300 border border-amber-500/25 whitespace-nowrap shrink-0"
                      title="Docked preference active on viewports ≥1280px (currently floating)"
                    >
                      Docked (queued)
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-content-muted truncate">
                  {datasetInfo ? datasetInfo.filename : 'Upload a dataset to query'}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-1.5 shrink-0">
              {/* Accessible Live Region for Screen Reader Announcements */}
              <div role="status" aria-live="polite" className="sr-only">
                {announcement}
              </div>

              {/* Layout Mode Toggle (DL-GAP-05) */}
              <div
                role="group"
                aria-label="Copilot layout mode"
                className="flex items-center p-0.5 rounded-lg border border-surface-border bg-surface-elevated/70 shrink-0"
              >
                <button
                  type="button"
                  data-testid="copilot-float-toggle"
                  aria-label="Switch to floating overlay layout"
                  aria-pressed={effectiveLayoutMode === 'floating'}
                  onClick={() => onToggleLayoutPreference && onToggleLayoutPreference('floating')}
                  className={`p-1 rounded-md text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${
                    effectiveLayoutMode === 'floating'
                      ? 'bg-brand-500/20 text-brand-400 font-semibold shadow-sm'
                      : 'text-content-muted hover:text-content-primary'
                  }`}
                  title="Floating overlay modal"
                >
                  <AppWindow className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  data-testid="copilot-dock-toggle"
                  aria-label="Switch to docked sidebar layout"
                  aria-pressed={effectiveLayoutMode === 'docked'}
                  disabled={!isDesktopWide}
                  aria-disabled={!isDesktopWide}
                  onClick={() => {
                    if (isDesktopWide && onToggleLayoutPreference) {
                      onToggleLayoutPreference('docked');
                    }
                  }}
                  className={`p-1 rounded-md text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${
                    !isDesktopWide
                      ? 'opacity-40 cursor-not-allowed text-content-muted'
                      : effectiveLayoutMode === 'docked'
                        ? 'bg-brand-500/20 text-brand-400 font-semibold shadow-sm'
                        : 'text-content-muted hover:text-content-primary'
                  }`}
                  title={
                    isDesktopWide
                      ? 'Dock to sidebar'
                      : 'Docked sidebar requires screen width ≥ 1280px (currently floating)'
                  }
                >
                  <PanelRight className="w-3.5 h-3.5" />
                </button>
              </div>

              {/* Scoped Reset Button: Clears active thread only (DL-GAP-11) */}
              {messages.length > 0 && (
                <button
                  type="button"
                  onClick={resetActiveThread || resetChat}
                  className="p-1.5 rounded-lg border border-surface-border text-content-muted hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                  title="Clear active thread"
                  aria-label="Clear active thread"
                  data-testid="copilot-reset-thread-btn"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              )}

              <button
                type="button"
                onClick={handleClose}
                className="min-h-[40px] min-w-[40px] sm:min-h-[28px] sm:min-w-[28px] inline-flex items-center justify-center p-1.5 rounded-lg border border-surface-border text-content-muted hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                title="Close AI Copilot"
                aria-label="Close AI Copilot"
                data-testid="copilot-close-button"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* ── Subheader Bar: Thread Switcher & Context Telemetry Pill (DL-GAP-11) ── */}
          <div
            data-testid="copilot-context-bar"
            className="border-b border-surface-border/70 bg-surface-elevated/40 px-3.5 py-2 flex flex-col gap-1.5 shrink-0 text-xs"
          >
            {/* Row 1: Thread Switcher & Token Telemetry */}
            <div className="flex items-center justify-between gap-2">
              <div className="relative flex items-center gap-1.5 min-w-0" ref={threadDropdownRef}>
                {/* Thread Switcher Selector */}
                <button
                  type="button"
                  data-testid="copilot-thread-selector"
                  aria-haspopup="listbox"
                  aria-expanded={isThreadDropdownOpen}
                  aria-label="Conversation threads"
                  onClick={() => setIsThreadDropdownOpen((prev) => !prev)}
                  className="flex items-center gap-1.5 px-2 py-1 rounded-lg border border-surface-border bg-surface-card hover:bg-surface-elevated text-content-primary text-[11px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 max-w-[200px]"
                  title={activeThreadTitle || 'Active thread'}
                >
                  <MessageSquare className="w-3 h-3 text-brand-400 shrink-0" />
                  <span className="truncate">{activeThreadTitle || 'Thread 1'}</span>
                  <ChevronDown className={`w-3 h-3 text-content-muted shrink-0 transition-transform ${isThreadDropdownOpen ? 'rotate-180' : ''}`} />
                </button>

                {/* New Thread Button */}
                <button
                  type="button"
                  data-testid="copilot-new-thread-btn"
                  aria-label="Create new conversation thread"
                  title="New Thread"
                  onClick={() => {
                    createThread();
                    setIsThreadDropdownOpen(false);
                  }}
                  className="flex items-center gap-1 px-2 py-1 rounded-lg border border-brand-500/30 bg-brand-500/10 hover:bg-brand-500/20 text-brand-400 text-[11px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 shrink-0"
                >
                  <Plus className="w-3 h-3" />
                  <span className="hidden xs:inline">New</span>
                </button>

                {/* Thread Dropdown Menu */}
                {isThreadDropdownOpen && (
                  <div
                    role="listbox"
                    aria-label="Threads list"
                    className="absolute left-0 top-full mt-1.5 w-56 max-h-60 overflow-y-auto z-30 rounded-xl bg-surface-card/95 backdrop-blur-md border border-surface-border shadow-xl p-1 space-y-0.5 custom-scrollbar"
                  >
                    <div className="px-2 py-1 text-[10px] font-semibold text-content-muted uppercase tracking-wider">
                      Switch Thread
                    </div>
                    {Array.isArray(threads) && threads.map((t) => {
                      const isSelected = t.id === activeThreadId;
                      return (
                        <button
                          key={t.id}
                          type="button"
                          role="option"
                          aria-selected={isSelected}
                          data-testid={`thread-item-${t.id}`}
                          onClick={() => {
                            switchThread(t.id);
                            setIsThreadDropdownOpen(false);
                          }}
                          className={`w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg text-left text-[11px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${
                            isSelected
                              ? 'bg-brand-500/15 text-brand-300 font-semibold'
                              : 'text-content-secondary hover:text-content-primary hover:bg-surface-elevated'
                          }`}
                        >
                          <div className="flex items-center gap-1.5 min-w-0">
                            <MessageSquare className="w-3 h-3 text-brand-400 shrink-0" />
                            <span className="truncate">{t.title || 'Thread'}</span>
                          </div>
                          <div className="flex items-center gap-1 shrink-0">
                            <span className="text-[9px] font-mono text-content-muted">
                              {t.messages?.length || 0}
                            </span>
                            {isSelected && <Check className="w-3 h-3 text-brand-400" />}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Token Telemetry Pill */}
              <div
                data-testid="copilot-context-token-count"
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono font-medium bg-surface-elevated border border-surface-border text-content-secondary shrink-0"
                title="History tokens estimated via character heuristic (~chars/4) strictly for the eligible 4-message context window sent to the model. Excludes system instructions, schema, and RAG retrieval chunks."
              >
                <Sparkles className="w-2.5 h-2.5 text-brand-400" />
                <span>{formatTokenEstimate(estimateHistoryTokens(messages, 2))}</span>
              </div>
            </div>

            {/* Row 2: Dataset Context Pill & Row Scope */}
            <div className="flex items-center justify-between text-[10px] font-mono text-content-muted">
              <span className="flex items-center gap-1.5 truncate max-w-[55%]">
                <Database className="w-3 h-3 text-brand-400 shrink-0" />
                <span className="truncate text-content-secondary">
                  {datasetInfo ? datasetInfo.filename : 'No dataset loaded'}
                </span>
              </span>

              <span
                data-testid="copilot-context-row-count"
                className="shrink-0 text-content-secondary"
              >
                {formatScopeRowCount(datasetInfo, filters, filteredTotal, dataLoading)}
              </span>
            </div>
          </div>

          {/* ── Messages & Scrollable Area ── */}
          <div
            ref={scrollRef}
            className="flex-1 overflow-y-auto p-4 space-y-3.5 custom-scrollbar"
          >
            {messages.length === 0 ? (
              /* Compact, Elegant Empty State */
              <div className="py-6 px-2 space-y-4 text-center">
                <div className="w-10 h-10 rounded-2xl bg-brand-500/10 border border-brand-500/20 flex items-center justify-center text-brand-400 mx-auto shadow-inner">
                  <Sparkles className="w-5 h-5" />
                </div>
                <div className="space-y-1">
                  <h3 className="text-xs font-bold text-content-primary">Ask anything about your data</h3>
                  <p className="text-[11px] text-content-secondary leading-relaxed max-w-[280px] mx-auto">
                    Compute metrics, analyze distributions, detect outliers, and discover patterns.
                  </p>
                </div>

                {/* Contextual Suggested Questions Chips */}
                {suggestedQuestions.length > 0 && (
                  <div className="pt-2 space-y-1.5 text-left">
                    <p className="text-[10px] font-semibold text-content-muted uppercase tracking-wider px-1">
                      Suggested Questions
                    </p>
                    <div className="space-y-1.5">
                      {suggestedQuestions.map((q, idx) => {
                        const QIcon = q.icon;
                        return (
                          <button
                            key={idx}
                            type="button"
                            onClick={() => {
                              if (inputRef.current) {
                                inputRef.current.value = q.text;
                                handleSend();
                              }
                            }}
                            className="w-full text-left p-2.5 rounded-xl border border-surface-border bg-surface-elevated/40 hover:bg-surface-elevated hover:border-brand-500/30 transition-all flex items-start gap-2.5 group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                          >
                            <QIcon className="w-3.5 h-3.5 text-brand-400 shrink-0 mt-0.5" />
                            <span className="text-[11px] text-content-secondary group-hover:text-content-primary transition-colors flex-1 leading-snug">
                              {q.text}
                            </span>
                            <ChevronRight className="w-3.5 h-3.5 text-content-muted group-hover:text-brand-400 transition-colors shrink-0 mt-0.5" />
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* Conversation Messages */
              messages.map((msg) => (
                <div
                  key={msg.id || `${msg.turnId}-${msg.role}`}
                  className={`group/turn relative flex flex-col ${msg.role === 'user' ? 'items-end' : 'items-start'}`}
                >
                  {/* User Bubble with Turn-Level Prune Action (DL-GAP-11) */}
                  {msg.role === 'user' ? (
                    <div className="flex items-start gap-1 max-w-[90%] justify-end">
                      <button
                        type="button"
                        data-testid="delete-turn-btn"
                        aria-label="Delete this turn from conversation context"
                        title="Delete this turn from conversation context"
                        onClick={() => deleteTurn(msg.turnId)}
                        className="opacity-0 group-hover/turn:opacity-100 focus-visible:opacity-100 p-1.5 rounded-lg text-content-muted hover:text-rose-400 hover:bg-rose-500/10 transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 shrink-0 mt-1"
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>

                      <div className="p-3 rounded-xl text-xs leading-relaxed bg-surface-elevated border border-surface-borderStrong text-content-primary rounded-br-none font-medium">
                        <ReactMarkdown
                          components={{
                            p: ({ node, ...props }) => <p className="mb-1.5 last:mb-0 leading-relaxed" {...props} />,
                            ul: ({ node, ...props }) => <ul className="list-disc pl-4 space-y-1 my-1" {...props} />,
                            ol: ({ node, ...props }) => <ol className="list-decimal pl-4 space-y-1 my-1" {...props} />,
                            li: ({ node, ...props }) => <li className="text-[11px]" {...props} />,
                            strong: ({ node, ...props }) => <strong className="font-bold text-brand-300" {...props} />,
                          }}
                        >
                          {msg.content}
                        </ReactMarkdown>

                        {/* Sending indicator */}
                        {msg.status === 'pending' && (
                          <div className="mt-1 flex items-center gap-1 text-[10px] text-brand-200">
                            <RefreshCw className="w-2.5 h-2.5 animate-spin" />
                            <span>Sending...</span>
                          </div>
                        )}
                      </div>
                    </div>
                  ) : (
                    /* Assistant Message Bubble */
                    <div
                      className={`p-3 rounded-2xl text-xs leading-relaxed max-w-[90%] shadow-sm ${
                        msg.status === 'cancelled'
                          ? 'bg-amber-500/10 border border-amber-500/30 text-amber-200 rounded-tl-none space-y-2'
                          : msg.status === 'error'
                            ? 'bg-rose-500/10 border border-rose-500/30 text-rose-200 rounded-tl-none space-y-2'
                            : 'bg-surface-elevated/90 border border-surface-border text-content-primary rounded-tl-none space-y-2'
                      }`}
                    >
                      {/* Cancelled badge indicator */}
                      {msg.status === 'cancelled' && (
                        <div
                          data-testid="copilot-turn-cancelled"
                          className="flex items-center gap-1 text-[10px] font-mono text-amber-300 mb-1"
                        >
                          <AlertCircle className="w-3 h-3 shrink-0" />
                          <span>Request cancelled (dataset switched or interrupted)</span>
                        </div>
                      )}

                      {/* DL-GAP-09: Semantic Query Token Chips */}
                      {msg.tokens && (
                        <QueryTokenChips tokens={msg.tokens} datasetId={msg.dataset_id || datasetInfo?.dataset_id} />
                      )}

                      <ReactMarkdown
                        components={{
                          p: ({ node, ...props }) => <p className="mb-1.5 last:mb-0 leading-relaxed" {...props} />,
                          ul: ({ node, ...props }) => <ul className="list-disc pl-4 space-y-1 my-1" {...props} />,
                          ol: ({ node, ...props }) => <ol className="list-decimal pl-4 space-y-1 my-1" {...props} />,
                          li: ({ node, ...props }) => <li className="text-[11px]" {...props} />,
                          strong: ({ node, ...props }) => <strong className="font-bold text-brand-300" {...props} />,
                        }}
                      >
                        {msg.content}
                      </ReactMarkdown>

                      {/* DL-GAP-03: Formula & Calculation Transparency Drawer */}
                      {isValidCalculationTrace(msg.calculationTrace, msg.dataset_id || datasetInfo?.dataset_id) && (
                        <CalculationTransparencyDrawer
                          calculationTrace={msg.calculationTrace}
                          datasetId={msg.dataset_id || datasetInfo?.dataset_id}
                        />
                      )}

                      {/* Deterministic Analytics Badge: fallback for legacy messages without a valid calculation trace */}
                      {!isValidCalculationTrace(msg.calculationTrace, msg.dataset_id || datasetInfo?.dataset_id) && msg.analytics && (
                        <div className="mt-2 p-2 rounded-xl bg-brand-500/10 border border-brand-500/25 text-[11px] space-y-1">
                          <div className="flex items-center justify-between text-brand-400 font-bold uppercase tracking-wider text-[10px]">
                            <span className="flex items-center gap-1">
                              <Zap className="w-3 h-3 text-brand-400" /> Deterministic Analytics
                            </span>
                            <span className="font-mono">{msg.analytics.operation || 'Calculation'}</span>
                          </div>
                          <div className="text-content-primary font-mono font-semibold">
                            {msg.analytics.group_value ? `${msg.analytics.group_value}: ` : ''}
                            {typeof msg.analytics.value === 'number'
                              ? msg.analytics.value.toLocaleString()
                              : String(msg.analytics.value ?? '')}
                            {msg.analytics.column ? ` (${msg.analytics.column})` : ''}
                          </div>
                        </div>
                      )}

                      {/* Verifiable Citations */}
                      {msg.citations && msg.citations.length > 0 && (
                        <div className="mt-2 pt-2 border-t border-surface-border/50 text-[11px]">
                          <details className="group/cit">
                            <summary className="text-brand-400 hover:text-brand-300 cursor-pointer flex flex-wrap items-center justify-between gap-2 font-medium select-none">
                              <span className="flex items-center gap-1.5">
                                <FileText className="w-3 h-3 text-brand-400 shrink-0" />
                                {msg.citations.length} Verified Citation{msg.citations.length > 1 ? 's' : ''}
                              </span>
                              <ChevronRight className="w-3 h-3 transition-transform group-open/cit:rotate-90 shrink-0" />
                            </summary>
                            <div className="mt-2 flex flex-col gap-2 pl-2 border-l border-brand-400/30 text-[11px] text-content-secondary max-h-48 overflow-y-auto custom-scrollbar">
                              {msg.citations.map((c, cIdx) => {
                                const label = formatCitationLabel(c);
                                const excerpt = formatCitationExcerpt(c);
                                const source = formatCitationSource(c);

                                return (
                                  <div key={c?.chunk_id || cIdx} className="bg-surface-card p-2 rounded-lg border border-surface-border font-mono max-w-full overflow-hidden">
                                    <div className="flex flex-wrap items-center justify-between gap-1.5 mb-1">
                                      <span className="font-semibold text-teal-300 break-words">
                                        {label}
                                      </span>
                                      {source && (
                                        <span className="text-[11px] text-content-muted truncate max-w-full" title={source}>
                                          {source}
                                        </span>
                                      )}
                                    </div>
                                    <div className="text-content-secondary whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed max-h-28 overflow-y-auto custom-scrollbar">
                                      {excerpt}
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          </details>
                        </div>
                      )}

                      {/* Footnote */}
                      {msg.role === 'assistant' && !msg.analytics && (!msg.citations || msg.citations.length === 0) && msg.status !== 'cancelled' && (
                        <div className="mt-1.5 pt-1 border-t border-surface-border/40 text-[9px] text-content-muted flex items-center gap-1">
                          <Bot className="w-3 h-3 text-brand-400" /> Synthesized from dataset context
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))
            )}

            {/* Loading Indicator */}
            {loading && (
              <div className="flex items-center gap-2 p-3 bg-surface-elevated border border-surface-border rounded-2xl rounded-tl-none w-fit text-xs text-content-secondary shadow-sm animate-pulse">
                <RefreshCw className="w-3.5 h-3.5 animate-spin text-brand-400" />
                <span>Analyzing dataset with Gemini…</span>
              </div>
            )}

            {/* ── Actionable Error Recovery Card (WP 6.4 / DL-GAP-08) ── */}
            {error && (
              <div className="pt-2">
                <ErrorRecoveryCard
                  error={error}
                  compact={true}
                  onAction={(action) => {
                    if (action === 'retry_prompt' || action === 'retry_operation') {
                      retryLastMessage();
                    }
                  }}
                  onDismiss={clearError}
                  isRetrying={loading}
                />
              </div>
            )}
          </div>

          {/* ── Fixed Bottom Input Form ── */}
          <div className="p-3 border-t border-surface-border bg-surface-card/90 shrink-0">
            <form onSubmit={handleSend} className="relative flex items-center">
              <QueryAutocomplete
                inputRef={inputRef}
                datasetInfo={datasetInfo}
                hygieneProfile={hygieneProfile}
              />
              <input
                ref={inputRef}
                id="copilot-input"
                data-testid="copilot-input"
                type="text"
                disabled={loading || !datasetInfo}
                placeholder={datasetInfo ? 'Ask AI Copilot about dataset...' : 'Upload dataset to start querying'}
                aria-label="Ask AI Copilot about dataset"
                className="w-full bg-surface-elevated border border-surface-border text-content-primary text-xs rounded-xl pl-3 pr-10 py-2.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 focus:border-brand-500 placeholder:text-content-muted disabled:opacity-50 transition-colors"
              />
              <button
                type="submit"
                disabled={loading || !datasetInfo}
                aria-label="Send message"
                className="absolute right-1.5 min-h-[34px] min-w-[34px] sm:min-h-[28px] sm:min-w-[28px] inline-flex items-center justify-center p-1.5 rounded-lg bg-brand-400 text-[#111215] hover:bg-brand-500 active:scale-95 disabled:opacity-40 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 focus-visible:ring-offset-2 focus-visible:ring-offset-surface-elevated"
              >
                {loading ? (
                  <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Send className="w-3.5 h-3.5" />
                )}
              </button>
            </form>
          </div>
        </aside>
      )}
    </>
  );
}
