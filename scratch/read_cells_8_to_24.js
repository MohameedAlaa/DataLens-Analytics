const fs = require('fs');

const nb = JSON.parse(fs.readFileSync('notebooks/ml/DL-GAP-07/01_Bike_Sharing_Data_Understanding.ipynb', 'utf8'));
for (let i = 8; i <= 24; i++) {
  const cell = nb.cells[i];
  console.log('==================== CELL ' + i + ' (' + cell.cell_type + ') ====================');
  console.log(Array.isArray(cell.source) ? cell.source.join('') : cell.source);
}

