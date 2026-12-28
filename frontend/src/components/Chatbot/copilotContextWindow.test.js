import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

describe('DL-GAP-11: Conversational Context Window & State Reset Controls (Chatbot Component Contract)', () => {
  const chatbotPath = path.resolve(__dirname, 'Chatbot.jsx');
  const chatbotSource = fs.readFileSync(chatbotPath, 'utf-8');

  // ---------------------------------------------------------------------------
  // 1. Thread Management & Actions
  // ---------------------------------------------------------------------------
  describe('Thread Switcher & Management Controls', () => {
    test('declares thread selector with data-testid, aria-haspopup="listbox", and aria-expanded', () => {
      assert.match(chatbotSource, /data-testid="copilot-thread-selector"/);
      assert.match(chatbotSource, /aria-haspopup="listbox"/);
      assert.match(chatbotSource, /aria-expanded=\{isThreadDropdownOpen\}/);
      assert.match(chatbotSource, /aria-label="Conversation threads"/);
    });

    test('declares New Thread button with data-testid and accessible label', () => {
      assert.match(chatbotSource, /data-testid="copilot-new-thread-btn"/);
      assert.match(chatbotSource, /aria-label="Create new conversation thread"/);
      assert.match(chatbotSource, /title="New Thread"/);
      assert.match(chatbotSource, /createThread\(\)/);
    });

    test('renders thread dropdown items with role="option", aria-selected, and testids', () => {
      assert.match(chatbotSource, /role="listbox"/);
      assert.match(chatbotSource, /role="option"/);
      assert.match(chatbotSource, /aria-selected=\{isSelected\}/);
      assert.match(chatbotSource, /data-testid=\{`thread-item-\$\{t\.id\}`\}/);
      assert.match(chatbotSource, /switchThread\(t\.id\)/);
    });
  });

  // ---------------------------------------------------------------------------
  // 2. Scoped Reset Control
  // ---------------------------------------------------------------------------
  describe('Scoped Reset Control', () => {
    test('declares scoped reset button targeting active thread only', () => {
      assert.match(chatbotSource, /data-testid="copilot-reset-thread-btn"/);
      assert.match(chatbotSource, /title="Clear active thread"/);
      assert.match(chatbotSource, /aria-label="Clear active thread"/);
      assert.match(chatbotSource, /resetActiveThread/);
    });
  });

  // ---------------------------------------------------------------------------
  // 3. Turn-Level Pruning Control
  // ---------------------------------------------------------------------------
  describe('Turn-Level Pruning Action', () => {
    test('declares delete turn button on user message bubbles with aria-label', () => {
      assert.match(chatbotSource, /data-testid="delete-turn-btn"/);
      assert.match(chatbotSource, /aria-label="Delete this turn from conversation context"/);
      assert.match(chatbotSource, /title="Delete this turn from conversation context"/);
      assert.match(chatbotSource, /deleteTurn\(msg\.turnId\)/);
    });
  });

  // ---------------------------------------------------------------------------
  // 4. Context Telemetry Bar (Context Pill)
  // ---------------------------------------------------------------------------
  describe('Context Pill Telemetry & Row Scope', () => {
    test('declares context bar container with data-testid="copilot-context-bar"', () => {
      assert.match(chatbotSource, /data-testid="copilot-context-bar"/);
    });

    test('declares token telemetry count with data-testid and estimation disclosure', () => {
      assert.match(chatbotSource, /data-testid="copilot-context-token-count"/);
      assert.match(chatbotSource, /formatTokenEstimate\(estimateHistoryTokens\(messages,\s*2\)\)/);
      assert.match(chatbotSource, /History tokens estimated via character heuristic/);
      assert.match(chatbotSource, /Excludes system instructions, schema, and RAG retrieval chunks/);
    });

    test('declares scoped row count with data-testid and formatScopeRowCount utility', () => {
      assert.match(chatbotSource, /data-testid="copilot-context-row-count"/);
      assert.match(chatbotSource, /formatScopeRowCount\(datasetInfo,\s*filters,\s*filteredTotal,\s*dataLoading\)/);
    });
  });

  // ---------------------------------------------------------------------------
  // 5. Message Reconciliation & Status Indication
  // ---------------------------------------------------------------------------
  describe('Message Reconciliation Keys & Status Indicators', () => {
    test('uses stable message ID key instead of array index for DOM reconciliation', () => {
      assert.match(chatbotSource, /key=\{msg\.id \|\| `\$\{msg\.turnId\}-\$\{msg\.role\}`\}/);
      // Verify raw key={idx} is not used for message list mapping
      assert.doesNotMatch(chatbotSource, /messages\.map\(\(msg,\s*idx\)\s*=>\s*\(\s*<div\s+key=\{idx\}/);
    });

    test('displays visual status indicator for cancelled turns', () => {
      assert.match(chatbotSource, /data-testid="copilot-turn-cancelled"/);
      assert.match(chatbotSource, /Request cancelled \(dataset switched or interrupted\)/);
    });

    test('displays pending sending indicator when message is in-flight', () => {
      assert.match(chatbotSource, /msg\.status === 'pending'/);
      assert.match(chatbotSource, /Sending\.\.\./);
    });
  });

  // ---------------------------------------------------------------------------
  // 6. Hook & Data Context Integration
  // ---------------------------------------------------------------------------
  describe('Hook & Context Integration', () => {
    test('consumes activeThreadId, activeThreadTitle, threads, and deleteTurn from useChat', () => {
      assert.match(chatbotSource, /activeThreadId/);
      assert.match(chatbotSource, /activeThreadTitle/);
      assert.match(chatbotSource, /threads/);
      assert.match(chatbotSource, /createThread/);
      assert.match(chatbotSource, /switchThread/);
      assert.match(chatbotSource, /deleteTurn/);
      assert.match(chatbotSource, /resetActiveThread/);
    });

    test('consumes filters and filteredTotal safely from useData', () => {
      assert.match(chatbotSource, /filters/);
      assert.match(chatbotSource, /filteredTotal/);
      assert.match(chatbotSource, /dataLoading/);
    });
  });
});

