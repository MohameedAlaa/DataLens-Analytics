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
  access_token: 'mock-e2e-jwt-token-calc-drawer',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000003',
    email: 'calc-tester@datalens.ai',
    name: 'Calc Drawer Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID = 'ds-calc-drawer-e2e-001';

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

const MOCK_QUANTITATIVE_TRACE = {
  trace_id: '4b6848be-5942-4f36-9bfe-7c08927e573a',
  schema_version: '1.0.0',
  dataset_id: MOCK_DATASET_ID,
  dataset_version: null,
  operation: 'mean',
  operation_label: 'Arithmetic Mean',
  target_column: 'salary',
  secondary_column: null,
  group_by_column: null,
  group_value: null,
  target_value: null,
  input_parameters: { skipna: true },
  applied_filters: { department: ['Engineering'] },
  total_row_count: 6,
  filter_row_count: 2,
  sample_size_valid: 2,
  null_count_excluded: 0,
  value: 115000.0,
  formula: "Mean(salary) WHERE department in ['Engineering']",
  equivalent_pandas_expression: "df[(df['department'].isin(['Engineering']))]['salary'].dropna().mean()",
  execution_timestamp: '2026-11-03T13:18:14.123456+00:00',
  duration_ms: 0.412,
  source_function: 'AnalyticsEngine.analyze',
};

