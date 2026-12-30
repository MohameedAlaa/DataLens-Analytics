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
  access_token: 'mock-e2e-jwt-token-table-actions',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000001',
    email: 'table-tester@datalens.ai',
    name: 'Table Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID = 'ds-table-e2e-001';

const MOCK_ROWS = [
  { account_id: 101, department: 'Engineering', revenue: 100, variance: 10 },
  { account_id: 102, department: 'Marketing', revenue: 120, variance: 15 },
  { account_id: 103, department: 'Engineering', revenue: 110, variance: 12 },
  { account_id: 104, department: 'Sales', revenue: 500, variance: 100 }, // Outlier row (revenue=500, variance=100)
];

const MOCK_PROFILE = {
  dataset_id: MOCK_DATASET_ID,
  filename: 'enterprise_accounts.csv',
  total_rows: 4,
  total_columns: 4,
  quality_scores: {
    completeness: 100.0,
    uniqueness: 100.0,
    consistency: 100.0,
    overall: 100.0,
    grade: 'A',
    status: 'evaluated',
  },
  columns: [
    {
      name: 'revenue',
      inferred_type: 'numeric',
      total_count: 4,
      null_count: 0,
      missing_percentage: 0.0,
      unique_count: 4,
      uniqueness_percentage: 100.0,
      is_constant: false,
      is_unique: true,
      distribution: {
        count: 4,
        mean: 207.5,
        median: 115.0,
        std: 195.51,
        min: 100.0,
        max: 500.0,
        range: 400.0,
        q25: 107.5,
        q75: 215.0,
        iqr: 107.5,
        histogram: [
          { bin_start: 100.0, bin_end: 150.0, count: 3 },
          { bin_start: 150.0, bin_end: 200.0, count: 0 },
          { bin_start: 200.0, bin_end: 250.0, count: 0 },
          { bin_start: 250.0, bin_end: 300.0, count: 0 },
          { bin_start: 300.0, bin_end: 350.0, count: 0 },
          { bin_start: 350.0, bin_end: 400.0, count: 0 },
          { bin_start: 400.0, bin_end: 450.0, count: 0 },
          { bin_start: 450.0, bin_end: 500.0, count: 1 },
        ],
      },
      outliers: {
        iqr: {
          lower_fence: 50.0,
          upper_fence: 376.25, // 215 + 1.5 * 107.5
          outlier_count: 1,    // 500
          outlier_percentage: 25.0,
          status: 'evaluated',
        },
      },
    },
    {
      name: 'department',
      inferred_type: 'categorical',
      total_count: 4,
      null_count: 0,
      missing_percentage: 0.0,
      unique_count: 3,
      uniqueness_percentage: 75.0,
      is_constant: false,
      is_unique: false,
      top_categories: [
        { value: 'Engineering', count: 2, percentage: 50.0 },
        { value: 'Marketing', count: 1, percentage: 25.0 },
        { value: 'Sales', count: 1, percentage: 25.0 },
      ],
    },
  ],
};

const MOCK_DATASET_DETAIL = {
  dataset_id: MOCK_DATASET_ID,
  filename: 'enterprise_accounts.csv',
  shape: [4, 4],
  row_count: 4,
  column_count: 4,
  columns: ['account_id', 'department', 'revenue', 'variance'],
  dtypes: { account_id: 'int64', department: 'object', revenue: 'int64', variance: 'int64' },
  numeric_columns: ['account_id', 'revenue', 'variance'],
  categorical_columns: ['department'],
  date_columns: [],
  preview: MOCK_ROWS,
  profile: MOCK_PROFILE,
};

// -----------------------------------------------------------------------------
// 50-Column Wide Dataset Fixtures for Rendering & Menu Performance Benchmark
// -----------------------------------------------------------------------------
const BENCHMARK_50COL_ID = 'ds-50col-benchmark';
const BENCHMARK_COLUMNS = Array.from({ length: 50 }, (_, i) => `metric_col_${i + 1}`);
const BENCHMARK_ROWS = Array.from({ length: 50 }, (_, rIdx) => {
  const row = { id: rIdx + 1 };
  for (let c = 1; c <= 50; c++) {
    row[`metric_col_${c}`] = (rIdx + 1) * c;
  }
  return row;
});

