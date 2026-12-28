import { chromium } from 'playwright';
import { preview } from 'vite';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_DIR = path.resolve(__dirname, '..');
const SCRATCH_DIR = 'C:\\Users\\moham\\.gemini\\antigravity\\brain\\d90507c4-0ea6-41e4-b5af-20c2f04f8942\\scratch';

const MOCK_AUTH = {
  access_token: 'mock-token',
  token_type: 'bearer',
  expires_in: 900,
  user: {
    id: 'user-pdf-001',
    email: 'executive@datalens.ai',
    name: 'Executive Analyst',
    role: 'user',
    is_verified: true,
  },
};

const COMPREHENSIVE_REPORT = {
  id: 'rep-comprehensive-pdf-001',
  user_id: 'user-pdf-001',
  dataset_id: 'ds-pdf-sales-001',
  dataset_name: 'global_enterprise_sales_2026.csv',
  title: 'Global Enterprise Performance & Revenue Integrity Report',
  description: 'Annual comprehensive analytical review of enterprise recurring revenue, regional margins, anomaly detection, and operational recommendations.',
  item_count: 7,
  created_at: '2026-10-31T14:30:00Z',
  updated_at: '2026-10-31T16:45:00Z',
  items: [
    {
      id: 'item-1',
      report_id: 'rep-comprehensive-pdf-001',
      item_type: 'metric',
      position: 0,
      title: 'Net New ARR (FY26)',
      caption: 'Exceeded board target by +18.2% with exceptional acceleration in enterprise tiers.',
      artifact_payload: {
        label: 'Net New ARR',
        value: 14850000,
        unit: 'USD',
        change_pct: 18.2,
        benchmark: 'Board Forecast ($12.5M)',
      },
    },
    {
      id: 'item-2',
      report_id: 'rep-comprehensive-pdf-001',
      item_type: 'metric',
      position: 1,
      title: 'Gross Revenue Retention (GRR)',
      caption: 'Top-decile SaaS benchmark maintained across key enterprise customer cohorts.',
      artifact_payload: {
        label: 'Gross Retention',
        value: '96.4%',
        unit: '',
        change_pct: 2.1,
        benchmark: '90.0% Peer Group Median',
      },
    },
    {
      id: 'item-3',
      report_id: 'rep-comprehensive-pdf-001',
      item_type: 'chart',
      position: 2,
      title: 'Monthly Revenue Run-Rate Trajectory',
      caption: 'Consistent month-over-month compounding with noticeable inflection following the Q3 platform release.',
      artifact_payload: {
        chart_type: 'trend',
        selected_columns: ['month', 'mrr'],
        data_points: [
          { i: 'Jan', v: 950000 },
          { i: 'Feb', v: 980000 },
          { i: 'Mar', v: 1040000 },
          { i: 'Apr', v: 1090000 },
          { i: 'May', v: 1140000 },
          { i: 'Jun', v: 1200000 },
          { i: 'Jul', v: 1280000 },
          { i: 'Aug', v: 1350000 },
          { i: 'Sep', v: 1450000 },
          { i: 'Oct', v: 1540000 },
          { i: 'Nov', v: 1650000 },
          { i: 'Dec', v: 1780000 },
        ],
      },
    },
    {
      id: 'item-4',
      report_id: 'rep-comprehensive-pdf-001',
      item_type: 'insight',
      position: 3,
      title: 'Automated Anomaly & Outlier Detection',
      caption: 'Critical operational finding: investigate EMEA professional services delivery costs.',
      artifact_payload: {
        insight_type: 'outlier',
        summary: 'EMEA regional cost per acquisition exhibited an unexpected 3.4x spike during Q3 due to outsourced delivery partner overhead.',
        score: 94,
        details: {
          region: 'EMEA',
          severity: 'High',
          variance_multiplier: '3.4x',
          affected_accounts: 18,
          remediation_status: 'Under Audit Review',
        },
      },
    },
    {
      id: 'item-5',
      report_id: 'rep-comprehensive-pdf-001',
      item_type: 'chart',
      position: 4,
      title: 'Regional Revenue Contribution Distribution',
      caption: 'North America represents 58% of aggregate revenue, followed by EMEA (26%) and APAC (16%).',
      artifact_payload: {
        chart_type: 'bar',
        selected_columns: ['region', 'revenue'],
        data_points: [
          { name: 'North America', count: 8600000 },
          { name: 'EMEA', count: 3850000 },
          { name: 'APAC', count: 2400000 },
        ],
      },
    },
    {
      id: 'item-6',
      report_id: 'rep-comprehensive-pdf-001',
      item_type: 'insight',
      position: 5,
      title: 'Dataset Hygiene & Data Integrity Scorecard',
      caption: 'Pre-computation hygiene verification confirms high analytical reliability.',
      artifact_payload: {
        insight_type: 'health_score',
        summary: 'Excellent overall data quality score of 98/100 across 125,000 ingested transaction rows.',
        score: 98,
        details: {
          total_records: 125000,
          null_ratio: '0.02%',
          duplicate_keys: 0,
          distribution_stability: 'Optimal',
        },
      },
    },
    {
      id: 'item-7',
      report_id: 'rep-comprehensive-pdf-001',
      item_type: 'text',
      position: 6,
      title: 'Executive Recommendations & Fiscal Horizon',
      caption: 'Approved by Financial Planning & Strategy committee on October 31, 2026.',
      artifact_payload: {
        content: `### Strategic Directives for FY27

1. **Enterprise Go-to-Market Expansion**:
   Double down on direct sales rep capacity within Tier-1 North American enterprise verticals where Net Expansion Rate exceeds 128%.

2. **Regional Margin Remediation**:
   Transition EMEA delivery engagements from external agency subcontractors to internal solutions engineering teams to recoup 420 basis points of gross margin.

3. **Continuous Analytical Tracking**:
   Maintain automated monthly report refreshes using DataLens analytical pinning engine with persistent audit logging enabled.`,
      },
    },
  ],
};

