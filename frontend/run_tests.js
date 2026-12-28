#!/usr/bin/env node
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const FRONTEND_DIR = path.dirname(fileURLToPath(import.meta.url));
const SRC_DIR = path.join(FRONTEND_DIR, 'src');

function collectTestFiles(dir) {
  const results = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...collectTestFiles(fullPath));
    } else if (entry.isFile() && entry.name.endsWith('.test.js')) {
      results.push(path.relative(FRONTEND_DIR, fullPath).split(path.sep).join('/'));
    }
  }
  return results.sort();
}

const testFiles = collectTestFiles(SRC_DIR);
if (testFiles.length === 0) {
  console.error('No frontend test files (*.test.js) found under src/.');
  process.exit(1);
}

const extraArgs = process.argv.slice(2);
const hasExplicitFiles = extraArgs.some((arg) => !arg.startsWith('-'));
const testArgs = hasExplicitFiles ? extraArgs : [...extraArgs, ...testFiles];

if (!hasExplicitFiles) {
  console.log(`Running ${testFiles.length} frontend test files under src/...`);
}
const result = spawnSync(
  process.execPath,
  ['--test', ...testArgs],
  { cwd: FRONTEND_DIR, stdio: 'inherit' }
);

if (result.error) {
  console.error(result.error);
  process.exit(1);
}
if (result.signal) {
  process.kill(process.pid, result.signal);
}
process.exit(result.status ?? 1);
