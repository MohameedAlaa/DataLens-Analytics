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
  access_token: 'mock-e2e-jwt-token-hygiene',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000001',
    email: 'hygiene-tester@datalens.ai',
    name: 'Hygiene Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID = 'ds-hygiene-e2e-001';

const MOCK_DATASET_LIST = {
  datasets: [
    {
      dataset_id: MOCK_DATASET_ID,
      filename: 'enterprise_financials_2026.csv',
      row_count: 500,
      column_count: 4,
      file_size_bytes: 45200,
      created_at: '2026-10-31T12:00:00Z',
      indexing_status: 'READY',
      hygiene_score: 95.5,
      hygiene_grade: 'A',
      hygiene_status: 'ready',
      columns: ['account_id', 'department', 'budget_amount', 'variance'],
    },
  ],
  total: 1,
};

const MOCK_DATASET_DETAIL = {
  dataset_id: MOCK_DATASET_ID,
  filename: 'enterprise_financials_2026.csv',
  shape: [500, 4],
  row_count: 500,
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
  preview: [
    { account_id: 101, department: 'Engineering', budget_amount: 150000, variance: 1200 },
    { account_id: 102, department: 'Marketing', budget_amount: 85000, variance: -450 },
    { account_id: 103, department: 'Sales', budget_amount: 220000, variance: 9500 },
    { account_id: 104, department: 'Operations', budget_amount: 60000, variance: 210 },
  ],
  filter_options: {
    department: { options: ['Engineering', 'Marketing', 'Sales', 'Operations'] },
  },
  hygiene_score: 95.5,
  hygiene_grade: 'A',
  hygiene_status: 'ready',
};

const MOCK_HYGIENE_PROFILE = {
  dataset_id: MOCK_DATASET_ID,
  filename: 'enterprise_financials_2026.csv',
  total_rows: 500,
  total_columns: 4,
  total_cells: 2000,
  total_null_cells: 30,
  duplicate_rows_count: 2,
  duplicate_rows_percentage: 0.4,
  memory_usage_bytes: 45200,
  memory_usage_formatted: '44.1 KB',
  quality_scores: {
    completeness: 98.5,
    uniqueness: 99.6,
    consistency: 99.0,
    overall: 95.5,
    grade: 'A',
  },
  columns: [
    {
      name: 'account_id',
      inferred_type: 'numeric',
      total_count: 500,
      null_count: 0,
      missing_percentage: 0.0,
      unique_count: 498,
      uniqueness_percentage: 99.6,
      is_constant: false,
      is_unique: false,
      distribution: { mean: 250.5, median: 250.0, std: 144.3, min: 1, max: 500, range: 499, q25: 125, q75: 375, iqr: 250 },
      outliers: { iqr: { outlier_count: 0, outlier_percentage: 0.0, lower_fence: -250, upper_fence: 750, status: 'evaluated' } },
    },
    {
      name: 'department',
      inferred_type: 'categorical',
      total_count: 500,
      null_count: 10,
      missing_percentage: 2.0, // < 5% Clean (Green)
      unique_count: 4,
      uniqueness_percentage: 0.8,
      is_constant: false,
      is_unique: false,
      top_categories: [{ value: 'Engineering', count: 180, percentage: 36.7 }],
    },
    {
      name: 'budget_amount',
      inferred_type: 'numeric',
      total_count: 500,
      null_count: 45,
      missing_percentage: 9.0, // 5-20% Warning (Orange)
      unique_count: 420,
      uniqueness_percentage: 92.3,
      is_constant: false,
      is_unique: false,
      distribution: { mean: 125000, median: 110000, std: 45000, min: 25000, max: 450000, range: 425000, q25: 85000, q75: 160000, iqr: 75000 },
      outliers: {
        iqr: {
          lower_fence: -27500,
          upper_fence: 272500,
          extreme_lower_fence: -140000,
          extreme_upper_fence: 385000,
          outlier_count: 4,
          outlier_percentage: 0.9,
          extreme_outlier_count: 1,
          status: 'evaluated',
        },
      },
    },
    {
      name: 'variance',
      inferred_type: 'numeric',
      total_count: 500,
      null_count: 120,
      missing_percentage: 24.0, // > 20% Critical (Terracotta)
      unique_count: 360,
      uniqueness_percentage: 94.7,
      is_constant: false,
      is_unique: false,
      distribution: { mean: 500, median: 120, std: 1500, min: -8000, max: 25000, range: 33000, q25: -200, q75: 900, iqr: 1100 },
      outliers: {
        iqr: {
          lower_fence: -1850,
          upper_fence: 2550,
          extreme_lower_fence: -3500,
          extreme_upper_fence: 4200,
          outlier_count: 8,
          outlier_percentage: 2.1,
          extreme_outlier_count: 3,
          status: 'evaluated',
        },
      },
    },
  ],
  recommendations: [
    {
      id: 'rem_missing_variance',
      type: 'missing_data',
      severity: 'critical',
      column: 'variance',
      title: "High Missing Rate in 'variance' (24.0%)",
      message: "Column 'variance' is missing 120 of 500 values (24.0%).",
      suggested_action: 'Impute missing values using median variance or inspect source accounting pipeline.',
      impact: 'Restores completeness without dropping 24% of rows during filtered analysis.',
    },
    {
      id: 'rem_outliers_budget',
      type: 'outliers',
      severity: 'warning',
      column: 'budget_amount',
      title: "Review 4 Outlier(s) in 'budget_amount'",
      message: "Column 'budget_amount' has 4 values beyond standard IQR fences [-27500, 272500].",
      suggested_action: 'Inspect extreme values for budget allocations to executive capital projects.',
      impact: 'Prevents statistical distortion in standard deviation and linear modeling.',
    },
    {
      id: 'rem_dup_rows',
      type: 'duplicates',
      severity: 'info',
      column: null,
      title: 'Deduplicate 2 Identical Rows (0.4%)',
      message: 'The dataset contains 2 completely duplicated rows.',
      suggested_action: 'Verify source data ingestion idempotency to prevent double-counting.',
      impact: 'Eliminates redundant records.',
    },
  ],
  profiled_at: '2026-10-31T12:05:00Z',
};

