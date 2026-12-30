import test, { describe, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { preview } from 'vite';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const FRONTEND_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BASE_URL = 'http://127.0.0.1:4211';
const USER = { id: 'e2e-user-1', email: 'stale@datalens.ai', name: 'Stale Tab', role: 'user', is_verified: true };

describe('E2E Browser Test: a tab left open across a deployment', () => {
  let server;
  let browser;

  before(async () => {
    server = await preview({
      root: FRONTEND_DIR,
      build: { outDir: path.join(FRONTEND_DIR, 'dist') },
      preview: { port: 4211, strictPort: true, host: '127.0.0.1' },
    });
    browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] });
  });

  after(async () => {
    await browser?.close();
    await server?.close();
  });

  // Vercel answers a deleted chunk with index.html, which the browser refuses to run as a module.
  async function openApp(isChunkMissing) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const state = { page, loads: 0, chunkRequests: 0 };
    page.on('load', () => { state.loads += 1; });
    const json = (body) => (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
    await page.route(/\/auth\/refresh/, json({ access_token: 'mock', token_type: 'bearer', expires_in: 900, user: USER }));
    await page.route(/\/auth\/me/, json(USER));
    await page.route(/\/datasets$/, json({ datasets: [], total: 0 }));
    await page.route(/\/assets\/Chatbot-.*\.js/, (route) => {
      state.chunkRequests += 1;
      return isChunkMissing(state.chunkRequests)
        ? route.fulfill({ status: 200, contentType: 'text/html', body: '<!doctype html>' })
        : route.continue();
    });
    await page.goto(`${BASE_URL}/app`);
    return state;
  }

  test('reloads once and shows the Copilot when its old chunk is gone', async () => {
    const { page } = await openApp((n) => n === 1);
    await page.locator('nav, header').getByRole('button', { name: 'Toggle AI Copilot' }).first().click({ timeout: 15000 });
    await page.getByLabel('Ask AI Copilot about dataset').waitFor({ timeout: 15000 });
    assert.equal(await page.getByTestId('error-boundary-fallback').count(), 0);
    await page.close();
  });

  test('does not reload in a loop when the chunk stays broken', async () => {
    const state = await openApp(() => true);
    await state.page.waitForTimeout(4000);
    assert.equal(await state.page.getByTestId('error-boundary-fallback').count(), 1);
    assert.equal(state.loads, 2);
    await state.page.close();
  });
});