const BENCHMARK_PROFILE = {
  dataset_id: BENCHMARK_50COL_ID,
  filename: 'wide_enterprise_50col.csv',
  total_rows: 50,
  total_columns: 50,
  quality_scores: {
    completeness: 100.0,
    uniqueness: 100.0,
    consistency: 100.0,
    overall: 100.0,
    grade: 'A',
    status: 'evaluated',
  },
  columns: BENCHMARK_COLUMNS.map((colName, idx) => ({
    name: colName,
    inferred_type: 'numeric',
    total_count: 50,
    null_count: 0,
    missing_percentage: 0.0,
    unique_count: 50,
    uniqueness_percentage: 100.0,
    is_constant: false,
    is_unique: true,
    distribution: {
      count: 50,
      mean: 25.5 * (idx + 1),
      median: 25.5 * (idx + 1),
      std: 14.5 * (idx + 1),
      min: 1 * (idx + 1),
      max: 50 * (idx + 1),
      range: 49 * (idx + 1),
      q25: 13 * (idx + 1),
      q75: 38 * (idx + 1),
      iqr: 25 * (idx + 1),
      histogram: [
        { bin_start: 1 * (idx + 1), bin_end: 25 * (idx + 1), count: 25 },
        { bin_start: 25 * (idx + 1), bin_end: 50 * (idx + 1), count: 25 },
      ],
    },
    outliers: {
      iqr: {
        lower_fence: 0.0,
        upper_fence: 100 * (idx + 1),
        outlier_count: 0,
        outlier_percentage: 0.0,
        status: 'evaluated',
      },
    },
  })),
};

const MOCK_DATASET_LIST = {
  datasets: [
    {
      dataset_id: MOCK_DATASET_ID,
      filename: 'enterprise_accounts.csv',
      row_count: 4,
      column_count: 4,
      file_size_bytes: 4096,
      created_at: '2026-10-31T12:00:00Z',
      indexing_status: 'READY',
      columns: ['account_id', 'department', 'revenue', 'variance'],
    },
    {
      dataset_id: BENCHMARK_50COL_ID,
      filename: 'wide_enterprise_50col.csv',
      row_count: 50,
      column_count: 50,
      file_size_bytes: 32768,
      created_at: '2026-10-31T14:00:00Z',
      indexing_status: 'READY',
      columns: BENCHMARK_COLUMNS,
    },
  ],
  total: 2,
};

