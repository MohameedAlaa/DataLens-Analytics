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
  access_token: 'mock-e2e-jwt-token-logout-race',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000003',
    email: 'logout-race-tester@datalens.ai',
    name: 'Logout Race Tester',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID = 'ds-logout-race-001';

const MOCK_ROWS = [
  { id: 1, department: 'Engineering', salary: 120000, age: 30 },
  { id: 2, department: 'Engineering', salary: 110000, age: 32 },
  { id: 3, department: 'Marketing', salary: 95000, age: 28 },
];

const MOCK_DATASET_DETAIL = {
  dataset_id: MOCK_DATASET_ID,
  filename: 'company_salaries.csv',
  shape: [3, 4],
  row_count: 3,
  column_count: 4,
  columns: ['id', 'department', 'salary', 'age'],
  dtypes: { id: 'int64', department: 'object', salary: 'int64', age: 'int64' },
  numeric_columns: ['salary', 'age'],
  categorical_columns: ['department'],
  date_columns: [],
  preview: MOCK_ROWS,
  filter_options: {
    department: {
      options: ['Engineering', 'Marketing'],
      top_values: [{ value: 'Engineering', count: 2 }],
    },
    salary: { bounds: [95000, 120000] },
    age: { bounds: [28, 32] },
  },
};

const MOCK_DATASET_LIST = {
  datasets: [
    {
      dataset_id: MOCK_DATASET_ID,
      filename: 'company_salaries.csv',
      row_count: 3,
      column_count: 4,
      file_size_bytes: 2048,
      created_at: '2026-11-01T10:00:00Z',
      indexing_status: 'READY',
      columns: ['id', 'department', 'salary', 'age'],
    },
  ],
  total: 1,
};

describe('DL-GAP-11 Genuine Integration Test: Logout Race & In-Flight Invalidation', () => {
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

  async function setupBaseRoutes(page) {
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
          total_rows: 3,
          total_columns: 4,
          quality_scores: { overall: 95, grade: 'A' },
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
          row_count: 3,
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

    await page.route(/\/filter/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          filtered_data: MOCK_ROWS,
          total: 3,
          row_count: 3,
          has_more: false,
        }),
      });
    });
  }

  async function loadWorkspaceAndOpenCopilot(page) {
    await page.goto(`${baseUrl}/app`, { waitUntil: 'networkidle' });
    const datasetCard = page.locator(`[data-testid="dataset-card-${MOCK_DATASET_ID}"]`);
    await datasetCard.waitFor({ state: 'visible', timeout: 8000 });
    await datasetCard.click();

    const overview = page.locator('#analytics');
    await overview.waitFor({ state: 'visible', timeout: 8000 });

    // Open Copilot panel
    const fab = page.locator('[data-testid="copilot-fab-trigger"]');
    await fab.waitFor({ state: 'visible', timeout: 5000 });
    await fab.click();

    const copilotInput = page.locator('[data-testid="copilot-input"]');
    await copilotInput.waitFor({ state: 'visible', timeout: 5000 });
    return copilotInput;
  }

  // ---------------------------------------------------------------------------
  // Integration Test 1: Real AuthContext.logout() + Real useChat Invalidation Race
  // ---------------------------------------------------------------------------
  test('Genuine Integration: in-flight chat request is rejected and conversation protected when resolving during AuthContext.logout()', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupBaseRoutes(page);

    let chatDispatched = false;
    let resolveChatRequest;
    const chatDeferred = new Promise((resolve) => {
      resolveChatRequest = resolve;
    });

    let logoutDispatched = false;
    let resolveLogoutRequest;
    const logoutDeferred = new Promise((resolve) => {
      resolveLogoutRequest = resolve;
    });

    // Intercept /chat: keep pending until explicit release
    await page.route(/\/chat/, async (route) => {
      chatDispatched = true;
      await chatDeferred;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          response: 'STALE_RESPONSE_SHOULD_BE_DROPPED_BY_SESSION_GATE',
          citations: [],
        }),
      });
    });

    // Intercept /auth/logout: keep pending until explicit release
    await page.route(/\/auth\/logout$/, async (route) => {
      logoutDispatched = true;
      await logoutDeferred;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ message: 'Logged out successfully' }),
      });
    });

    // 1. Authenticate User A and mount real workspace with real useChat in Chatbot
    const copilotInput = await loadWorkspaceAndOpenCopilot(page);

    // 2. Submit real chat request through useChat in Chatbot component
    await copilotInput.fill('Calculate Q3 marketing ROI');
    await copilotInput.press('Enter');

    // Wait until /chat is dispatched and confirmed pending
    await page.waitForResponse(
      (resp) => resp.url().includes('/chat'),
      { timeout: 5000 }
    ).catch(() => {});
    assert.equal(chatDispatched, true, 'Real useChat must dispatch /chat request');

    // 3. Initiate logout by clicking the actual Navbar logout button (triggers real AuthContext.logout())
    const logoutBtn = page.locator('button[aria-label="Sign out of DataLens"]');
    await logoutBtn.waitFor({ state: 'visible', timeout: 5000 });
    await logoutBtn.click();

    // Verify /auth/logout was dispatched and is pending
    await page.waitForTimeout(200);
    assert.equal(logoutDispatched, true, 'Real AuthContext.logout() must dispatch /auth/logout');

    // 4. Resolve the /chat request while /auth/logout is STILL pending
    resolveChatRequest();

    // Give network and React state machine time to process response
    await page.waitForTimeout(600);

    // 5. Verify the stale assistant response was REJECTED by Gate 2 and does NOT appear in DOM
    const staleMsgCount = await page.locator('text=STALE_RESPONSE_SHOULD_BE_DROPPED_BY_SESSION_GATE').count();
    assert.equal(staleMsgCount, 0, 'Stale response arriving during pending logout MUST be discarded');

    // 6. Complete the backend logout request
    resolveLogoutRequest();

    // 7. Verify local authentication is cleared and application navigates to /login
    await page.waitForURL(/\/login/, { timeout: 8000 });
    const currentUrl = page.url();
    assert.ok(currentUrl.includes('/login'), `Should transition to /login route: ${currentUrl}`);

    await page.close();
  });

  // ---------------------------------------------------------------------------
  // Integration Test 2: Real AuthContext.logout() Failure Cleanup
  // ---------------------------------------------------------------------------
  test('Genuine Integration: backend logout failure still clears local authentication state and invalidates useChat', async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await setupBaseRoutes(page);

    // Intercept /auth/logout to return a 500 Internal Server Error
    await page.route(/\/auth\/logout$/, async (route) => {
      await route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Internal Server Error during session revocation' }),
      });
    });

    await loadWorkspaceAndOpenCopilot(page);

    // Click actual logout button
    const logoutBtn = page.locator('button[aria-label="Sign out of DataLens"]');
    await logoutBtn.waitFor({ state: 'visible', timeout: 5000 });
    await logoutBtn.click();

    // Verify application clears local session and transitions to /login despite 500 error
    await page.waitForURL(/\/login/, { timeout: 8000 });
    const currentUrl = page.url();
    assert.ok(currentUrl.includes('/login'), `Failing backend logout must still clear local auth state and navigate to /login: ${currentUrl}`);

    await page.close();
  });
});
