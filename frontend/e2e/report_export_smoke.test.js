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

const MOCK_REPORT_POPULATED = {
  id: 'rep-e2e-export-001',
  user_id: 'e2e-user-00000000-0000-0000-0000-000000000001',
  dataset_id: 'ds-e2e-export-dataset',
  dataset_name: 'enterprise_q4_metrics.csv',
  title: 'Q4 Global Performance Review',
  description: 'Executive analytical summary covering revenue, anomalies, and tactical recommendations.',
  item_count: 3,
  created_at: '2026-10-31T14:00:00Z',
  updated_at: '2026-10-31T15:30:00Z',
  items: [
    {
      id: 'item-exp-1',
      report_id: 'rep-e2e-export-001',
      item_type: 'metric',
      position: 0,
      title: 'Net New ARR',
      caption: 'Exceeded forecast by 18.2% across North America.',
      artifact_payload: {
        label: 'Net New ARR',
        value: 4850000,
        unit: 'USD',
        change_pct: 18.2,
        benchmark: 'Q3 Forecast',
      },
      created_at: '2026-10-31T14:05:00Z',
      updated_at: '2026-10-31T14:05:00Z',
    },
    {
      id: 'item-exp-2',
      report_id: 'rep-e2e-export-001',
      item_type: 'chart',
      position: 1,
      title: 'Monthly Revenue Run Rate',
      caption: 'Consistent upward trajectory from October through December.',
      artifact_payload: {
        chart_type: 'trend',
        selected_columns: ['month', 'revenue'],
        data_points: [
          { month: 'Oct', revenue: 1420000 },
          { month: 'Nov', revenue: 1680000 },
          { month: 'Dec', revenue: 1750000 },
        ],
      },
      created_at: '2026-10-31T14:10:00Z',
      updated_at: '2026-10-31T14:10:00Z',
    },
    {
      id: 'item-exp-3',
      report_id: 'rep-e2e-export-001',
      item_type: 'text',
      position: 2,
      title: 'Strategic Priorities',
      caption: 'Agreed by executive team during Q4 planning.',
      artifact_payload: {
        content: '### Action Items\n\n1. Accelerate enterprise pipeline.\n2. Scale customer success team.',
      },
      created_at: '2026-10-31T14:15:00Z',
      updated_at: '2026-10-31T14:15:00Z',
    },
  ],
};

const MOCK_REPORT_EMPTY = {
  id: 'rep-e2e-export-empty',
  user_id: 'e2e-user-00000000-0000-0000-0000-000000000001',
  dataset_id: 'ds-e2e-export-dataset',
  dataset_name: 'enterprise_q4_metrics.csv',
  title: 'Blank Preliminary Canvas',
  description: 'Draft canvas without pinned items yet.',
  item_count: 0,
  created_at: '2026-10-31T16:00:00Z',
  updated_at: '2026-10-31T16:00:00Z',
  items: [],
};

