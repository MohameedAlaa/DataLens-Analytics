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
  access_token: 'mock-e2e-jwt-token-active-filter-bar',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000001',
    email: 'tester@datalens.ai',
    name: 'Filter Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID = 'ds-active-filter-e2e-001';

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

describe('E2E Browser Test: Active Global Filter Status Bar (DL-GAP-10)', () => {
  let previewServer;
  let browser;
  let baseUrl;

  before(async () => {
    previewServer = await preview({
      root: FRONTEND_DIR,
      build: { outDir: path.resolve(FRONTEND_DIR, 'dist') },
      preview: { port: 4195, host: '127.0.0.1' },
    });
    baseUrl = 'http://127.0.0.1:4195';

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

    // Mock filtering endpoint
    await page.route(/\/filter/, async (route) => {
      const payload = JSON.parse(route.request().postData() || '{}');
      const activeFilters = payload.filters || {};
      let filtered = [...MOCK_ROWS];

      if (Array.isArray(activeFilters.department) && activeFilters.department.length > 0) {
        filtered = filtered.filter((r) => activeFilters.department.includes(r.department));
      }
      if (activeFilters.salary) {
        if (Array.isArray(activeFilters.salary.range)) {
          const [lo, hi] = activeFilters.salary.range;
          if (lo !== '' && lo !== undefined) filtered = filtered.filter((r) => r.salary >= Number(lo));
          if (hi !== '' && hi !== undefined) filtered = filtered.filter((r) => r.salary <= Number(hi));
        }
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

  async function loadActiveDataset(page) {
    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });
    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();

    const overview = page.locator('#analytics');
    await overview.waitFor({ state: 'visible', timeout: 8000 });
  }

  test('Permanent Live Region is mounted even when no filters are active', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Verify permanent live region is attached in DOM
    const liveRegion = page.locator('[data-testid="active-filter-live-region"]');
    await liveRegion.waitFor({ state: 'attached', timeout: 5000 });
    assert.equal(await liveRegion.count(), 1);

    // Visible status bar is not rendered when no filters are active
    const statusBar = page.locator('[data-testid="active-filter-status-bar"]');
    assert.equal(await statusBar.count(), 0);

    await page.close();
  });

  test('Applying a categorical filter renders an active pill in the status bar beneath KPI cards', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Ensure dataset filters section is open
    const filterToggle = page.locator('[aria-label="Toggle Dataset Filters Section"]');
    await filterToggle.waitFor({ state: 'visible', timeout: 5000 });
    if ((await filterToggle.getAttribute('aria-expanded')) === 'false') {
      await filterToggle.click();
    }

    // Expand department column accordion
    const deptButton = page.locator('button[aria-label="Filter by department"]');
    await deptButton.waitFor({ state: 'visible', timeout: 5000 });
    await deptButton.scrollIntoViewIfNeeded();
    await deptButton.click();

    // Check 'Engineering'
    const engCheckbox = page.locator('label:has-text("Engineering") input[type="checkbox"]');
    await engCheckbox.waitFor({ state: 'visible', timeout: 5000 });
    await engCheckbox.scrollIntoViewIfNeeded();
    await engCheckbox.check();

    // Verify Active Filter Status Bar appears
    const statusBar = page.locator('[data-testid="active-filter-status-bar"]');
    await statusBar.waitFor({ state: 'visible', timeout: 6000 });

    // Verify the pill for Engineering renders
    const pill = page.locator('[data-testid="active-filter-pill-cat-department-Engineering"]');
    await pill.waitFor({ state: 'visible', timeout: 5000 });
    const pillText = await pill.innerText();
    assert.match(pillText, /department/);
    assert.match(pillText, /Engineering/);

    // Verify Clear All Filters button is rendered
    const clearAllBtn = page.locator('[data-testid="clear-all-filters-btn"]');
    assert.equal(await clearAllBtn.isVisible(), true);

    await page.close();
  });

  test('Clicking ✕ on a pill removes the constraint and collapses status bar', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open filters and select Engineering
    const filterToggle = page.locator('[aria-label="Toggle Dataset Filters Section"]');
    await filterToggle.waitFor({ state: 'visible', timeout: 5000 });
    if ((await filterToggle.getAttribute('aria-expanded')) === 'false') {
      await filterToggle.click();
    }
    const deptButton = page.locator('button[aria-label="Filter by department"]');
    await deptButton.waitFor({ state: 'visible', timeout: 5000 });
    await deptButton.scrollIntoViewIfNeeded();
    await deptButton.click();
    const engCheckbox = page.locator('label:has-text("Engineering") input[type="checkbox"]');
    await engCheckbox.waitFor({ state: 'visible', timeout: 5000 });
    await engCheckbox.scrollIntoViewIfNeeded();
    await engCheckbox.check();

    // Wait for pill to render
    const pillDismissBtn = page.locator('[data-testid="dismiss-pill-btn-cat-department-Engineering"]');
    await pillDismissBtn.waitFor({ state: 'visible', timeout: 6000 });

    // Dismiss the pill
    await pillDismissBtn.click();

    // Verify Active Filter Status Bar collapses
    const statusBar = page.locator('[data-testid="active-filter-status-bar"]');
    await statusBar.waitFor({ state: 'detached', timeout: 5000 });
    assert.equal(await statusBar.count(), 0);

    // Verify live region announced removal
    const liveText = await page.locator('[data-testid="active-filter-live-region"]').innerText();
    assert.match(liveText, /All filters removed/);

    await page.close();
  });

  test('Clear All Filters button atomically resets all filters', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open filters and select Marketing
    const filterToggle = page.locator('[aria-label="Toggle Dataset Filters Section"]');
    await filterToggle.waitFor({ state: 'visible', timeout: 5000 });
    if ((await filterToggle.getAttribute('aria-expanded')) === 'false') {
      await filterToggle.click();
    }
    const deptButton = page.locator('button[aria-label="Filter by department"]');
    await deptButton.waitFor({ state: 'visible', timeout: 5000 });
    await deptButton.scrollIntoViewIfNeeded();
    await deptButton.click();
    const mktCheckbox = page.locator('label:has-text("Marketing") input[type="checkbox"]');
    await mktCheckbox.waitFor({ state: 'visible', timeout: 5000 });
    await mktCheckbox.scrollIntoViewIfNeeded();
    await mktCheckbox.check();

    const clearAllBtn = page.locator('[data-testid="clear-all-filters-btn"]');
    await clearAllBtn.waitFor({ state: 'visible', timeout: 6000 });

    // Click Clear All Filters
    await clearAllBtn.click();

    // Status bar unmounts
    const statusBar = page.locator('[data-testid="active-filter-status-bar"]');
    await statusBar.waitFor({ state: 'detached', timeout: 5000 });
    assert.equal(await statusBar.count(), 0);

    // Live region announces restoration
    const liveText = await page.locator('[data-testid="active-filter-live-region"]').innerText();
    assert.match(liveText, /cleared/);

    await page.close();
  });
});
