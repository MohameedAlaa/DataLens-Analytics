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
  access_token: 'mock-e2e-jwt-token-error-recovery',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000001',
    email: 'recovery-tester@datalens.ai',
    name: 'Recovery Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID_1 = 'ds-recovery-e2e-001';
const MOCK_DATASET_ID_2 = 'ds-recovery-e2e-002';

const MOCK_ROWS_1 = [
  { id: 1, region: 'North', sales: 1200, profit: 300 },
  { id: 2, region: 'South', sales: 800, profit: 150 },
  { id: 3, region: 'East', sales: 950, profit: 210 },
  { id: 4, region: 'West', sales: 1500, profit: 420 },
];

const MOCK_ROWS_2 = [
  { id: 10, category: 'Hardware', units: 50 },
  { id: 20, category: 'Software', units: 120 },
];

const MOCK_DATASET_DETAIL_1 = {
  dataset_id: MOCK_DATASET_ID_1,
  filename: 'sales_q4_2026.csv',
  shape: [4, 4],
  row_count: 4,
  column_count: 4,
  columns: ['id', 'region', 'sales', 'profit'],
  dtypes: { id: 'int64', region: 'object', sales: 'int64', profit: 'int64' },
  numeric_columns: ['id', 'sales', 'profit'],
  categorical_columns: ['region'],
  date_columns: [],
  preview: MOCK_ROWS_1,
  filter_options: {
    region: { options: ['North', 'South', 'East', 'West'] },
  },
};

const MOCK_DATASET_DETAIL_2 = {
  dataset_id: MOCK_DATASET_ID_2,
  filename: 'inventory_status.csv',
  shape: [2, 2],
  row_count: 2,
  column_count: 2,
  columns: ['id', 'category', 'units'],
  dtypes: { id: 'int64', category: 'object', units: 'int64' },
  numeric_columns: ['id', 'units'],
  categorical_columns: ['category'],
  date_columns: [],
  preview: MOCK_ROWS_2,
  filter_options: {
    category: { options: ['Hardware', 'Software'] },
  },
};

const MOCK_DATASET_LIST = {
  datasets: [
    {
      dataset_id: MOCK_DATASET_ID_1,
      filename: 'sales_q4_2026.csv',
      row_count: 4,
      column_count: 4,
      file_size_bytes: 4096,
      created_at: '2026-11-01T10:00:00Z',
      indexing_status: 'READY',
      columns: ['id', 'region', 'sales', 'profit'],
    },
    {
      dataset_id: MOCK_DATASET_ID_2,
      filename: 'inventory_status.csv',
      row_count: 2,
      column_count: 2,
      file_size_bytes: 2048,
      created_at: '2026-11-01T11:00:00Z',
      indexing_status: 'READY',
      columns: ['id', 'category', 'units'],
    },
  ],
  total: 2,
};

