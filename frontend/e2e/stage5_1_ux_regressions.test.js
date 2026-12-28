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
  access_token: 'mock-stage5-1-jwt',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'stage51-user-0001',
    email: 'stage51@datalens.internal',
    full_name: 'Stage 5.1 QA',
    role: 'user',
    is_verified: true,
  },
};

const MOCK_DATASET_ID = 'ds-stage51-001';
const MOCK_DATASET_DETAIL = {
  dataset_id: MOCK_DATASET_ID,
  filename: 'stage51_sales.csv',
  shape: [4, 3],
  row_count: 4,
  column_count: 3,
  columns: ['region', 'product', 'revenue'],
  dtypes: { region: 'object', product: 'object', revenue: 'int64' },
  numeric_columns: ['revenue'],
  categorical_columns: ['region', 'product'],
  date_columns: [],
  preview: [
    { region: 'North', product: 'Laptop', revenue: 2500 },
    { region: 'South', product: 'Tablet', revenue: 1500 },
    { region: 'East', product: 'Phone', revenue: 2000 },
    { region: 'West', product: 'Laptop', revenue: 3000 },
  ],
  filter_options: { region: { options: ['North', 'South', 'East', 'West'] } },
  hygiene_score: 100,
  hygiene_grade: 'A',
  hygiene_status: 'ready',
};

const MOCK_HYGIENE_PROFILE = {
  dataset_id: MOCK_DATASET_ID,
  filename: 'stage51_sales.csv',
  total_rows: 4,
  total_columns: 3,
  duplicate_rows_count: 0,
  duplicate_rows_percentage: 0,
  memory_usage_formatted: '1.2 KB',
  quality_scores: { overall: 100, grade: 'A', status: 'evaluated', completeness: 100, uniqueness: 100, consistency: 100 },
  columns: [
    { name: 'region', inferred_type: 'categorical', total_count: 4, null_count: 0, missing_percentage: 0, is_constant: false },
    { name: 'revenue', inferred_type: 'numeric', total_count: 4, null_count: 0, missing_percentage: 0, is_constant: false },
  ],
  recommendations: [],
};

