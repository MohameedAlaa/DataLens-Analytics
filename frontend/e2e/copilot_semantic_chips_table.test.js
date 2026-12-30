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
  access_token: 'mock-e2e-jwt-token-semantic-chips',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000009',
    email: 'chips-tester@datalens.ai',
    name: 'Semantic Chips Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID = 'ds-semantic-chips-e2e-001';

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

describe('E2E Browser Test: Tokenized Semantic Query Chips & Autocomplete (DL-GAP-09)', () => {
  let previewServer;
  let browser;
  let baseUrl;

  before(async () => {
    previewServer = await preview({
      root: FRONTEND_DIR,
      build: { outDir: path.resolve(FRONTEND_DIR, 'dist') },
      preview: { port: 4197, host: '127.0.0.1' },
    });
    baseUrl = 'http://127.0.0.1:4197';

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

    await page.route(/\/chat/, async (route) => {
      const resp = {
        answer: 'Average salary in Engineering is $115,000 across 2 recorded team members.',
        mode: 'analytics',
        citations: [],
        semantic_tokens: {
          measures: [
            {
              column: 'salary',
              display_name: 'salary',
              dtype: 'int64',
              matched_term: 'salary',
              explicit_aggregation: 'avg',
            },
          ],
          filters: [
            {
              column: 'department',
              value: 'Engineering',
              operator: '=',
              value_type: 'string',
            },
          ],
          temporal_windows: [],
          unresolved: [],
        },
      };

      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(resp),
      });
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

  test('Full Interaction: Autocomplete suggestion -> Submit query -> Render Token Chips -> Click chip highlights table column (AC-1 & AC-2)', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Verify primary table rendered
    const tableWrapper = page.locator('[data-table-id="datalens-primary-table"]');
    await tableWrapper.waitFor({ state: 'visible', timeout: 8000 });

    // Open Copilot FAB
    const fabButton = page.locator('[data-testid="copilot-fab-trigger"]');
    await fabButton.waitFor({ state: 'visible', timeout: 5000 });
    await fabButton.click();

    const copilotInput = page.locator('[data-testid="copilot-input"]');
    await copilotInput.waitFor({ state: 'visible', timeout: 5000 });

    // 1. Verify Query Autocomplete behavior
    await copilotInput.fill('sal');
    const autocompleteListbox = page.locator('[data-testid="copilot-autocomplete-listbox"]');
    await autocompleteListbox.waitFor({ state: 'visible', timeout: 5000 });

    // Suggestion option for measure salary visible
    const option0 = page.locator('[data-testid="autocomplete-option-0"]');
    await option0.waitFor({ state: 'visible', timeout: 3000 });
    const optionText = await option0.innerText();
    assert.match(optionText, /salary/i);

    // Press Enter on autocomplete suggestion to insert
    await copilotInput.press('Enter');

    // Type query and submit
    await copilotInput.fill('What is average salary in Engineering?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();

    // 2. Verify Query Token Chips render (AC-1)
    const measureChip = page.locator('[data-testid="token-chip-measure-salary"]');
    await measureChip.waitFor({ state: 'visible', timeout: 8000 });
    const measureChipText = await measureChip.innerText();
    assert.match(measureChipText, /salary/i);
    assert.match(measureChipText, /\(avg\)/i);

    const filterChip = page.locator('[data-testid="token-chip-filter-department"]');
    await filterChip.waitFor({ state: 'visible', timeout: 5000 });
    const filterChipText = await filterChip.innerText();
    assert.match(filterChipText, /department/i);
    assert.match(filterChipText, /Engineering/i);

    // 3. Verify Table Navigation on Chip Click (AC-2)
    const salaryHeader = page.locator('th[data-column-name="salary"]');
    await salaryHeader.waitFor({ state: 'visible' });

    // Click measure chip
    await measureChip.click();

    // Verify highlight ring applied to salary header
    await page.waitForFunction(() => {
      const el = document.querySelector('th[data-column-name="salary"]');
      return el && el.className.includes('ring-brand-400');
    }, { timeout: 4000 });

    const headerClass = await salaryHeader.getAttribute('class');
    assert.match(headerClass, /ring-brand-400/);
    assert.match(headerClass, /bg-brand-500\/20/);

    await page.close();
  });

  test('Dataset Isolation & Keyboard Navigation: Stale dataset events rejected and Combobox Escape key works', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    const tableWrapper = page.locator('[data-table-id="datalens-primary-table"]');
    await tableWrapper.waitFor({ state: 'visible', timeout: 8000 });

    // Open Copilot FAB
    const fabButton = page.locator('[data-testid="copilot-fab-trigger"]');
    await fabButton.click();

    const copilotInput = page.locator('[data-testid="copilot-input"]');
    await copilotInput.waitFor({ state: 'visible', timeout: 5000 });

    // Test Combobox Keyboard Navigation & Escape dismissal
    await copilotInput.fill('dep');
    const autocompleteListbox = page.locator('[data-testid="copilot-autocomplete-listbox"]');
    await autocompleteListbox.waitFor({ state: 'visible', timeout: 5000 });

    // Press ArrowDown to navigate options
    await copilotInput.press('ArrowDown');
    // Press Escape to dismiss combobox listbox
    await copilotInput.press('Escape');
    await autocompleteListbox.waitFor({ state: 'hidden', timeout: 3000 });

    // Test Stale Dataset Isolation:
    // Dispatch datalens:highlight-column with stale dataset ID
    await page.evaluate(() => {
      window.dispatchEvent(
        new CustomEvent('datalens:highlight-column', {
          detail: {
            columnName: 'salary',
            datasetId: 'stale-old-dataset-id',
          },
        })
      );
    });

    // Wait 500ms and verify salary header NEVER received highlight ring
    await page.waitForTimeout(500);
    const salaryHeader = page.locator('th[data-column-name="salary"]');
    const staleHeaderClass = await salaryHeader.getAttribute('class');
    assert.doesNotMatch(staleHeaderClass || '', /ring-brand-400/);

    // Now dispatch valid active dataset event
    await page.evaluate((dsId) => {
      window.dispatchEvent(
        new CustomEvent('datalens:highlight-column', {
          detail: {
            columnName: 'salary',
            datasetId: dsId,
          },
        })
      );
    }, MOCK_DATASET_ID);

    await page.waitForFunction(() => {
      const el = document.querySelector('th[data-column-name="salary"]');
      return el && el.className.includes('ring-brand-400');
    }, { timeout: 3000 });

    const activeHeaderClass = await salaryHeader.getAttribute('class');
    assert.match(activeHeaderClass, /ring-brand-400/);

    await page.close();
  });
});