describe('E2E Browser Test: Dataset Hygiene Scorecard & Quality Badge (DL-GAP-06)', () => {
  let previewServer;
  let browser;
  let page;
  let baseUrl;

  before(async () => {
    previewServer = await preview({
      root: FRONTEND_DIR,
      build: { outDir: path.resolve(FRONTEND_DIR, 'dist') },
      preview: { port: 4180, host: '127.0.0.1' },
    });
    baseUrl = 'http://127.0.0.1:4180';

    browser = await chromium.launch({
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
    });
  });

  after(async () => {
    if (browser) await browser.close();
    if (previewServer) await previewServer.close();
  });

  test('Workspace header displays compact hygiene badge and opens inspection slide-over with color thresholds', async () => {
    page = await browser.newPage({ viewport: { width: 1440, height: 900 } });

    // Mock API routes
    await page.route('**/api/auth/refresh', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_AUTH_PAYLOAD),
      });
    });

    await page.route('**/api/auth/me', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_AUTH_PAYLOAD.user),
      });
    });

    await page.route('**/api/datasets', async (route) => {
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

    await page.route(`**/api/datasets/${MOCK_DATASET_ID}`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_DETAIL),
      });
    });

    await page.route(`**/api/datasets/${MOCK_DATASET_ID}/profile*`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_HYGIENE_PROFILE),
      });
    });

    await page.route('**/*stats*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          row_count: 500,
          column_count: 4,
          numeric_summary: {},
          categorical_summary: {},
          correlation_matrix: {},
        }),
      });
    });

    await page.route('**/api/reports*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ reports: [], total: 0 }),
      });
    });

    // 1. Navigate to application
    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });

    // 2. Select dataset from Navigator
    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 5000 });
    await datasetCard.click();

    // 3. Verify compact hygiene badge in header
    const hygieneBadge = page.locator('[data-testid="dataset-hygiene-badge"]');
    await hygieneBadge.waitFor({ state: 'visible', timeout: 5000 });
    const badgeText = await hygieneBadge.innerText();
    assert.match(badgeText, /Hygiene:\s*96%\s*Clean/i, 'Badge text displays score');
    assert.match(badgeText, /A/i, 'Badge text displays Grade A');

    // 4. Click badge to open slide-over panel
    await hygieneBadge.click();

    const slideover = page.locator('[data-testid="dataset-hygiene-slideover"]');
    await slideover.waitFor({ state: 'visible', timeout: 5000 });

    // 5. Verify slideover header & grade
    const gradeBadge = page.locator('[data-testid="hygiene-grade-badge"]');
    const gradeText = await gradeBadge.innerText();
    assert.match(gradeText, /Grade A · 96% Clean/i);

    // 6. Verify column missingness table and color pills
    const missingnessSection = page.locator('[data-testid="column-missingness-section"]');
    await missingnessSection.waitFor({ state: 'visible' });

    // Department: 2.0% -> Clean (emerald / green)
    const deptPill = page.locator('[data-testid="missingness-pill-department"]');
    assert.match(await deptPill.innerText(), /2\.0%/);

    // Budget: 9.0% -> Warning (amber / orange)
    const budgetPill = page.locator('[data-testid="missingness-pill-budget_amount"]');
    assert.match(await budgetPill.innerText(), /9\.0%/);

    // Variance: 24.0% -> Critical (rose / terracotta)
    const variancePill = page.locator('[data-testid="missingness-pill-variance"]');
    assert.match(await variancePill.innerText(), /24\.0%/);

    // 7. Verify Duplicate rows & Tukey IQR outliers
    const dupSection = page.locator('[data-testid="duplicate-rows-section"]');
    assert.match(await dupSection.innerText(), /2 Duplicate Row/i);

    const outlierSection = page.locator('[data-testid="outliers-section"]');
    assert.match(await outlierSection.innerText(), /budget_amount/i);
    assert.match(await outlierSection.innerText(), /variance/i);

    // 8. Verify Advisory Recommendations
    const recSection = page.locator('[data-testid="recommendations-section"]');
    assert.match(await recSection.innerText(), /High Missing Rate in 'variance'/i);
    assert.match(await recSection.innerText(), /Review 4 Outlier\(s\) in 'budget_amount'/i);

    // 9. Close slide-over with Escape key
    await page.keyboard.press('Escape');
    await slideover.waitFor({ state: 'hidden', timeout: 3000 });
  });
});