describe('E2E Browser Test: Table Column Quick Actions & Intelligence (WP 6.3 / DL-GAP-02)', () => {
  let previewServer;
  let browser;
  let baseUrl;

  before(async () => {
    previewServer = await preview({
      root: FRONTEND_DIR,
      build: { outDir: path.resolve(FRONTEND_DIR, 'dist') },
      preview: { port: 4188, host: '127.0.0.1' },
    });
    baseUrl = 'http://127.0.0.1:4188';

    browser = await chromium.launch({
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
    });
  });

  after(async () => {
    if (browser) await browser.close();
    if (previewServer) await previewServer.close();
  });

  const setupMockRoutes = async (page) => {
    await page.addInitScript((mockToken) => {
      window.localStorage.setItem('datalens_auth_token', mockToken);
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

    await page.route(new RegExp(`/datasets/${BENCHMARK_50COL_ID}$`), async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          dataset_id: BENCHMARK_50COL_ID,
          filename: 'wide_enterprise_50col.csv',
          shape: [50, 50],
          row_count: 50,
          column_count: 50,
          columns: BENCHMARK_COLUMNS,
          dtypes: Object.fromEntries(BENCHMARK_COLUMNS.map((c) => [c, 'int64'])),
          numeric_columns: BENCHMARK_COLUMNS,
          categorical_columns: [],
          date_columns: [],
          preview: BENCHMARK_ROWS,
          profile: BENCHMARK_PROFILE,
        }),
      });
    });

    await page.route(/\/profile/, async (route) => {
      const url = route.request().url();
      const payload = url.includes(BENCHMARK_50COL_ID) ? BENCHMARK_PROFILE : MOCK_PROFILE;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(payload),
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
      const postData = JSON.parse(route.request().postData() || '{}');
      const reqFilters = postData.filters || {};
      const targetDatasetId = postData.dataset_id;
      let baseRows = targetDatasetId === BENCHMARK_50COL_ID ? [...BENCHMARK_ROWS] : [...MOCK_ROWS];
      let filtered = baseRows;

      // Handle outside/outlier filtering
      if (reqFilters.revenue?.outside) {
        const [lo, hi] = reqFilters.revenue.outside;
        filtered = filtered.filter((r) => r.revenue < lo || r.revenue > hi);
      }
      // Handle range filtering
      if (reqFilters.revenue?.range) {
        const [lo, hi] = reqFilters.revenue.range;
        filtered = filtered.filter((r) => r.revenue >= lo && r.revenue <= hi);
      }
      // Handle categorical filtering
      if (Array.isArray(reqFilters.department)) {
        filtered = filtered.filter((r) => reqFilters.department.includes(r.department));
      }

      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          row_count: filtered.length,
          total: filtered.length,
          filtered_data: filtered,
          has_more: false,
        }),
      });
    });
  };

  // ---------------------------------------------------------------------------
  // Test 1: Column Header Action Trigger & Non-Interference with Sort
  // ---------------------------------------------------------------------------
  test('1. Column Header Action Trigger Opens Menu Without Triggering Sort & Inspects Metadata', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    // Select dataset
    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Data Table' }).click();

    // Scroll to Data Table
    const datasetSection = page.locator('#dataset');
    await datasetSection.waitFor({ state: 'visible', timeout: 8000 });
    await datasetSection.scrollIntoViewIfNeeded();

    // Check first row value before opening menu
    const firstRowBefore = await page.locator('tbody tr').first().innerText();

    // Click the column action trigger button
    const triggerBtn = page.locator('[data-testid="col-action-trigger-revenue"]');
    await triggerBtn.waitFor({ state: 'visible', timeout: 5000 });
    await triggerBtn.click();

    // Verify popover appears
    const popover = page.locator('[data-testid="column-intelligence-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    // Confirm table sorting did NOT change
    const firstRowAfter = await page.locator('tbody tr').first().innerText();
    assert.equal(firstRowBefore, firstRowAfter, 'Trigger button click must not alter column sorting');

    // Confirm metadata rendered in popover
    const popoverText = await popover.innerText();
    assert(popoverText.toLowerCase().includes('numeric'), 'Must display numeric badge');
    assert(popoverText.includes('0%'), 'Must display 0% missing');
    assert(popoverText.includes('4'), 'Must display distinct count of 4');

    // Confirm precomputed distribution stats in popover
    assert(popoverText.includes('100.0'), 'Must display min value 100.0');
    assert(popoverText.includes('500.0'), 'Must display max value 500.0');
    assert(popoverText.includes('207.50'), 'Must display mean value 207.50');

    // Confirm Distribution tab mini histogram sparkline
    const distPanel = page.locator('[data-testid="distribution-panel"]');
    await distPanel.waitFor({ state: 'visible', timeout: 5000 });
    assert(await distPanel.isVisible(), 'Distribution panel must be visible by default');

    // Close popover
    const closeBtn = page.locator('[data-testid="close-column-popover-btn"]');
    await closeBtn.click();
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // Test 2: Filter by Column Quick Action Flow
  // ---------------------------------------------------------------------------
  test('2. Filter by Column Quick Action Applies Numeric Range & Updates Table', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Data Table' }).click();

    const datasetSection = page.locator('#dataset');
    await datasetSection.waitFor({ state: 'visible', timeout: 8000 });
    await datasetSection.scrollIntoViewIfNeeded();

    // Open column menu
    const triggerBtn = page.locator('[data-testid="col-action-trigger-revenue"]');
    await triggerBtn.waitFor({ state: 'visible', timeout: 5000 });
    await triggerBtn.click();

    const popover = page.locator('[data-testid="column-intelligence-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    // Switch to Filter tab
    const filterTab = page.locator('[data-testid="tab-filter"]');
    await filterTab.click();

    // Set filter range 100 to 120 (excludes 500 row)
    const minInput = page.locator('[data-testid="numeric-filter-min"]');
    const maxInput = page.locator('[data-testid="numeric-filter-max"]');
    await minInput.fill('100');
    await maxInput.fill('120');

    const applyFilterBtn = page.locator('[data-testid="apply-column-filter-btn"]');
    await applyFilterBtn.click();

    // Popover dismisses automatically after apply
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    // Verify table filtered to matching rows (3 rows: 100, 120, 110)
    await page.waitForTimeout(300);
    const rows = page.locator('tbody tr');
    assert.equal(await rows.count(), 3, 'Table must display exactly 3 matching rows within range [100, 120]');

    // Re-open column menu and clear filter
    await triggerBtn.click();
    await popover.waitFor({ state: 'visible', timeout: 5000 });
    await filterTab.click();

    const clearFilterBtn = page.locator('[data-testid="clear-column-filter-btn"]');
    await clearFilterBtn.waitFor({ state: 'visible', timeout: 3000 });
    await clearFilterBtn.click();

    // Verify table restored to 4 rows
    await page.waitForTimeout(300);
    assert.equal(await rows.count(), 4, 'Table must restore all 4 rows upon clearing filter');

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // Test 3: Inspect Outliers Quick Action Flow
  // ---------------------------------------------------------------------------
  test('3. Inspect Outliers Action Filters Table Strictly Outside Tukey Fences', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Data Table' }).click();

    const datasetSection = page.locator('#dataset');
    await datasetSection.waitFor({ state: 'visible', timeout: 8000 });
    await datasetSection.scrollIntoViewIfNeeded();

    // Open column menu on revenue
    const triggerBtn = page.locator('[data-testid="col-action-trigger-revenue"]');
    await triggerBtn.waitFor({ state: 'visible', timeout: 5000 });
    await triggerBtn.click();

    const popover = page.locator('[data-testid="column-intelligence-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    // Switch to Outliers tab
    const outliersTab = page.locator('[data-testid="tab-outliers"]');
    await outliersTab.click();

    const outliersPanel = page.locator('[data-testid="outliers-panel"]');
    await outliersPanel.waitFor({ state: 'visible', timeout: 5000 });

    // Verify Tukey fences are displayed
    const panelText = await outliersPanel.innerText();
    assert(panelText.includes('50.00'), 'Must display lower fence 50.00');
    assert(panelText.includes('376.25'), 'Must display upper fence 376.25');
    assert(panelText.includes('1 row'), 'Must reflect 1 detected outlier');

    // Click "Filter Table to Outliers" button
    const filterOutliersBtn = page.locator('[data-testid="filter-outliers-btn"]');
    await filterOutliersBtn.click();

    // Popover closes, table updates to only the 1 outlier record (revenue=500)
    await popover.waitFor({ state: 'hidden', timeout: 2000 });
    await page.waitForTimeout(300);

    const rows = page.locator('tbody tr');
    assert.equal(await rows.count(), 1, 'Table must display exactly 1 outlier record outside Tukey fences');
    assert((await rows.first().innerText()).includes('500'), 'Displayed outlier row must have revenue=500');

    // The sidebar debounce (350 ms) must not wipe the filter, and a sidebar edit must be added to it
    await page.waitForTimeout(600);
    assert.equal(await rows.count(), 1, 'Outlier filter must survive the sidebar sync');
    await page.getByRole('button', { name: 'Filter by department' }).click();
    const combined = page.waitForRequest((r) => /\/filter/.test(r.url()));
    await page.locator('aside input[type="checkbox"]').first().check();
    const sent = (await combined).postDataJSON().filters;
    assert.ok(sent.revenue?.outside, 'Sidebar edit must keep the outlier filter');
    assert.equal(sent.department.length, 1);
    await page.locator('aside input[type="checkbox"]').first().uncheck();
    await page.waitForTimeout(600);

    // Clear outlier filter
    await triggerBtn.click();
    await popover.waitFor({ state: 'visible', timeout: 5000 });
    await outliersTab.click();

    const clearOutlierBtn = page.locator('[data-testid="clear-outlier-filter-btn"]');
    await clearOutlierBtn.waitFor({ state: 'visible', timeout: 3000 });
    await clearOutlierBtn.click();

    await page.waitForTimeout(300);
    assert.equal(await rows.count(), 4, 'Table must restore all 4 rows upon clearing outlier filter');

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // Test 4: Accessibility Keyboard Navigation & Mobile Viewport
  // ---------------------------------------------------------------------------
  test('4. Accessibility Keyboard Dismissal, Focus Restoration & Mobile Clamping', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Data Table' }).click();

    const datasetSection = page.locator('#dataset');
    await datasetSection.waitFor({ state: 'visible', timeout: 8000 });
    await datasetSection.scrollIntoViewIfNeeded();

    const triggerBtn = page.locator('[data-testid="col-action-trigger-revenue"]');
    await triggerBtn.waitFor({ state: 'visible', timeout: 5000 });
    await triggerBtn.click();

    const popover = page.locator('[data-testid="column-intelligence-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    // Test Escape key dismissal
    await page.keyboard.press('Escape');
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    // Confirm focus returned to trigger
    const isTriggerFocused = await triggerBtn.evaluate((node) => document.activeElement === node);
    assert.equal(isTriggerFocused, true, 'Focus must return to trigger button after Escape dismissal');

    // Resize to Mobile viewport (375x667)
    await page.setViewportSize({ width: 375, height: 667 });
    await triggerBtn.scrollIntoViewIfNeeded();
    await triggerBtn.click();

    await popover.waitFor({ state: 'visible', timeout: 5000 });

    // Verify mobile clamping: bounding box width <= 375 and left >= 0
    const box = await popover.boundingBox();
    assert.ok(box, 'Popover must have bounding box');
    assert(box.width <= 375, `Popover width (${box.width}px) must fit within mobile screen`);
    assert(box.x >= 0, `Popover x (${box.x}px) must not overflow off-screen`);
    assert(box.x + box.width <= 375, `Popover right edge (${box.x + box.width}) must not exceed viewport width`);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // Test 5: Show Categorical Distribution & Apply Categorical Filter by Column
  // ---------------------------------------------------------------------------
  test('5. Show Categorical Distribution & Apply Categorical Filter by Column Flow', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Data Table' }).click();

    const datasetSection = page.locator('#dataset');
    await datasetSection.waitFor({ state: 'visible', timeout: 8000 });
    await datasetSection.scrollIntoViewIfNeeded();

    // Open column menu on categorical column 'department'
    const triggerBtn = page.locator('[data-testid="col-action-trigger-department"]');
    await triggerBtn.waitFor({ state: 'visible', timeout: 5000 });
    await triggerBtn.click();

    const popover = page.locator('[data-testid="column-intelligence-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });

    // Verify metadata reflects Text type and 3 distinct values
    const popoverText = await popover.innerText();
    assert(popoverText.toLowerCase().includes('text'), 'Must display Text badge');
    assert(popoverText.includes('Distinct') && popoverText.includes('3'), 'Must display distinct count of 3');

    // Tab 1: Show Distribution panel displays precomputed top categories
    const distPanel = page.locator('[data-testid="distribution-panel"]');
    await distPanel.waitFor({ state: 'visible', timeout: 5000 });
    const distText = await distPanel.innerText();
    assert(distText.includes('Engineering'), 'Must display Engineering category');
    assert(distText.includes('Marketing'), 'Must display Marketing category');
    assert(distText.includes('Sales'), 'Must display Sales category');
    assert(distText.includes('50%'), 'Must display 50% frequency for Engineering');

    // Switch to Tab 2: Filter by Column
    const filterTab = page.locator('[data-testid="tab-filter"]');
    await filterTab.click();

    // Select Engineering category checkbox within the popover filter panel
    const engLabel = popover.locator('label', { hasText: 'Engineering' });
    await engLabel.waitFor({ state: 'visible', timeout: 3000 });
    await engLabel.click();

    const applyFilterBtn = page.locator('[data-testid="apply-column-filter-btn"]');
    await applyFilterBtn.click();

    // Popover automatically closes, table updates to 2 rows
    await popover.waitFor({ state: 'hidden', timeout: 2000 });
    await page.waitForTimeout(300);

    const rows = page.locator('tbody tr');
    assert.equal(await rows.count(), 2, 'Table must display exactly 2 rows for Engineering');
    const tableText = await rows.allInnerTexts();
    for (const rText of tableText) {
      assert(rText.includes('Engineering'), 'Every filtered row must be Engineering');
      assert(!rText.includes('Marketing'), 'Marketing must be excluded');
      assert(!rText.includes('Sales'), 'Sales must be excluded');
    }

    // Reopen and clear categorical filter
    await triggerBtn.click();
    await popover.waitFor({ state: 'visible', timeout: 5000 });
    await filterTab.click();

    const clearFilterBtn = page.locator('[data-testid="clear-column-filter-btn"]');
    await clearFilterBtn.waitFor({ state: 'visible', timeout: 3000 });
    await clearFilterBtn.click();

    await page.waitForTimeout(300);
    assert.equal(await rows.count(), 4, 'Table must restore all 4 rows upon clearing categorical filter');

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // Test 6: Real Browser 50-Column Wide Table Rendering & Column Menu Benchmark
  // ---------------------------------------------------------------------------
  test('6. Real Browser 50-Column Wide Table Rendering & Column Menu Benchmark', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupMockRoutes(page);

    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    // Select 50-column dataset card
    const datasetCard = page.locator(`[data-testid="dataset-card-${BENCHMARK_50COL_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });

    const renderStartTime = Date.now();
    await datasetCard.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Data Table' }).click();

    const datasetSection = page.locator('#dataset');
    await datasetSection.waitFor({ state: 'visible', timeout: 10000 });
    await datasetSection.scrollIntoViewIfNeeded();

    // Wait until at least 50 th column headers are rendered
    await page.waitForFunction(() => {
      const headers = document.querySelectorAll('thead th');
      return headers && headers.length >= 50;
    }, { timeout: 10000 });

    const tableRenderDurationMs = Date.now() - renderStartTime;
    console.log(`[BENCHMARK] 50-Column Table Browser Render Latency: ${tableRenderDurationMs}ms`);
    assert(tableRenderDurationMs < 8000, `50-column table browser render must complete in < 8000ms (actual: ${tableRenderDurationMs}ms)`);

    // Verify 50 column headers exist
    const headerCount = await page.locator('thead th').count();
    assert(headerCount >= 50, `Table must render at least 50 column headers (actual: ${headerCount})`);

    // Click column action trigger on col_25 (middle column)
    const trigger25 = page.locator('[data-testid="col-action-trigger-metric_col_25"]');
    await trigger25.waitFor({ state: 'visible', timeout: 5000 });

    const openStartTime = Date.now();
    await trigger25.click();

    const popover = page.locator('[data-testid="column-intelligence-popover"]');
    await popover.waitFor({ state: 'visible', timeout: 5000 });
    const menuOpenDurationMs = Date.now() - openStartTime;

    console.log(`[BENCHMARK] Col 25 Menu Mount & Open Latency: ${menuOpenDurationMs}ms`);
    assert(menuOpenDurationMs < 2000, `Column menu popover must open in < 2000ms (actual: ${menuOpenDurationMs}ms)`);

    // Verify popover reflects metric_col_25
    const popoverText = await popover.innerText();
    assert(popoverText.includes('metric_col_25'), 'Popover must show metric_col_25 metadata');

    // Close popover
    const closeBtn = page.locator('[data-testid="close-column-popover-btn"]');
    await closeBtn.click();
    await popover.waitFor({ state: 'hidden', timeout: 2000 });

    // Click column action trigger on col_50 (last column)
    const trigger50 = page.locator('[data-testid="col-action-trigger-metric_col_50"]');
    await trigger50.scrollIntoViewIfNeeded();
    await trigger50.waitFor({ state: 'visible', timeout: 5000 });

    const open50StartTime = Date.now();
    await trigger50.click();
    await popover.waitFor({ state: 'visible', timeout: 5000 });
    const menu50OpenDurationMs = Date.now() - open50StartTime;

    console.log(`[BENCHMARK] Col 50 Menu Mount & Open Latency: ${menu50OpenDurationMs}ms`);
    assert(menu50OpenDurationMs < 2000, `Column 50 menu popover must open in < 2000ms (actual: ${menu50OpenDurationMs}ms)`);

    const popover50Text = await popover.innerText();
    assert(popover50Text.includes('metric_col_50'), 'Popover must show metric_col_50 metadata');

    await page.close();
  });
});
