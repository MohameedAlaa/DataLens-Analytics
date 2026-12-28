/**
 * DataLens Citation Formatter Utility
 *
 * Normalizes citation metadata between backend RAG pipeline (canonical)
 * and frontend chat rendering.
 *
 * Canonical Backend Contract:
 * - chunk_id: string
 * - dataset_id: string (UUID)
 * - text: string (chunk content including CSV headers and row data)
 * - row_start: number | null (0-based inclusive start row index in DataFrame)
 * - row_end: number | null (0-based inclusive end row index in DataFrame)
 * - filename: string | null
 * - source: string | null ("dataset" or sheet name)
 *
 * Legacy / Fallback Fields:
 * - row_index: number | null
 * - snippet: string | null
 */

/**
 * Checks whether a given value is a valid, finite integer (or string representation of one).
 * @param {any} val
 * @returns {boolean}
 */
export const isIntegerIndex = (val) => {
  if (val === null || val === undefined || val === '') return false;
  const num = Number(val);
  return Number.isInteger(num);
};

/**
 * Formats the display label for a citation.
 * Accurately displays 1-based human-friendly row boundaries (converted from 0-based backend metadata)
 * without ever fabricating row numbers when metadata is absent.
 *
 * @param {Object} citation
 * @returns {string} e.g. "Row 1", "Rows 1–4", "sales.csv", or "Citation"
 */
export const formatCitationLabel = (citation) => {
  if (!citation || typeof citation !== 'object') {
    return 'Citation';
  }

  const hasRowStart = isIntegerIndex(citation.row_start);
  const hasRowEnd = isIntegerIndex(citation.row_end);

  if (hasRowStart && hasRowEnd) {
    const start = Number(citation.row_start);
    const end = Number(citation.row_end);
    // Display human-facing data row numbers using 1-based numbering (e.g. 0..3 -> Rows 1–4)
    const minRow = Math.min(start, end) + 1;
    const maxRow = Math.max(start, end) + 1;
    if (minRow === maxRow) {
      return `Row ${minRow}`;
    }
    return `Rows ${minRow}–${maxRow}`;
  }

  if (hasRowStart) {
    return `Row ${Number(citation.row_start) + 1}`;
  }

  if (hasRowEnd) {
    return `Row ${Number(citation.row_end) + 1}`;
  }

  if (isIntegerIndex(citation.row_index)) {
    const idx = Number(citation.row_index);
    return `Row ${idx === 0 ? 1 : idx}`;
  }

  // Never fabricate row numbers when metadata is absent.
  if (citation.filename && typeof citation.filename === 'string') {
    return citation.filename;
  }

  if (citation.source && typeof citation.source === 'string' && citation.source !== 'dataset') {
    return citation.source;
  }

  return 'Citation';
};

/**
 * Formats the excerpt text from a citation object.
 * Extracts the canonical text or legacy snippet, falling back gracefully
 * without ever exposing raw JSON string dumps to the user.
 *
 * @param {Object|string} citation
 * @returns {string}
 */
export const formatCitationExcerpt = (citation) => {
  if (citation === null || citation === undefined) {
    return 'No excerpt available';
  }

  if (typeof citation === 'string') {
    const trimmed = citation.trim();
    return trimmed.length > 0 ? trimmed : 'No excerpt available';
  }

  if (typeof citation !== 'object') {
    return 'No excerpt available';
  }

  // Canonical field: text
  if (typeof citation.text === 'string' && citation.text.trim().length > 0) {
    return citation.text.trim();
  }

  // Legacy field: snippet
  if (typeof citation.snippet === 'string' && citation.snippet.trim().length > 0) {
    return citation.snippet.trim();
  }

  // Fallback chunk text fields
  if (typeof citation.document === 'string' && citation.document.trim().length > 0) {
    return citation.document.trim();
  }

  if (typeof citation.content === 'string' && citation.content.trim().length > 0) {
    return citation.content.trim();
  }

  return 'No excerpt available';
};

/**
 * Formats source / origin details (filename and/or sheet name) for a citation.
 *
 * @param {Object} citation
 * @returns {string}
 */
export const formatCitationSource = (citation) => {
  if (!citation || typeof citation !== 'object') {
    return '';
  }

  const filename = typeof citation.filename === 'string' ? citation.filename.trim() : '';
  const source = typeof citation.source === 'string' ? citation.source.trim() : '';

  if (filename && source && source !== 'dataset' && source !== filename) {
    return `${filename} (${source})`;
  }

  if (filename) {
    return filename;
  }

  if (source && source !== 'dataset') {
    return source;
  }

  return '';
};