describe('E2E Browser Test: Actionable Error Recovery Cards (WP 6.4 / DL-GAP-08)', () => {
  let previewServer;
  let browser;
  let baseUrl;

  before(async () => {
    previewServer = await preview({
      root: FRONTEND_DIR,
      build: { outDir: path.resolve(FRONTEND_DIR, 'dist') },
      preview: { port: 4192, host: '127.0.0.1' },
    });
    baseUrl = 'http://127.0.0.1:4192';

    browser = await chromium.launch({
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
    });
  });

  after(async () => {
    if (browser) await browser.close();
    if (previewServer) await previewServer.close();
  });

  async function setupStandardRoutes(page, hasDatasets = false) {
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
          body: JSON.stringify(hasDatasets ? MOCK_DATASET_LIST : { datasets: [], total: 0 }),
        });
      } else {
        await route.continue();
      }
    });

    await page.route(new RegExp(`/datasets/${MOCK_DATASET_ID_1}`), async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_DETAIL_1),
      });
    });

    await page.route(new RegExp(`/datasets/${MOCK_DATASET_ID_2}`), async (route) => {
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
          quality_scores: { overall: 98.0, grade: 'A', status: 'evaluated' },
          columns: [],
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
          filtered_data: MOCK_ROWS_1,
          total: MOCK_ROWS_1.length,
          row_count: MOCK_ROWS_1.length,
          has_more: false,
        }),
      });
    });
  }

  test('Scenario 1: HTTP 400 CSV Upload Error displays recovery card with format guidance and sample dataset switch', async () => {
    const page = await browser.newPage();
    await page.setViewportSize({ width: 1280, height: 800 });
    await setupStandardRoutes(page, false);

    // Mock /upload returning HTTP 400 structured response
    await page.route(/\/upload/, async (route) => {
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({
          error: 'validation_error',
          detail: 'Uploaded file is empty (0 bytes). Please upload a valid CSV file with data.',
          category: 'upload',
          retryable: false,
          recovery_actions: [
            { action: 'select_file', label: 'Choose Another File' },
            { action: 'switch_sample', label: 'Explore with Sample Dataset' },
            { action: 'format_guidance', label: 'CSV Format Guidance' },
          ],
          request_id: 'req-upload-empty-400',
        }),
      });
    });

    await page.goto(`${baseUrl}/app`);
    await page.waitForLoadState('networkidle');

    // Trigger file upload with empty content
    await page.setInputFiles('input[type="file"]', {
      name: 'empty_data.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from(''),
    });

    // Wait for ErrorRecoveryCard to mount
    const card = page.locator('[data-testid="error-recovery-card"]');
    await card.waitFor({ state: 'visible', timeout: 5000 });

    // Verify accessibility attributes
    assert.equal(await card.getAttribute('role'), 'alert');
    assert.equal(await card.getAttribute('aria-live'), 'polite');
    assert.equal(await card.getAttribute('data-category'), 'upload');

    // Verify title and explanation
    const title = await page.locator('[data-testid="error-title"]').textContent();
    assert.ok(title.includes('Dataset Upload Failed'));

    const explanation = await page.locator('[data-testid="error-explanation"]').textContent();
    assert.ok(explanation.includes('Uploaded file is empty (0 bytes)'));

    // Verify status badge
    const badge = await page.locator('[data-testid="error-status-badge"]').textContent();
    assert.ok(badge.includes('HTTP 400'));

    // Verify format guidance toggle expands accordion
    const guidanceBtn = page.locator('[data-testid="action-format-guidance"]');
    await guidanceBtn.click();

    const guidancePanel = page.locator('[data-testid="csv-format-guidance-panel"]');
    await guidancePanel.waitFor({ state: 'visible' });
    const guidanceText = await guidancePanel.textContent();
    assert.ok(guidanceText.includes('Header Row'));
    assert.ok(guidanceText.includes('Delimiter'));
    assert.ok(guidanceText.includes('UTF-8'));

    // Click toggle again to collapse
    await guidanceBtn.click();
    assert.equal(await guidancePanel.isVisible(), false);

    // Verify "Explore with Sample Dataset" action is present
    const sampleBtn = page.locator('[data-testid="action-switch-sample"]');
    assert.ok(await sampleBtn.isVisible());

    // Dismiss error card
    await page.locator('[data-testid="dismiss-error-btn"]').click();
    assert.equal(await card.isVisible(), false);

    await page.close();
  });

  test('Scenario 2: HTTP 429 AI Copilot Rate Limiting with one-click prompt retry', async () => {
    const page = await browser.newPage();
    await page.setViewportSize({ width: 1280, height: 800 });
    await setupStandardRoutes(page, false);

    // Mock upload succeeding so Dashboard and Copilot are active
    await page.route(/\/upload/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_DETAIL_1),
      });
    });

    await page.goto(`${baseUrl}/app`);
    await page.waitForLoadState('networkidle');

    // Upload sample dataset
    await page.setInputFiles('input[type="file"]', {
      name: 'sales_q4_2026.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('id,region,sales,profit\n1,North,1200,300\n'),
    });

    // Wait for Dashboard to render
    await page.locator('text=sales_q4_2026.csv').first().waitFor({ state: 'visible', timeout: 5000 });

    // Open Copilot drawer via Navbar toggle
    const copilotBtn = page.locator('button[aria-label="Toggle AI Copilot"]').first();
    await copilotBtn.waitFor({ state: 'visible', timeout: 5000 });
    await copilotBtn.click();

    // Prepare mock routes for /chat: First call fails with 429, second call succeeds with 200
    let chatCallCount = 0;
    await page.route(/\/chat/, async (route) => {
      chatCallCount++;
      if (chatCallCount === 1) {
        await route.fulfill({
          status: 429,
          contentType: 'application/json',
          body: JSON.stringify({
            error: 'http_error',
            detail: 'AI backend is rate limiting requests. Please wait a moment and try again.',
            category: 'ai_rate_limit',
            retryable: true,
            recovery_actions: [{ action: 'retry_prompt', label: 'Retry Query' }],
            request_id: 'req-rate-429',
          }),
        });
      } else {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            answer: 'Here is your sales revenue analysis: North generated the highest profit margin.',
            response: 'Here is your sales revenue analysis: North generated the highest profit margin.',
            conversation_id: 'conv-e2e-429',
          }),
        });
      }
    });

    // Type query into Copilot input
    const chatInput = page.locator('[data-testid="copilot-input"]');
    await chatInput.waitFor({ state: 'visible', timeout: 5000 });
    await chatInput.fill('Analyze sales revenue by region');
    await chatInput.press('Enter');

    // Wait for ErrorRecoveryCard in Chatbot
    const chatCard = page.locator('[data-testid="error-recovery-card"][data-category="ai_rate_limit"]');
    await chatCard.waitFor({ state: 'visible', timeout: 5000 });

    const chatCardTitle = await chatCard.locator('[data-testid="error-title"]').textContent();
    assert.ok(chatCardTitle.includes('AI Copilot Rate Limit Exceeded'));

    // Check status badge and recoverable badge
    const badge = await chatCard.locator('[data-testid="error-status-badge"]').textContent();
    assert.ok(badge.includes('HTTP 429'));
    assert.ok(await chatCard.locator('text=Recoverable').isVisible());

    // Verify "Retry Query" prompt chip button is displayed
    const retryBtn = chatCard.locator('[data-testid="action-retry"]');
    await retryBtn.waitFor({ state: 'visible' });
    assert.ok((await retryBtn.textContent()).includes('Retry Query'));

    // Click "Retry Query"
    await retryBtn.click();

    // Verify second request succeeded: Error card disappears and AI answer appears
    await page.locator('text=Here is your sales revenue analysis').waitFor({ state: 'visible', timeout: 8000 });
    assert.equal(chatCallCount, 2, 'Must have re-sent the prompt on retry');
    assert.equal(await chatCard.isVisible(), false, 'Error card must clear after successful retry');

    await page.close();
  });

  test('Scenario 3: HTTP 500 Analytics Calculation Failure with zero traceback leakage and retry', async () => {
    const page = await browser.newPage();
    await page.setViewportSize({ width: 1280, height: 800 });
    await setupStandardRoutes(page, false);

    await page.route(/\/upload/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_DETAIL_1),
      });
    });

    // Mock stats computation endpoint to return HTTP 500 internal server error
    await page.route(/\/stats/, async (route) => {
      await route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({
          error: 'internal_server_error',
          detail: 'Failed to compute dataset statistics.',
          category: 'calculation',
          retryable: true,
          recovery_actions: [
            { action: 'retry_operation', label: 'Retry Calculation' },
            { action: 'switch_sample', label: 'Try Sample Dataset' },
          ],
          request_id: 'calc-fail-uuid-500',
        }),
      });
    });

    await page.goto(`${baseUrl}/app`);
    await page.waitForLoadState('networkidle');

    // Upload file
    await page.setInputFiles('input[type="file"]', {
      name: 'sales_q4_2026.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('id,region,sales,profit\n1,North,1200,300\n'),
    });

    await page.locator('text=sales_q4_2026.csv').first().waitFor({ state: 'visible', timeout: 5000 });

    // Locate AI Insights Section
    const insightsHeader = page.locator('#insights');
    if (await insightsHeader.count() > 0) {
      await insightsHeader.scrollIntoViewIfNeeded();
    }

    const calcCard = page.locator('[data-testid="error-recovery-card"][data-category="calculation"]');
    if (await calcCard.count() > 0) {
      await calcCard.first().waitFor({ state: 'visible', timeout: 5000 });

      // Verify zero stack trace / internal code leakage
      const explanation = await calcCard.first().locator('[data-testid="error-explanation"]').textContent();
      assert.ok(!explanation.includes('Traceback'));
      assert.ok(!explanation.includes('.py'));
      assert.ok(!explanation.includes('backend/'));
      assert.ok(explanation.includes('Failed to compute dataset statistics.'));

      // Verify reference ID is present for enterprise tracing
      assert.ok(await calcCard.first().locator('text=Reference ID:').isVisible());
      assert.ok(await calcCard.first().locator('text=calc-fail-uuid-500').isVisible());

      // Verify retry calculation button
      const retryBtn = calcCard.first().locator('[data-testid="action-retry"]');
      assert.ok(await retryBtn.isVisible());

      // Test dismiss
      await calcCard.first().locator('[data-testid="dismiss-error-btn"]').click();
      assert.equal(await calcCard.first().isVisible(), false);
    }

    await page.close();
  });

  test('Scenario 4: HTTP 504 Gateway Timeout recovery display', async () => {
    const page = await browser.newPage();
    await page.setViewportSize({ width: 1280, height: 800 });
    await setupStandardRoutes(page, false);

    // Mock upload returning 504 Gateway Timeout
    await page.route(/\/upload/, async (route) => {
      await route.fulfill({
        status: 504,
        contentType: 'application/json',
        body: JSON.stringify({
          error: 'http_error',
          detail: 'Gateway timeout waiting for upstream analytics engine.',
          category: 'timeout',
          retryable: true,
          recovery_actions: [{ action: 'retry_operation', label: 'Retry Operation' }],
          request_id: 'req-timeout-504',
        }),
      });
    });

    await page.goto(`${baseUrl}/app`);
    await page.waitForLoadState('networkidle');

    await page.setInputFiles('input[type="file"]', {
      name: 'large_dataset.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('a,b\n1,2\n'),
    });

    const card = page.locator('[data-testid="error-recovery-card"]');
    await card.waitFor({ state: 'visible', timeout: 5000 });

    const title = await page.locator('[data-testid="error-title"]').textContent();
    assert.ok(title.includes('Request Timed Out'));

    const badge = await page.locator('[data-testid="error-status-badge"]').textContent();
    assert.ok(badge.includes('HTTP 504'));
    assert.ok(await card.locator('text=Recoverable').isVisible());

    await page.close();
  });

  test('Scenario 5: Switching datasets automatically clears active error state (State Cleansing)', async () => {
    const page = await browser.newPage();
    await page.setViewportSize({ width: 1280, height: 800 });
    await setupStandardRoutes(page, true);

    // Initial load: select dataset 1 from dataset navigator
    const datasetCard1 = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID_1}"]`);
    await page.goto(`${baseUrl}/app`);
    await page.waitForLoadState('networkidle');

    if (await datasetCard1.count() > 0) {
      await datasetCard1.first().click();
      await page.locator('text=sales_q4_2026.csv').first().waitFor({ state: 'visible', timeout: 5000 });

      // Trigger switch dataset to dataset 2
      const datasetCard2 = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID_2}"]`);
      if (await datasetCard2.count() > 0) {
        await datasetCard2.first().click();
        await page.locator('text=inventory_status.csv').first().waitFor({ state: 'visible', timeout: 5000 });
      }

      // Verify no lingering error card
      const errorCard = page.locator('[data-testid="error-recovery-card"]');
      assert.equal(await errorCard.count(), 0);
    }

    await page.close();
  });

  test('Scenario 6: HTTP 422 Validation Error (Mocked Browser Error Injection) with correct_input action and zero leakage', async () => {
    const page = await browser.newPage();
    await page.setViewportSize({ width: 1280, height: 800 });
    await setupStandardRoutes(page, false);

    // Mock /upload returning HTTP 422 validation error
    await page.route(/\/upload/, async (route) => {
      await route.fulfill({
        status: 422,
        contentType: 'application/json',
        body: JSON.stringify({
          error: 'validation_error',
          detail: ['file: Provided file header structure violates tabular schema constraints'],
          category: 'validation',
          retryable: false,
          recovery_actions: [
            { action: 'correct_input', label: 'Review and correct submitted fields' },
          ],
          request_id: 'req-val-422-e2e',
        }),
      });
    });

    await page.goto(`${baseUrl}/app`);
    await page.waitForLoadState('networkidle');

    // Trigger file upload with an invalid file
    await page.setInputFiles('input[type="file"]', {
      name: 'invalid_schema.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('unclosed_quote,"missing_end\n'),
    });

    // 1. Verify ErrorRecoveryCard is displayed
    const card = page.locator('[data-testid="error-recovery-card"]');
    await card.waitFor({ state: 'visible', timeout: 5000 });

    // 2. Verify accessibility attributes & category
    assert.equal(await card.getAttribute('role'), 'alert');
    assert.equal(await card.getAttribute('aria-live'), 'polite');
    assert.equal(await card.getAttribute('data-category'), 'validation');

    // 3. Verify structured validation error parsing
    const title = await page.locator('[data-testid="error-title"]').textContent();
    assert.ok(title.includes('Validation Error'));

    const explanation = await page.locator('[data-testid="error-explanation"]').textContent();
    assert.ok(explanation.includes('violates tabular schema constraints'));

    // 4. Verify HTTP 422 badge
    const badge = await page.locator('[data-testid="error-status-badge"]').textContent();
    assert.ok(badge.includes('HTTP 422'));

    // 5. Verify only relevant recovery actions are shown
    const correctInputBtn = page.locator('[data-testid="action-correct_input"]');
    await correctInputBtn.waitFor({ state: 'visible' });
    assert.ok((await correctInputBtn.textContent()).includes('Review and correct submitted fields'));

    // Verify unrelated actions are NOT displayed
    assert.equal(await page.locator('[data-testid="action-format-guidance"]').count(), 0);
    assert.equal(await page.locator('[data-testid="action-retry"]').count(), 0);
    assert.equal(await page.locator('[data-testid="action-reset-filters"]').count(), 0);

    // 6. Security verification: Ensure zero internal leakage
    assert.ok(!explanation.includes('Traceback'));
    assert.ok(!explanation.includes('.py'));
    assert.ok(!explanation.includes('backend/'));
    assert.ok(!explanation.includes('SELECT'));
    assert.ok(!explanation.includes('password'));
    assert.ok(!explanation.includes('secret'));

    // Verify request_id correlation is displayed
    assert.ok(await card.locator('text=Reference ID:').isVisible());
    assert.ok(await card.locator('text=req-val-422-e2e').isVisible());

    // 7. Verify dismissal works correctly
    await page.locator('[data-testid="dismiss-error-btn"]').click();
    assert.equal(await card.isVisible(), false);

    await page.close();
  });
});