async function run() {
  console.log('Starting Vite preview server on port 4210...');
  const server = await preview({
    root: FRONTEND_DIR,
    preview: { port: 4210, strictPort: false },
  });
  const baseUrl = server.resolvedUrls.local[0].replace(/\/+$/, '');
  console.log(`Preview server running at: ${baseUrl}`);

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();

  page.on('console', (msg) => console.log('[PAGE CONSOLE]', msg.text()));
  page.on('pageerror', (err) => console.error('[PAGE ERROR]', err));

  // Route auth
  await page.route('**/auth/refresh*', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_AUTH) });
  });

  // Route reports
  await page.route(/\/reports/, async (route) => {
    const req = route.request();
    if (req.resourceType() === 'document' || req.headers()['accept']?.includes('text/html')) {
      return route.fallback();
    }
    const pathname = new URL(req.url()).pathname;
    if (pathname.includes(COMPREHENSIVE_REPORT.id)) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(COMPREHENSIVE_REPORT) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ reports: [COMPREHENSIVE_REPORT], total: 1 }) });
  });

  console.log('Navigating to report URL...');
  await page.goto(`${baseUrl}/reports/${COMPREHENSIVE_REPORT.id}`, { waitUntil: 'networkidle' });

  // Wait for canvas elements and charts to render
  await page.waitForSelector('h1:has-text("Global Enterprise Performance")', { timeout: 10000 });
  await page.waitForSelector('.report-item-card', { timeout: 10000 });
  // Wait for SVGs inside Recharts
  await page.waitForSelector('svg.recharts-surface', { timeout: 10000 });
  await page.waitForTimeout(1000); // Allow SVG layout animations to settle

  const pdfPath = path.join(SCRATCH_DIR, 'comprehensive_report_output.pdf');
  console.log(`Generating actual PDF at: ${pdfPath}`);

  await page.pdf({
    path: pdfPath,
    format: 'A4',
    printBackground: true,
    margin: {
      top: '15mm',
      bottom: '15mm',
      left: '15mm',
      right: '15mm',
    },
  });

  const stats = fs.statSync(pdfPath);
  console.log(`PDF successfully generated! Size: ${stats.size} bytes (${(stats.size / 1024).toFixed(1)} KB)`);

  // Emulate print and capture full print page screenshot for visual inspection
  await page.emulateMedia({ media: 'print' });
  await page.waitForTimeout(500);

  const printScreenshotPath = path.join(SCRATCH_DIR, 'print_layout_fullpage.png');
  await page.screenshot({ path: printScreenshotPath, fullPage: true });
  console.log(`Captured full print layout screenshot at: ${printScreenshotPath}`);

  // Also capture individual card screenshots to inspect elements
  const cards = await page.$$('.report-item-card');
  console.log(`Found ${cards.length} report item cards in print view.`);
  for (let i = 0; i < cards.length; i++) {
    const cardScreenshotPath = path.join(SCRATCH_DIR, `card_${i + 1}.png`);
    await cards[i].screenshot({ path: cardScreenshotPath });
    console.log(`Captured card #${i + 1} screenshot at: ${cardScreenshotPath}`);
  }

  // Now, let's also inspect how many pages the PDF has and render the PDF pages!
  // In Chromium, we can open the PDF using Chromium or check page dimensions
  const pdfBuffer = fs.readFileSync(pdfPath);
  const pdfString = pdfBuffer.toString('binary');
  
  // Count pages via PDF binary structure
  const pageMatches = pdfString.match(/\/Type\s*\/Page\b/g);
  const pageCount = pageMatches ? pageMatches.length : 'unknown';
  console.log(`PDF Page Count detected from PDF catalog: ${pageCount} pages`);

  fs.writeFileSync(
    path.join(SCRATCH_DIR, 'pdf_summary.json'),
    JSON.stringify(
      {
        pdfPath,
        fileSizeBytes: stats.size,
        fileSizeKb: (stats.size / 1024).toFixed(1),
        pageCount,
        cardCount: cards.length,
        reportTitle: COMPREHENSIVE_REPORT.title,
        datasetName: COMPREHENSIVE_REPORT.dataset_name,
        timestamp: new Date().toISOString(),
      },
      null,
      2
    )
  );

  await browser.close();
  await new Promise((resolve) => server.httpServer.close(resolve));
  console.log('PDF generation and evidence collection completed successfully!');
}

run().catch((err) => {
  console.error('Fatal error during PDF generation:', err);
  process.exit(1);
});

