const fs = require('fs');
const path = require('path');

const root = process.cwd();
const patterns = ['sklearn', 'scikit', 'lightgbm', 'xgboost', 'BackgroundTasks', 'Celery', 'ProcessingJob', 'joblib'];

function scanDir(dir, results) {
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (['.venv', 'node_modules', '.git', '__pycache__', '.pytest_cache', 'dist', 'build'].includes(entry.name)) {
        continue;
      }
      scanDir(full, results);
    } else if (entry.isFile() && /\.(py|jsx?|tsx?|md|txt)$/.test(entry.name)) {
      try {
        const content = fs.readFileSync(full, 'utf8');
        for (const p of patterns) {
          const reg = new RegExp('\\b' + p + '\\b', 'i');
          if (reg.test(content)) {
            if (!results[p]) results[p] = [];
            results[p].push(path.relative(root, full));
          }
        }
      } catch (e) {}
    }
  }
}

const results = {};
scanDir(path.join(root, 'backend'), results);
scanDir(path.join(root, 'frontend', 'src'), results);

console.log(JSON.stringify(results, null, 2));

