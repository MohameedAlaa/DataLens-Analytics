/**
 * DL-GAP-05: Copilot Layout Persistence & Viewport Utility
 * Manages persistent user preferences and viewport breakpoint evaluation
 * for the DataLens AI Copilot layout (Floating Overlay vs. Docked Sidebar).
 */

export const COPILOT_LAYOUT_KEY = 'datalens:copilot_layout_mode';
export const COPILOT_WIDTH = 400; // Canonical width (px) for docked sidebar
export const MIN_DOCKED_WIDTH = 1280; // Viewport threshold (px) for docked mode

export const LAYOUT_MODES = {
  FLOATING: 'floating',
  DOCKED: 'docked',
};

const VALID_MODES = new Set([LAYOUT_MODES.FLOATING, LAYOUT_MODES.DOCKED]);

/**
 * Retrieve the saved Copilot layout preference from browser localStorage.
 * Defensive against SSR, unavailable storage, SecurityError (private browsing),
 * and corrupted or unexpected values.
 *
 * @returns {'floating' | 'docked'} The validated layout preference (defaults to 'floating')
 */
export function getStoredCopilotLayout() {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return LAYOUT_MODES.FLOATING;
    }
    const val = window.localStorage.getItem(COPILOT_LAYOUT_KEY);
    return VALID_MODES.has(val) ? val : LAYOUT_MODES.FLOATING;
  } catch {
    // Fail-closed fallback for restricted environments (e.g. strict cookie/storage policies)
    return LAYOUT_MODES.FLOATING;
  }
}

/**
 * Persist the user's Copilot layout preference to browser localStorage.
 * Rejects invalid modes and guards against QuotaExceededError or SecurityError.
 *
 * @param {'floating' | 'docked'} mode
 * @returns {boolean} Whether the write succeeded
 */
export function setStoredCopilotLayout(mode) {
  if (!VALID_MODES.has(mode)) {
    return false;
  }
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem(COPILOT_LAYOUT_KEY, mode);
      return true;
    }
    return false;
  } catch {
    // Gracefully handle storage quota or private-browsing restrictions
    return false;
  }
}

/**
 * Determine if the current or provided viewport width supports docked Copilot mode.
 * Docking is strictly supported on viewports at least 1280px wide.
 *
 * @param {number} [customWidth] Optional explicit width in pixels (useful for testing)
 * @returns {boolean}
 */
export function isDockingSupported(customWidth) {
  if (typeof customWidth === 'number' && Number.isFinite(customWidth)) {
    return customWidth >= MIN_DOCKED_WIDTH;
  }
  if (typeof window === 'undefined') {
    return false;
  }
  if (typeof window.matchMedia === 'function') {
    try {
      return window.matchMedia(`(min-width: ${MIN_DOCKED_WIDTH}px)`).matches;
    } catch {
      // Fall through to innerWidth
    }
  }
  return typeof window.innerWidth === 'number' && window.innerWidth >= MIN_DOCKED_WIDTH;
}

