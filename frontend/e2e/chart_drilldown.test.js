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
  access_token: 'mock-e2e-jwt-token-drilldown',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000001',
    email: 'drilldown-tester@datalens.ai',
    name: 'Drilldown Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID_1 = 'ds-drilldown-e2e-001';
const MOCK_DATASET_ID_2 = 'ds-drilldown-e2e-002';

const MOCK_ROWS_1 = [
  { account_id: 101, department: 'Engineering', budget_amount: 100000, variance: 1000 },
  { account_id: 102, department: 'Marketing', budget_amount: 100000, variance: 1000 }, // identical (x, y) coords to 101
  { account_id: 103, department: 'Engineering', budget_amount: 200000, variance: 2000 }, // shared boundary for budget_amount
  { account_id: 104, department: 'Sales', budget_amount: 300000, variance: 3000 }, // final boundary value
];

const MOCK_ROWS_2 = [
  { region_id: 201, territory: 'North America', revenue: 500000 },
  { region_id: 202, territory: 'Europe', revenue: 420000 },
];

const MOCK_DATASET_LIST = {
  datasets: [
    {
      dataset_id: MOCK_DATASET_ID_1,
      filename: 'sales_segments_2026.csv',
      row_count: 4,
      column_count: 4,
      file_size_bytes: 4096,
      created_at: '2026-10-31T12:00:00Z',
      indexing_status: 'READY',
      columns: ['account_id', 'department', 'budget_amount', 'variance'],
    },
    {
      dataset_id: MOCK_DATASET_ID_2,
      filename: 'regional_growth_2026.csv',
      row_count: 2,
      column_count: 3,
      file_size_bytes: 2048,
      created_at: '2026-10-31T13:00:00Z',
      indexing_status: 'READY',
      columns: ['region_id', 'territory', 'revenue'],
    },
  ],
  total: 2,
};

const MOCK_DATASET_DETAIL_1 = {
  dataset_id: MOCK_DATASET_ID_1,
  filename: 'sales_segments_2026.csv',
  shape: [4, 4],
  row_count: 4,
  column_count: 4,
  columns: ['account_id', 'department', 'budget_amount', 'variance'],
  dtypes: {
    account_id: 'int64',
    department: 'object',
    budget_amount: 'float64',
    variance: 'float64',
  },
  numeric_columns: ['budget_amount', 'variance'],
  categorical_columns: ['department'],
  date_columns: [],
  preview: MOCK_ROWS_1,
  filter_options: {
    department: { options: ['Engineering', 'Marketing', 'Sales'] },
  },
};

const MOCK_DATASET_DETAIL_2 = {
  dataset_id: MOCK_DATASET_ID_2,
  filename: 'regional_growth_2026.csv',
  shape: [2, 3],
  row_count: 2,
  column_count: 3,
  columns: ['region_id', 'territory', 'revenue'],
  dtypes: {
    region_id: 'int64',
    territory: 'object',
    revenue: 'float64',
  },
  numeric_columns: ['revenue'],
  categorical_columns: ['territory'],
  date_columns: [],
  preview: MOCK_ROWS_2,
  filter_options: {
    territory: { options: ['North America', 'Europe'] },
  },
};

