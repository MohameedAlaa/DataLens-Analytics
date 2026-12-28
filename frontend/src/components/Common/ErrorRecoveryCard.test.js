import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseApiError } from '../../utils/apiClient.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

describe('WP 6.4 / DL-GAP-08: Actionable Error Recovery Cards', () => {
  describe('Structured Error Parsing (parseApiError)', () => {
    test('HTTP 400 upload error maps to upload category with sample switch and guidance actions', () => {
      const mockError = {
        response: {
          status: 400,
          data: {
            error: 'validation_error',
            detail: 'Failed to parse CSV file structure. Please ensure it is a valid CSV formatted file.',
            category: 'upload',
            retryable: false,
            recovery_actions: [
              { action: 'select_file', label: 'Choose Another File' },
              { action: 'switch_sample', label: 'Explore with Sample Dataset' },
              { action: 'format_guidance', label: 'CSV Format Guidance' },
            ],
            request_id: 'req-upload-123',
          },
        },
        config: { url: '/api/upload' },
      };

      const parsed = parseApiError(mockError);
      assert.equal(parsed.category, 'upload');
      assert.equal(parsed.status, 400);
      assert.equal(parsed.retryable, false);
      assert.equal(parsed.title, 'Dataset Upload Failed');
      assert.equal(parsed.operation, 'Dataset Ingestion');
      assert.equal(parsed.requestId, 'req-upload-123');
      assert.equal(parsed.recoveryActions.length, 3);
      assert.ok(parsed.recoveryActions.some((a) => a.action === 'switch_sample'));
      assert.ok(parsed.recoveryActions.some((a) => a.action === 'format_guidance'));
    });

    test('HTTP 422 validation error maps to validation category with correct_input action', () => {
      const mockError = {
        response: {
          status: 422,
          data: {
            error: 'validation_error',
            detail: ['body.limit: Input should be greater than or equal to 1'],
            category: 'validation',
            retryable: false,
            recovery_actions: [{ action: 'correct_input', label: 'Review and correct submitted fields' }],
          },
        },
      };

      const parsed = parseApiError(mockError);
      assert.equal(parsed.category, 'validation');
      assert.equal(parsed.status, 422);
      assert.equal(parsed.retryable, false);
      assert.equal(parsed.title, 'Validation Error');
      assert.ok(parsed.message.includes('Input should be greater than or equal to 1'));
    });

    test('HTTP 429 rate limit error maps to ai_rate_limit category with retry_prompt action', () => {
      const mockError = {
        response: {
          status: 429,
          data: {
            error: 'http_error',
            detail: 'AI backend is rate limiting requests. Please wait a moment and try again.',
            category: 'ai_rate_limit',
            retryable: true,
            recovery_actions: [{ action: 'retry_prompt', label: 'Retry Query' }],
          },
        },
        config: { url: '/api/chat' },
      };

      const parsed = parseApiError(mockError);
      assert.equal(parsed.category, 'ai_rate_limit');
      assert.equal(parsed.status, 429);
      assert.equal(parsed.retryable, true);
      assert.equal(parsed.title, 'AI Copilot Rate Limit Exceeded');
      assert.equal(parsed.operation, 'AI Copilot');
      assert.ok(parsed.recoveryActions.some((a) => a.action === 'retry_prompt'));
    });

    test('HTTP 504 gateway timeout maps to timeout category with retry_operation action', () => {
      const mockError = {
        response: {
          status: 504,
          data: {
            error: 'http_error',
            detail: 'Gateway timeout waiting for upstream analytics engine.',
            category: 'timeout',
            retryable: true,
            recovery_actions: [{ action: 'retry_operation', label: 'Retry Operation' }],
          },
        },
      };

      const parsed = parseApiError(mockError);
      assert.equal(parsed.category, 'timeout');
      assert.equal(parsed.status, 504);
      assert.equal(parsed.retryable, true);
      assert.equal(parsed.title, 'Request Timed Out');
      assert.ok(parsed.recoveryActions.some((a) => a.action === 'retry_operation'));
    });

    test('HTTP 500 calculation error maps to calculation category and preserves data safety', () => {
      const mockError = {
        response: {
          status: 500,
          data: {
            error: 'http_error',
            detail: 'Failed to compute dataset statistics.',
            category: 'calculation',
            retryable: true,
            recovery_actions: [
              { action: 'retry_operation', label: 'Retry Calculation' },
              { action: 'switch_sample', label: 'Try Sample Dataset' },
            ],
            request_id: 'calc-err-789',
          },
        },
        config: { url: '/api/stats/ds-123' },
      };

      const parsed = parseApiError(mockError);
      assert.equal(parsed.category, 'calculation');
      assert.equal(parsed.status, 500);
      assert.equal(parsed.retryable, true);
      assert.equal(parsed.title, 'Analytics Calculation Failed');
      assert.equal(parsed.requestId, 'calc-err-789');
    });

    test('Network timeout / abort code ECONNABORTED infers timeout category', () => {
      const mockError = {
        code: 'ECONNABORTED',
        message: 'timeout of 30000ms exceeded',
      };

      const parsed = parseApiError(mockError);
      assert.equal(parsed.category, 'timeout');
      assert.equal(parsed.status, 504);
      assert.equal(parsed.retryable, true);
      assert.ok(parsed.recoveryActions.some((a) => a.action === 'retry_operation'));
    });

    test('Network failure without response maps to network category and retry action', () => {
      const mockError = {
        message: 'Network Error',
        isAxiosError: true,
      };

      const parsed = parseApiError(mockError);
      assert.equal(parsed.category, 'network');
      assert.equal(parsed.status, null);
      assert.equal(parsed.retryable, true);
      assert.equal(parsed.title, 'Connection Error');
      assert.ok(parsed.recoveryActions.some((a) => a.action === 'retry_operation'));
    });

    test('Unknown error without status provides safe fallback recovery actions', () => {
      const mockError = new Error('Something broke');
      const parsed = parseApiError(mockError);
      assert.equal(parsed.category, 'general');
      assert.equal(parsed.status, null);
      assert.equal(parsed.retryable, false);
      assert.ok(parsed.recoveryActions.some((a) => a.action === 'switch_sample'));
    });
  });

  describe('ErrorRecoveryCard Component Source Code & WCAG Accessibility Contract', () => {
    const cardComponentPath = path.resolve(__dirname, 'ErrorRecoveryCard.jsx');
    const cardCode = fs.readFileSync(cardComponentPath, 'utf8');

    test('declares accessible role="alert" and aria-live="polite"', () => {
      assert.match(cardCode, /role="alert"/);
      assert.match(cardCode, /aria-live="polite"/);
      assert.match(cardCode, /data-testid="error-recovery-card"/);
    });

    test('implements dark graphite visual styling and semantic status badges', () => {
      assert.match(cardCode, /border-terracotta-500\/30|border-rose-500\/30/);
      assert.match(cardCode, /HTTP \{status\}/);
      assert.match(cardCode, /Recoverable/);
    });

    test('provides dismiss button with aria-label and testid', () => {
      assert.match(cardCode, /data-testid="dismiss-error-btn"/);
      assert.match(cardCode, /aria-label="Dismiss error card"/);
    });

    test('implements format guidance toggle and interactive explanation accordion', () => {
      assert.match(cardCode, /data-testid="action-format-guidance"/);
      assert.match(cardCode, /data-testid="csv-format-guidance-panel"/);
      assert.match(cardCode, /Valid Tabular File Guidelines/);
      assert.match(cardCode, /Header Row/);
      assert.match(cardCode, /UTF-8/);
    });

    test('supports all canonical recovery action types', () => {
      assert.match(cardCode, /switch_sample/);
      assert.match(cardCode, /select_file/);
      assert.match(cardCode, /retry_prompt/);
      assert.match(cardCode, /retry_operation/);
    });

    test('handles retrying loading state and button disablement', () => {
      assert.match(cardCode, /disabled=\{isRetrying\}/);
      assert.match(cardCode, /Retrying…/);
      assert.match(cardCode, /animate-spin/);
    });
  });

  describe('Integration Points Source Inspection', () => {
    test('WorkspaceHero.jsx imports and mounts ErrorRecoveryCard with sample and file picker wiring', () => {
      const heroPath = path.resolve(__dirname, '../Upload/WorkspaceHero.jsx');
      const heroCode = fs.readFileSync(heroPath, 'utf8');
      assert.match(heroCode, /import ErrorRecoveryCard from '\.\.\/Common\/ErrorRecoveryCard'/);
      assert.match(heroCode, /<ErrorRecoveryCard/);
      assert.match(heroCode, /loadSampleDataset/);
      assert.match(heroCode, /inputRef\.current\?\.click\(\)/);
    });

    test('Chatbot.jsx imports and mounts ErrorRecoveryCard with prompt retry wiring', () => {
      const chatPath = path.resolve(__dirname, '../Chatbot/Chatbot.jsx');
      const chatCode = fs.readFileSync(chatPath, 'utf8');
      assert.match(chatCode, /import ErrorRecoveryCard from '\.\.\/Common\/ErrorRecoveryCard'/);
      assert.match(chatCode, /<ErrorRecoveryCard/);
      assert.match(chatCode, /retryLastMessage/);
    });

    test('AIInsightsSection.jsx imports and mounts ErrorRecoveryCard with calculation retry wiring', () => {
      const insightsPath = path.resolve(__dirname, '../Insights/AIInsightsSection.jsx');
      const insightsCode = fs.readFileSync(insightsPath, 'utf8');
      assert.match(insightsPath, /AIInsightsSection\.jsx/);
      assert.match(insightsCode, /import ErrorRecoveryCard from '\.\.\/Common\/ErrorRecoveryCard'/);
      assert.match(insightsCode, /<ErrorRecoveryCard/);
      assert.match(insightsCode, /retryTrigger/);
    });

    test('DataContext.jsx exposes clearError handler', () => {
      const contextPath = path.resolve(__dirname, '../../context/DataContext.jsx');
      const contextCode = fs.readFileSync(contextPath, 'utf8');
      assert.match(contextCode, /const clearError = useCallback\(\(\)\s*=>\s*\{/);
      assert.match(contextCode, /setError\(null\)/);
    });

    test('Calculation error recovery preserves active filters and omits misleading reset_filters', () => {
      const insightsPath = path.resolve(__dirname, '../Insights/AIInsightsSection.jsx');
      const insightsCode = fs.readFileSync(insightsPath, 'utf8');
      // Verify retry preserves filters and dismiss preserves filters
      assert.doesNotMatch(insightsCode, /resetFilters\(\)/, 'AIInsightsSection must never automatically clear filters on error');

      const cardPath = path.resolve(__dirname, 'ErrorRecoveryCard.jsx');
      const cardCode = fs.readFileSync(cardPath, 'utf8');
      assert.doesNotMatch(cardCode, /data-testid="action-reset-filters"/, 'ErrorRecoveryCard must not offer misleading filter wipe action');
    });
  });
});
