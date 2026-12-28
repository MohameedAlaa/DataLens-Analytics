import test, { describe, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import {
  COPILOT_LAYOUT_KEY,
  COPILOT_WIDTH,
  MIN_DOCKED_WIDTH,
  LAYOUT_MODES,
  getStoredCopilotLayout,
  setStoredCopilotLayout,
  isDockingSupported,
} from './copilotLayout.js';

describe('DL-GAP-05: Copilot Layout Utility & Persistence', () => {
  let mockStorage = {};
  let originalWindow;

  beforeEach(() => {
    mockStorage = {};
    originalWindow = globalThis.window;

    globalThis.window = {
      localStorage: {
        getItem: (key) => (Object.prototype.hasOwnProperty.call(mockStorage, key) ? mockStorage[key] : null),
        setItem: (key, val) => {
          mockStorage[key] = String(val);
        },
        removeItem: (key) => {
          delete mockStorage[key];
        },
      },
      innerWidth: 1440,
      matchMedia: (query) => {
        const minMatch = query.match(/min-width:\s*(\d+)px/);
        const minWidth = minMatch ? parseInt(minMatch[1], 10) : 0;
        return {
          matches: (globalThis.window.innerWidth || 1440) >= minWidth,
          addEventListener: () => {},
          removeEventListener: () => {},
        };
      },
    };
  });

  afterEach(() => {
    globalThis.window = originalWindow;
  });

  test('Canonical architectural constants adhere to DL-GAP-05 specification', () => {
    assert.equal(COPILOT_WIDTH, 400, 'Docked Copilot width must be canonical 400px');
    assert.equal(MIN_DOCKED_WIDTH, 1280, 'Minimum docking viewport boundary must be 1280px');
    assert.equal(COPILOT_LAYOUT_KEY, 'datalens:copilot_layout_mode');
    assert.equal(LAYOUT_MODES.FLOATING, 'floating');
    assert.equal(LAYOUT_MODES.DOCKED, 'docked');
  });

  test('getStoredCopilotLayout returns floating when storage is empty', () => {
    assert.equal(getStoredCopilotLayout(), 'floating');
  });

  test('getStoredCopilotLayout returns docked when docked mode is stored', () => {
    mockStorage[COPILOT_LAYOUT_KEY] = 'docked';
    assert.equal(getStoredCopilotLayout(), 'docked');
  });

  test('getStoredCopilotLayout returns floating when floating mode is stored', () => {
    mockStorage[COPILOT_LAYOUT_KEY] = 'floating';
    assert.equal(getStoredCopilotLayout(), 'floating');
  });

  test('getStoredCopilotLayout falls back safely to floating for corrupted or unknown values', () => {
    const invalidValues = ['sidebar', 'modal', 'undefined', 'null', '{}', '123', ''];
    for (const val of invalidValues) {
      mockStorage[COPILOT_LAYOUT_KEY] = val;
      assert.equal(getStoredCopilotLayout(), 'floating', `Failed fallback for invalid value: ${val}`);
    }
  });

  test('getStoredCopilotLayout handles SecurityError / storage exceptions defensively', () => {
    globalThis.window.localStorage.getItem = () => {
      throw new Error('SecurityError: Access to localStorage is denied');
    };
    assert.equal(getStoredCopilotLayout(), 'floating');
  });

  test('getStoredCopilotLayout returns floating when window or localStorage is undefined (SSR)', () => {
    globalThis.window = undefined;
    assert.equal(getStoredCopilotLayout(), 'floating');
  });

  test('setStoredCopilotLayout persists valid modes successfully', () => {
    const successDocked = setStoredCopilotLayout('docked');
    assert.equal(successDocked, true);
    assert.equal(mockStorage[COPILOT_LAYOUT_KEY], 'docked');

    const successFloating = setStoredCopilotLayout('floating');
    assert.equal(successFloating, true);
    assert.equal(mockStorage[COPILOT_LAYOUT_KEY], 'floating');
  });

  test('setStoredCopilotLayout rejects invalid mode strings and preserves existing preference', () => {
    mockStorage[COPILOT_LAYOUT_KEY] = 'docked';

    const rejected1 = setStoredCopilotLayout('invalid_mode');
    assert.equal(rejected1, false);
    assert.equal(mockStorage[COPILOT_LAYOUT_KEY], 'docked');

    const rejected2 = setStoredCopilotLayout(null);
    assert.equal(rejected2, false);
    assert.equal(mockStorage[COPILOT_LAYOUT_KEY], 'docked');
  });

  test('setStoredCopilotLayout handles QuotaExceededError without throwing', () => {
    globalThis.window.localStorage.setItem = () => {
      throw new Error('QuotaExceededError: Storage quota exceeded');
    };
    const result = setStoredCopilotLayout('docked');
    assert.equal(result, false);
  });

  test('isDockingSupported classifies viewport widths accurately against 1280px threshold', () => {
    // Explicit custom widths
    assert.equal(isDockingSupported(1024), false, '1024px must not support docking');
    assert.equal(isDockingSupported(1279), false, '1279px must not support docking');
    assert.equal(isDockingSupported(1280), true, '1280px must support docking');
    assert.equal(isDockingSupported(1440), true, '1440px must support docking');
    assert.equal(isDockingSupported(1536), true, '1536px must support docking');
    assert.equal(isDockingSupported(1920), true, '1920px must support docking');

    // Dynamic window width via matchMedia
    globalThis.window.innerWidth = 1200;
    assert.equal(isDockingSupported(), false);

    globalThis.window.innerWidth = 1280;
    assert.equal(isDockingSupported(), true);

    globalThis.window.innerWidth = 1920;
    assert.equal(isDockingSupported(), true);
  });
});

