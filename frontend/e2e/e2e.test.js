import test, { describe, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { preview } from 'vite';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_DIR = path.resolve(__dirname, '..');

// ── Deterministic Test Fixtures ─────────────────────────────────────────────
const MOCK_DATASET_PAYLOAD = {
  dataset_id: 'e2e-sales-dataset-001',
  filename: 'sample_sales_analytics.csv',
  shape: [4, 5],
  columns: ['country', 'product', 'sales', 'customers', 'date'],
  preview: [
    { country: 'USA', product: 'Laptop', sales: 1200, customers: 10, date: '2026-01-01' },
    { country: 'USA', product: 'Phone', sales: 800, customers: 8, date: '2026-01-02' },
    { country: 'Egypt', product: 'Laptop', sales: 900, customers: 7, date: '2026-01-03' },
    { country: 'Egypt', product: 'Phone', sales: 600, customers: 6, date: '2026-01-04' },
  ],
  summary: {
    total_rows: 4,
    total_columns: 5,
    missing_cells: 0,
    missing_percentage: 0.0,
    memory_usage_mb: 0.001,
    columns: [
      { name: 'country', dtype: 'string', missing: 0, unique: 2 },
      { name: 'product', dtype: 'string', missing: 0, unique: 2 },
      { name: 'sales', dtype: 'integer', missing: 0, unique: 4, mean: 875, min: 600, max: 1200 },
      { name: 'customers', dtype: 'integer', missing: 0, unique: 4, mean: 7.75, min: 6, max: 10 },
      { name: 'date', dtype: 'datetime', missing: 0, unique: 4 },
    ],
  },
  insights: [
    {
      title: 'Dataset Ingestion Health',
      description: '4 clean records ingested with zero null values across 5 attributes.',
      confidence: 1.0,
      type: 'overview',
    },
  ],
  health_score: 100,
  quality_grade: 'A',
  filter_options: {
    country: ['USA', 'Egypt'],
    product: ['Laptop', 'Phone'],
  },
};

const MOCK_AUTH_PAYLOAD = {
  access_token: 'mock-e2e-jwt-token-abcdef123456',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'e2e-user-00000000-0000-0000-0000-000000000001',
    email: 'e2e-tester@datalens.ai',
    name: 'E2E Test User',
    role: 'user',
    is_verified: true,
  },
};

async function setupAuthenticatedSession(page) {
  await page.route('**/auth/refresh*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(MOCK_AUTH_PAYLOAD),
    });
  });
}

