import { useState, useCallback, useRef, useEffect, useMemo } from 'react';
import axios from 'axios';
import { useData } from '../context/DataContext';
import { useAuth } from '../context/AuthContext';
import { apiClient, parseApiError } from '../utils/apiClient';
import { buildTurnAwareHistory } from '../utils/tokenEstimator';

/**
 * Creates a new blank exploration thread with stable ID and timestamps.
 */
function createDefaultThread(index = 1) {
  const now = new Date().toISOString();
  return {
    id: `thread-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    title: `Exploration ${index}`,
    createdAt: now,
    updatedAt: now,
    messages: [],
  };
}

/**
 * Generates an initial session container for a given dataset.
 */
function createDefaultSession(index = 1) {
  const firstThread = createDefaultThread(index);
  return {
    activeThreadId: firstThread.id,
    threads: [firstThread],
  };
}

/**
 * Hook to handle chat messages, conversation threads, and turn pruning with the backend LLM endpoint.
 *
 * Implements DL-GAP-11 architecture:
 * - Dataset-scoped in-memory thread storage (sessionsByDataset).
 * - Logical turn boundaries with turnId linking user prompt and assistant response.
 * - Turn-level pruning and scoped reset.
 * - Concurrency tracking with per-thread loading and per-turn AbortControllers.
 * - Multi-dataset session retention and complete logout cleanup.
 */
export const useChat = () => {
  const { datasetInfo, filters } = useData();

  // Inspect auth context defensively for tenant/user isolation and session generation
  let auth = null;
  try {
    auth = useAuth();
  } catch {
    // Outside AuthProvider in test environments
  }
  const currentUserId = auth?.user?.id || null;
  const currentSessionGeneration = auth?.getSessionGeneration
    ? auth.getSessionGeneration()
    : (auth?.sessionGeneration !== undefined
      ? auth.sessionGeneration
      : (currentUserId ? `fallback-gen-${currentUserId}` : null));

  const prevSessionGenerationRef = useRef(currentSessionGeneration);
  const currentSessionGenerationRef = useRef(currentSessionGeneration);
  const currentUserIdRef = useRef(currentUserId);

  const activeDatasetId = datasetInfo?.dataset_id || '__no_dataset__';
  const currentDatasetIdRef = useRef(activeDatasetId);

  // Synchronize current refs directly in render body
  currentDatasetIdRef.current = activeDatasetId;
  currentUserIdRef.current = currentUserId;
  currentSessionGenerationRef.current = currentSessionGeneration;

  // In-memory sessions by dataset: Record<datasetId, { activeThreadId: string, threads: ChatThread[] }>
  const [sessionsByDataset, setSessionsByDataset] = useState(() => {
    return {
      [activeDatasetId]: createDefaultSession(1),
    };
  });

  // Per-thread loading map: Record<`${datasetId}::${threadId}`, boolean>
  const [loadingMap, setLoadingMap] = useState({});
  // Per-thread error map: Record<`${datasetId}::${threadId}`, object|string|null>
  const [errorMap, setErrorMap] = useState({});

  // Active in-flight request tracking: Map<turnId, { turnId, threadId, datasetId, userId, sessionGeneration, abortController }>
  const inFlightRequestsRef = useRef(new Map());
  const lastQuestionRef = useRef('');

  // Synchronize current refs
  useEffect(() => {
    currentDatasetIdRef.current = activeDatasetId;
  }, [activeDatasetId]);

  useEffect(() => {
    currentUserIdRef.current = currentUserId;
  }, [currentUserId]);

  useEffect(() => {
    currentSessionGenerationRef.current = currentSessionGeneration;
  }, [currentSessionGeneration]);

  // Subscribe to immediate synchronous session invalidation (e.g. at the start of logout)
  useEffect(() => {
    if (!auth?.subscribeSessionInvalidation) return;
    return auth.subscribeSessionInvalidation(() => {
      // Abort ALL in-flight requests across all datasets immediately
      for (const req of inFlightRequestsRef.current.values()) {
        req.abortController.abort();
      }
      inFlightRequestsRef.current.clear();

      // Wipe all in-memory dataset sessions and reset loading/error
      setSessionsByDataset({
        [currentDatasetIdRef.current]: createDefaultSession(1),
      });
      setLoadingMap({});
      setErrorMap({});
    });
  }, [auth?.subscribeSessionInvalidation]);

  // Ensure active dataset has an in-memory session entry
  useEffect(() => {
    setSessionsByDataset((prev) => {
      if (prev[activeDatasetId]) return prev;
      return {
        ...prev,
        [activeDatasetId]: createDefaultSession(1),
      };
    });
  }, [activeDatasetId]);

  // Clean isolation on dataset switch:
  // Abort requests for abandoned dataset, settle loading, mark incomplete turns cancelled,
  // but PRESERVE existing sessionsByDataset in memory!
  useEffect(() => {
    const prevDatasetId = currentDatasetIdRef.current;
    const nextDatasetId = activeDatasetId;

    if (prevDatasetId !== nextDatasetId) {
      // 1. Abort pending requests for previous dataset
      for (const [turnId, req] of inFlightRequestsRef.current.entries()) {
        if (req.datasetId === prevDatasetId) {
          req.abortController.abort();
          inFlightRequestsRef.current.delete(turnId);
        }
      }

      // 2. Settle loading states for previous dataset
      setLoadingMap((prev) => {
        let changed = false;
        const next = { ...prev };
        for (const key of Object.keys(next)) {
          if (key.startsWith(`${prevDatasetId}::`)) {
            delete next[key];
            changed = true;
          }
        }
        return changed ? next : prev;
      });

      // 3. Mark in-flight turns for previous dataset as 'cancelled' so they never enter history
      if (prevDatasetId && prevDatasetId !== '__no_dataset__') {
        setSessionsByDataset((prev) => {
          const session = prev[prevDatasetId];
          if (!session) return prev;
          let turnMarked = false;
          const updatedThreads = session.threads.map((t) => {
            const hasPending = t.messages.some((m) => m.status === 'pending');
            if (!hasPending) return t;
            turnMarked = true;
            return {
              ...t,
              messages: t.messages.map((m) =>
                m.status === 'pending'
                  ? { ...m, status: 'cancelled' }
                  : m
              ),
            };
          });
          if (!turnMarked) return prev;
          return {
            ...prev,
            [prevDatasetId]: { ...session, threads: updatedThreads },
          };
        });
      }
    }
  }, [activeDatasetId]);

  // Full session purge on user logout, authenticated identity change, or session replacement
  useEffect(() => {
    if (prevSessionGenerationRef.current !== currentSessionGeneration) {
      prevSessionGenerationRef.current = currentSessionGeneration;

      // Abort ALL in-flight requests across all datasets
      for (const req of inFlightRequestsRef.current.values()) {
        req.abortController.abort();
      }
      inFlightRequestsRef.current.clear();

      // Wipe all in-memory dataset sessions and reset loading/error
      setSessionsByDataset({
        [activeDatasetId]: createDefaultSession(1),
      });
      setLoadingMap({});
      setErrorMap({});
    }
  }, [currentSessionGeneration, activeDatasetId]);

  // Purge in-memory conversation state and abort in-flight requests when a dataset is permanently deleted
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const handleDatasetDeleted = (event) => {
      const deletedId = event?.detail?.datasetId;
      if (!deletedId) return;

      for (const [turnId, req] of inFlightRequestsRef.current.entries()) {
        if (req.datasetId === deletedId) {
          req.abortController.abort();
          inFlightRequestsRef.current.delete(turnId);
        }
      }

      setSessionsByDataset((prev) => {
        if (!prev[deletedId]) return prev;
        const next = { ...prev };
        delete next[deletedId];
        return next;
      });

      setLoadingMap((prev) => {
        let changed = false;
        const next = { ...prev };
        for (const key of Object.keys(next)) {
          if (key.startsWith(`${deletedId}::`)) {
            delete next[key];
            changed = true;
          }
        }
        return changed ? next : prev;
      });

      setErrorMap((prev) => {
        let changed = false;
        const next = { ...prev };
        for (const key of Object.keys(next)) {
          if (key.startsWith(`${deletedId}::`)) {
            delete next[key];
            changed = true;
          }
        }
        return changed ? next : prev;
      });
    };

    window.addEventListener('datalens:dataset-deleted', handleDatasetDeleted);
    return () => window.removeEventListener('datalens:dataset-deleted', handleDatasetDeleted);
  }, []);

  // Component unmount cleanup: abort all in-flight controllers
  useEffect(() => {
    return () => {
      for (const req of inFlightRequestsRef.current.values()) {
        req.abortController.abort();
      }
      inFlightRequestsRef.current.clear();
    };
  }, []);

  // Active Session & Thread resolution
  const activeSession = useMemo(() => {
    return sessionsByDataset[activeDatasetId] || {
      activeThreadId: 'default',
      threads: [createDefaultThread(1)],
    };
  }, [sessionsByDataset, activeDatasetId]);

  const activeThread = useMemo(() => {
    return (
      activeSession.threads.find((t) => t.id === activeSession.activeThreadId) ||
      activeSession.threads[0] ||
      createDefaultThread(1)
    );
  }, [activeSession]);

  const messages = activeThread.messages;

  // Composite key for thread-scoped loading and error tracking
  const activeCompositeKey = `${activeDatasetId}::${activeThread.id}`;
  const loading = Boolean(loadingMap[activeCompositeKey]);
  const error = errorMap[activeCompositeKey] || null;

  // ── Actions ────────────────────────────────────────────────────────────────

  /**
   * Starts a new conversation thread within the active dataset session.
   * Activates it immediately and preserves all existing threads.
   */
  const createThread = useCallback(() => {
    setSessionsByDataset((prev) => {
      const session = prev[activeDatasetId] || createDefaultSession(1);
      const nextIndex = session.threads.length + 1;
      const newThread = createDefaultThread(nextIndex);
      return {
        ...prev,
        [activeDatasetId]: {
          activeThreadId: newThread.id,
          threads: [...session.threads, newThread],
        },
      };
    });
  }, [activeDatasetId]);

  /**
   * Switches to an existing thread within the active dataset session.
   * Restores its messages and request state without aborting background requests in other threads.
   */
  const switchThread = useCallback((threadId) => {
    setSessionsByDataset((prev) => {
      const session = prev[activeDatasetId];
      if (!session) return prev;
      const targetExists = session.threads.some((t) => t.id === threadId);
      if (!targetExists) return prev;
      return {
        ...prev,
        [activeDatasetId]: {
          ...session,
          activeThreadId: threadId,
        },
      };
    });
  }, [activeDatasetId]);

  /**
   * Prunes an individual turn (user prompt + assistant response).
   * Aborts in-flight request if the turn is pending, and excises it from state.
   */
  const deleteTurn = useCallback((turnId) => {
    if (!turnId) return;

    // 1. Abort if this turn has an in-flight request
    const inFlight = inFlightRequestsRef.current.get(turnId);
    if (inFlight) {
      inFlight.abortController.abort();
      inFlightRequestsRef.current.delete(turnId);
      setLoadingMap((prev) => {
        const next = { ...prev };
        delete next[`${inFlight.datasetId}::${inFlight.threadId}`];
        return next;
      });
    }

    // 2. Remove all messages matching turnId from active thread
    setSessionsByDataset((prev) => {
      const session = prev[activeDatasetId];
      if (!session) return prev;
      const updatedThreads = session.threads.map((t) => {
        if (t.id !== session.activeThreadId) return t;
        return {
          ...t,
          updatedAt: new Date().toISOString(),
          messages: t.messages.filter((m) => m.turnId !== turnId),
        };
      });
      return {
        ...prev,
        [activeDatasetId]: {
          ...session,
          threads: updatedThreads,
        },
      };
    });

    // 3. Clear active thread error if any
    setErrorMap((prev) => {
      if (!prev[activeCompositeKey]) return prev;
      const next = { ...prev };
      delete next[activeCompositeKey];
      return next;
    });
  }, [activeDatasetId, activeCompositeKey]);

  /**
   * Resets only the active conversation thread.
   * Clears its messages while strictly preserving sibling exploration threads.
   */
  const resetActiveThread = useCallback(() => {
    // Abort any in-flight requests in the active thread
    for (const [turnId, req] of inFlightRequestsRef.current.entries()) {
      if (req.datasetId === activeDatasetId && req.threadId === activeThread.id) {
        req.abortController.abort();
        inFlightRequestsRef.current.delete(turnId);
      }
    }

    setLoadingMap((prev) => {
      if (!prev[activeCompositeKey]) return prev;
      const next = { ...prev };
      delete next[activeCompositeKey];
      return next;
    });

    setErrorMap((prev) => {
      if (!prev[activeCompositeKey]) return prev;
      const next = { ...prev };
      delete next[activeCompositeKey];
      return next;
    });

    setSessionsByDataset((prev) => {
      const session = prev[activeDatasetId];
      if (!session) return prev;
      const updatedThreads = session.threads.map((t) => {
        if (t.id !== session.activeThreadId) return t;
        return {
          ...t,
          updatedAt: new Date().toISOString(),
          messages: [],
        };
      });
      return {
        ...prev,
        [activeDatasetId]: {
          ...session,
          threads: updatedThreads,
        },
      };
    });

    lastQuestionRef.current = '';
  }, [activeDatasetId, activeThread.id, activeCompositeKey]);

  /**
   * Backward-compatible alias for resetActiveThread.
   */
  const resetChat = resetActiveThread;

  /**
   * Clears active thread error.
   */
  const clearError = useCallback(() => {
    setErrorMap((prev) => {
      if (!prev[activeCompositeKey]) return prev;
      const next = { ...prev };
      delete next[activeCompositeKey];
      return next;
    });
  }, [activeCompositeKey]);

  /**
   * Submits a user question to the AI Copilot.
   */
  const sendMessage = useCallback(
    async (question) => {
      const trimmedQuestion = question?.trim();
      if (!trimmedQuestion) return;

      const targetThreadId = activeThread.id;
      const threadCompositeKey = `${activeDatasetId}::${targetThreadId}`;

      // Prevent duplicate submission in this specific thread
      if (loadingMap[threadCompositeKey]) return;

      if (!datasetInfo?.dataset_id) {
        setErrorMap((prev) => ({
          ...prev,
          [threadCompositeKey]: 'No dataset loaded. Please upload a dataset first.',
        }));
        return;
      }

      const requestDatasetId = datasetInfo.dataset_id;
      const requestUserId = currentUserIdRef.current;
      const requestSessionGeneration = currentSessionGenerationRef.current;
      lastQuestionRef.current = trimmedQuestion;

      // Generate stable IDs
      const nowIso = new Date().toISOString();
      const messageId = `msg-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      const turnId = `turn-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

      const userMsg = {
        id: messageId,
        turnId,
        role: 'user',
        content: trimmedQuestion,
        status: 'pending',
        timestamp: nowIso,
      };

      // Create turn-scoped AbortController
      const abortController = new AbortController();
      inFlightRequestsRef.current.set(turnId, {
        turnId,
        threadId: targetThreadId,
        datasetId: requestDatasetId,
        userId: requestUserId,
        sessionGeneration: requestSessionGeneration,
        abortController,
      });

      // Optimistically append user message and auto-derive title if first turn
      setSessionsByDataset((prev) => {
        const session = prev[requestDatasetId] || createDefaultSession(1);
        const updatedThreads = session.threads.map((t) => {
          if (t.id !== targetThreadId) return t;

          // Auto-title derived from prompt if still default title
          let title = t.title;
          if (t.messages.length === 0 && (t.title.startsWith('Exploration ') || !t.title)) {
            title = trimmedQuestion.slice(0, 24).trim();
            if (trimmedQuestion.length > 24) title += '…';
          }

          return {
            ...t,
            title,
            updatedAt: nowIso,
            messages: [...t.messages, userMsg],
          };
        });

        return {
          ...prev,
          [requestDatasetId]: {
            ...session,
            threads: updatedThreads,
          },
        };
      });

      // Mark this specific thread as loading
      setLoadingMap((prev) => ({ ...prev, [threadCompositeKey]: true }));
      setErrorMap((prev) => {
        if (!prev[threadCompositeKey]) return prev;
        const next = { ...prev };
        delete next[threadCompositeKey];
        return next;
      });

      try {
        // Build turn-aware history: at most the last 2 completed pairs (4 messages)
        const currentMessages = activeThread.messages;
        const history = buildTurnAwareHistory(currentMessages, 2);

        const resp = await apiClient.post(
          '/chat',
          {
            question: trimmedQuestion,
            dataset_id: requestDatasetId,
            history,
            filters: filters || {},
          },
          { signal: abortController.signal }
        );

        // Verification Gate 1: Check dataset still active
        if (currentDatasetIdRef.current !== requestDatasetId) {
          return;
        }

        // Verification Gate 2: Check request not aborted, pruned, or from an expired session
        const inFlight = inFlightRequestsRef.current.get(turnId);
        const activeSessionGen = auth?.getSessionGeneration
          ? auth.getSessionGeneration()
          : currentSessionGenerationRef.current;
        currentSessionGenerationRef.current = activeSessionGen;

        if (
          !inFlight ||
          inFlight.userId !== currentUserIdRef.current ||
          inFlight.sessionGeneration !== currentSessionGenerationRef.current
        ) {
          return;
        }

        const data = resp.data || {};
        const assistantMsg = {
          id: `msg-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          turnId,
          role: 'assistant',
          content: data.answer || data.response || 'No response returned from assistant.',
          status: 'resolved',
          citations: Array.isArray(data.citations) ? data.citations : [],
          analytics: data.analytics || null,
          mode: data.mode || (data.analytics ? 'analytics' : 'rag'),
          tokens: data.semantic_tokens || null,
          calculationTrace: data.calculation_trace || null,
          dataset_id: data.dataset_id || requestDatasetId,
          timestamp: new Date().toISOString(),
        };

        // Immutably update originating thread (even if active thread switched!)
        setSessionsByDataset((prev) => {
          const session = prev[requestDatasetId];
          if (!session) return prev;

          const updatedThreads = session.threads.map((t) => {
            if (t.id !== targetThreadId) return t;

            // Verification Gate 3: Check turn was not pruned while in flight
            const turnExists = t.messages.some((m) => m.turnId === turnId);
            if (!turnExists) {
              return t; // Discard late response
            }

            // Transition user message to 'resolved' and append assistant message
            const updatedMessages = t.messages.map((m) =>
              m.turnId === turnId && m.role === 'user'
                ? { ...m, status: 'resolved' }
                : m
            );

            return {
              ...t,
              updatedAt: new Date().toISOString(),
              messages: [...updatedMessages, assistantMsg],
            };
          });

          return {
            ...prev,
            [requestDatasetId]: {
              ...session,
              threads: updatedThreads,
            },
          };
        });
      } catch (e) {
        if (axios.isCancel(e) || e.name === 'CanceledError' || e.name === 'AbortError') {
          // Interrupted by prune, dataset switch, or clear; do not set error
          return;
        }

        const activeSessionGen = auth?.getSessionGeneration
          ? auth.getSessionGeneration()
          : currentSessionGenerationRef.current;
        currentSessionGenerationRef.current = activeSessionGen;

        // If dataset, user, and session generation match, mark turn as error and set error for ErrorRecoveryCard
        if (
          currentDatasetIdRef.current === requestDatasetId &&
          currentUserIdRef.current === requestUserId &&
          currentSessionGenerationRef.current === requestSessionGeneration
        ) {
          const parsed = parseApiError(e, 'Failed to send message');
          setErrorMap((prev) => ({
            ...prev,
            [threadCompositeKey]: parsed,
          }));

          setSessionsByDataset((prev) => {
            const session = prev[requestDatasetId];
            if (!session) return prev;
            const updatedThreads = session.threads.map((t) => {
              if (t.id !== targetThreadId) return t;
              return {
                ...t,
                messages: t.messages.map((m) =>
                  m.turnId === turnId ? { ...m, status: 'error' } : m
                ),
              };
            });
            return {
              ...prev,
              [requestDatasetId]: { ...session, threads: updatedThreads },
            };
          });
        }
      } finally {
        inFlightRequestsRef.current.delete(turnId);
        setLoadingMap((prev) => {
          if (!prev[threadCompositeKey]) return prev;
          const next = { ...prev };
          delete next[threadCompositeKey];
          return next;
        });
      }
    },
    [activeThread, activeDatasetId, datasetInfo, filters, loadingMap]
  );

  const retryLastMessage = useCallback(() => {
    if (lastQuestionRef.current && !loading) {
      sendMessage(lastQuestionRef.current);
    }
  }, [sendMessage, loading]);

  return {
    // Current Active Thread Messages & Data
    messages,
    activeThreadId: activeThread.id,
    activeThreadTitle: activeThread.title,
    threads: activeSession.threads,

    // Actions
    sendMessage,
    retryLastMessage,
    resetChat,
    resetActiveThread,
    createThread,
    switchThread,
    deleteTurn,

    // States
    loading,
    error,
    clearError,
    lastQuestion: lastQuestionRef.current,
  };
};
