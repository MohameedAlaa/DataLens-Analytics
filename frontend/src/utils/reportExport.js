/**
 * DataLens Analytics — High-Fidelity Report Export Utility (WP 5.4)
 * 
 * Provides:
 * 1. Safe Markdown generation preserving report metadata, item ordering,
 *    KPI metric blocks, insight summaries, chart data tables, and narrative notes.
 * 2. Client-side Markdown file download.
 * 3. Browser-native Print / PDF preparation and trigger.
 */

/**
 * Sanitize strings to prevent malicious HTML/script injection in exported documents.
 * Escapes markdown table pipes and strips executable HTML tags.
 */
export function sanitizeMarkdownText(text) {
  if (text === null || text === undefined) return '';
  const str = String(text);
  return str
    .replace(/<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>/gi, '') // Strip script tags
    .replace(/<iframe\b[^<]*(?:(?!<\/iframe>)<[^<]*)*<\/iframe>/gi, '') // Strip iframe tags
    .replace(/javascript:/gi, ''); // Strip javascript: URIs
}

/**
 * Escape pipe characters for safe rendering inside Markdown table cells.
 */
export function escapeTableCell(val) {
  if (val === null || val === undefined) return '';
  return String(val).replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');
}

/**
 * Format timestamp into standard readable UTC / local string.
 */
export function formatReportDate(dateStr) {
  if (!dateStr) return 'N/A';
  try {
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return String(dateStr);
    return d.toISOString().replace('T', ' ').substring(0, 19) + ' UTC';
  } catch {
    return String(dateStr);
  }
}

/**
 * Generate a filename slug from report title.
 */
export function generateReportFilename(title, ext = 'md') {
  const safeBase = (title || 'datalens-report')
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '') || 'datalens-report';
  const dateStamp = new Date().toISOString().slice(0, 10);
  return `${safeBase}-${dateStamp}.${ext}`;
}

/**
 * Converts chart data points into a readable Markdown table.
 * Supports up to maxRows to prevent generating massive documents.
 */
export function formatChartDataPointsMarkdown(dataPoints, maxRows = 25) {
  if (!Array.isArray(dataPoints) || dataPoints.length === 0) {
    return '> *No tabular data points recorded in snapshot.*';
  }

  // Derive columns from the keys of the first object
  const sample = dataPoints[0];
  if (!sample || typeof sample !== 'object') {
    return '> *Data points format is not tabular.*';
  }

  const columns = Object.keys(sample);
  if (columns.length === 0) {
    return '> *Empty data point fields.*';
  }

  const headerRow = `| ${columns.map((c) => escapeTableCell(c)).join(' | ')} |`;
  const dividerRow = `| ${columns.map(() => '---').join(' | ')} |`;

  const rowsToDisplay = dataPoints.slice(0, maxRows);
  const dataRows = rowsToDisplay.map((row) => {
    return `| ${columns.map((c) => escapeTableCell(row[c] !== undefined ? row[c] : '')).join(' | ')} |`;
  });

  const lines = [headerRow, dividerRow, ...dataRows];
  if (dataPoints.length > maxRows) {
    lines.push(`\n*... and ${dataPoints.length - maxRows} additional recorded data points.*`);
  }

  return lines.join('\n');
}

/**
 * Generate full Markdown document from a Report entity.
 * 
 * @param {Object} report - Complete report object including metadata and items array.
 * @returns {string} Clean, formatted Markdown string.
 */
