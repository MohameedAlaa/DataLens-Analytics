import json
from pathlib import Path

nb_path = Path("notebooks/ml/DL-GAP-07/01_Bike_Sharing_Data_Understanding.ipynb")
with open(nb_path, "r", encoding="utf-8") as f:
    nb = json.load(f)

# Find cell 21 or search for the assertion in code cells
found = False
for i, cell in enumerate(nb["cells"]):
    if cell["cell_type"] == "code":
        source_text = "".join(cell["source"])
        if 'train_window["timestamp"].max() <=' in source_text:
            print(f"Found assertion in cell {i}")
            # Replace in source lines
            new_source = []
            for line in cell["source"]:
                if 'assert train_window["timestamp"].max() <=' in line:
                    new_source.append('assert train_window["timestamp"].max() < test_window["timestamp"].min(), (\n')
                elif '"Temporal integrity violation: training timestamps overlap with test window!"' in line:
                    new_source.append('    "Temporal integrity violation: training must strictly precede the test window!"\n')
                else:
                    new_source.append(line)
            cell["source"] = new_source
            found = True
            break

if not found:
    raise RuntimeError("Assertion line not found in notebook!")

with open(nb_path, "w", encoding="utf-8") as f:
    json.dump(nb, f, indent=1)

print("Updated assertion to strict '<' in notebook.")