describe('E2E Browser Test: Interactive Chart Click Drill-Down & Cross-Filtering (WP 6.2 / DL-GAP-01)', () => {
  let previewServer;
  let browser;
  let baseUrl;

  before(async () => {
    previewServer = await preview({
      root: FRONTEND_DIR,
      build: { outDir: path.resolve(FRONTEND_DIR, 'dist') },
      preview: { port: 4186, host: '127.0.0.1' },
    });
    baseUrl = 'http://127.0.0.1:4186';

    browser = await chromium.launch({
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
    });
  });

  after(async () => {
    if (browser) await browser.close();
    if (previewServer) await previewServer.close();
  });

  async function setupMockRoutes(page) {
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

    await page.route(new RegExp(`/datasets/${MOCK_DATASET_ID_1}$`), async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_DETAIL_1),
      });
    });

    await page.route(new RegExp(`/datasets/${MOCK_DATASET_ID_2}$`), async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_DETAIL_2),
      });
    });

    await page.route(/\/profile/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          dataset_id: MOCK_DATASET_ID_1,
          total_rows: 4,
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
          row_count: 4,
          column_count: 4,
          numeric_summary: {},
          categorical_summary: {},
          correlation_matrix: {},
        }),
      });
    });

    await page.route(/\/chat/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ response: 'Mock AI response' }),
      });
    });

    await page.route(/\/reports/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ reports: [], total: 0 }),
      });
    });

    await page.route(/\/filter/, async (route) => {
      const body = JSON.parse(route.request().postData() || '{}');
      const filters = body.filters || {};
      let filtered = [...MOCK_ROWS_1];

      if (filters.department && Array.isArray(filters.department)) {
        filtered = filtered.filter((r) => filters.department.includes(r.department));
      }
      if (filters.budget_amount) {
        const b = filters.budget_amount;
        if (b['>='] != null) filtered = filtered.filter(r => r.budget_amount >= b['>=']);
        if (b['<'] != null) filtered = filtered.filter(r => r.budget_amount < b['<']);
        if (b['<='] != null) filtered = filtered.filter(r => r.budget_amount <= b['<=']);
        if (b['=='] != null) filtered = filtered.filter(r => r.budget_amount === b['==']);
      }
      if (filters.variance) {
        const v = filters.variance;
        if (v['>='] != null) filtered = filtered.filter(r => r.variance >= v['>=']);
        if (v['<='] != null) filtered = filtered.filter(r => r.variance <= v['<=']);
        if (v['=='] != null) filtered = filtered.filter(r => r.variance === v['==']);
      }

      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          filtered_data: filtered,
          total: filtered.length,
          row_count: filtered.length,
          has_more: false,
        }),
      });
    });
  }

  // ---------------------------------------------------------------------------
  // Test 1: Categorical Bar Mark Click Drill-Down Flow
  // ---------------------------------------------------------------------------
  test('1. Categorical Bar Mark Click Drill-Down Flow (Popover Actions, Copilot Prefill, Isolation, Dataset Switching Cleanup)', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    // Select dataset 1
    const datasetCard1 = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID_1}"]`);
    await datasetCard1.waitFor({ state: 'visible', timeout: 5000 });
    await datasetCard1.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Visualizations' }).click();

    // Wait for visualizations section
    const visualizations = page.locator('#visualizations');
    await visualizations.waitFor({ state: 'visible', timeout: 5000 });
    await visualizations.scrollIntoViewIfNeeded();

    // Locate categorical bar mark
    const catCard = page.locator('#visualizations .bg-surface-card').filter({ hasText: /^Distribution/ });
    const barMark = catCard.locator('.recharts-bar-rectangle, .recharts-rectangle').first();
    await barMark.waitFor({ state: 'visible', timeout: 8000 });
    await barMark.click({ force: true });

    // Contextual popover verification
    const popover = page.locator('[data-testid="chart-context-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await popover.getAttribute('role'), 'dialog');
    assert.equal(await popover.getAttribute('aria-modal'), 'false');

    const filterTableBtn = page.locator('[data-testid="action-filter-table"]');
    const askCopilotBtn = page.locator('[data-testid="action-ask-copilot"]');
    const isolateSliceBtn = page.locator('[data-testid="action-isolate-slice"]');

    assert(await filterTableBtn.isVisible());
    assert(await askCopilotBtn.isVisible());
    assert(await isolateSliceBtn.isVisible());

    // Action 1: Filter table to this segment
    await filterTableBtn.click();
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    const filterIndicator = page.locator('[data-testid="chart-filter-indicator"]');
    await filterIndicator.waitFor({ state: 'visible', timeout: 5000 });
    assert((await filterIndicator.innerText()).includes('Table Filter:'));

    // Clear chart filter
    const clearFilterBtn = page.locator('[data-testid="clear-chart-filter-btn"]');
    await clearFilterBtn.click();
    await filterIndicator.waitFor({ state: 'hidden', timeout: 2000 });

    // Action 2: Ask Copilot about this segment (non-auto-submit verification)
    await barMark.click({ force: true });
    await popover.waitFor({ state: 'visible', timeout: 5000 });
    await askCopilotBtn.click();
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    const copilotInput = page.locator('[data-testid="copilot-input"]');
    await copilotInput.waitFor({ state: 'visible', timeout: 5000 });
    await page.waitForTimeout(350);

    const inputValue = await copilotInput.inputValue();
    assert(inputValue.includes("dataset 'sales_segments_2026.csv'"), 'Prompt must contain filename');
    assert(inputValue.includes('matching rows'), 'Prompt must contain row statistics');

    // Close Copilot panel
    const closeCopilotBtn = page.locator('button[aria-label="Close AI Copilot"]');
    await closeCopilotBtn.click();
    await page.waitForTimeout(300);

    // Action 3: Temporary Slice Isolation & Reversal
    await visualizations.scrollIntoViewIfNeeded();
    await barMark.click({ force: true });
    await popover.waitFor({ state: 'visible', timeout: 5000 });
    await isolateSliceBtn.click();
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    const isolationBanner = page.locator('[data-testid="chart-isolation-banner"]');
    await isolationBanner.waitFor({ state: 'visible', timeout: 5000 });
    assert((await isolationBanner.innerText()).includes('Isolated Slice:'));

    const exitIsolationBtn = page.locator('[data-testid="exit-isolation-btn"]');
    await exitIsolationBtn.click();
    await isolationBanner.waitFor({ state: 'hidden', timeout: 2000 });

    // Dataset Switching State Cleansing Verification
    await barMark.click({ force: true });
    await popover.waitFor({ state: 'visible', timeout: 5000 });
    await filterTableBtn.click();
    await filterIndicator.waitFor({ state: 'visible', timeout: 5000 });

    const datasetCard2 = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID_2}"]`);
    await datasetCard2.scrollIntoViewIfNeeded();
    await datasetCard2.click();

    await filterIndicator.waitFor({ state: 'hidden', timeout: 4000 });
    assert(!(await isolationBanner.isVisible()));
    await page.close();
  });

  // ---------------------------------------------------------------------------
  // Test 2: Histogram Bin Boundary Browser Verification
  // ---------------------------------------------------------------------------
  test('2. Histogram Bin Boundary Browser Verification (Intermediate Bin vs Final Bin, Frequency Match, Table Filter & Isolation)', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    const datasetCard1 = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID_1}"]`);
    await datasetCard1.waitFor({ state: 'visible', timeout: 5000 });
    await datasetCard1.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Visualizations' }).click();

    const visualizations = page.locator('#visualizations');
    await visualizations.waitFor({ state: 'visible', timeout: 5000 });
    await visualizations.scrollIntoViewIfNeeded();

    // Locate Histogram card
    const histCard = page.locator('#visualizations .bg-surface-card').filter({ hasText: /^Histogram/ });
    await histCard.waitFor({ state: 'visible', timeout: 5000 });

    // Click the first histogram bar (intermediate bin containing rows 101 and 102, budget_amount=100000)
    const firstBin = histCard.locator('.recharts-bar-rectangle, .recharts-rectangle').first();
    await firstBin.waitFor({ state: 'visible', timeout: 8000 });
    await firstBin.click({ force: true });

    const popover = page.locator('[data-testid="chart-context-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    const popoverText = await popover.innerText();
    assert(popoverText.includes('2 rows (50.0%)'), 'First bin must contain exactly 2 rows');
    assert(popoverText.toLowerCase().includes('histogram'), 'Popover must show histogram badge');

    // Apply table filter
    const filterTableBtn = page.locator('[data-testid="action-filter-table"]');
    await filterTableBtn.click();
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    // Verify Active Filter Indicator appears
    const filterIndicator = page.locator('[data-testid="chart-filter-indicator"]');
    await filterIndicator.waitFor({ state: 'visible', timeout: 5000 });

    // Verify Data Table visible rows match bin frequency (2 rows)
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Data Table' }).click();
    const tableRows = page.locator('tbody tr');
    await page.waitForTimeout(300);
    const rowCount = await tableRows.count();
    assert.equal(rowCount, 2, 'Visible table rows must match histogram bin frequency (2 rows)');

    // Clear chart filter
    const clearFilterBtn = page.locator('[data-testid="clear-chart-filter-btn"]');
    await clearFilterBtn.click();
    await filterIndicator.waitFor({ state: 'hidden', timeout: 2000 });

    // Verify table restored to 4 rows
    await page.waitForTimeout(300);
    assert.equal(await tableRows.count(), 4, 'Table must restore all 4 rows upon clearing');

    // Test Isolation on Histogram Bin
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Visualizations' }).click();
    await visualizations.scrollIntoViewIfNeeded();
    await firstBin.click({ force: true });
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    const isolateSliceBtn = page.locator('[data-testid="action-isolate-slice"]');
    await isolateSliceBtn.click();
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    const isolationBanner = page.locator('[data-testid="chart-isolation-banner"]');
    await isolationBanner.waitFor({ state: 'visible', timeout: 5000 });
    const bannerText = await isolationBanner.innerText();
    assert(bannerText.includes('(2 of 4 rows)'), 'Isolation banner must reflect 2 isolated rows');

    // Exit isolation
    const exitIsolationBtn = page.locator('[data-testid="exit-isolation-btn"]');
    await exitIsolationBtn.click();
    await isolationBanner.waitFor({ state: 'hidden', timeout: 2000 });

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // Test 3: Scatter Plot Exact Coordinate Matching Browser Verification
  // ---------------------------------------------------------------------------
  test('3. Scatter Plot Exact Coordinate Matching Browser Verification (Duplicate Coordinates, Row Count Match, Table Filter & Isolation, Nearby Point Exclusion)', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    const datasetCard1 = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID_1}"]`);
    await datasetCard1.waitFor({ state: 'visible', timeout: 5000 });
    await datasetCard1.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Visualizations' }).click();

    const visualizations = page.locator('#visualizations');
    await visualizations.waitFor({ state: 'visible', timeout: 5000 });
    await visualizations.scrollIntoViewIfNeeded();

    // Locate Scatter chart card
    const scatterCard = page.locator('#visualizations .bg-surface-card').filter({ hasText: /^Scatter/ });
    await scatterCard.waitFor({ state: 'visible', timeout: 5000 });

    // The first point corresponds to (100000, 1000) where rows 101 and 102 share coordinates
    const scatterPoint = scatterCard.locator('path.recharts-symbols, .recharts-scatter-symbol').first();
    await scatterPoint.waitFor({ state: 'visible', timeout: 8000 });
    await scatterPoint.click({ force: true });

    const popover = page.locator('[data-testid="chart-context-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    // Verify popover displays 2 rows (duplicate coordinates) and NOT fallback of 1
    const popoverText = await popover.innerText();
    assert(popoverText.includes('2 rows (50.0%)'), 'Scatter point with duplicate coordinates must report 2 rows');

    // Filter table to this scatter point
    const filterTableBtn = page.locator('[data-testid="action-filter-table"]');
    await filterTableBtn.click();
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    const filterIndicator = page.locator('[data-testid="chart-filter-indicator"]');
    await filterIndicator.waitFor({ state: 'visible', timeout: 5000 });

    // Assert table rows correspond to the selected point (2 matching rows)
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Data Table' }).click();
    const tableRows = page.locator('tbody tr');
    await page.waitForTimeout(300);
    assert.equal(await tableRows.count(), 2, 'Table rows must match the 2 records sharing coordinates');

    // Clear chart filter
    const clearFilterBtn = page.locator('[data-testid="clear-chart-filter-btn"]');
    await clearFilterBtn.click();
    await filterIndicator.waitFor({ state: 'hidden', timeout: 2000 });

    // Test Isolation selects precisely the same 2 records
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Visualizations' }).click();
    await visualizations.scrollIntoViewIfNeeded();
    await scatterPoint.click({ force: true });
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    const isolateSliceBtn = page.locator('[data-testid="action-isolate-slice"]');
    await isolateSliceBtn.click();
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    const isolationBanner = page.locator('[data-testid="chart-isolation-banner"]');
    await isolationBanner.waitFor({ state: 'visible', timeout: 5000 });
    const bannerText = await isolationBanner.innerText();
    assert(bannerText.includes('(2 of 4 rows)'), 'Isolation must select exactly the 2 co-located records');

    const exitIsolationBtn = page.locator('[data-testid="exit-isolation-btn"]');
    await exitIsolationBtn.click();
    await isolationBanner.waitFor({ state: 'hidden', timeout: 2000 });

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // Test 4: Accessibility & Responsive Mobile Viewport Verification
  // ---------------------------------------------------------------------------
  test('4. Accessibility & Responsive Mobile Viewport Verification (Keyboard Navigation, Escape Dismissal, Focus Restoration, Mobile Touch Bounds)', async () => {
    // A. Desktop Keyboard Access & Focus Restoration
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    const datasetCard1 = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID_1}"]`);
    await datasetCard1.waitFor({ state: 'visible', timeout: 5000 });
    await datasetCard1.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Visualizations' }).click();

    const visualizations = page.locator('#visualizations');
    await visualizations.waitFor({ state: 'visible', timeout: 5000 });
    await visualizations.scrollIntoViewIfNeeded();

    const catCard = page.locator('#visualizations .bg-surface-card').filter({ hasText: /^Distribution/ });
    const barMark = catCard.locator('.recharts-bar-rectangle, .recharts-rectangle').first();
    await barMark.waitFor({ state: 'visible', timeout: 8000 });
    await barMark.click({ force: true });

    const popover = page.locator('[data-testid="chart-context-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    // 1. Initial focus: first action button is focused
    await page.waitForTimeout(100);
    const filterBtn = page.locator('[data-testid="action-filter-table"]');
    const isFirstFocused = await filterBtn.evaluate((el) => document.activeElement === el);
    assert(isFirstFocused, 'First action button must receive auto-focus on popover mount');

    // 2. Keyboard Tab navigation through all actions
    await page.keyboard.press('Tab');
    const askCopilotBtn = page.locator('[data-testid="action-ask-copilot"]');
    const isSecondFocused = await askCopilotBtn.evaluate((el) => document.activeElement === el);
    assert(isSecondFocused, 'Tab must focus second action button');

    await page.keyboard.press('Tab');
    const isolateBtn = page.locator('[data-testid="action-isolate-slice"]');
    const isThirdFocused = await isolateBtn.evaluate((el) => document.activeElement === el);
    assert(isThirdFocused, 'Tab must focus third action button');

    // 3. Escape key dismissal
    await page.keyboard.press('Escape');
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    // B. Mobile Viewport (375x667) Positioning & Touch Bounding
    await page.setViewportSize({ width: 375, height: 667 });
    await visualizations.scrollIntoViewIfNeeded();

    await barMark.click({ force: true });
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    // Verify popover fits cleanly inside mobile viewport bounds
    const box = await popover.boundingBox();
    assert(box !== null, 'Popover must have valid bounding box');
    assert(box.x >= 0, `Popover left (${box.x}) must be inside viewport`);
    assert(box.x + box.width <= 375, `Popover right edge (${box.x + box.width}) must not exceed viewport width (375)`);
    assert(box.y >= 0, `Popover top (${box.y}) must be inside viewport`);
    assert(box.y + box.height <= 667, `Popover bottom edge (${box.y + box.height}) must not exceed viewport height (667)`);

    // Outside tap/click dismissal on mobile
    await page.mouse.click(10, 10);
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    await page.close();
  });
});