export function generateMarkdownReport(report) {
  if (!report || typeof report !== 'object') {
    return '# Untitled Report\n\n> *No report data provided.*';
  }

  const title = sanitizeMarkdownText(report.title || 'Untitled Report');
  const description = report.description ? sanitizeMarkdownText(report.description) : null;
  const datasetName = sanitizeMarkdownText(report.dataset_name || 'Archived Dataset');
  const createdAt = formatReportDate(report.created_at);
  const updatedAt = formatReportDate(report.updated_at);
  const rawItems = Array.isArray(report.items) ? report.items : [];

  // Sort items deterministically by position
  const items = [...rawItems].sort((a, b) => {
    const posA = typeof a.position === 'number' ? a.position : 0;
    const posB = typeof b.position === 'number' ? b.position : 0;
    return posA - posB;
  });

  const sections = [];

  // 1. Report Header & Metadata
  sections.push(`# ${title}\n`);
  sections.push(`> **DataLens Analytics Report**  
> **Source Dataset:** ${datasetName}  
> **Created:** ${createdAt}  
> **Last Modified:** ${updatedAt}  
> **Artifact Count:** ${items.length} item${items.length !== 1 ? 's' : ''}`);

  if (description) {
    sections.push(`\n### Executive Summary\n\n${description}`);
  }

  sections.push('\n---\n');

  // 2. Empty Report Handler
  if (items.length === 0) {
    sections.push('> *Notice: This report currently contains no pinned analytical artifacts or narrative sections.*\n');
    return sections.join('\n');
  }

  // 3. Render Each Item in Order
  items.forEach((item, index) => {
    const itemNum = index + 1;
    const itemType = (item.item_type || 'text').toLowerCase();
    const itemTitle = item.title ? sanitizeMarkdownText(item.title) : null;
    const caption = item.caption ? sanitizeMarkdownText(item.caption) : null;
    const payload = item.artifact_payload || {};

    const itemLines = [];

    // Item Heading
    const defaultTitle = itemTitle || `${itemType.charAt(0).toUpperCase() + itemType.slice(1)} Artifact`;
    itemLines.push(`## ${itemNum}. ${defaultTitle}`);

    // Annotation / Caption if present
    if (caption) {
      itemLines.push(`> **Annotation:** ${caption}\n`);
    }

    // Render by Artifact Type
    switch (itemType) {
      case 'metric': {
        const label = sanitizeMarkdownText(payload.label || 'Metric');
        const val = payload.value !== undefined ? payload.value : '—';
        const formattedVal = typeof val === 'number' ? val.toLocaleString() : String(val);
        const unit = payload.unit ? ` ${sanitizeMarkdownText(payload.unit)}` : '';
        const changePct = payload.change_pct;
        const benchmark = payload.benchmark ? sanitizeMarkdownText(payload.benchmark) : null;

        itemLines.push(`**Metric:** \`${label}\`  `);
        itemLines.push(`**Value:** **${formattedVal}${unit}**  `);
        if (changePct !== undefined && changePct !== null) {
          const sign = changePct >= 0 ? '+' : '';
          itemLines.push(`**Period Change:** \`${sign}${changePct}%\`  `);
        }
        if (benchmark) {
          itemLines.push(`**Benchmark:** vs *${benchmark}*  `);
        }
        break;
      }

      case 'insight': {
        const insightType = sanitizeMarkdownText(payload.insight_type || 'General');
        const summary = sanitizeMarkdownText(payload.summary || 'No summary recorded.');
        const score = payload.score;
        const details = payload.details;

        itemLines.push(`- **Classification:** \`${insightType.toUpperCase()}\``);
        if (score !== undefined && score !== null) {
          itemLines.push(`- **Confidence Score:** \`${score}/100\``);
        }
        itemLines.push(`\n**Finding:**  \n${summary}\n`);

        if (details && typeof details === 'object' && Object.keys(details).length > 0) {
          itemLines.push('**Key Attributes:**\n');
          itemLines.push('| Attribute | Value |');
          itemLines.push('| :--- | :--- |');
          for (const [k, v] of Object.entries(details)) {
            const cleanK = sanitizeMarkdownText(k.replace(/_/g, ' '));
            const cleanV = typeof v === 'object' ? JSON.stringify(v) : sanitizeMarkdownText(String(v));
            itemLines.push(`| ${escapeTableCell(cleanK)} | ${escapeTableCell(cleanV)} |`);
          }
        }
        break;
      }

      case 'chart': {
        const chartType = sanitizeMarkdownText((payload.chart_type || 'chart').toUpperCase());
        const selectedCols = Array.isArray(payload.selected_columns)
          ? payload.selected_columns.map(sanitizeMarkdownText).join(', ')
          : 'None specified';
        const dataPoints = Array.isArray(payload.data_points) ? payload.data_points : [];

        itemLines.push(`- **Visualization Type:** \`${chartType}\``);
        itemLines.push(`- **Selected Dimension(s):** ${selectedCols}`);
        itemLines.push(`- **Sample Points Count:** ${dataPoints.length}\n`);

        if (dataPoints.length > 0) {
          itemLines.push('**Data Points Snapshot:**\n');
          itemLines.push(formatChartDataPointsMarkdown(dataPoints, 25));
        } else {
          itemLines.push('> *No data points captured in snapshot.*');
        }
        break;
      }

      case 'text': {
        const content = payload.content ? sanitizeMarkdownText(payload.content) : '';
        itemLines.push(content || '> *Empty narrative section.*');
        break;
      }

      default: {
        itemLines.push(`> *Unsupported artifact type: \`${itemType}\`*`);
        break;
      }
    }

    itemLines.push('\n---\n');
    sections.push(itemLines.join('\n'));
  });

  // Footer
  sections.push(`\n*Generated with [DataLens Analytics](https://github.com/DataLens-Analytics) — High Fidelity Export Engine.*`);

  return sections.join('\n');
}

/**
 * Triggers a client-side file download of the Markdown report.
 */
export function downloadMarkdownFile(filename, markdownContent) {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    throw new Error('downloadMarkdownFile must be executed in a browser environment.');
  }

  const blob = new Blob([markdownContent], { type: 'text/markdown;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = 'none';

  document.body.appendChild(anchor);
  anchor.click();

  // Cleanup
  setTimeout(() => {
    document.body.removeChild(anchor);
    URL.revokeObjectURL(url);
  }, 100);
}

/**
 * Prepares document and triggers browser print dialog for high-fidelity PDF export.
 */
export function triggerPrintReport() {
  if (typeof window === 'undefined') {
    throw new Error('triggerPrintReport must be executed in a browser environment.');
  }

  // Add print tracking class to document body
  document.body.classList.add('datalens-print-active');

  const cleanup = () => {
    document.body.classList.remove('datalens-print-active');
    window.removeEventListener('afterprint', cleanup);
  };

  window.addEventListener('afterprint', cleanup);

  // Invoke native browser print dialogue
  window.print();

  // Fallback cleanup if afterprint does not fire in certain mock/headless environments
  setTimeout(cleanup, 2000);
}

