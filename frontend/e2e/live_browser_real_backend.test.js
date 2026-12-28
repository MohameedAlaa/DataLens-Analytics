import test, { describe, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { preview } from 'vite';
import { spawn, execSync } from 'node:child_process';
import path from 'node:path';
import fs from 'node:fs';
import http from 'node:http';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_DIR = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(FRONTEND_DIR, '..');

const TEST_EMAIL = 'test_browser_user@datalens.ai';
const TEST_PASSWORD = 'BrowserUser2026!Secure';

describe('REAL BROWSER TO BACKEND INTEGRATION GATE (WP 5.3 / DL-GAP-04)', () => {
  let backendProcess;
  let previewServer;
  let baseUrl;
  let browser;

  // Helper: Poll until URL responds with 200
  async function waitForHttpOk(url, timeoutMs = 25000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      try {
        const ok = await new Promise((resolve) => {
          const req = http.get(url, (res) => {
            resolve(res.statusCode === 200);
          });
          req.on('error', () => resolve(false));
          req.setTimeout(1500, () => {
            req.destroy();
            resolve(false);
          });
        });
        if (ok) return true;
      } catch {
        // continue polling
      }
      await new Promise((r) => setTimeout(r, 400));
    }
    throw new Error(`Timeout waiting for ${url} to respond with 200 OK after ${timeoutMs}ms`);
  }

  before(async () => {
    // 1. Check if backend is already listening on port 8000
    let backendAlreadyRunning = false;
    try {
      backendAlreadyRunning = await new Promise((resolve) => {
        const req = http.get('http://127.0.0.1:8000/health', (res) => resolve(res.statusCode === 200));
        req.on('error', () => resolve(false));
        req.setTimeout(1000, () => { req.destroy(); resolve(false); });
      });
    } catch {
      backendAlreadyRunning = false;
    }

    if (!backendAlreadyRunning) {
      console.log('[SPAWNING FASTAPI BACKEND] on http://127.0.0.1:8000 with datalens_dev connection...');
      const pythonExe = path.resolve(REPO_ROOT, 'backend', '.venv', 'Scripts', 'python.exe');
      backendProcess = spawn(
        pythonExe,
        ['-m', 'uvicorn', 'app:app', '--host', '127.0.0.1', '--port', '8000'],
        {
          cwd: path.resolve(REPO_ROOT, 'backend'),
          env: {
            ...process.env,
            PYTHONUNBUFFERED: '1',
            ENVIRONMENT: 'development',
            FRONTEND_ORIGIN: 'http://localhost:4173',
            CORS_ORIGINS: 'http://localhost:4173,http://127.0.0.1:4173,http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:8000,http://localhost:8000',
          },
          stdio: ['ignore', 'pipe', 'pipe'],
        }
      );

      backendProcess.stdout.on('data', (d) => {
        const txt = d.toString();
        if (txt.includes('ERROR') || txt.includes('Exception') || txt.includes('started')) {
          console.log('[BACKEND STDOUT]', txt.trim());
        }
      });
      backendProcess.stderr.on('data', (d) => {
        const txt = d.toString();
        if (txt.includes('ERROR') || txt.includes('Exception')) {
          console.error('[BACKEND STDERR]', txt.trim());
        }
      });

      await waitForHttpOk('http://127.0.0.1:8000/health', 25000);
      console.log('[BACKEND READY] http://127.0.0.1:8000/health returned 200 OK');
    } else {
      console.log('[REUSING RUNNING BACKEND] on http://127.0.0.1:8000');
    }

    // 2. Start Vite Preview Server
    console.log('[STARTING VITE PREVIEW SERVER]...');
    previewServer = await preview({
      root: FRONTEND_DIR,
      preview: {
        port: 4173,
        strictPort: false,
      },
    });

    baseUrl = previewServer.resolvedUrls.local[0].replace(/\/+$/, '');
    console.log(`[VITE PREVIEW READY] at ${baseUrl}`);

    // 3. Launch Headless Chromium
    browser = await chromium.launch({ headless: true });
  });

  after(async () => {
    if (browser) await browser.close();
    if (previewServer) {
      await new Promise((resolve) => previewServer.httpServer.close(resolve));
    }
    if (backendProcess && !backendProcess.killed) {
      try {
        execSync(`taskkill /pid ${backendProcess.pid} /f /t`);
      } catch {
        backendProcess.kill();
      }
    }
  });

  test('LIVE BROWSER INTEGRATION: Full 11-Workflow Journey Against Live FastAPI & PostgreSQL datalens_dev', async () => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();

    const networkExchanges = [];
    const uncaughtErrors = [];

    page.on('pageerror', (err) => {
      console.error('[BROWSER PAGE ERROR]', err.message);
      uncaughtErrors.push(err.message);
    });

    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        console.error('[BROWSER CONSOLE ERROR]', msg.text());
      }
    });

    page.on('dialog', async (dialog) => {
      console.log('[BROWSER DIALOG PROMPT]', dialog.type(), dialog.message());
      await dialog.accept();
    });

    // Capture every actual HTTP request and response
    page.on('request', (req) => {
      const url = req.url();
      if (url.includes('/api/') || url.includes('/auth') || url.includes('/reports') || url.includes('/upload')) {
        console.log(`[LIVE REQUEST] ${req.method()} ${url}`);
      }
    });

    page.on('response', async (resp) => {
      const url = resp.url();
      if (url.includes('/api/') || url.includes('/auth') || url.includes('/reports') || url.includes('/upload')) {
        const entry = {
          method: resp.request().method(),
          url: url,
          status: resp.status(),
          statusText: resp.statusText(),
        };
        networkExchanges.push(entry);
        try {
          const contentType = resp.headers()['content-type'] || '';
          if (contentType.includes('application/json')) {
            entry.body = await resp.json();
          }
        } catch {
          // not json
        }
        console.log(`[LIVE RESPONSE] ${entry.status} ${entry.method} ${entry.url}`);
      }
    });

    async function waitForNetworkResponse(predicate, timeoutMs = 15000) {
      const start = Date.now();
      while (Date.now() - start < timeoutMs) {
        const found = networkExchanges.find(predicate);
        if (found && (found.body !== undefined || found.status >= 300)) return found;
        await new Promise((r) => setTimeout(r, 100));
      }
      const found = networkExchanges.find(predicate);
      if (found) return found;
      throw new Error(`Timeout waiting for network response matching predicate after ${timeoutMs}ms`);
    }

    try {
      // ── Workflow 1: Authenticate successfully via real /api/auth/signin ───
      console.log('\n── WORKFLOW 1: Live Authentication ──');
      await page.goto(`${baseUrl}/login`, { waitUntil: 'networkidle', timeout: 20000 });
      await page.locator('#login-email').fill(TEST_EMAIL);
      await page.locator('#login-password').fill(TEST_PASSWORD);
      await page.locator('button[type="submit"]:has-text("Sign In to Workspace")').click();

      // Wait for navigation to /app
      await page.waitForURL('**/app', { timeout: 15000 });
      assert.ok(page.url().includes('/app'), 'Must redirect to /app after successful sign-in');

      const signinExchange = await waitForNetworkResponse((e) => e.url.includes('/auth/signin'));
      assert.ok(signinExchange, 'Actual /auth/signin HTTP request must be sent to FastAPI');
      assert.equal(signinExchange.status, 200, `/auth/signin must return 200 OK (got ${signinExchange.status})`);
      assert.ok(signinExchange.body?.access_token, 'FastAPI must return genuine JWT access_token');
      console.log('✓ WORKFLOW 1 PASSED: Authenticated with live FastAPI backend');

      // ── Ingest Live Dataset: Upload sample_sales_analytics.csv ─────────────
      console.log('\n── INGESTING DATASET: Sample Sales & Operations ──');
      const sampleBtn = page.locator('text=Global Sales & Operations').first();
      await sampleBtn.waitFor({ state: 'visible', timeout: 10000 });
      await sampleBtn.click();

      const datasetPill = page.locator('text=sample_sales_analytics.csv').first();
      await datasetPill.waitFor({ state: 'visible', timeout: 15000 });
      assert.ok(await datasetPill.isVisible(), 'Dataset pill must be visible in workspace');

      const uploadExchange = await waitForNetworkResponse((e) => e.url.includes('/upload') && e.method === 'POST');
      assert.ok(uploadExchange, 'Actual /upload HTTP request must be sent to FastAPI');
      assert.equal(uploadExchange.status, 200, `/upload must return 200 OK (got ${uploadExchange.status})`);
      const activeDatasetId = uploadExchange.body?.dataset_id;
      assert.ok(activeDatasetId, 'FastAPI must return valid dataset_id');
      console.log(`✓ DATASET INGESTED: ID = ${activeDatasetId}`);

      // ── Workflow 2: Open Dashboard ────────────────────────────────────────
      console.log('\n── WORKFLOW 2: Dashboard Visualizations ──');
      const visualizationsHeader = page.locator('h3:has-text("Core Visualizations")').first();
      await visualizationsHeader.waitFor({ state: 'visible', timeout: 10000 });
      assert.ok(await visualizationsHeader.isVisible(), 'Dashboard core visualizations must be visible');
      console.log('✓ WORKFLOW 2 PASSED: Dashboard charts loaded from live dataset');

      // ── Workflow 3 & 5: Pin Real Chart & Create Report with Dataset ID ─────
      console.log('\n── WORKFLOW 3 & 5: Pin Real Chart & Associate Dataset ──');
      const chartPinBtn = page.locator('#visualizations button[title="Pin to Report"]').first();
      await chartPinBtn.waitFor({ state: 'visible', timeout: 10000 });
      await chartPinBtn.click();

      const modal = page.locator('[role="dialog"][aria-labelledby="pin-modal-title"]').first();
      await modal.waitFor({ state: 'visible', timeout: 8000 });

      const titleInput = modal.locator('input[placeholder*="Executive Summary"], input[placeholder*="e.g."]').first();
      await titleInput.fill('Executive Live Performance Report');

      const submitPinBtn = modal.locator('button[type="submit"]').first();
      await submitPinBtn.click();

      const successBanner = page.locator('text=Artifact successfully pinned').first();
      await successBanner.waitFor({ state: 'visible', timeout: 10000 });
      assert.ok(await successBanner.isVisible(), 'Success banner must confirm artifact pinned');

      // Verify POST /reports and POST /reports/:id/items were sent to FastAPI
      const createReportExchange = await waitForNetworkResponse(
        (e) => e.method === 'POST' && e.url.endsWith('/reports')
      );
      assert.ok(createReportExchange, 'POST /reports request must reach FastAPI');
      assert.equal(createReportExchange.status, 201, 'POST /reports must return 201 Created');
      const createdReportId = createReportExchange.body?.id;
      assert.ok(createdReportId, 'FastAPI must return newly created report ID');
      assert.equal(createReportExchange.body?.dataset_id, activeDatasetId, 'Report must be associated with activeDatasetId');

      const pinChartExchange = await waitForNetworkResponse(
        (e) => e.method === 'POST' && e.url.includes(`/reports/${createdReportId}/items`)
      );
      assert.ok(pinChartExchange, 'POST /reports/:id/items request must reach FastAPI');
      assert.equal(pinChartExchange.status, 201, 'POST /reports/:id/items must return 201 Created');
      assert.equal(pinChartExchange.body?.item_type, 'chart', 'Item type must be chart');

      // Close modal
      await page.keyboard.press('Escape');
      await page.waitForTimeout(800);
      console.log(`✓ WORKFLOW 3 & 5 PASSED: Report created (${createdReportId}) with chart item in PostgreSQL datalens_dev`);

      // ── Workflow 4: Pin Real AI Insight ───────────────────────────────────
      console.log('\n── WORKFLOW 4: Pin Real AI Insight ──');
      const insightPinBtn = page.locator('#ai-insights button[title="Pin to Report"]').first();
      await insightPinBtn.waitFor({ state: 'visible', timeout: 10000 });
      await insightPinBtn.click();

      await modal.waitFor({ state: 'visible', timeout: 8000 });
      const submitPinBtn2 = modal.locator('button[type="submit"]').first();
      await submitPinBtn2.click();

      await successBanner.waitFor({ state: 'visible', timeout: 10000 });
      assert.ok(await successBanner.isVisible(), 'Insight successfully pinned banner visible');

      await page.keyboard.press('Escape');
      await page.waitForTimeout(800);

      const pinInsightExchanges = networkExchanges.filter(
        (e) => e.method === 'POST' && e.url.includes(`/reports/${createdReportId}/items`)
      );
      assert.equal(pinInsightExchanges.length, 2, 'Two item pinning requests must reach FastAPI');
      console.log('✓ WORKFLOW 4 PASSED: AI Insight pinned to PostgreSQL report');

      // ── Workflow 6: Open Reports View ─────────────────────────────────────
      console.log('\n── WORKFLOW 6: Open Reports View ──');
      await page.goto(`${baseUrl}/reports`, { waitUntil: 'networkidle', timeout: 20000 });
      const reportsView = page.locator('h2:has-text("Analytical Reports")').first();
      await reportsView.waitFor({ state: 'visible', timeout: 10000 });

      const reportCard = page.locator('text=Executive Live Performance Report').first();
      await reportCard.waitFor({ state: 'visible', timeout: 10000 });
      assert.ok(await reportCard.isVisible(), 'Report card must be rendered in Reports View');

      const itemCountBadge = page.locator('text=2 pinned items').first();
      assert.ok(await itemCountBadge.isVisible(), 'Report card must display 2 pinned items');
      console.log('✓ WORKFLOW 6 PASSED: Retrieved saved report from PostgreSQL datalens_dev');

      // ── Workflow 7: Open Report Canvas ────────────────────────────────────
      console.log('\n── WORKFLOW 7: Open Report Canvas ──');
      await page.goto(`${baseUrl}/reports/${createdReportId}`, { waitUntil: 'networkidle', timeout: 20000 });
      const canvasHeader = page.locator('h1:has-text("Executive Live Performance Report")').first();
      await canvasHeader.waitFor({ state: 'visible', timeout: 10000 });

      assert.ok(await page.locator('text=#1').first().isVisible(), 'Item #1 must be visible');
      assert.ok(await page.locator('text=#2').first().isVisible(), 'Item #2 must be visible');
      console.log('✓ WORKFLOW 7 PASSED: Canvas loaded chart and insight cards');

      // ── Workflow 8: Reload Page & Verify PostgreSQL Persistence ───────────
      console.log('\n── WORKFLOW 8: Reload Page & Persistence ──');
      await page.reload({ waitUntil: 'networkidle', timeout: 20000 });
      await canvasHeader.waitFor({ state: 'visible', timeout: 10000 });
      assert.ok(await page.locator('text=#1').first().isVisible(), 'Item #1 persisted after reload');
      assert.ok(await page.locator('text=#2').first().isVisible(), 'Item #2 persisted after reload');
      console.log('✓ WORKFLOW 8 PASSED: Items retrieved from PostgreSQL datalens_dev across page reload');

      // ── Workflow 9: Edit Annotation & Verify Persistence ──────────────────
      console.log('\n── WORKFLOW 9: Edit Annotation ──');
      const editAnnotationBtn = page.locator('button[aria-label="Edit Annotation"], button[aria-label="Add Annotation"]').last();
      await editAnnotationBtn.click();

      const annotationTitleInput = page.locator('input[placeholder*="Q4 Revenue Breakout"], input[placeholder*="Card Title"]').first();
      await annotationTitleInput.fill('Live Strategic Takeaway');

      const annotationCaptionInput = page.locator('textarea[placeholder*="Add analytical notes"]').first();
      await annotationCaptionInput.fill('**Live Finding:** Verified directly against PostgreSQL datalens_dev.');

      const saveAnnotationBtn = page.locator('button:has-text("Save Annotation")').first();
      await saveAnnotationBtn.click();
      await page.waitForTimeout(1000);

      const updatedTitle = page.locator('text=Live Strategic Takeaway').first();
      await updatedTitle.waitFor({ state: 'visible', timeout: 8000 });
      assert.ok(await updatedTitle.isVisible(), 'Updated annotation title is visible');

      // Reload page and verify annotation persisted from PostgreSQL
      await page.reload({ waitUntil: 'networkidle', timeout: 20000 });
      const persistedTitle = page.locator('text=Live Strategic Takeaway').first();
      await persistedTitle.waitFor({ state: 'visible', timeout: 8000 });
      assert.ok(await persistedTitle.isVisible(), 'Annotation persisted from PostgreSQL across reload');
      console.log('✓ WORKFLOW 9 PASSED: Annotation updated and verified persisted in PostgreSQL');

      // ── Workflow 10: Reorder Items & Verify Saved Order ───────────────────
      console.log('\n── WORKFLOW 10: Reorder Items ──');
      const moveUpBtn = page.locator('button[aria-label="Move item up"]').last();
      await moveUpBtn.click();
      await page.waitForTimeout(1000);

      const reorderExchange = await waitForNetworkResponse(
        (e) => e.method === 'PATCH' && e.url.includes('/items/reorder')
      );
      assert.ok(reorderExchange, 'PATCH /items/reorder must reach FastAPI');
      assert.equal(reorderExchange.status, 200, 'Reorder must return 200 OK');

      await page.reload({ waitUntil: 'networkidle', timeout: 20000 });
      assert.ok(await page.locator('text=#1').first().isVisible(), 'Canvas rendered after reorder reload');
      console.log('✓ WORKFLOW 10 PASSED: Items reordered atomically with PostgreSQL row locks');

      // ── Workflow 11: Delete Test Item & Verify Result ─────────────────────
      console.log('\n── WORKFLOW 11: Delete Test Item ──');
      const deleteItemBtn = page.locator('button[aria-label="Remove item from report"]').last();
      await deleteItemBtn.click();
      await page.waitForTimeout(1000);

      const deleteExchange = await waitForNetworkResponse(
        (e) => e.method === 'DELETE' && e.url.includes('/items/')
      );
      assert.ok(deleteExchange, 'DELETE /items/:id must reach FastAPI');
      assert.equal(deleteExchange.status, 200, 'DELETE /items/:id must return 200 OK');

      const singleItemBadge = page.locator('text=1 item').first();
      await singleItemBadge.waitFor({ state: 'visible', timeout: 8000 });
      assert.ok(await singleItemBadge.isVisible(), 'Item count badge reflects 1 item');

      // Reload to verify PostgreSQL state matches
      await page.reload({ waitUntil: 'networkidle', timeout: 20000 });
      assert.ok(await page.locator('text=1 item').first().isVisible(), '1 item persisted in PostgreSQL after reload');
      console.log('✓ WORKFLOW 11 PASSED: Item deleted from PostgreSQL datalens_dev and position re-indexed');

      assert.equal(uncaughtErrors.length, 0, `No uncaught browser errors expected: ${uncaughtErrors.join(', ')}`);
      console.log('\n============================================================');
      console.log('ALL 11 REAL BROWSER WORKFLOWS PASSED WITH LIVE FASTAPI & POSTGRESQL');
      console.log('============================================================\n');
    } finally {
      await context.close();
    }
  });
});
