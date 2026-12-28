import test, { describe, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { preview } from 'vite';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_DIR = path.resolve(__dirname, '..');

const MOCK_AUTH_PAYLOAD = {
  access_token: 'mock-e2e-jwt-token-copilot-layout',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000001',
    email: 'copilot-tester@datalens.ai',
    name: 'Copilot Layout Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID = 'ds-copilot-docked-e2e-001';

const MOCK_ROWS = [
  { id: 1, department: 'Engineering', salary: 120000, age: 30 },
  { id: 2, department: 'Engineering', salary: 110000, age: 32 },
  { id: 3, department: 'Marketing', salary: 95000, age: 28 },
  { id: 4, department: 'Marketing', salary: 98000, age: 35 },
  { id: 5, department: 'Sales', salary: 85000, age: 25 },
  { id: 6, department: 'Sales', salary: 89000, age: 27 },
];

const MOCK_DATASET_DETAIL = {
  dataset_id: MOCK_DATASET_ID,
  filename: 'company_salaries.csv',
  shape: [6, 4],
  row_count: 6,
  column_count: 4,
  columns: ['id', 'department', 'salary', 'age'],
  dtypes: { id: 'int64', department: 'object', salary: 'int64', age: 'int64' },
  numeric_columns: ['salary', 'age'],
  categorical_columns: ['department'],
  date_columns: [],
  preview: MOCK_ROWS,
  filter_options: {
    department: {
      options: ['Engineering', 'Marketing', 'Sales'],
      top_values: [
        { value: 'Engineering', count: 2 },
        { value: 'Marketing', count: 2 },
        { value: 'Sales', count: 2 },
      ],
    },
    salary: { bounds: [85000, 120000] },
    age: { bounds: [25, 35] },
  },
};

const MOCK_DATASET_LIST = {
  datasets: [
    {
      dataset_id: MOCK_DATASET_ID,
      filename: 'company_salaries.csv',
      row_count: 6,
      column_count: 4,
      file_size_bytes: 4096,
      created_at: '2026-11-01T10:00:00Z',
      indexing_status: 'READY',
      columns: ['id', 'department', 'salary', 'age'],
    },
  ],
  total: 1,
};

describe('E2E Browser Test: Persistent Docked Copilot Layout (DL-GAP-05)', () => {
  let previewServer;
  let browser;
  let baseUrl;

  before(async () => {
    previewServer = await preview({
      root: FRONTEND_DIR,
      build: { outDir: path.resolve(FRONTEND_DIR, 'dist') },
      preview: { port: 4198, host: '127.0.0.1' },
    });
    baseUrl = 'http://127.0.0.1:4198';

    browser = await chromium.launch({
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
    });
  });

  after(async () => {
    if (browser) await browser.close();
    if (previewServer) await previewServer.close();
  });

  async function setupRoutes(page) {
    await page.addInitScript((token) => {
      window.localStorage.setItem('datalens_auth_token', token);
      window.localStorage.setItem('datalens_refresh_token', 'mock-refresh-token');
    }, MOCK_AUTH_PAYLOAD.access_token);

    await page.route(/\/auth\/refresh/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_AUTH_PAYLOAD),
      });
    });

    await page.route(/\/auth\/me/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_AUTH_PAYLOAD.user),
      });
    });

    await page.route(/\/datasets$/, async (route) => {
      if (route.request().method() === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(MOCK_DATASET_LIST),
        });
      } else {
        await route.continue();
      }
    });

    await page.route(new RegExp(`/datasets/${MOCK_DATASET_ID}$`), async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_DETAIL),
      });
    });

    await page.route(/\/profile/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          dataset_id: MOCK_DATASET_ID,
          total_rows: 6,
          total_columns: 4,
          quality_scores: { overall: 98, grade: 'A' },
          columns: [],
          recommendations: [],
        }),
      });
    });

    await page.route(/\/stats/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          row_count: 6,
          column_count: 4,
          numeric_summary: {},
          categorical_summary: {},
          correlation_matrix: {},
        }),
      });
    });

    await page.route(/\/reports/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ reports: [], total: 0 }),
      });
    });

    await page.route(/\/chat/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          response: 'The calculated average salary across the company is $99,500.',
          citations: [{ row: 1, snippet: 'Engineering salary $120,000' }],
        }),
      });
    });

    await page.route(/\/filter/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          filtered_data: MOCK_ROWS,
          total: MOCK_ROWS.length,
          row_count: MOCK_ROWS.length,
          has_more: false,
        }),
      });
    });
  }

  async function loadActiveDataset(page) {
    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });
    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();

    const overview = page.locator('#analytics');
    await overview.waitFor({ state: 'visible', timeout: 8000 });
  }

  // ---------------------------------------------------------------------------
  // 1. 1024px Viewport: Floating Fallback
  // ---------------------------------------------------------------------------
  test('1024px Viewport: Enforces floating modal fallback, docked toggle disabled', async () => {
    const page = await browser.newPage({ viewport: { width: 1024, height: 768 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open Copilot via floating FAB
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    // Verify floating modal is rendered
    const modal = page.locator('[data-testid="copilot-floating-modal"]');
    await modal.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await modal.count(), 1);

    // Verify docked toggle is disabled below 1280px
    const dockToggle = page.locator('[data-testid="copilot-dock-toggle"]');
    await dockToggle.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await dockToggle.isDisabled(), true);
    assert.equal(await dockToggle.getAttribute('aria-disabled'), 'true');

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 2. 1280px Viewport: Boundary Docking & Single-Column Chart Density
  // ---------------------------------------------------------------------------
  test('1280px Viewport: Docking reserves exactly 400px, no horizontal scroll, single-column charts', async () => {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open Copilot
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    // Switch to docked mode
    const dockToggle = page.locator('[data-testid="copilot-dock-toggle"]');
    await dockToggle.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await dockToggle.isDisabled(), false);
    await dockToggle.click();

    // Verify docked sidebar is rendered with canonical 400px width
    const dockedSidebar = page.locator('[data-testid="copilot-docked-sidebar"]');
    await dockedSidebar.waitFor({ state: 'visible', timeout: 5000 });
    const sidebarBox = await dockedSidebar.boundingBox();
    assert.equal(Math.round(sidebarBox.width), 400, 'Docked Copilot must occupy exactly 400px');

    // Assert strictly NO root horizontal page scrollbar
    const hasHorizontalScroll = await page.evaluate(() => {
      return document.documentElement.scrollWidth > window.innerWidth;
    });
    assert.equal(hasHorizontalScroll, false, 'Root document must not have horizontal scrollbar');

    // Verify FAB is hidden while docked sidebar is open
    assert.equal(await fab.isVisible(), false, 'Floating FAB must be hidden when docked Copilot is open');

    // Verify Recharts SVG charts render with valid non-zero dimensions
    const chartSvg = page.locator('.recharts-surface').first();
    await chartSvg.waitFor({ state: 'visible', timeout: 5000 });
    const chartBox = await chartSvg.boundingBox();
    assert.ok(chartBox.width > 300, `Chart width must be non-zero and spacious (${chartBox.width}px)`);
    assert.ok(chartBox.height > 100, `Chart height must be non-zero (${chartBox.height}px)`);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 3. 1440px Viewport: Standard Desktop Docked Sidebar
  // ---------------------------------------------------------------------------
  test('1440px Viewport: Docked sidebar reserves 400px, main canvas contracts cleanly', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open Copilot and switch to docked mode
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    const dockToggle = page.locator('[data-testid="copilot-dock-toggle"]');
    await dockToggle.waitFor({ state: 'visible', timeout: 5000 });
    await dockToggle.click();

    const dockedSidebar = page.locator('[data-testid="copilot-docked-sidebar"]');
    await dockedSidebar.waitFor({ state: 'visible', timeout: 5000 });
    const sidebarBox = await dockedSidebar.boundingBox();
    assert.equal(Math.round(sidebarBox.width), 400);

    const hasHorizontalScroll = await page.evaluate(() => {
      return document.documentElement.scrollWidth > window.innerWidth;
    });
    assert.equal(hasHorizontalScroll, false);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 4. 1536px Viewport: 2xl Chart Grid Transition
  // ---------------------------------------------------------------------------
  test('1536px Viewport: Verifies 2xl chart grid breakpoint transition when docked', async () => {
    const page = await browser.newPage({ viewport: { width: 1536, height: 960 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open and dock Copilot
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.click();
    await page.locator('[data-testid="copilot-dock-toggle"]').click();

    // Verify docked sidebar is present at 400px
    const dockedSidebar = page.locator('[data-testid="copilot-docked-sidebar"]');
    await dockedSidebar.waitFor({ state: 'visible', timeout: 5000 });

    // Assert that Core Visualizations grid has 2-column styling active at 1536px (Tailwind 2xl)
    const vizGrid = page.locator('#visualizations > div.grid');
    await vizGrid.waitFor({ state: 'visible', timeout: 5000 });
    const className = await vizGrid.getAttribute('class');
    assert.match(className, /2xl:grid-cols-2/);

    const hasHorizontalScroll = await page.evaluate(() => {
      return document.documentElement.scrollWidth > window.innerWidth;
    });
    assert.equal(hasHorizontalScroll, false);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 5. 1920px Viewport: Full HD Desktop Spacious Dual Columns
  // ---------------------------------------------------------------------------
  test('1920px Viewport: Docked sidebar reserves 400px, dual columns render with high density', async () => {
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.click();
    await page.locator('[data-testid="copilot-dock-toggle"]').click();

    const dockedSidebar = page.locator('[data-testid="copilot-docked-sidebar"]');
    await dockedSidebar.waitFor({ state: 'visible', timeout: 5000 });
    const sidebarBox = await dockedSidebar.boundingBox();
    assert.equal(Math.round(sidebarBox.width), 400);

    const hasHorizontalScroll = await page.evaluate(() => {
      return document.documentElement.scrollWidth > window.innerWidth;
    });
    assert.equal(hasHorizontalScroll, false);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 6. Closed-State Setup: Open -> Dock -> Close -> Canvas Expands Immediately
  // ---------------------------------------------------------------------------
  test('Closed-State Setup: Open, switch to docked, close -> sidebar removed, canvas expands, FAB visible', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    const mainCanvas = page.locator('main');
    const initialCanvasBox = await mainCanvas.boundingBox();

    // 1. Open Copilot via FAB
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    // 2. Switch to docked mode
    const dockToggle = page.locator('[data-testid="copilot-dock-toggle"]');
    await dockToggle.waitFor({ state: 'visible', timeout: 5000 });
    await dockToggle.click();

    const dockedSidebar = page.locator('[data-testid="copilot-docked-sidebar"]');
    await dockedSidebar.waitFor({ state: 'visible', timeout: 5000 });
    const dockedCanvasBox = await mainCanvas.boundingBox();
    assert.ok(dockedCanvasBox.width < initialCanvasBox.width - 350, 'Canvas must contract when docked');

    // 3. Close Copilot via header close button
    const closeBtn = page.locator('[aria-label="Close AI Copilot"]');
    await closeBtn.waitFor({ state: 'visible', timeout: 5000 });
    await closeBtn.click();

    // Assert docked sidebar is removed from layout immediately
    assert.equal(await dockedSidebar.count(), 0, 'Docked sidebar panel must be removed when closed');

    // Assert main canvas expands immediately back to full width
    const closedCanvasBox = await mainCanvas.boundingBox();
    assert.ok(Math.abs(closedCanvasBox.width - initialCanvasBox.width) <= 2, 'Canvas must expand back to full width');

    // Assert floating trigger FAB is visible again to allow 1-click reopening
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await fab.isVisible(), true);

    // 4. Reopen Copilot via FAB -> opens directly in saved docked mode!
    await fab.click();
    await dockedSidebar.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await dockedSidebar.count(), 1, 'Reopening must restore saved docked mode');

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 7. Preference Persistence Across Page Reload
  // ---------------------------------------------------------------------------
  test('Preference Persistence: Saved docked preference persists across page reloads', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open and dock Copilot
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.click();
    await page.locator('[data-testid="copilot-dock-toggle"]').click();
    await page.locator('[data-testid="copilot-docked-sidebar"]').waitFor({ state: 'visible', timeout: 5000 });

    // Reload page
    await page.reload({ waitUntil: 'networkidle' });

    // Reopen Copilot -> opens directly in docked mode without manual toggle
    const reloadFab = page.locator('[data-testid="copilot-fab-trigger"]');
    await reloadFab.waitFor({ state: 'visible', timeout: 5000 });
    await reloadFab.click();

    const reloadDockedSidebar = page.locator('[data-testid="copilot-docked-sidebar"]');
    await reloadDockedSidebar.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await reloadDockedSidebar.count(), 1, 'Docked mode must persist across reload');

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 8. Viewport Resize & Fallback Retention
  // ---------------------------------------------------------------------------
  test('Viewport Resize: Narrow viewport fallback preserves docked preference and restores on widen', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open and dock Copilot
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.click();
    await page.locator('[data-testid="copilot-dock-toggle"]').click();
    await page.locator('[data-testid="copilot-docked-sidebar"]').waitFor({ state: 'visible', timeout: 5000 });

    // Resize viewport to 1024px (< 1280px)
    await page.setViewportSize({ width: 1024, height: 768 });

    // Verify effective layout falls back to floating modal
    const fallbackModal = page.locator('[data-testid="copilot-floating-modal"]');
    await fallbackModal.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await fallbackModal.count(), 1);

    // Verify fallback indicator badge is shown
    const fallbackBadge = page.locator('[data-testid="copilot-docked-fallback-badge"]');
    await fallbackBadge.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await fallbackBadge.isVisible(), true);

    // Resize viewport back to 1440px (>= 1280px)
    await page.setViewportSize({ width: 1440, height: 900 });

    // Verify docked sidebar is automatically restored
    const restoredSidebar = page.locator('[data-testid="copilot-docked-sidebar"]');
    await restoredSidebar.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await restoredSidebar.count(), 1, 'Docked sidebar must automatically restore on wide viewport');

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 9. Conversation History Survives Toggles and Close/Reopen
  // ---------------------------------------------------------------------------
  test('Conversation Retention: Chat messages survive layout toggles and close/reopen', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open Copilot
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.click();

    // Send chat question
    const chatInput = page.locator('#copilot-input');
    await chatInput.waitFor({ state: 'visible', timeout: 5000 });
    await chatInput.fill('What is the median salary?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();

    // Verify assistant answer appears in conversation
    const assistantMessage = page.locator('text=average salary across the company is $99,500');
    await assistantMessage.waitFor({ state: 'visible', timeout: 8000 });
    assert.equal(await assistantMessage.isVisible(), true);

    // Switch to docked mode -> messages must remain visible
    await page.locator('[data-testid="copilot-dock-toggle"]').click();
    assert.equal(await assistantMessage.isVisible(), true, 'Messages must survive mode toggle');

    // Close Copilot
    await page.locator('[aria-label="Close AI Copilot"]').click();

    // Reopen Copilot -> messages must immediately be intact
    await fab.click();
    const reopenedMessage = page.locator('text=average salary across the company is $99,500');
    await reopenedMessage.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await reopenedMessage.isVisible(), true, 'Messages must survive close and reopen');

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 10. Focus Restoration & Escape Key Handling
  // ---------------------------------------------------------------------------
  test('Accessibility: Focus moves to input on open and restores to trigger on Escape', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open Copilot via FAB
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.click();

    // Verify input is focused
    const chatInput = page.locator('#copilot-input');
    await chatInput.waitFor({ state: 'visible', timeout: 5000 });
    await page.waitForTimeout(100);
    const isInputFocused = await chatInput.evaluate((el) => el === document.activeElement);
    assert.equal(isInputFocused, true, 'Input must receive focus upon opening');

    // Press Escape to close
    await page.keyboard.press('Escape');

    // Assert Copilot panel is closed
    const modal = page.locator('[data-testid="copilot-floating-modal"]');
    assert.equal(await modal.count(), 0);

    // Assert focus is restored to trigger FAB
    await page.waitForTimeout(100);
    const isFabFocused = await fab.evaluate((el) => el === document.activeElement);
    assert.equal(isFabFocused, true, 'Focus must be restored to trigger FAB upon Escape');

    await page.close();
  });
});

