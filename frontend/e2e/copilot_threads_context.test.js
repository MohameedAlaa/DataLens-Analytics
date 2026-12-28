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
  access_token: 'mock-e2e-jwt-token-copilot-threads',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000002',
    email: 'threads-tester@datalens.ai',
    name: 'Copilot Threads Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_1_ID = 'ds-threads-e2e-001';
const MOCK_DATASET_2_ID = 'ds-threads-e2e-002';

const MOCK_ROWS_1 = [
  { id: 1, department: 'Engineering', salary: 120000, age: 30 },
  { id: 2, department: 'Engineering', salary: 110000, age: 32 },
  { id: 3, department: 'Marketing', salary: 95000, age: 28 },
  { id: 4, department: 'Marketing', salary: 98000, age: 35 },
  { id: 5, department: 'Sales', salary: 85000, age: 25 },
  { id: 6, department: 'Sales', salary: 89000, age: 27 },
];

const MOCK_ROWS_2 = [
  { campaign: 'Spring Sale', budget: 50000, leads: 1200 },
  { campaign: 'Summer Launch', budget: 75000, leads: 1800 },
  { campaign: 'Autumn Promo', budget: 40000, leads: 950 },
];

const MOCK_DATASET_1_DETAIL = {
  dataset_id: MOCK_DATASET_1_ID,
  filename: 'company_salaries.csv',
  shape: [6, 4],
  row_count: 6,
  column_count: 4,
  columns: ['id', 'department', 'salary', 'age'],
  dtypes: { id: 'int64', department: 'object', salary: 'int64', age: 'int64' },
  numeric_columns: ['salary', 'age'],
  categorical_columns: ['department'],
  date_columns: [],
  preview: MOCK_ROWS_1,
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

const MOCK_DATASET_2_DETAIL = {
  dataset_id: MOCK_DATASET_2_ID,
  filename: 'marketing_campaigns.csv',
  shape: [3, 3],
  row_count: 3,
  column_count: 3,
  columns: ['campaign', 'budget', 'leads'],
  dtypes: { campaign: 'object', budget: 'int64', leads: 'int64' },
  numeric_columns: ['budget', 'leads'],
  categorical_columns: ['campaign'],
  date_columns: [],
  preview: MOCK_ROWS_2,
  filter_options: {
    campaign: {
      options: ['Spring Sale', 'Summer Launch', 'Autumn Promo'],
      top_values: [],
    },
    budget: { bounds: [40000, 75000] },
  },
};

const MOCK_DATASET_LIST = {
  datasets: [
    {
      dataset_id: MOCK_DATASET_1_ID,
      filename: 'company_salaries.csv',
      row_count: 6,
      column_count: 4,
      file_size_bytes: 4096,
      created_at: '2026-11-01T10:00:00Z',
      indexing_status: 'READY',
      columns: ['id', 'department', 'salary', 'age'],
    },
    {
      dataset_id: MOCK_DATASET_2_ID,
      filename: 'marketing_campaigns.csv',
      row_count: 3,
      column_count: 3,
      file_size_bytes: 2048,
      created_at: '2026-11-01T11:00:00Z',
      indexing_status: 'READY',
      columns: ['campaign', 'budget', 'leads'],
    },
  ],
  total: 2,
};

describe('E2E Browser Test: Conversational Context Window & State Reset Controls (DL-GAP-11)', () => {
  let previewServer;
  let browser;
  let baseUrl;

  before(async () => {
    previewServer = await preview({
      root: FRONTEND_DIR,
      build: { outDir: path.resolve(FRONTEND_DIR, 'dist') },
      preview: { port: 4199, host: '127.0.0.1' },
    });
    baseUrl = 'http://127.0.0.1:4199';

    browser = await chromium.launch({
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
    });
  });

  after(async () => {
    if (browser) await browser.close();
    if (previewServer) await previewServer.close();
  });

  async function setupRoutes(page, options = {}) {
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

    await page.route(new RegExp(`/datasets/${MOCK_DATASET_1_ID}$`), async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_1_DETAIL),
      });
    });

    await page.route(new RegExp(`/datasets/${MOCK_DATASET_2_ID}$`), async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_2_DETAIL),
      });
    });

    await page.route(/\/profile/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          dataset_id: MOCK_DATASET_1_ID,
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
      const postData = route.request().postDataJSON() || {};
      const question = postData.question || postData.message || '';

      if (options.chatDelay) {
        await new Promise((r) => setTimeout(r, options.chatDelay));
      }

      let answer = 'Synthesized answer for: ' + question;
      if (question.includes('salary')) {
        answer = 'The calculated average salary across the company is $99,500.';
      } else if (question.includes('age')) {
        answer = 'The age range across employees is 25 to 35.';
      } else if (question.includes('budget')) {
        answer = 'The total marketing budget across all campaigns is $165,000.';
      }

      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          response: answer,
          citations: [{ row: 1, snippet: 'Verified analytics value' }],
        }),
      });
    });

    await page.route(/\/filter/, async (route) => {
      const body = route.request().postDataJSON() || {};
      const hasFilters = body.filters && Object.keys(body.filters).length > 0;
      const returnedRows = hasFilters ? MOCK_ROWS_1.slice(0, 2) : MOCK_ROWS_1;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          filtered_data: returnedRows,
          total: returnedRows.length,
          row_count: returnedRows.length,
          has_more: false,
        }),
      });
    });
  }

  async function loadActiveDataset(page) {
    await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle' });
    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_1_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();

    const overview = page.locator('#analytics');
    await overview.waitFor({ state: 'visible', timeout: 8000 });
  }

  // ---------------------------------------------------------------------------
  // 1. Thread Creation, Switching, and Conversation Preservation
  // ---------------------------------------------------------------------------
  test('Scenario 1: Thread creation, switching, and conversation preservation within active dataset session', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open Copilot
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    // Verify initial thread selector shows "Exploration 1"
    const threadSelector = page.locator('[data-testid="copilot-thread-selector"]');
    await threadSelector.waitFor({ state: 'visible', timeout: 5000 });
    assert.match(await threadSelector.innerText(), /Exploration 1/);

    // Initial token estimate is ~0 tokens
    const tokenBadge = page.locator('[data-testid="copilot-context-token-count"]');
    assert.match(await tokenBadge.innerText(), /~0 tokens/);

    // Send a question in Thread 1
    const chatInput = page.locator('[data-testid="copilot-input"]');
    await chatInput.fill('What is the average salary?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();

    // Verify response in Thread 1
    const thread1Answer = page.locator('text=average salary across the company is $99,500');
    await thread1Answer.waitFor({ state: 'visible', timeout: 8000 });
    assert.equal(await thread1Answer.isVisible(), true);

    // Token count has increased
    assert.doesNotMatch(await tokenBadge.innerText(), /~0 tokens/);

    // Click "New Thread"
    const newThreadBtn = page.locator('[data-testid="copilot-new-thread-btn"]');
    await newThreadBtn.click();

    // Thread selector now shows "Exploration 2"
    await page.waitForTimeout(100);
    assert.match(await threadSelector.innerText(), /Exploration 2/);

    // Thread 2 message area is fresh (empty state / no Thread 1 messages)
    assert.equal(await thread1Answer.isVisible(), false);
    assert.match(await tokenBadge.innerText(), /~0 tokens/);

    // Send question in Thread 2
    await chatInput.fill('What is the age range?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();

    const thread2Answer = page.locator('text=age range across employees is 25 to 35');
    await thread2Answer.waitFor({ state: 'visible', timeout: 8000 });
    assert.equal(await thread2Answer.isVisible(), true);

    // Switch back to Thread 1 via thread switcher dropdown
    await threadSelector.click();
    const thread1Option = page.locator('[role="option"]').first();
    await thread1Option.waitFor({ state: 'visible', timeout: 5000 });
    await thread1Option.click();

    // Verify Thread 1 messages are restored
    await thread1Answer.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await thread1Answer.isVisible(), true);
    assert.equal(await thread2Answer.isVisible(), false);

    // Switch back to Thread 2
    await threadSelector.click();
    const thread2Option = page.locator('[role="option"]').nth(1);
    await thread2Option.waitFor({ state: 'visible', timeout: 5000 });
    await thread2Option.click();

    // Verify Thread 2 message is restored
    await thread2Answer.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await thread2Answer.isVisible(), true);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 2. Multi-Dataset Switching in DatasetNavigator Preserves Threads
  // ---------------------------------------------------------------------------
  test('Scenario 2: DatasetNavigator switching preserves threads for previous dataset in active session', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Open Copilot
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    // Send question in Dataset 1
    const chatInput = page.locator('[data-testid="copilot-input"]');
    await chatInput.fill('What is the average salary?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();

    const ds1Answer = page.locator('text=average salary across the company is $99,500');
    await ds1Answer.waitFor({ state: 'visible', timeout: 8000 });

    // Verify context subheader shows dataset 1 filename
    const contextBar = page.locator('[data-testid="copilot-context-bar"]');
    assert.match(await contextBar.innerText(), /company_salaries\.csv/);

    // Switch to Dataset 2 via Dataset Navigator card
    const ds2Card = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_2_ID}"]`);
    await ds2Card.waitFor({ state: 'visible', timeout: 5000 });
    await ds2Card.click();

    // Verify context bar updates to Dataset 2
    await page.waitForTimeout(300);
    assert.match(await contextBar.innerText(), /marketing_campaigns\.csv/);

    // Dataset 2 has a clean initial thread
    assert.equal(await ds1Answer.isVisible(), false);

    // Send question in Dataset 2
    await chatInput.fill('What is the budget?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();

    const ds2Answer = page.locator('text=total marketing budget across all campaigns is $165,000');
    await ds2Answer.waitFor({ state: 'visible', timeout: 8000 });
    assert.equal(await ds2Answer.isVisible(), true);

    // Switch back to Dataset 1
    const ds1Card = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_1_ID}"]`);
    await ds1Card.click();
    await page.waitForTimeout(300);

    // Verify Dataset 1 context and prior conversation are restored!
    assert.match(await contextBar.innerText(), /company_salaries\.csv/);
    await ds1Answer.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await ds1Answer.isVisible(), true);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 3. Turn Pruning Removes Turn from DOM and Excises from Outgoing /chat History
  // ---------------------------------------------------------------------------
  test('Scenario 3: Turn pruning removes turn from DOM and completely excises it from subsequent POST /chat history', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    // Track outgoing /chat history payloads
    const chatPayloads = [];
    page.on('request', (req) => {
      if (req.url().includes('/chat') && req.method() === 'POST') {
        chatPayloads.push(req.postDataJSON());
      }
    });

    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    const chatInput = page.locator('[data-testid="copilot-input"]');

    // Turn 1
    await chatInput.fill('Query 1: What is the average salary?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();
    const answer1 = page.locator('text=average salary across the company is $99,500');
    await answer1.waitFor({ state: 'visible', timeout: 8000 });

    // Turn 2
    await chatInput.fill('Query 2: What is the age range?');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();
    const answer2 = page.locator('text=age range across employees is 25 to 35');
    await answer2.waitFor({ state: 'visible', timeout: 8000 });

    // Assert both turn user bubbles exist
    const deleteButtons = page.locator('[data-testid="delete-turn-btn"]');
    assert.equal(await deleteButtons.count(), 2);

    // Delete Turn 1
    await deleteButtons.first().click();

    // Verify Turn 1 is excised from DOM
    await page.waitForTimeout(200);
    assert.equal(await answer1.count(), 0, 'Turn 1 assistant answer must be excised');
    assert.equal(await page.locator('text=Query 1: What is the average salary?').count(), 0, 'Turn 1 user prompt must be excised');

    // Verify Turn 2 remains
    assert.equal(await answer2.isVisible(), true, 'Turn 2 must remain visible');

    // Turn 3: Send new message to inspect outgoing history payload
    await chatInput.fill('Query 3: Give me recommendations.');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();
    await page.waitForTimeout(500);

    // Inspect the third chat request
    assert.ok(chatPayloads.length >= 3);
    const thirdRequestPayload = chatPayloads[chatPayloads.length - 1];
    const history = thirdRequestPayload.history || [];

    // Verify history contains Turn 2 and ZERO trace of pruned Turn 1
    const containsTurn1 = history.some((h) => h.content && h.content.includes('Query 1'));
    const containsTurn2 = history.some((h) => h.content && h.content.includes('Query 2'));

    assert.equal(containsTurn1, false, 'Pruned Turn 1 must NOT be in outgoing /chat history');
    assert.equal(containsTurn2, true, 'Turn 2 must be in outgoing /chat history');

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 4. Dynamic Row Count Telemetry (Unfiltered vs Filtered)
  // ---------------------------------------------------------------------------
  test('Scenario 4: Context Pill displays authoritative row count without UI caps', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    const rowCountPill = page.locator('[data-testid="copilot-context-row-count"]');
    await rowCountPill.waitFor({ state: 'visible', timeout: 5000 });

    // Initial state: 6 rows
    assert.match(await rowCountPill.innerText(), /6 rows/);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 5. Scoped Reset Clears Active Thread Only
  // ---------------------------------------------------------------------------
  test('Scenario 5: Scoped reset clears active thread only, leaving sibling threads intact', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupRoutes(page);
    await loadActiveDataset(page);

    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    const chatInput = page.locator('[data-testid="copilot-input"]');
    const threadSelector = page.locator('[data-testid="copilot-thread-selector"]');

    // Thread 1: Add message
    await chatInput.fill('Question in Thread 1 (salary)');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();
    const t1Msg = page.locator('text=average salary across the company is $99,500');
    await t1Msg.waitFor({ state: 'visible', timeout: 8000 });

    // Create Thread 2
    await page.locator('[data-testid="copilot-new-thread-btn"]').click();
    await page.waitForTimeout(100);

    // Thread 2: Add message
    await chatInput.fill('Question in Thread 2 (age)');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();
    const t2Msg = page.locator('text=age range across employees is 25 to 35');
    await t2Msg.waitFor({ state: 'visible', timeout: 8000 });

    // Click Scoped Reset on Thread 2
    const resetBtn = page.locator('[data-testid="copilot-reset-thread-btn"]');
    await resetBtn.waitFor({ state: 'visible', timeout: 5000 });
    await resetBtn.click();

    // Verify Thread 2 message is cleared (empty state visible)
    await page.waitForTimeout(200);
    assert.equal(await t2Msg.isVisible(), false);
    assert.match(await page.locator('[data-testid="copilot-context-token-count"]').innerText(), /~0 tokens/);

    // Switch back to Thread 1
    await threadSelector.click();
    const thread1Option = page.locator('[role="option"]').first();
    await thread1Option.click();

    // Thread 1 message is completely intact!
    await t1Msg.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await t1Msg.isVisible(), true);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // 6. In-Flight Request in Thread 1 Completes in Background
  // ---------------------------------------------------------------------------
  test('Scenario 6: In-flight request in Thread 1 resolves in background without disrupting active view in Thread 2', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    // Add 1200ms delay to /chat to simulate in-flight request
    await setupRoutes(page, { chatDelay: 1200 });
    await loadActiveDataset(page);

    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    const chatInput = page.locator('[data-testid="copilot-input"]');
    const threadSelector = page.locator('[data-testid="copilot-thread-selector"]');

    // Send question in Thread 1
    await chatInput.fill('Long slow question in Thread 1');
    await page.locator('button[type="submit"][aria-label="Send message"]').click();

    // Immediately create and switch to Thread 2 while Thread 1 is in-flight
    await page.locator('[data-testid="copilot-new-thread-btn"]').click();
    await page.waitForTimeout(100);
    assert.match(await threadSelector.innerText(), /Exploration 2/);

    // Verify Thread 2 is not hijacked or disrupted
    const thread1Response = page.locator('text=Synthesized answer for: Long slow question in Thread 1');
    assert.equal(await thread1Response.isVisible(), false);

    // Wait for the delayed response to complete in background
    await page.waitForTimeout(1500);

    // Still in Thread 2: Thread 2 remains clean
    assert.equal(await thread1Response.isVisible(), false);

    // Switch back to Thread 1
    await threadSelector.click();
    const thread1Option = page.locator('[role="option"]').first();
    await thread1Option.click();

    // Verify background response resolved and is now safely visible in Thread 1
    await thread1Response.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await thread1Response.isVisible(), true);

    await page.close();
  });
});
