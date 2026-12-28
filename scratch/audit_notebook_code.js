const fs = require('fs');

const nb = JSON.parse(fs.readFileSync('notebooks/ml/DL-GAP-07/01_Bike_Sharing_Data_Understanding.ipynb', 'utf8'));
nb.cells.forEach((cell, i) => {
  if (cell.cell_type === 'code') {
    console.log(`\n==================== CODE CELL ${i} (exec: ${cell.execution_count}) ====================`);
    const src = Array.isArray(cell.source) ? cell.source.join('') : cell.source;
    console.log(src);
  }
});

