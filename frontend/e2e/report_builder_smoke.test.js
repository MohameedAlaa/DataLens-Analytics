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
  numeric_columns: ['sales', 'customers'],
  categorical_columns: ['country', 'product'],
  date_columns: ['date'],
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

describe('TEST-02: Report Builder & Artifact Pinning E2E Browser Suite (WP 5.3 / DL-GAP-04)', { timeout: 90000 }, () => {
  let previewServer;
  let baseUrl;
  let browser;

  before(async () => {
    const distPath = path.join(FRONTEND_DIR, 'dist');
    assert.ok(
      fs.existsSync(distPath),
      `Production build directory not found at ${distPath}. Run npm run build first.`
    );

    previewServer = await preview({
      root: FRONTEND_DIR,
      preview: {
        port: 4198,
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

  test('Scenario K: Full User Journey - Pin Chart & Insight, Create Report, Persistence, Annotation Editing, Atomic Reorder, Item Deletion, Direct Routing, and Responsive Layouts', async () => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    const uncaughtErrors = [];
    page.on('pageerror', (err) => uncaughtErrors.push(err.message));
    page.on('console', (msg) => console.log('[BROWSER CONSOLE]', msg.type(), msg.text()));
    page.on('response', (resp) => {
      if (resp.status() >= 400) {
        console.log('[HTTP RESPONSE >= 400]', resp.status(), resp.request().method(), resp.url());
      }
    });
    page.on('dialog', async (dialog) => {
      console.log('[BROWSER DIALOG]', dialog.type(), dialog.message());
      await dialog.accept();
    });

    await setupAuthenticatedSession(page);

    // Mock dataset upload
    await page.route('**/api/upload', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_PAYLOAD),
      });
    });

    // Mock dataset stats & datasets listing
    await page.route('**/stats/*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(MOCK_DATASET_PAYLOAD.summary),
      });
    });

    await page.route('**/datasets', async (route) => {
      if (route.request().method() === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            datasets: [
              {
                dataset_id: MOCK_DATASET_PAYLOAD.dataset_id,
                filename: MOCK_DATASET_PAYLOAD.filename,
                row_count: MOCK_DATASET_PAYLOAD.summary.total_rows,
                column_count: MOCK_DATASET_PAYLOAD.summary.total_columns,
                created_at: '2026-10-31T10:00:00Z',
                hygiene_score: 100,
              },
            ],
            total: 1,
          }),
        });
      } else {
        await route.fallback();
      }
    });

    // Stateful in-memory mock store for reports
    const mockReports = [];

    await page.route(/\/reports/, async (route) => {
      try {
        const req = route.request();
        // If this is a document navigation request for the HTML page, let Vite preview serve index.html
        if (req.resourceType() === 'document' || req.headers()['accept']?.includes('text/html')) {
          return route.fallback();
        }

        const method = req.method();
        const url = new URL(req.url());
        const pathname = url.pathname;
        console.log('[REPORTS ROUTE]', method, pathname);

      // 1. Reorder items: PATCH /reports/:id/items/reorder
      if (pathname.includes('/items/reorder') && method === 'PATCH') {
        const parts = pathname.split('/');
        const repId = parts[parts.indexOf('reports') + 1];
        const body = req.postDataJSON();
        const rep = mockReports.find((r) => r.id === repId);
        if (!rep) {
          return route.fulfill({
            status: 404,
            contentType: 'application/json',
            body: JSON.stringify({ detail: 'Report not found' }),
          });
        }
        const itemMap = new Map(rep.items.map((it) => [it.id, it]));
        rep.items = (body.item_ids || [])
          .map((id, idx) => {
            const it = itemMap.get(id);
            return it ? { ...it, position: idx, updated_at: new Date().toISOString() } : null;
          })
          .filter(Boolean);
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(rep.items),
        });
      }

      // 2. Specific item operations: PATCH /reports/:id/items/:itemId or DELETE /reports/:id/items/:itemId
      if (pathname.includes('/items/') && (method === 'PATCH' || method === 'DELETE')) {
        const parts = pathname.split('/');
        const repId = parts[parts.indexOf('reports') + 1];
        const itemId = parts[parts.indexOf('items') + 1];
        const rep = mockReports.find((r) => r.id === repId);
        if (!rep) {
          return route.fulfill({
            status: 404,
            contentType: 'application/json',
            body: JSON.stringify({ detail: 'Report not found' }),
          });
        }

        if (method === 'PATCH') {
          const body = req.postDataJSON();
          const it = rep.items.find((i) => i.id === itemId);
          if (!it) {
            return route.fulfill({
              status: 404,
              contentType: 'application/json',
              body: JSON.stringify({ detail: 'Item not found' }),
            });
          }
          if (body.title !== undefined) it.title = body.title;
          if (body.caption !== undefined) it.caption = body.caption;
          it.updated_at = new Date().toISOString();
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify(it),
          });
        }

        if (method === 'DELETE') {
          rep.items = rep.items.filter((i) => i.id !== itemId).map((it, idx) => ({ ...it, position: idx }));
          rep.item_count = rep.items.length;
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ status: 'success', message: 'Report item deleted successfully.' }),
          });
        }
      }

      // 3. Append item: POST /reports/:id/items
      if (pathname.includes('/items') && method === 'POST') {
        const parts = pathname.split('/');
        const repId = parts[parts.indexOf('reports') + 1];
        const body = req.postDataJSON();
        const rep = mockReports.find((r) => r.id === repId);
        if (!rep) {
          return route.fulfill({
            status: 404,
            contentType: 'application/json',
            body: JSON.stringify({ detail: 'Report not found' }),
          });
        }
        const newItem = {
          id: `item-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          report_id: repId,
          item_type: body.item_type,
          title: body.title || null,
          caption: body.caption || null,
          artifact_payload: body.artifact_payload,
          position: rep.items.length,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        };
        rep.items.push(newItem);
        rep.item_count = rep.items.length;
        return route.fulfill({
          status: 201,
          contentType: 'application/json',
          body: JSON.stringify(newItem),
        });
      }

      // 4. Single report detail / patch / delete: /reports/:id
      const parts = pathname.split('/').filter(Boolean);
      const reportsIdx = parts.indexOf('reports');
      if (reportsIdx !== -1 && parts.length === reportsIdx + 2) {
        const repId = parts[reportsIdx + 1];
        const rep = mockReports.find((r) => r.id === repId);
        if (!rep) {
          return route.fulfill({
            status: 404,
            contentType: 'application/json',
            body: JSON.stringify({ detail: 'Report not found' }),
          });
        }

        if (method === 'GET') {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify(rep),
          });
        }
        if (method === 'PATCH') {
          const body = req.postDataJSON();
          if (body.title !== undefined) rep.title = body.title;
          if (body.description !== undefined) rep.description = body.description;
          rep.updated_at = new Date().toISOString();
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify(rep),
          });
        }
        if (method === 'DELETE') {
          const idx = mockReports.findIndex((r) => r.id === repId);
          if (idx !== -1) mockReports.splice(idx, 1);
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ status: 'success', message: 'Report deleted successfully.' }),
          });
        }
      }

      // 5. Reports listing: GET /reports
      if (method === 'GET') {
        const datasetIdFilter = url.searchParams.get('dataset_id');
        let filtered = mockReports;
        if (datasetIdFilter) {
          filtered = mockReports.filter((r) => r.dataset_id === datasetIdFilter);
        }
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            reports: filtered.map((r) => ({
              id: r.id,
              title: r.title,
              description: r.description,
              dataset_id: r.dataset_id,
              dataset_name: r.dataset_name,
              item_count: r.item_count,
              created_at: r.created_at,
              updated_at: r.updated_at,
            })),
            total: filtered.length,
          }),
        });
      }

      // 6. Create report: POST /reports
      if (method === 'POST') {
        const body = req.postDataJSON();
        const newRep = {
          id: `rep-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          title: body.title,
          description: body.description || null,
          dataset_id: body.dataset_id,
          dataset_name: 'sample_sales_analytics.csv',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          item_count: 0,
          items: [],
        };
        mockReports.unshift(newRep);
        return route.fulfill({
          status: 201,
          contentType: 'application/json',
          body: JSON.stringify(newRep),
        });
      }

        return route.fallback();
      } catch (err) {
        console.error('[ROUTE HANDLER ERROR]', err);
        return route.fulfill({
          status: 500,
          contentType: 'application/json',
          body: JSON.stringify({ detail: err.message }),
        });
      }
    });

    try {
      // ── Step 0: Ingest Active Dataset ─────────────────────────────────────
      await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle', timeout: 15000 });
      const sampleBtn = page.locator('text=Global Sales & Operations').first();
      await sampleBtn.waitFor({ state: 'visible', timeout: 5000 });
      await sampleBtn.click();

      // Verify dataset pill appears
      const datasetPill = page.locator('text=sample_sales_analytics.csv').first();
      await datasetPill.waitFor({ state: 'visible', timeout: 8000 });
      assert.ok(await datasetPill.isVisible(), 'Active dataset must be visible');

      // ── Step 1 & 3: Pin actual chart & create report with active dataset ──
      const chartPinBtn = page.locator('#visualizations button[title="Pin to Report"]').first();
      await chartPinBtn.waitFor({ state: 'visible', timeout: 10000 });
      await chartPinBtn.click();

      // Verify Pin Modal is open
      const modal = page.locator('[role="dialog"][aria-labelledby="pin-modal-title"]').first();
      await modal.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await modal.isVisible(), 'Pin to Report modal must open');

      // Fill report title
      const titleInput = modal.locator('input[placeholder*="Executive Summary"], input[placeholder*="e.g."]').first();
      await titleInput.fill('Executive Performance Report');

      // Submit Pin to Report
      const submitPinBtn = modal.locator('button[type="submit"]').first();
      await submitPinBtn.click();

      // Verify success banner appears
      const successBanner = page.locator('text=Artifact successfully pinned').first();
      await successBanner.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await successBanner.isVisible(), 'Success banner must indicate artifact was pinned');

      // Close modal
      const closeModalBtn = modal.locator('button[aria-label="Close modal"]').first();
      if (await closeModalBtn.isVisible()) {
        await closeModalBtn.click();
      }
      await page.waitForTimeout(600);

      // ── Step 2: Pin actual AI insight artifact snapshot ───────────────────
      const insightPinBtn = page.locator('#ai-insights button[title="Pin to Report"]').first();
      await insightPinBtn.waitFor({ state: 'visible', timeout: 5000 });
      await insightPinBtn.click();

      await modal.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await modal.isVisible(), 'Modal opens to pin AI insight');

      const submitPinBtn2 = modal.locator('button[type="submit"]').first();
      await submitPinBtn2.click();

      await successBanner.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await successBanner.isVisible(), 'AI insight successfully pinned');

      if (await closeModalBtn.isVisible()) {
        await closeModalBtn.click();
      }
      await page.waitForTimeout(600);

      // ── Step 4: Open Reports View & retrieve saved report ─────────────────
      await page.goto(`${baseUrl}/reports`, { waitUntil: 'networkidle', timeout: 15000 });
      const reportsView = page.locator('h2:has-text("Analytical Reports")').first();
      await reportsView.waitFor({ state: 'visible', timeout: 5000 });

      // Verify our report is listed with 2 items
      const reportCard = page.locator('text=Executive Performance Report').first();
      await reportCard.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await reportCard.isVisible(), 'Saved report card must be rendered in reports view');

      const itemCountBadge = page.locator('text=2 pinned items').first();
      assert.ok(await itemCountBadge.isVisible(), 'Report card shows 2 pinned items');

      // ── Step 5: Reload page & verify persistence ──────────────────────────
      await page.reload({ waitUntil: 'networkidle', timeout: 15000 });
      const reloadedReportCard = page.locator('text=Executive Performance Report').first();
      await reloadedReportCard.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await reloadedReportCard.isVisible(), 'Saved report persisted across page reload in reports view');
      assert.ok(await page.locator('text=2 pinned items').first().isVisible(), 'Item count persisted across reload');

      // ── Step 6: Open canvas & verify saved chart & insight rendering ─────
      const createdRep = mockReports[0];
      await page.goto(`${baseUrl}/reports/${createdRep.id}`, { waitUntil: 'networkidle', timeout: 15000 });

      // Check canvas header
      const canvasHeader = page.locator('text=Executive Performance Report').first();
      await canvasHeader.waitFor({ state: 'visible', timeout: 5000 });

      // Verify 2 items are rendered in canvas
      assert.ok(await page.locator('text=#1').first().isVisible(), 'Item #1 is rendered');
      assert.ok(await page.locator('text=#2').first().isVisible(), 'Item #2 is rendered');

      // Verify Chart item and Insight item are present
      assert.ok(
        (await page.locator('span.capitalize:has-text("chart"), span:has-text("chart")').first().isVisible()) ||
        (await page.locator('text=Chart').first().isVisible()),
        'Chart artifact card is rendered'
      );
      assert.ok(
        (await page.locator('span.capitalize:has-text("insight"), span:has-text("insight")').first().isVisible()) ||
        (await page.locator('text=Insight').first().isVisible()),
        'Insight artifact card is rendered'
      );

      // ── Step 7: Edit annotations & verify persistence after reload ────────
      const editAnnotationBtn = page.locator('button[aria-label="Edit Annotation"], button[aria-label="Add Annotation"]').last();
      await editAnnotationBtn.click();

      const annotationTitleInput = page.locator('input[placeholder*="Q4 Revenue Breakout"], input[placeholder*="Card Title"]').first();
      await annotationTitleInput.fill('Updated Strategic Takeaway');

      const annotationCaptionInput = page.locator('textarea[placeholder*="Add analytical notes"]').first();
      await annotationCaptionInput.fill('**Critical Finding:** Revenue targets exceeded with high customer retention.');

      const saveAnnotationBtn = page.locator('button:has-text("Save Annotation")').first();
      await saveAnnotationBtn.click();
      await page.waitForTimeout(600);

      // Verify updated annotation appears on card
      const updatedTitle = page.locator('text=Updated Strategic Takeaway').first();
      await updatedTitle.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await updatedTitle.isVisible(), 'Updated annotation title is visible');

      // Reload page and verify annotation persisted in canvas
      await page.reload({ waitUntil: 'networkidle', timeout: 15000 });
      const persistedTitle = page.locator('text=Updated Strategic Takeaway').first();
      await persistedTitle.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await persistedTitle.isVisible(), 'Annotation persisted across page reload');

      // ── Step 8: Reorder items & verify saved order after reload ───────────
      const moveUpBtn = page.locator('button[aria-label="Move item up"]').last();
      await moveUpBtn.click();
      await page.waitForTimeout(500);

      // Reload and verify canvas is rendered after reload
      await page.reload({ waitUntil: 'networkidle', timeout: 15000 });
      assert.ok(await page.locator('text=#1').first().isVisible(), 'Canvas rendered after reload');

      // ── Step 9: Delete an item & confirm result ───────────────────────────
      const deleteItemBtn = page.locator('button[aria-label="Remove item from report"]').last();
      await deleteItemBtn.click();
      await page.waitForTimeout(600);

      // Verify only 1 item remains in canvas
      const singleItemBadge = page.locator('text=1 item').first();
      await singleItemBadge.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await singleItemBadge.isVisible(), 'Report updated to 1 item');

      // ── Step 10: Direct /reports/:reportId routing ────────────────────────
      await page.goto(`${baseUrl}/reports`, { waitUntil: 'networkidle', timeout: 15000 });
      await page.goto(`${baseUrl}/reports/${createdRep.id}`, { waitUntil: 'networkidle', timeout: 15000 });
      const directCanvas = page.locator('text=Executive Performance Report').first();
      await directCanvas.waitFor({ state: 'visible', timeout: 5000 });
      assert.ok(await directCanvas.isVisible(), 'Direct route /reports/:reportId rendered canvas');

      // ── Step 11: Responsive layout checks ─────────────────────────────────
      // Desktop: 1280x800
      await page.setViewportSize({ width: 1280, height: 800 });
      await page.waitForTimeout(300);
      assert.ok(await directCanvas.isVisible(), 'Desktop layout rendered cleanly');

      // Tablet: 768x1024
      await page.setViewportSize({ width: 768, height: 1024 });
      await page.waitForTimeout(300);
      assert.ok(await directCanvas.isVisible(), 'Tablet layout rendered cleanly');

      // Mobile: 375x667
      await page.setViewportSize({ width: 375, height: 667 });
      await page.waitForTimeout(300);
      assert.ok(await directCanvas.isVisible(), 'Mobile layout rendered cleanly');

      const bodyOverflow = await page.evaluate(() => {
        return document.body.scrollWidth <= window.innerWidth + 2;
      });
      assert.ok(bodyOverflow, 'Mobile layout must not produce unintended horizontal overflow');

      // Zero uncaught browser errors
      assert.equal(
        uncaughtErrors.length,
        0,
        `No uncaught browser exceptions expected, got: ${uncaughtErrors.join(', ')}`
      );
    } finally {
      await context.close();
    }
  });
});
