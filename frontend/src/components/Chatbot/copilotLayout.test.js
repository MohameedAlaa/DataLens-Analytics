import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

describe('DL-GAP-05: Copilot Layout Architecture & Accessibility Contract', () => {
  const chatbotPath = path.resolve(__dirname, 'Chatbot.jsx');
  const chatbotSource = fs.readFileSync(chatbotPath, 'utf-8');

  const workspacePath = path.resolve(__dirname, '../Workspace/DataLensWorkspace.jsx');
  const workspaceSource = fs.readFileSync(workspacePath, 'utf-8');

  const dashboardPath = path.resolve(__dirname, '../Dashboard/Dashboard.jsx');
  const dashboardSource = fs.readFileSync(dashboardPath, 'utf-8');

  // ---------------------------------------------------------------------------
  // 1. Header Layout Toggle & Accessibility (Chatbot.jsx)
  // ---------------------------------------------------------------------------
  describe('Header Layout Toggle & Controls', () => {
    test('declares accessible segmented control with role="group" and aria-label', () => {
      assert.match(chatbotSource, /role="group"/);
      assert.match(chatbotSource, /aria-label="Copilot layout mode"/);
    });

    test('implements floating overlay toggle with data-testid, aria-label, and aria-pressed', () => {
      assert.match(chatbotSource, /data-testid="copilot-float-toggle"/);
      assert.match(chatbotSource, /aria-label="Switch to floating overlay layout"/);
      assert.match(chatbotSource, /aria-pressed=\{effectiveLayoutMode === 'floating'\}/);
    });

    test('implements docked sidebar toggle with data-testid, aria-label, and aria-pressed', () => {
      assert.match(chatbotSource, /data-testid="copilot-dock-toggle"/);
      assert.match(chatbotSource, /aria-label="Switch to docked sidebar layout"/);
      assert.match(chatbotSource, /aria-pressed=\{effectiveLayoutMode === 'docked'\}/);
    });

    test('disables docked toggle on screens below 1280px with aria-disabled and tooltip', () => {
      assert.match(chatbotSource, /disabled=\{!isDesktopWide\}/);
      assert.match(chatbotSource, /aria-disabled=\{!isDesktopWide\}/);
      assert.match(chatbotSource, /Docked sidebar requires screen width ≥ 1280px/);
    });

    test('renders docked fallback badge when docked preference is active on narrow screens', () => {
      assert.match(chatbotSource, /data-testid="copilot-docked-fallback-badge"/);
      assert.match(chatbotSource, /layoutPreference === 'docked' && !isDesktopWide/);
      assert.match(chatbotSource, /Docked \(queued\)/);
    });

    test('implements screen reader live region with role="status" and aria-live="polite"', () => {
      assert.match(chatbotSource, /role="status"/);
      assert.match(chatbotSource, /aria-live="polite"/);
      assert.match(chatbotSource, /className="sr-only"/);
      assert.match(chatbotSource, /AI Copilot docked to workspace sidebar/);
      assert.match(chatbotSource, /AI Copilot switched to floating overlay/);
      assert.match(chatbotSource, /Screen width below 1280px: AI Copilot switched to floating overlay/);
    });
  });

  // ---------------------------------------------------------------------------
  // 2. Panel Semantics, Width, and Conditional Rendering (Chatbot.jsx)
  // ---------------------------------------------------------------------------
  describe('Panel Semantics, Width, and Layout Contract', () => {
    test('renders complementary landmark semantics and testid in docked mode', () => {
      assert.match(chatbotSource, /role=\{effectiveLayoutMode === 'docked' \? 'complementary' : 'dialog'\}/);
      assert.match(chatbotSource, /aria-label=\{effectiveLayoutMode === 'docked' \? 'DataLens AI Copilot Sidebar' : 'DataLens AI Copilot'\}/);
      assert.match(chatbotSource, /data-testid=\{effectiveLayoutMode === 'docked' \? 'copilot-docked-sidebar' : 'copilot-floating-modal'\}/);
    });

    test('docked panel enforces canonical 400px width in horizontal flex container', () => {
      assert.match(chatbotSource, /w-\[400px\] shrink-0 h-full border-l border-surface-border/);
    });

    test('floating modal enforces non-modal dialog contract (aria-modal="false")', () => {
      assert.match(chatbotSource, /aria-modal=\{effectiveLayoutMode === 'floating' \? 'false' : undefined\}/);
    });

    test('conditionally renders panel subtree based strictly on isChatOpen', () => {
      assert.match(chatbotSource, /\{isChatOpen && \(\s*<aside/);
    });

    test('preserves reduced motion preferences with motion-reduce:transition-none', () => {
      assert.match(chatbotSource, /motion-reduce:transition-none/);
    });
  });

  // ---------------------------------------------------------------------------
  // 3. Floating Trigger FAB Behavior (Chatbot.jsx)
  // ---------------------------------------------------------------------------
  describe('Floating Trigger FAB Availability', () => {
    test('FAB is rendered when Copilot is closed in any mode and when open in floating mode', () => {
      assert.match(chatbotSource, /\{\(!isChatOpen \|\| effectiveLayoutMode === 'floating'\) && \(/);
    });

    test('FAB attaches ref for reliable focus restoration fallback', () => {
      assert.match(chatbotSource, /ref=\{fabRef\}/);
    });
  });

  // ---------------------------------------------------------------------------
  // 4. Focus Entry, Focus Restoration, and Escape Handling (Chatbot.jsx)
  // ---------------------------------------------------------------------------
  describe('Focus Management & Keyboard Navigation', () => {
    test('captures invoking trigger element into openerRef upon open', () => {
      assert.match(chatbotSource, /openerRef\.current = document\.activeElement/);
    });

    test('automatically shifts focus into chat input when opened', () => {
      assert.match(chatbotSource, /inputRef\.current\.focus\(\)/);
    });

    test('restores focus to invoking trigger when closed via handleClose or Escape', () => {
      assert.match(chatbotSource, /const target = openerRef\.current \|\| fabRef\.current/);
      assert.match(chatbotSource, /target\.focus\(\)/);
    });

    test('implements Escape key handler to close Copilot and restore focus', () => {
      assert.match(chatbotSource, /e\.key === 'Escape' && isChatOpen/);
      assert.match(chatbotSource, /handleClose\(\)/);
    });
  });

  // ---------------------------------------------------------------------------
  // 5. Workspace State Ownership & Component Mounting (DataLensWorkspace.jsx)
  // ---------------------------------------------------------------------------
  describe('Workspace State Ownership & Lifecycle', () => {
    test('owns layoutPreference with persistent localStorage initialization', () => {
      assert.match(workspaceSource, /const \[layoutPreference, setLayoutPreference\] = useState\(\(\) => getStoredCopilotLayout\(\)\)/);
    });

    test('owns isDesktopWide tracking via 1280px media query', () => {
      assert.match(workspaceSource, /window\.matchMedia\('\(min-width: 1280px\)'\)/);
    });

    test('derives effectiveLayoutMode and isCopilotDocked correctly', () => {
      assert.match(workspaceSource, /const effectiveLayoutMode = layoutPreference === 'docked' && isDesktopWide \? 'docked' : 'floating'/);
      assert.match(workspaceSource, /const isCopilotDocked = effectiveLayoutMode === 'docked' && isCopilotOpen/);
    });

    test('closing Copilot only sets isCopilotOpen=false without modifying layoutPreference', () => {
      assert.match(workspaceSource, /onClose=\{\(\) => setIsCopilotOpen\(false\)\}/);
    });

    test('keeps Chatbot mounted at all times inside Suspense and ErrorBoundary', () => {
      // Must not use {isCopilotOpen && <Chatbot />}
      assert.match(workspaceSource, /<Chatbot\s+isOpen=\{isCopilotOpen\}/);
    });

    test('passes isCopilotDocked to Dashboard', () => {
      assert.match(workspaceSource, /<Dashboard onPrefillCopilot=\{handlePrefillCopilot\} isCopilotDocked=\{isCopilotDocked\} \/>/);
    });
  });

  // ---------------------------------------------------------------------------
  // 6. Chart Grid Density Adaptation (Dashboard.jsx)
  // ---------------------------------------------------------------------------
  describe('Chart Grid Density Adaptation (Dashboard.jsx)', () => {
    test('Dashboard accepts isCopilotDocked prop', () => {
      assert.match(dashboardSource, /export default memo\(function Dashboard\(\{\s*onPrefillCopilot,\s*isCopilotDocked = false\s*\}\)/);
    });

    test('chartGridClass switches from 1-column on xl to 2-column only at 2xl when docked', () => {
      assert.match(dashboardSource, /const chartGridClass = isCopilotDocked\s*\?\s*'grid grid-cols-1 2xl:grid-cols-2 gap-5'\s*:\s*'grid grid-cols-1 xl:grid-cols-2 gap-5'/);
    });

    test('applies chartGridClass to Core Visualizations, Proportions, and Correlations', () => {
      const occurrences = (dashboardSource.match(/<div className=\{chartGridClass\}>/g) || []).length;
      assert.equal(occurrences, 3, 'Must apply chartGridClass to all 3 primary chart grid sections');
    });
  });
});