describe('Stage 5.1 Browser Regressions: EXP-03 (Login), EXP-12 (Mobile Navbar), EXP-07/08 (Hygiene SlideOver)', () => {
  let server;
  let browser;
  let baseUrl;

  before(async () => {
    server = await preview({
      root: FRONTEND_DIR,
      preview: { port: 0, host: '127.0.0.1' },
      logLevel: 'silent',
    });
    const addr = server.httpServer.address();
    baseUrl = `http://127.0.0.1:${addr.port}`;
    browser = await chromium.launch({ headless: true });
  });

  after(async () => {
    if (browser) await browser.close();
    if (server) await new Promise((resolve) => server.httpServer.close(resolve));
  });

  test('EXP-03: Login blocks invalid inputs client-side with zero signin API requests and sanitizes 422', async () => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    let signinCalls = 0;
    let mock422 = false;
    let mock401 = false;

    await page.route('**/api/**', async (route) => {
      const url = route.request().url();
      if (url.includes('/auth/refresh')) {
        return route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ detail: 'No cookie' }) });
      }
      if (url.includes('/auth/signin')) {
        signinCalls += 1;
        if (mock422) {
          return route.fulfill({
            status: 422,
            contentType: 'application/json',
            body: JSON.stringify({ detail: 'body → email: value is not a valid email address: An email address must have an @-sign.' }),
          });
        }
        if (mock401) {
          return route.fulfill({
            status: 401,
            contentType: 'application/json',
            body: JSON.stringify({ detail: 'Invalid email or password.' }),
          });
        }
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_AUTH_PAYLOAD) });
      }
      if (url.includes('/datasets')) {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ datasets: [], total: 0 }) });
      }
      return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
    });

    await page.goto(`${baseUrl}/login`, { waitUntil: 'networkidle' });

    // 1. Both empty
    await page.getByRole('button', { name: /Sign In to Workspace/i }).click();
    await assert.doesNotReject(() => page.getByRole('alert').waitFor({ state: 'visible', timeout: 2000 }));
    assert.match(await page.getByRole('alert').innerText(), /Please enter your email address and password/i);
    assert.equal(signinCalls, 0, 'Empty submit must NOT call /api/auth/signin');

    // 2. Empty email with password filled
    await page.fill('#login-password', 'SomePass123!');
    await page.getByRole('button', { name: /Sign In to Workspace/i }).click();
    assert.match(await page.getByRole('alert').innerText(), /Please enter your email address\./i);
    assert.equal(signinCalls, 0);

    // 3. Invalid email format + Enter key submit
    await page.fill('#login-email', 'invalid-email');
    await page.locator('#login-password').press('Enter');
    assert.match(await page.getByRole('alert').innerText(), /Please enter a valid email address\./i);
    assert.equal(signinCalls, 0);

    // 4. Valid email + empty password
    await page.fill('#login-email', 'stage51@datalens.internal');
    await page.fill('#login-password', '');
    await page.getByRole('button', { name: /Sign In to Workspace/i }).click();
    assert.match(await page.getByRole('alert').innerText(), /Please enter your password\./i);
    assert.equal(signinCalls, 0);

    // 5. Backend 422 fallback is sanitized
    mock422 = true;
    await page.fill('#login-password', 'SomePass123!');
    await page.getByRole('button', { name: /Sign In to Workspace/i }).click();
    await page.waitForTimeout(200);
    assert.equal(signinCalls, 1);
    const alert422 = await page.getByRole('alert').innerText();
    assert.match(alert422, /Please enter a valid email address\./i);
    assert.doesNotMatch(alert422, /body/i);

    // 6. Wrong credentials 401
    mock422 = false;
    mock401 = true;
    await page.getByRole('button', { name: /Sign In to Workspace/i }).click();
    await page.waitForTimeout(200);
    assert.equal(signinCalls, 2);
    assert.match(await page.getByRole('alert').innerText(), /Invalid email or password\./i);

    // 7. Valid login via Enter key
    mock401 = false;
    await page.locator('#login-password').press('Enter');
    await page.waitForURL('**/app', { timeout: 5000 });
    assert.equal(signinCalls, 3);

    await context.close();
  });

  test('EXP-12 & EXP-07: Navbar fits cleanly at 390x844, 375x812, 768x1024, 1440x900 with zero clipping and Hygiene SlideOver opens safely', async () => {
    const viewports = [
      { name: 'mobile-390', width: 390, height: 844, isMobile: true },
      { name: 'mobile-375', width: 375, height: 812, isMobile: true },
      { name: 'tablet-768', width: 768, height: 1024, isMobile: false },
      { name: 'desktop-1440', width: 1440, height: 900, isMobile: false },
    ];

    for (const vp of viewports) {
      const context = await browser.newContext({ viewport: { width: vp.width, height: vp.height } });
      const page = await context.newPage();
      const pageErrors = [];
      page.on('pageerror', (err) => pageErrors.push(err.message));

      await page.route('**/api/**', async (route) => {
        const url = route.request().url();
        if (url.includes('/auth/refresh')) {
          return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_AUTH_PAYLOAD) });
        }
        if (url.includes(`/datasets/${MOCK_DATASET_ID}/profile`)) {
          return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_HYGIENE_PROFILE) });
        }
        if (url.includes(`/datasets/${MOCK_DATASET_ID}`)) {
          return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_DATASET_DETAIL) });
        }
        if (url.includes('/datasets')) {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ datasets: [MOCK_DATASET_DETAIL], total: 1 }),
          });
        }
        if (url.includes('/stats/')) {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ row_count: 4, column_count: 3, summary: {}, distributions: {}, correlations: {} }),
          });
        }
        return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
      });

      await page.goto(`${baseUrl}/app`, { waitUntil: 'networkidle' });

      // Verify Navbar bounds before AND after loading dataset
      const checkNavbarBounds = async (phaseLabel) => {
        const metrics = await page.evaluate(() => {
          const vw = window.innerWidth;
          const overflow = document.documentElement.scrollWidth > vw;
          const items = Array.from(document.querySelectorAll('header button, header a')).map((el) => {
            const r = el.getBoundingClientRect();
            return {
              label: el.getAttribute('aria-label') || el.getAttribute('title') || (el.innerText || '').trim(),
              visible: r.width > 0 && r.height > 0,
              left: Math.round(r.left),
              right: Math.round(r.right),
              width: Math.round(r.width),
              height: Math.round(r.height),
            };
          });
          return { vw, scrollWidth: document.documentElement.scrollWidth, overflow, items };
        });

        assert.equal(metrics.overflow, false, `${vp.name} (${phaseLabel}): horizontal page overflow detected`);
        const visibleItems = metrics.items.filter((i) => i.visible);
        assert.ok(visibleItems.length >= 4, `${vp.name} (${phaseLabel}): expected visible navbar controls`);
        for (const item of visibleItems) {
          assert.ok(
            item.left >= 0 && item.right <= metrics.vw,
            `${vp.name} (${phaseLabel}): control "${item.label}" out of bounds [${item.left}..${item.right}] vs viewport ${metrics.vw}`
          );
        }
        assert.ok(
          visibleItems.some((i) => i.label === 'Account Settings'),
          `${vp.name} (${phaseLabel}): Account Settings must be visible within viewport`
        );
        assert.ok(
          visibleItems.some((i) => i.label === 'Sign out of DataLens'),
          `${vp.name} (${phaseLabel}): Sign out of DataLens must be visible within viewport`
        );
      };

      await checkNavbarBounds('empty-workspace');

      if (vp.isMobile) {
        // Open mobile drawer, select dataset, and verify drawer closes
        await page.getByRole('button', { name: 'Toggle navigation menu' }).click();
        await page.getByRole('dialog', { name: 'Mobile Navigation Drawer' }).waitFor({ state: 'visible' });
        assert.ok(
          await page.getByRole('button', { name: 'Sign out from drawer' }).isVisible(),
          `${vp.name}: drawer Sign out button should be visible`
        );
        await page.getByRole('button', { name: /stage51_sales\.csv/i }).click();
        await page.getByRole('button', { name: 'Close menu' }).click();
      } else {
        await page.getByRole('button', { name: /stage51_sales\.csv/i }).click();
      }

      const badgeSelector = vp.isMobile
        ? '[data-testid="dataset-hygiene-badge-mobile"]'
        : '[data-testid="dataset-hygiene-badge"]';
      await page.locator(badgeSelector).waitFor({ state: 'visible', timeout: 5000 });
      await checkNavbarBounds('dataset-loaded');

      // Click Hygiene Badge -> verify SlideOver opens cleanly without crash
      await page.locator(badgeSelector).click();
      await page.locator('[data-testid="dataset-hygiene-slideover"]').waitFor({ state: 'visible', timeout: 5000 });
      await page.getByRole('button', { name: 'Close hygiene details' }).click();
      await page.locator('[data-testid="dataset-hygiene-slideover"]').waitFor({ state: 'hidden', timeout: 5000 });

      assert.deepEqual(pageErrors, [], `${vp.name}: unexpected page errors: ${pageErrors.join('; ')}`);
      await context.close();
    }
  });
});