describe('E2E Browser Test: Formula & Calculation Transparency Drawer (DL-GAP-03)', () => {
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
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_LIST),
      });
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
          columns: [
            {
              name: 'department',
              dtype: 'object',
              top_categories: [{ value: 'Engineering', count: 2 }],
            },
          ],
        }),
      });
    });

    await page.route(/\/stats/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          shape: [6, 4],
          columns: ['id', 'department', 'salary', 'age'],
          missing_cells: 0,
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

    // Mock chat responses for quantitative vs qualitative queries
    await page.route(/\/chat/, async (route) => {
      const postData = JSON.parse(route.request().postData() || '{}');
      const question = postData.question || '';

      if (question.includes('average') || question.includes('salary')) {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            answer: 'Average salary in Engineering is $115,000.',
            mode: 'analytics',
            citations: [],
            analytics: {
              operation: 'mean',
              column: 'salary',
              value: 115000.0,
            },
            calculation_trace: MOCK_QUANTITATIVE_TRACE,
          }),
        });
      } else {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            answer: 'This dataset describes company staff across three departments.',
            mode: 'rag',
            citations: [],
            analytics: null,
            calculation_trace: null,
          }),
        });
      }
    });
  }

  async function loadActiveDataset(page) {
    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });
    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();
    await page.getByRole('navigation', { name: 'Workspace Navigation' }).getByRole('button', { name: 'Data Table' }).click();

    const overview = page.locator('#analytics');
    await overview.waitFor({ state: 'visible', timeout: 8000 });
  }

  test('Floating Layout User Journey: Open Copilot, submit query, inspect drawer, copy pandas logic, navigate column', async () => {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
    });

    // Mock clipboard API permissions
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);

    await setupRoutes(page);
    await loadActiveDataset(page);

    // 1. Verify primary table rendered
    const tableWrapper = page.locator('[data-table-id="datalens-primary-table"]');
    await tableWrapper.waitFor({ state: 'visible', timeout: 8000 });

    // 2. Open Copilot via FAB
    const fabButton = page.locator('[data-testid="copilot-fab-trigger"]');
    await fabButton.waitFor({ state: 'visible', timeout: 5000 });
    await fabButton.click();

    // 3. Locate copilot input and submit calculation question
    const input = page.locator('[data-testid="copilot-input"]');
    await input.waitFor({ state: 'visible', timeout: 5000 });
    await input.fill('What is the average salary in Engineering?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();

    // 4. Observe the assistant response and disclosure trigger
    const trigger = page.locator('[data-testid="calculation-transparency-trigger"]');
    await trigger.waitFor({ state: 'visible', timeout: 8000 });
    const triggerText = await trigger.innerText();
    assert.match(triggerText, /View Calculation & Logic/);

    // 5. Verify initially collapsed (aria-expanded is false)
    assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
    const content = page.locator('[data-testid="calculation-transparency-drawer-content"]');
    assert.equal(await content.isVisible(), false);

    // 6. Click to expand drawer
    await trigger.click();
    assert.equal(await trigger.getAttribute('aria-expanded'), 'true');
    await content.waitFor({ state: 'visible', timeout: 3000 });

    // 7. Inspect result, formula, equivalent pandas logic, scope, and filters
    const resultVal = page.locator('[data-testid="calculation-result-value"]');
    assert.match(await resultVal.innerText(), /115,000/);

    const formulaEl = page.locator('[data-testid="calculation-formula-text"]');
    assert.match(await formulaEl.innerText(), /Mean\(salary\)/);

    const pandasEl = page.locator('[data-testid="calculation-pandas-expression"]');
    assert.match(await pandasEl.innerText(), /df\[.*department.*salary.*mean/);

    const scopeTotal = page.locator('[data-testid="scope-total-rows"]');
    assert.match(await scopeTotal.innerText(), /6/);

    const scopeValid = page.locator('[data-testid="scope-valid-observations"]');
    assert.match(await scopeValid.innerText(), /2/);

    const filtersEl = page.locator('[data-testid="calculation-applied-filters"]');
    assert.match(await filtersEl.innerText(), /department/);

    // 8. Click copy button
    const copyButton = page.locator('[data-testid="copy-pandas-expression-button"]');
    await copyButton.click();
    await page.waitForTimeout(300);

    // 9. Click target column button and verify table navigation event
    const targetColBtn = page.locator('[data-testid="calculation-target-column-button"]');
    await targetColBtn.waitFor({ state: 'visible' });
    assert.equal(await targetColBtn.innerText(), 'salary');

    const salaryHeader = page.locator('th[data-column-name="salary"]');
    await salaryHeader.waitFor({ state: 'visible' });
    await targetColBtn.click();

    // Verify highlight ring applied to salary header
    await page.waitForFunction(() => {
      const el = document.querySelector('th[data-column-name="salary"]');
      return el && el.className.includes('ring-brand-400');
    }, { timeout: 4000 });

    const headerClass = await salaryHeader.getAttribute('class');
    assert.match(headerClass, /ring-brand-400/);
    assert.match(headerClass, /bg-brand-500\/20/);

    // 10. Qualitative query returns no calculation drawer
    await input.fill('Tell me about the departments');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();
    await page.waitForTimeout(1000);

    // Exactly one calculation drawer trigger remains (on the first quantitative message)
    const allTriggers = page.locator('[data-testid="calculation-transparency-trigger"]');
    assert.equal(await allTriggers.count(), 1);

    await page.close();
  });

  test('Docked Layout: Calculation drawer expands seamlessly inside docked sidebar without horizontal overflow', async () => {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
    });

    await setupRoutes(page);
    await loadActiveDataset(page);

    // 1. Open Copilot via FAB
    const fabButton = page.locator('[data-testid="copilot-fab-trigger"]');
    await fabButton.waitFor({ state: 'visible', timeout: 5000 });
    await fabButton.click();

    // 2. Toggle to docked layout mode
    const dockToggle = page.locator('[data-testid="copilot-dock-toggle"]');
    await dockToggle.waitFor({ state: 'visible', timeout: 3000 });
    await dockToggle.click();

    const dockedSidebar = page.locator('[data-testid="copilot-docked-sidebar"]');
    await dockedSidebar.waitFor({ state: 'visible', timeout: 5000 });

    // 3. Submit quantitative query in docked mode
    const input = page.locator('[data-testid="copilot-input"]');
    await input.fill('What is average salary?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();

    // 4. Verify trigger and expand drawer in docked mode
    const trigger = page.locator('[data-testid="calculation-transparency-trigger"]');
    await trigger.waitFor({ state: 'visible', timeout: 8000 });
    await trigger.click();

    const content = page.locator('[data-testid="calculation-transparency-drawer-content"]');
    await content.waitFor({ state: 'visible', timeout: 3000 });

    // 5. Check no horizontal overflow in docked sidebar
    const scrollWidth = await content.evaluate((el) => el.scrollWidth);
    const clientWidth = await content.evaluate((el) => el.clientWidth);
    assert.ok(scrollWidth <= clientWidth + 5, `Expected scrollWidth (${scrollWidth}) <= clientWidth (${clientWidth})`);

    await page.close();
  });
});
