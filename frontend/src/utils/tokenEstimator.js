/**
 * DL-GAP-11: Token Estimation and Turn-Aware History Construction Utility
 *
 * Implements client-side conversation context calculations:
 * 1. buildTurnAwareHistory: Selects at most the last 2 complete, resolved turn pairs
 *    (4 messages total), ensuring no orphan assistant messages and zero broken turns.
 * 2. estimateHistoryTokens: Calculates dependency-free character-based token approximation
 *    (~4 chars per token) strictly over the eligible conversation history messages.
 * 3. formatScopeRowCount: Authoritatively determines row count in scope for the Context Pill.
 */

/**
 * Builds chronological turn-aware history payload for the backend /chat endpoint.
 * Selects at most `maxTurnPairs` complete (user, assistant) pairs.
 * 
 * Guarantees:
 * - Every assistant message is paired with its originating user question.
 * - Slicing is performed on turn boundaries, never on raw message indices.
 * - Excludes pending, failed, cancelled, or orphan turns.
 * - Aligns with backend PromptBuilder history[-4:] contract.
 *
 * @param {Array<object>} messages - Message objects from the active thread
 * @param {number} [maxTurnPairs=2] - Maximum number of completed turn pairs (default: 2 pairs = 4 messages)
 * @returns {Array<{role: 'user'|'assistant', content: string}>} Outgoing history payload
 */
export function buildTurnAwareHistory(messages = [], maxTurnPairs = 2) {
  if (!Array.isArray(messages) || messages.length === 0) {
    return [];
  }

  // Preserve message ordering by tracking first occurrence of each turnId
  const turnMap = new Map();

  for (const msg of messages) {
    if (!msg || !msg.turnId) continue;
    // Omit error or cancelled messages from eligible turns
    if (msg.status === 'error' || msg.status === 'cancelled') continue;

    if (!turnMap.has(msg.turnId)) {
      turnMap.set(msg.turnId, { user: null, assistant: null, index: messages.indexOf(msg) });
    }

    const turn = turnMap.get(msg.turnId);
    if (msg.role === 'user' && typeof msg.content === 'string' && msg.content.trim()) {
      turn.user = msg;
    } else if (
      msg.role === 'assistant' &&
      msg.status === 'resolved' &&
      typeof msg.content === 'string' &&
      msg.content.trim()
    ) {
      turn.assistant = msg;
    }
  }

  // Filter to only complete, paired turns
  const completeTurns = [];
  for (const turn of turnMap.values()) {
    if (turn.user && turn.assistant) {
      completeTurns.push(turn);
    }
  }

  // Sort by original chronological order
  completeTurns.sort((a, b) => a.index - b.index);

  // Take up to the last maxTurnPairs
  const selectedTurns = completeTurns.slice(-maxTurnPairs);

  // Flatten into chronological message sequence
  const historyPayload = [];
  for (const turn of selectedTurns) {
    historyPayload.push({ role: 'user', content: turn.user.content });
    historyPayload.push({ role: 'assistant', content: turn.assistant.content });
  }

  return historyPayload;
}

/**
 * Estimates token count for the eligible conversation history context window.
 * Strictly measures only the messages that will enter the backend prompt payload.
 *
 * Uses standard heuristic of ~4 characters per token for English & tabular text.
 *
 * @param {Array<object>} messagesOrHistory - Thread messages or pre-built history array
 * @param {number} [maxTurnPairs=2] - Turn pairs to include if raw messages provided
 * @returns {number} Estimated token count (integer >= 0)
 */
export function estimateHistoryTokens(messagesOrHistory = [], maxTurnPairs = 2) {
  if (!Array.isArray(messagesOrHistory) || messagesOrHistory.length === 0) {
    return 0;
  }

  let historyItems = messagesOrHistory;
  // If raw thread messages passed (has turnId or role not yet filtered)
  const isRawMessages = messagesOrHistory.some((m) => m && (m.turnId || m.status));
  if (isRawMessages) {
    historyItems = buildTurnAwareHistory(messagesOrHistory, maxTurnPairs);
  }

  if (historyItems.length === 0) {
    return 0;
  }

  let totalChars = 0;
  for (const item of historyItems) {
    if (item && typeof item.content === 'string') {
      totalChars += item.content.length;
    }
  }

  return Math.ceil(totalChars / 4);
}

/**
 * Formats token count display string with honest approximation disclosure.
 *
 * @param {number} tokenCount
 * @returns {string} Formatted string, e.g. "~120 tokens (history)"
 */
export function formatTokenEstimate(tokenCount) {
  const count = Math.max(0, Number(tokenCount) || 0);
  return `~${count.toLocaleString()} tokens (history)`;
}

/**
 * Computes authoritative row count string for the Context Pill based on DataContext semantics.
 *
 * Sourcing logic:
 * - When filters are recalculating: "Filtering rows..."
 * - When filters are active (Object.keys(filters).length > 0):
 *     - If filteredTotal is a valid number: "${filteredTotal.toLocaleString()} rows (filtered)"
 *     - Else: "Scope unavailable"
 * - When no filters active: "${totalRows.toLocaleString()} rows"
 *
 * @param {object} datasetInfo - DataContext dataset metadata
 * @param {object} filters - Active filter dictionary
 * @param {number|null} filteredTotal - Server-side matching row count from /filter
 * @param {boolean} [filterLoading=false] - Whether a filter query is in-flight
 * @returns {string} User-facing row count scope string
 */
export function formatScopeRowCount(datasetInfo, filters, filteredTotal, filterLoading = false) {
  if (filterLoading) {
    return 'Filtering rows...';
  }

  const hasActiveFilters = filters && typeof filters === 'object' && Object.keys(filters).length > 0;

  if (hasActiveFilters) {
    if (typeof filteredTotal === 'number' && !isNaN(filteredTotal)) {
      return `${filteredTotal.toLocaleString()} rows (filtered)`;
    }
    return 'Scope unavailable';
  }

  const rawTotal = datasetInfo?.shape?.[0] ?? datasetInfo?.row_count ?? 0;
  return `${Number(rawTotal).toLocaleString()} rows`;
}

