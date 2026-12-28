import json

nb_path = r"notebooks/ml/DL-GAP-07/01_Bike_Sharing_Data_Understanding.ipynb"
with open(nb_path, "r", encoding="utf-8") as f:
    nb = json.load(f)

print(f"Total cells: {len(nb['cells'])}")
for i, cell in enumerate(nb['cells']):
    ctype = cell['cell_type']
    source = "".join(cell.get('source', []))
    exec_count = cell.get('execution_count')
    outputs = cell.get('outputs', [])
    print(f"\n==================== CELL {i} ({ctype}, exec_count: {exec_count}) ====================")
    print(source)
    if outputs:
        print(f"--- Outputs ({len(outputs)}) ---")
        for out in outputs:
            output_type = out.get('output_type')
            if output_type == 'stream':
                print(f"[stream {out.get('name')}]: {''.join(out.get('text', []))[:200]}")
            elif output_type in ('execute_result', 'display_data'):
                data = out.get('data', {})
                keys = list(data.keys())
                print(f"[{output_type}]: mime types {keys}")
                if 'text/plain' in data:
                    print(f"  text/plain: {''.join(data['text/plain'])[:200]}")
            elif output_type == 'error':
                print(f"[error]: {out.get('ename')}: {out.get('evalue')}")

