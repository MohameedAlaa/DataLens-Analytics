import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  buildTurnAwareHistory,
  estimateHistoryTokens,
  formatTokenEstimate,
  formatScopeRowCount,
} from './tokenEstimator.js';

describe('DL-GAP-11: Token Estimator & Turn-Aware History Utility', () => {
  describe('buildTurnAwareHistory()', () => {
    test('returns empty array for empty or non-array inputs', () => {
      assert.deepEqual(buildTurnAwareHistory([]), []);
      assert.deepEqual(buildTurnAwareHistory(null), []);
      assert.deepEqual(buildTurnAwareHistory(undefined), []);
    });

    test('excludes pending or incomplete turns (user message without resolved assistant)', () => {
      const messages = [
        { id: 'm1', turnId: 't1', role: 'user', content: 'What is salary?', status: 'pending' },
      ];
      assert.deepEqual(buildTurnAwareHistory(messages), []);
    });

    test('excludes turns with error status', () => {
      const messages = [
        { id: 'm1', turnId: 't1', role: 'user', content: 'What is salary?', status: 'error' },
        { id: 'm2', turnId: 't1', role: 'assistant', content: 'Rate limit error', status: 'error' },
      ];
      assert.deepEqual(buildTurnAwareHistory(messages), []);
    });

    test('excludes turns with cancelled status', () => {
      const messages = [
        { id: 'm1', turnId: 't1', role: 'user', content: 'Compute mean', status: 'cancelled' },
      ];
      assert.deepEqual(buildTurnAwareHistory(messages), []);
    });

    test('excludes orphan assistant messages without a matching user turn', () => {
      const messages = [
        { id: 'm1', turnId: 't1', role: 'assistant', content: 'Orphan answer', status: 'resolved' },
      ];
      assert.deepEqual(buildTurnAwareHistory(messages), []);
    });

    test('returns complete chronological pair for 1 resolved turn', () => {
      const messages = [
        { id: 'm1', turnId: 't1', role: 'user', content: 'Show mean salary', status: 'resolved' },
        { id: 'm2', turnId: 't1', role: 'assistant', content: 'Mean salary is $95,000.', status: 'resolved' },
      ];
      const result = buildTurnAwareHistory(messages);
      assert.equal(result.length, 2);
      assert.deepEqual(result, [
        { role: 'user', content: 'Show mean salary' },
        { role: 'assistant', content: 'Mean salary is $95,000.' },
      ]);
    });

    test('selects at most the last 2 complete turn pairs (4 messages) when 3 complete turns exist', () => {
      const messages = [
        { id: 'm1', turnId: 't1', role: 'user', content: 'Question 1', status: 'resolved' },
        { id: 'm2', turnId: 't1', role: 'assistant', content: 'Answer 1', status: 'resolved' },
        { id: 'm3', turnId: 't2', role: 'user', content: 'Question 2', status: 'resolved' },
        { id: 'm4', turnId: 't2', role: 'assistant', content: 'Answer 2', status: 'resolved' },
        { id: 'm5', turnId: 't3', role: 'user', content: 'Question 3', status: 'resolved' },
        { id: 'm6', turnId: 't3', role: 'assistant', content: 'Answer 3', status: 'resolved' },
      ];
      const result = buildTurnAwareHistory(messages, 2);
      assert.equal(result.length, 4);
      assert.deepEqual(result, [
        { role: 'user', content: 'Question 2' },
        { role: 'assistant', content: 'Answer 2' },
        { role: 'user', content: 'Question 3' },
        { role: 'assistant', content: 'Answer 3' },
      ]);
    });

    test('turn pruning: deleting Turn 1 leaves complete Turn 2 pair in outgoing history', () => {
      // Thread had T1 and T2, but T1 was deleted from state
      const messagesAfterPruning = [
        { id: 'm3', turnId: 't2', role: 'user', content: 'Question 2', status: 'resolved' },
        { id: 'm4', turnId: 't2', role: 'assistant', content: 'Answer 2', status: 'resolved' },
      ];
      const result = buildTurnAwareHistory(messagesAfterPruning);
      assert.equal(result.length, 2);
      assert.deepEqual(result, [
        { role: 'user', content: 'Question 2' },
        { role: 'assistant', content: 'Answer 2' },
      ]);
    });
  });

  describe('estimateHistoryTokens()', () => {
    test('returns 0 for empty messages or history', () => {
      assert.equal(estimateHistoryTokens([]), 0);
      assert.equal(estimateHistoryTokens(null), 0);
    });

    test('calculates ceil(totalChars / 4) strictly over eligible history turns', () => {
      const messages = [
        { id: 'm1', turnId: 't1', role: 'user', content: '1234', status: 'resolved' }, // 4 chars
        { id: 'm2', turnId: 't1', role: 'assistant', content: '12345678', status: 'resolved' }, // 8 chars -> total 12 chars -> 3 tokens
      ];
      assert.equal(estimateHistoryTokens(messages), 3);
    });

    test('only includes the last 2 completed turns in the estimate', () => {
      const messages = [
        { id: 'm1', turnId: 't1', role: 'user', content: 'A'.repeat(40), status: 'resolved' }, // Oldest turn - excluded by maxTurnPairs=2
        { id: 'm2', turnId: 't1', role: 'assistant', content: 'B'.repeat(40), status: 'resolved' },
        { id: 'm3', turnId: 't2', role: 'user', content: 'C'.repeat(16), status: 'resolved' }, // 16 chars
        { id: 'm4', turnId: 't2', role: 'assistant', content: 'D'.repeat(24), status: 'resolved' }, // 24 chars
        { id: 'm5', turnId: 't3', role: 'user', content: 'E'.repeat(20), status: 'resolved' }, // 20 chars
        { id: 'm6', turnId: 't3', role: 'assistant', content: 'F'.repeat(20), status: 'resolved' }, // 20 chars
      ];
      // Eligible: t2 (16+24=40) + t3 (20+20=40) = 80 chars -> 80/4 = 20 tokens
      assert.equal(estimateHistoryTokens(messages, 2), 20);
    });
  });

  describe('formatTokenEstimate()', () => {
    test('formats token count with approximate symbol and history descriptor', () => {
      assert.equal(formatTokenEstimate(0), '~0 tokens (history)');
      assert.equal(formatTokenEstimate(142), '~142 tokens (history)');
    });
  });

  describe('formatScopeRowCount()', () => {
    test('returns "Filtering rows..." when filter query is in-flight', () => {
      const result = formatScopeRowCount({ shape: [1000, 5] }, { age: [20, 30] }, 250, true);
      assert.equal(result, 'Filtering rows...');
    });

    test('returns full dataset row count when no filters are active', () => {
      const result = formatScopeRowCount({ shape: [5000, 10] }, {}, null, false);
      assert.equal(result, '5,000 rows');
    });

    test('returns filtered row count with (filtered) badge when filters are active', () => {
      const result = formatScopeRowCount({ shape: [5000, 10] }, { department: ['Sales'] }, 840, false);
      assert.equal(result, '840 rows (filtered)');
    });

    test('returns "Scope unavailable" when filters are active but filteredTotal is null', () => {
      const result = formatScopeRowCount({ shape: [5000, 10] }, { department: ['Sales'] }, null, false);
      assert.equal(result, 'Scope unavailable');
    });
  });
});