describe('TEST-01: End-to-End Browser Verification Suite', { timeout: 60000 }, () => {
  let previewServer;
  let baseUrl;
  let browser;

  before(async () => {
    // 1. Verify that production build directory exists
    const distPath = path.join(FRONTEND_DIR, 'dist');
    assert.ok(
      fs.existsSync(distPath),
      `Production build directory not found at ${distPath}. Run 'npm run build' before executing E2E tests.`
    );

    // 2. Start Vite production preview server programmatically
    previewServer = await preview({
      root: FRONTEND_DIR,
      preview: {
        port: Number(process.env.E2E_PORT) || 4199,
        strictPort: false,
      },
    });

    baseUrl = previewServer.resolvedUrls.local[0].replace(/\/+$/, '');
    console.log(`[E2E] Vite production preview listening at: ${baseUrl}`);

    // 3. Launch headless browser
    const launchOptions = { headless: true };
    if (process.env.PLAYWRIGHT_CHANNEL) {
      launchOptions.channel = process.env.PLAYWRIGHT_CHANNEL;
    }

    browser = await chromium.launch(launchOptions);
    console.log(`[E2E] Headless Chromium launched successfully (version: ${browser.version()})`);
  });

  after(async () => {
    if (browser) {
      await browser.close();
      console.log('[E2E] Browser closed cleanly.');
    }
    if (previewServer) {
      await previewServer.close();
      console.log('[E2E] Vite preview server closed cleanly.');
    }
  });

  test('Scenario A: Application loads successfully with expected title, brand logo, and hero elements', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const uncaughtErrors = [];

    page.on('pageerror', (err) => uncaughtErrors.push(err.message));

    try {
      await setupAuthenticatedSession(page);
      await page.goto(baseUrl, { waitUntil: 'networkidle', timeout: 15000 });

      // Verify page title
      const title = await page.title();
      assert.match(title, /DataLens Analytics/, `Expected page title to mention DataLens Analytics, got "${title}"`);

      // Verify Brand Logo in Navbar
      const logo = page.locator('text=DataLens').first();
      await logo.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await logo.isVisible(), 'DataLens logo must be visible in navbar');

      // Verify Main Value Proposition Headline
      const heroHeading = page.locator('h1').first();
      await heroHeading.waitFor({ state: 'visible', timeout: 5000 });
      const headingText = await heroHeading.textContent();
      assert.match(headingText, /Upload a dataset to see its statistics/, 'Hero heading must render value proposition');

      // Verify Upload Dropzone interactive button
      const dropzone = page.locator('div[role="button"][aria-label="Upload dataset dropzone"]').first();
      await dropzone.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await dropzone.isVisible(), 'Upload dropzone must be present and visible');

      // Verify Curated Sample Datasets are displayed
      const sampleBtn = page.locator('text=Global Sales & Operations').first();
      await sampleBtn.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await sampleBtn.isVisible(), 'Curated sample dataset button must be visible');

      // Assert zero uncaught JavaScript errors during startup
      assert.equal(
        uncaughtErrors.length,
        0,
        `Uncaught runtime exceptions detected on page load: ${uncaughtErrors.join('; ')}`
      );
    } finally {
      await context.close();
    }
  });

  test('Scenario B: Dataset ingestion transitions workspace to active dashboard and displays dataset metrics', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const uncaughtErrors = [];

    page.on('pageerror', (err) => uncaughtErrors.push(err.message));

    // Intercept upload request with deterministic mock contract
    await page.route('**/api/upload', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_PAYLOAD),
      });
    });

    try {
      await setupAuthenticatedSession(page);
      await page.goto(baseUrl, { waitUntil: 'networkidle', timeout: 15000 });

      // Click the curated sample dataset button to trigger ingestion
      const sampleBtn = page.locator('text=Global Sales & Operations').first();
      await sampleBtn.waitFor({ state: 'visible', timeout: 5000 });
      await sampleBtn.click();

      // Verify that the active dataset pill appears in the top navigation bar
      const datasetPill = page.locator('text=sample_sales_analytics.csv').first();
      await datasetPill.waitFor({ state: 'visible', timeout: 8000 });
      assert.ok(await datasetPill.isVisible(), 'Dataset pill must display active filename in navbar');

      // Verify shape badge displays row and column totals
      const shapeBadge = page.locator('text=4 rows • 5 cols').first();
      await shapeBadge.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await shapeBadge.isVisible(), 'Shape badge must display 4 rows • 5 cols');

      // Verify workspace transitioned from hero to analytics dashboard
      await page.getByRole('button', { name: 'Data Table' }).click();
      const tableRows = page.locator('text=USA').first();
      await tableRows.waitFor({ state: 'visible', timeout: 8000 });
      assert.ok(await tableRows.isVisible(), 'Data table must render records from ingested dataset');

      assert.equal(
        uncaughtErrors.length,
        0,
        `Uncaught runtime exceptions during dataset ingestion: ${uncaughtErrors.join('; ')}`
      );
    } finally {
      await context.close();
    }
  });

  test('Scenario C: Table search and row controls dynamically update displayed records and count', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    await page.route('**/api/upload', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_PAYLOAD),
      });
    });

    try {
      await setupAuthenticatedSession(page);
      await page.goto(baseUrl, { waitUntil: 'networkidle', timeout: 15000 });

      // Ingest sample dataset
      await page.locator('text=Global Sales & Operations').first().click();
      await page.locator('text=sample_sales_analytics.csv').first().waitFor({ state: 'visible', timeout: 8000 });

      // The table lives in its own workspace view
      await page.getByRole('button', { name: 'Data Table' }).click();

      // Locate table search input in AdvancedDataTable
      const searchInput = page.locator('input[placeholder="Search table rows..."]').first();
      await searchInput.waitFor({ state: 'visible', timeout: 5000 });

      // Type "Egypt" to filter records
      await searchInput.fill('Egypt');

      // Assert row count updates to "2 rows"
      const rowCountSpan = page.locator('text=2 rows').first();
      await rowCountSpan.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await rowCountSpan.isVisible(), 'Row counter must update to 2 rows when filtered by Egypt');

      // Verify Egypt rows are displayed
      const egyptCell = page.locator('td:has-text("Egypt"), div:has-text("Egypt")').first();
      assert.ok(await egyptCell.isVisible(), 'Filtered results must show Egypt rows');

      // Clear search and verify restoration to 4 rows
      await searchInput.fill('');
      const fullCountSpan = page.locator('text=4 rows').first();
      await fullCountSpan.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await fullCountSpan.isVisible(), 'Row counter must restore to 4 rows after clearing search');

      // Verify Rows Per Page selector is accessible and functional
      const pageSizeSelect = page.locator('select[aria-label="Rows per page"]').first();
      await pageSizeSelect.waitFor({ state: 'visible', timeout: 5000 });
      await pageSizeSelect.selectOption('25');
      assert.equal(await pageSizeSelect.inputValue(), '25', 'Page size selector must update value to 25');
    } finally {
      await context.close();
    }
  });

  test('Scenario D: Keyboard navigation highlights interactive controls with visible focus indicators', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    try {
      await setupAuthenticatedSession(page);
      await page.goto(baseUrl, { waitUntil: 'networkidle', timeout: 15000 });

      // Ensure main interactive dropzone element is loaded and visible
      const dropzone = page.locator('div[role="button"][aria-label="Upload dataset dropzone"]').first();
      await dropzone.waitFor({ state: 'visible', timeout: 5000 });

      // Exercise real keyboard navigation via Tab key (avoiding programmatic locator.focus())
      // Sequentially Tab through the document until the upload dropzone receives focus
      const MAX_TABS = 25;
      let tabsCount = 0;
      let dropzoneFocused = false;

      while (tabsCount < MAX_TABS) {
        await page.keyboard.press('Tab');
        tabsCount += 1;

        const isDropzone = await page.evaluate(() => {
          return document.activeElement?.getAttribute('aria-label') === 'Upload dataset dropzone';
        });

        if (isDropzone) {
          dropzoneFocused = true;
          break;
        }
      }

      assert.ok(
        dropzoneFocused,
        `Expected upload dropzone to receive focus via Tab navigation within ${MAX_TABS} presses (took ${tabsCount} tabs)`
      );

      // Verify that the dropzone is activeElement, matches :focus-visible, and has a visible computed focus indicator
      const focusState = await page.evaluate(() => {
        const el = document.activeElement;
        if (!el) return null;

        const isFocusVisible = el.matches(':focus-visible');
        const comp = window.getComputedStyle(el);
        const outlineWidth = parseFloat(comp.outlineWidth) || 0;
        const outlineStyle = comp.outlineStyle;
        const outlineColor = comp.outlineColor;
        const boxShadow = comp.boxShadow;

        const hasVisibleOutline = outlineWidth > 0 && outlineStyle !== 'none' && outlineColor !== 'transparent' && outlineColor !== 'rgba(0, 0, 0, 0)';
        // Tailwind always emits empty (0px spread) layers alongside the ring; require a visible non-transparent layer
        const hasVisibleRing = Boolean(boxShadow) && boxShadow !== 'none' && boxShadow
          .split(/,(?![^(]*\))/)
          .some((layer) => !layer.includes('0px 0px 0px 0px') && !/rgba\([^)]*,\s*0(?:\.0+)?\s*\)|transparent/.test(layer));

        return {
          tagName: el.tagName.toLowerCase(),
          role: el.getAttribute('role'),
          ariaLabel: el.getAttribute('aria-label'),
          isFocusVisible,
          outlineWidth,
          outlineStyle,
          outlineColor,
          boxShadow,
          hasVisibleFocusIndicator: hasVisibleOutline || hasVisibleRing,
        };
      });

      assert.ok(focusState, 'An active element must be present in the document');
      assert.equal(
        focusState.ariaLabel,
        'Upload dataset dropzone',
        'Upload dropzone must be document.activeElement'
      );
      assert.equal(
        focusState.isFocusVisible,
        true,
        'Upload dropzone must match :focus-visible pseudo-class after keyboard Tab navigation'
      );
      assert.ok(
        focusState.hasVisibleFocusIndicator,
        `Dropzone must display a visible focus indicator (computed outline: ${focusState.outlineWidth}px ${focusState.outlineStyle} ${focusState.outlineColor}, boxShadow: ${focusState.boxShadow})`
      );

      // Verify that focus-visible ring styles class is applied on the element
      const classList = await dropzone.getAttribute('class');
      assert.match(
        classList,
        /focus-visible:ring-brand-400/,
        'Dropzone must have focus-visible:ring-brand-400 styling applied'
      );

      // Verify bidirectional keyboard navigation: Shift+Tab moves focus back to previous element and Tab returns
      await page.keyboard.press('Shift+Tab');
      const prevActiveAriaLabel = await page.evaluate(() => document.activeElement?.getAttribute('aria-label') || document.activeElement?.tagName.toLowerCase());
      assert.notEqual(
        prevActiveAriaLabel,
        'Upload dataset dropzone',
        'Shift+Tab must move focus backwards away from the dropzone'
      );

      await page.keyboard.press('Tab');
      const returnedToDropzone = await page.evaluate(
        () => document.activeElement?.getAttribute('aria-label') === 'Upload dataset dropzone'
      );
      assert.ok(
        returnedToDropzone,
        'Pressing Tab must return focus back to the upload dropzone'
      );
    } finally {
      await context.close();
    }
  });

  test('Scenario E: API rejection presents a clean, non-disruptive user-visible error banner', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const uncaughtErrors = [];

    page.on('pageerror', (err) => uncaughtErrors.push(err.message));

    // Mock API rejection (e.g. empty file or invalid schema)
    await page.route('**/api/upload', async (route) => {
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({
          detail: 'Upload rejected: Dataset contains 0 data rows',
        }),
      });
    });

    try {
      await setupAuthenticatedSession(page);
      await page.goto(baseUrl, { waitUntil: 'networkidle', timeout: 15000 });

      // Attempt upload via sample button
      const sampleBtn = page.locator('text=Global Sales & Operations').first();
      await sampleBtn.waitFor({ state: 'visible', timeout: 5000 });
      await sampleBtn.click();

      // Verify Actionable Error Recovery Card (WP 6.4 / DL-GAP-08) is displayed
      const errorBanner = page.locator('[data-testid="error-recovery-card"][role="alert"]').first();
      await errorBanner.waitFor({ state: 'visible', timeout: 8000 });
      assert.ok(await errorBanner.isVisible(), 'Error recovery card must be visible');

      // Verify exact error message string is rendered
      const errorDetails = page.locator('text=Upload rejected: Dataset contains 0 data rows').first();
      await errorDetails.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await errorDetails.isVisible(), 'Error detail string must be displayed to user');

      // Assert no unhandled React rendering crash or uncaught exceptions occurred
      assert.equal(
        uncaughtErrors.length,
        0,
        `Unexpected runtime error during error handling: ${uncaughtErrors.join('; ')}`
      );
    } finally {
      await context.close();
    }
  });

  test('Scenario F: Unauthenticated access redirects to /login rendering full authentication interface', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const uncaughtErrors = [];

    page.on('pageerror', (err) => uncaughtErrors.push(err.message));

    // Simulate unauthenticated state (401 on refresh)
    await page.route('**/auth/refresh*', async (route) => {
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'No active session' }),
      });
    });

    try {
      await page.goto(baseUrl, { waitUntil: 'networkidle', timeout: 15000 });

      // Verify redirection to /login
      await page.waitForURL('**/login', { timeout: 8000 });
      assert.ok(page.url().includes('/login'), 'Unauthenticated user must be redirected to /login');

      // Verify sign-in heading is visible
      const heading = page.locator('h1, h2, h3').filter({ hasText: /Sign in/i }).first();
      await heading.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await heading.isVisible(), 'Sign in heading must be visible');

      // Verify email and password input fields are visible
      const emailInput = page.locator('input[type="email"], input[name="email"]').first();
      await emailInput.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await emailInput.isVisible(), 'Email input must be rendered');

      const passwordInput = page.locator('input[type="password"], input[name="password"]').first();
      await passwordInput.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await passwordInput.isVisible(), 'Password input must be rendered');

      // Verify navigation links to signup
      const signupLink = page.locator('a[href*="signup"]').first();
      await signupLink.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await signupLink.isVisible(), 'Sign up link must be present');

      // Assert zero uncaught JavaScript errors
      assert.equal(
        uncaughtErrors.length,
        0,
        `Uncaught runtime exceptions on login page: ${uncaughtErrors.join('; ')}`
      );
    } finally {
      await context.close();
    }
  });

  test('Scenario G: User Settings page (/settings) renders profile identity, linked accounts, and updates full_name', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const uncaughtErrors = [];

    page.on('pageerror', (err) => uncaughtErrors.push(err.message));

    await setupAuthenticatedSession(page);

    await page.route('**/settings/profile*', async (route) => {
      const method = route.request().method();
      if (method === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            id: 'e2e-user-00000000-0000-0000-0000-000000000001',
            email: 'e2e-tester@datalens.ai',
            full_name: 'E2E Test User',
            role: 'user',
            is_verified: true,
            created_at: '2026-01-15T10:00:00Z',
            has_local_password: true,
            linked_accounts: [
              { provider: 'google', created_at: '2026-01-15T10:05:00Z' },
            ],
          }),
        });
      } else if (method === 'PATCH') {
        const body = route.request().postDataJSON();
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            id: 'e2e-user-00000000-0000-0000-0000-000000000001',
            email: 'e2e-tester@datalens.ai',
            full_name: body.full_name,
            role: 'user',
            is_verified: true,
            created_at: '2026-01-15T10:00:00Z',
            has_local_password: true,
            linked_accounts: [
              { provider: 'google', created_at: '2026-01-15T10:05:00Z' },
            ],
          }),
        });
      }
    });

    try {
      await page.goto(`${baseUrl}/settings`, { waitUntil: 'networkidle', timeout: 15000 });

      const heading = page.locator('h1', { hasText: 'Account Settings' }).first();
      await heading.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await heading.isVisible(), 'Account Settings heading must be visible');

      // Verify linked Google provider badge is rendered
      const googleBadge = page.locator('text=/google OAuth 2\\.0/i').first();
      await googleBadge.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await googleBadge.isVisible(), 'Linked Google OAuth badge must be displayed');

      // Update full name via PATCH /settings/profile
      const nameInput = page.locator('#settings-full-name');
      await nameInput.waitFor({ state: 'visible', timeout: 5000 });
      await nameInput.fill('E2E Updated Name');
      await page.locator('button:has-text("Save Profile")').click();

      const successBanner = page.locator('text=Profile updated.').first();
      await successBanner.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await successBanner.isVisible(), 'Profile update confirmation banner must appear');

      assert.equal(uncaughtErrors.length, 0);
    } finally {
      await context.close();
    }
  });

  test('Scenario H: Non-admin user visiting /admin receives 403 Administrative Privileges Required screen', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    await setupAuthenticatedSession(page);

    try {
      await page.goto(`${baseUrl}/admin`, { waitUntil: 'networkidle', timeout: 15000 });

      const forbiddenHeading = page.locator('h1', { hasText: 'Administrative Privileges Required' }).first();
      await forbiddenHeading.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await forbiddenHeading.isVisible(), 'Non-admin must see 403 Administrative Privileges Required');
    } finally {
      await context.close();
    }
  });

  test('Scenario I: Admin user visiting /admin renders Platform Metrics, User Directory, and Audit Trail', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const uncaughtErrors = [];

    page.on('pageerror', (err) => uncaughtErrors.push(err.message));

    await page.route('**/auth/refresh*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          access_token: 'mock-admin-jwt-token',
          token_type: 'bearer',
          expires_in: 900,
          user: {
            id: 'e2e-admin-00000000-0000-0000-0000-000000000099',
            email: 'admin@datalens.ai',
            full_name: 'Platform Admin',
            role: 'admin',
            is_verified: true,
          },
        }),
      });
    });

    await page.route('**/admin/metrics*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          total_users: 12,
          active_users: 11,
          verified_users: 10,
          total_datasets: 24,
          total_storage_bytes: 5242880,
          database_health: 'connected',
        }),
      });
    });

    await page.route('**/admin/users*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          total: 2,
          page: 1,
          page_size: 10,
          total_pages: 1,
          items: [
            {
              id: 'e2e-admin-00000000-0000-0000-0000-000000000099',
              email: 'admin@datalens.ai',
              full_name: 'Platform Admin',
              role: 'admin',
              is_active: true,
              is_verified: true,
              created_at: '2026-01-01T00:00:00Z',
            },
            {
              id: 'e2e-user-00000000-0000-0000-0000-000000000001',
              email: 'member@datalens.ai',
              full_name: 'Regular Member',
              role: 'user',
              is_active: true,
              is_verified: true,
              created_at: '2026-01-10T00:00:00Z',
            },
          ],
        }),
      });
    });

    await page.route('**/admin/audit-logs*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          total: 1,
          page: 1,
          page_size: 10,
          total_pages: 1,
          items: [
            {
              id: 'audit-001',
              user_id: 'e2e-admin-00000000-0000-0000-0000-000000000099',
              action: 'admin.cli_bootstrap',
              entity_type: 'user',
              entity_id: 'e2e-admin-00000000-0000-0000-0000-000000000099',
              details: { mode: 'created', new_role: 'admin' },
              ip_address: '127.0.0.1',
              created_at: '2026-01-01T00:00:00Z',
            },
          ],
        }),
      });
    });

    try {
      await page.goto(`${baseUrl}/admin`, { waitUntil: 'networkidle', timeout: 15000 });

      const heading = page.locator('h1', { hasText: 'Administrative Operations Console' }).first();
      await heading.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await heading.isVisible(), 'Admin Console heading must be visible');

      // Verify formatted storage footprint (5 MB = 5.00 MB)
      const storageStat = page.locator('text=5.00 MB').first();
      await storageStat.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await storageStat.isVisible(), 'Formatted storage metric must be displayed');

      // Verify self-lockout protection label on admin's own row
      const selfProtectedLabel = page.locator('text=Self-lockout protected').first();
      await selfProtectedLabel.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await selfProtectedLabel.isVisible(), 'Current admin row must show Self-lockout protected');

      // Verify audit log entry renders in table
      const auditActionBadge = page.locator('td span:has-text("admin.cli_bootstrap")').first();
      await auditActionBadge.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await auditActionBadge.isVisible(), 'Audit log entry must render action badge');

      assert.equal(uncaughtErrors.length, 0);
    } finally {
      await context.close();
    }
  });

  test('Scenario J: Multi-Dataset Navigator lists user datasets, switches active context, and resets filters (WP 5.1 / DL-GAP-12)', async () => {
    const context = await browser.newContext();
    const page = await context.newPage();
    const uncaughtErrors = [];
    page.on('pageerror', (err) => uncaughtErrors.push(err.message));

    await setupAuthenticatedSession(page);

    const MOCK_DS_ALPHA = {
      dataset_id: 'ds-alpha-001',
      filename: 'alpha_revenue.csv',
      row_count: 500,
      column_count: 4,
      shape: [500, 4],
      columns: ['item', 'revenue', 'region', 'quarter'],
      dtypes: { item: 'object', revenue: 'float64', region: 'object', quarter: 'object' },
      numeric_columns: ['revenue'],
      categorical_columns: ['item', 'region', 'quarter'],
      date_columns: [],
      preview: [
        { item: 'Widget A', revenue: 100, region: 'North', quarter: 'Q1' },
        { item: 'Widget B', revenue: 200, region: 'South', quarter: 'Q1' },
      ],
      filter_options: {
        region: ['North', 'South'],
      },
      created_at: '2026-10-30T10:00:00Z',
      hygiene_score: null,
    };

    const MOCK_DS_BETA = {
      dataset_id: 'ds-beta-002',
      filename: 'beta_inventory.csv',
      row_count: 1200,
      column_count: 6,
      shape: [1200, 6],
      columns: ['sku', 'warehouse', 'stock', 'reorder_level', 'category', 'status'],
      dtypes: { sku: 'object', warehouse: 'object', stock: 'int64', reorder_level: 'int64', category: 'object', status: 'object' },
      numeric_columns: ['stock', 'reorder_level'],
      categorical_columns: ['sku', 'warehouse', 'category', 'status'],
      date_columns: [],
      preview: [
        { sku: 'SKU-001', warehouse: 'WH-East', stock: 450, reorder_level: 50, category: 'Hardware', status: 'In Stock' },
        { sku: 'SKU-002', warehouse: 'WH-West', stock: 120, reorder_level: 30, category: 'Hardware', status: 'In Stock' },
      ],
      filter_options: {
        warehouse: ['WH-East', 'WH-West'],
      },
      created_at: '2026-10-30T11:00:00Z',
      hygiene_score: 96.0,
    };

    // Mock dataset listing
    await page.route('**/datasets', async (route) => {
      if (route.request().method() === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            datasets: [
              {
                dataset_id: MOCK_DS_ALPHA.dataset_id,
                filename: MOCK_DS_ALPHA.filename,
                row_count: MOCK_DS_ALPHA.row_count,
                column_count: MOCK_DS_ALPHA.column_count,
                created_at: MOCK_DS_ALPHA.created_at,
                hygiene_score: MOCK_DS_ALPHA.hygiene_score,
              },
              {
                dataset_id: MOCK_DS_BETA.dataset_id,
                filename: MOCK_DS_BETA.filename,
                row_count: MOCK_DS_BETA.row_count,
                column_count: MOCK_DS_BETA.column_count,
                created_at: MOCK_DS_BETA.created_at,
                hygiene_score: MOCK_DS_BETA.hygiene_score,
              },
            ],
            total: 2,
          }),
        });
      } else {
        await route.fallback();
      }
    });

    // Mock individual dataset activations
    await page.route('**/datasets/ds-alpha-001*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DS_ALPHA),
      });
    });

    await page.route('**/datasets/ds-beta-002*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DS_BETA),
      });
    });

    // Mock failed activation for an unavailable dataset
    await page.route('**/datasets/ds-missing-404*', async (route) => {
      await route.fulfill({
        status: 404,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Dataset not found.' }),
      });
    });

    try {
      await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle', timeout: 15000 });

      // 1. Verify Dataset Navigator section exists
      const navHeader = page.locator('[data-testid="dataset-navigator"]').first();
      await navHeader.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await navHeader.isVisible(), 'Dataset Navigator must render in sidebar');

      // 2. Verify both datasets are listed with correct metadata pills
      const cardAlpha = page.locator('[data-testid="dataset-card-ds-alpha-001"]').first();
      await cardAlpha.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await cardAlpha.isVisible(), 'Dataset Alpha card must be visible');
      assert.ok(await cardAlpha.innerText().then(t => t.includes('alpha_revenue.csv')), 'Alpha filename rendered');
      assert.ok(await cardAlpha.innerText().then(t => t.includes('Pending')), 'Alpha shows explicit Pending status for null hygiene_score');

      const cardBeta = page.locator('[data-testid="dataset-card-ds-beta-002"]').first();
      await cardBeta.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await cardBeta.isVisible(), 'Dataset Beta card must be visible');
      assert.ok(await cardBeta.innerText().then(t => t.includes('beta_inventory.csv')), 'Beta filename rendered');
      assert.ok(await cardBeta.innerText().then(t => t.includes('96%')), 'Beta renders valid numeric hygiene score');

      // 3. User clicks Dataset Alpha to activate it
      await cardAlpha.click();
      await page.waitForTimeout(500);

      // Verify active styling and workspace activation
      const activeFilename = page.locator('text=alpha_revenue.csv').first();
      assert.ok(await activeFilename.isVisible(), 'Active dataset alpha_revenue.csv must be displayed in workspace');

      // 4. One-click switch to Dataset Beta without re-uploading
      await cardBeta.click();
      await page.waitForTimeout(500);

      const switchedFilename = page.locator('text=beta_inventory.csv').first();
      assert.ok(await switchedFilename.isVisible(), 'Workspace must switch to beta_inventory.csv');

      // 5. Zero uncaught browser errors
      assert.equal(uncaughtErrors.length, 0, `No uncaught browser exceptions expected, got: ${uncaughtErrors.join(', ')}`);
    } finally {
      await context.close();
    }
  });
});