describe('TEST-03: Report Export & Print Styles E2E Suite (WP 5.4 / DL-GAP-04)', { timeout: 90000 }, () => {
  let previewServer;
  let baseUrl;
  let browser;

  before(async () => {
    previewServer = await preview({
      root: FRONTEND_DIR,
      preview: {
        port: 4199,
        strictPort: false,
      },
    });

    baseUrl = previewServer.resolvedUrls.local[0].replace(/\/+$/, '');
    browser = await chromium.launch({ headless: true });
  });

  after(async () => {
    if (browser) await browser.close();
    if (previewServer) {
      await new Promise((resolve) => {
        previewServer.httpServer.close(resolve);
      });
    }
  });

  test('Scenario E1: Markdown Export Download & Content Integrity', async () => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    const uncaughtErrors = [];
    page.on('pageerror', (err) => uncaughtErrors.push(err.message));

    // Auth & API routes
    await page.route('**/auth/refresh*', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_AUTH_PAYLOAD) });
    });

    await page.route(/\/reports/, async (route) => {
      const req = route.request();
      if (req.resourceType() === 'document' || req.headers()['accept']?.includes('text/html')) {
        return route.fallback();
      }
      const pathname = new URL(req.url()).pathname;
      if (pathname.endsWith(MOCK_REPORT_POPULATED.id)) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(MOCK_REPORT_POPULATED),
        });
      }
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ reports: [MOCK_REPORT_POPULATED], total: 1 }),
      });
    });

    try {
      // Direct navigation to populated report canvas
      await page.goto(`${baseUrl}/reports/${MOCK_REPORT_POPULATED.id}`, { waitUntil: 'networkidle', timeout: 15000 });

      // Verify report canvas loaded
      const heading = page.locator('h1:has-text("Q4 Global Performance Review")');
      await heading.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await heading.isVisible(), 'Report header is rendered');

      // Verify Export buttons exist
      const exportMdBtn = page.locator('button[aria-label="Export Markdown Report"]');
      const exportPdfBtn = page.locator('button[aria-label="Print or Save Report as PDF"]');
      assert.ok(await exportMdBtn.isVisible(), 'Export Markdown button is visible');
      assert.ok(await exportPdfBtn.isVisible(), 'Export PDF button is visible');

      // Trigger Markdown download and capture event
      const downloadPromise = page.waitForEvent('download');
      await exportMdBtn.click();
      const download = await downloadPromise;

      const suggestedFilename = download.suggestedFilename();
      assert.match(suggestedFilename, /^q4-global-performance-review-\d{4}-\d{2}-\d{2}\.md$/, 'Filename matches slug format');

      // Read downloaded stream content
      const stream = await download.createReadStream();
      const chunks = [];
      for await (const chunk of stream) {
        chunks.push(chunk);
      }
      const mdContent = Buffer.concat(chunks).toString('utf-8');

      // Verify Markdown content elements
      assert.ok(mdContent.includes('# Q4 Global Performance Review'), 'Title preserved');
      assert.ok(mdContent.includes('enterprise_q4_metrics.csv'), 'Dataset name preserved');
      assert.ok(mdContent.includes('1. Net New ARR'), 'Metric item preserved');
      assert.ok(mdContent.includes('4,850,000 USD'), 'Metric value preserved');
      assert.ok(mdContent.includes('+18.2%'), 'Metric change preserved');
      assert.ok(mdContent.includes('2. Monthly Revenue Run Rate'), 'Chart item preserved');
      assert.ok(mdContent.includes('| month | revenue |'), 'Chart table preserved');
      assert.ok(mdContent.includes('3. Strategic Priorities'), 'Text item preserved');
      assert.ok(mdContent.includes('Accelerate enterprise pipeline'), 'Narrative content preserved');

      // Verify UI notification banner
      const noticeBanner = page.locator('div[role="status"]:has-text("Markdown document")');
      await noticeBanner.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await noticeBanner.isVisible(), 'Export notification banner is displayed');

      assert.equal(uncaughtErrors.length, 0, 'Zero uncaught browser errors');
    } finally {
      await context.close();
    }
  });

  test('Scenario E2: Print Media Layout & High-Fidelity PDF Presentation', async () => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();

    await page.route('**/auth/refresh*', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_AUTH_PAYLOAD) });
    });

    await page.route(/\/reports/, async (route) => {
      const req = route.request();
      if (req.resourceType() === 'document' || req.headers()['accept']?.includes('text/html')) {
        return route.fallback();
      }
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_REPORT_POPULATED),
      });
    });

    try {
      await page.goto(`${baseUrl}/reports/${MOCK_REPORT_POPULATED.id}`, { waitUntil: 'networkidle', timeout: 15000 });

      // Emulate Print Media
      await page.emulateMedia({ media: 'print' });
      await page.waitForTimeout(300);

      // Verify application chrome is hidden in print
      const isHeaderHidden = await page.locator('header').evaluate((el) => {
        return window.getComputedStyle(el).display === 'none';
      });
      assert.ok(isHeaderHidden, 'Application header/navbar must be display: none in print media');

      const isSidebarHidden = await page.locator('aside').first().evaluate((el) => {
        return window.getComputedStyle(el).display === 'none';
      });
      assert.ok(isSidebarHidden, 'Sidebar must be display: none in print media');

      // Verify report print canvas is visible
      const canvasEl = page.locator('.report-print-canvas').first();
      assert.ok(await canvasEl.isVisible(), 'Report print canvas is visible');

      // Verify watermark is visible in print
      const watermark = page.locator('.print-only-watermark').first();
      const isWatermarkVisible = await watermark.evaluate((el) => {
        return window.getComputedStyle(el).display !== 'none';
      });
      assert.ok(isWatermarkVisible, 'Print watermark is visible in print media');

      // Verify break-inside: avoid on report item cards
      const hasPageBreakAvoid = await page.locator('.report-item-card').first().evaluate((el) => {
        const style = window.getComputedStyle(el);
        return style.breakInside === 'avoid' || style.pageBreakInside === 'avoid';
      });
      assert.ok(hasPageBreakAvoid, 'Report item card must have break-inside: avoid');

      // Restore screen media
      await page.emulateMedia({ media: 'screen' });
    } finally {
      await context.close();
    }
  });

  test('Scenario E3: Empty Report Export Advisory Handling', async () => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();

    await page.route('**/auth/refresh*', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_AUTH_PAYLOAD) });
    });

    await page.route(/\/reports/, async (route) => {
      const req = route.request();
      if (req.resourceType() === 'document' || req.headers()['accept']?.includes('text/html')) {
        return route.fallback();
      }
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_REPORT_EMPTY),
      });
    });

    try {
      await page.goto(`${baseUrl}/reports/${MOCK_REPORT_EMPTY.id}`, { waitUntil: 'networkidle', timeout: 15000 });

      // Canvas shows empty state
      const emptyHeading = page.locator('text=Report Canvas is Empty');
      await emptyHeading.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await emptyHeading.isVisible(), 'Empty state message is shown');

      // Click Export Markdown on empty canvas
      const exportMdBtn = page.locator('button[aria-label="Export Markdown Report"]');
      await exportMdBtn.click();

      // Warning notification banner should appear
      const warningBanner = page.locator('div[role="status"]:has-text("Cannot export an empty report")');
      await warningBanner.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await warningBanner.isVisible(), 'Advisory notification banner is displayed on empty export');
    } finally {
      await context.close();
    }
  });
});
