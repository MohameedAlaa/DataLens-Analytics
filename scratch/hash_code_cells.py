import json
import hashlib

with open("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb", "r", encoding="utf-8") as f:
    nb = json.load(f)

code_hashes = {}
for idx, cell in enumerate(nb["cells"]):
    if cell["cell_type"] == "code":
        source_str = "".join(cell["source"])
        outputs_str = json.dumps(cell.get("outputs", []), sort_keys=True)
        exec_count = cell.get("execution_count")
        
        h_source = hashlib.sha256(source_str.encode("utf-8")).hexdigest()
        h_outputs = hashlib.sha256(outputs_str.encode("utf-8")).hexdigest()
        
        code_hashes[idx] = {
            "execution_count": exec_count,
            "source_hash": h_source,
            "outputs_hash": h_outputs,
            "num_outputs": len(cell.get("outputs", []))
        }

with open("scratch/nb05_code_hashes_baseline.json", "w", encoding="utf-8") as f:
    json.dump(code_hashes, f, indent=2)

print("Saved baseline code cell hashes:")
for idx, data in code_hashes.items():
    print(f"Cell {idx:2d}: exec_count={data['execution_count']} num_outputs={data['num_outputs']} src={data['source_hash'][:8]} out={data['outputs_hash'][:8]}")

