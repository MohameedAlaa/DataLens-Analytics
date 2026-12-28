const fs = require('fs');

const content = fs.readFileSync('backend/app.py', 'utf8');
const lines = content.split('\n');

lines.forEach((line, idx) => {
  if (line.includes('BackgroundTasks') || line.includes('ProcessingJob') || line.includes('/jobs') || line.includes('processing_jobs')) {
    console.log(`${idx + 1}: ${line}`);
  }
});

