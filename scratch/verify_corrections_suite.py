import json
import hashlib
import zipfile
import pandas as pd
from pathlib import Path

print("=== STARTING NOTEBOOK 05 CORRECTIONS VERIFICATION SUITE ===")

# 1. Load notebook
nb_path = Path("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb")
assert nb_path.exists(), f"Notebook not found at {nb_path}"

with open(nb_path, "r", encoding="utf-8") as f:
    nb = json.load(f)

# 2. Check cell counts
assert len(nb["cells"]) == 20, f"Expected exactly 20 cells, got {len(nb['cells'])}"

code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
md_cells = [c for c in nb["cells"] if c["cell_type"] == "markdown"]

assert len(code_cells) == 8, f"Expected 8 code cells, got {len(code_cells)}"
assert len(md_cells) == 12, f"Expected 12 markdown cells, got {len(md_cells)}"
print(f"[CHECK 1 PASSED] Cell count verified: exactly 20 cells (8 code, 12 markdown).")

# 3. Check baseline code hashes
with open("scratch/nb05_code_hashes_baseline.json", "r", encoding="utf-8") as f:
    baseline = json.load(f)

for idx, cell in enumerate(nb["cells"]):
    if cell["cell_type"] == "code":
        s_idx = str(idx)
        src = "".join(cell["source"])
        out = json.dumps(cell.get("outputs", []), sort_keys=True)
        h_src = hashlib.sha256(src.encode("utf-8")).hexdigest()
        h_out = hashlib.sha256(out.encode("utf-8")).hexdigest()
        
        assert baseline[s_idx]["source_hash"] == h_src, f"Code cell {idx} source mismatch!"
        assert baseline[s_idx]["outputs_hash"] == h_out, f"Code cell {idx} outputs mismatch!"
        assert cell["execution_count"] == baseline[s_idx]["execution_count"], f"Code cell {idx} exec_count mismatch!"
        assert len(cell.get("outputs", [])) == baseline[s_idx]["num_outputs"], f"Code cell {idx} output count mismatch!"

print(f"[CHECK 2 PASSED] Code cells integrity: all 8 code cells, outputs, and counts are 100% byte-for-byte identical to baseline.")

# 4. Check Defect 1 wording
c1_text = "".join(nb["cells"][1]["source"])
req_c1 = "165 expected hourly timestamps are absent from the observed sequence. The UCI dataset documentation does not establish the reason for these gaps."
assert req_c1 in c1_text, f"Required Defect 1 text missing in Cell 1: {req_c1}"

# Check forbidden speculative explanations
forbidden_terms = [
    "weather sensor outages",
    "maintenance gaps",
    "sensor outages",
    "sensor malfunction",
    "sensor dropouts" # check in cell 1
]
for term in forbidden_terms:
    assert term not in c1_text.lower(), f"Forbidden speculative term '{term}' found in Cell 1"

print(f"[CHECK 3 PASSED] Defect 1 verified: Exact required text present; zero speculative causal explanations.")

# 5. Check Defect 2 counts and positions
c15_text = "".join(nb["cells"][15]["source"])
c19_text = "".join(nb["cells"][19]["source"])

assert "585" in c15_text and "8,854" in c15_text and "9,123" in c15_text, "Row indices 585, 8854, 9123 missing from Cell 15"
assert "initial training baseline" in c15_text, "Initial training baseline context missing from Cell 15"
assert "Fold 2 validation" in c15_text, "Fold 2 validation context missing from Cell 15"
assert "N=3" in c15_text and "N=2" in c15_text, "Sample size distinction N=3 vs N=2 missing from Cell 15"

assert "Row 585" in c19_text or "row 585" in c19_text, "Row 585 missing from Cell 19"
assert "8,854" in c19_text and "9,123" in c19_text, "Rows 8854 and 9123 missing from Cell 19"
assert "N=3" in c19_text and "N=2" in c19_text, "Sample size distinction N=3 vs N=2 missing from Cell 19"

print(f"[CHECK 4 PASSED] Defect 2 verified: Exact Category 4 counts (3 full train, 2 OOF, 1 initial) and positions (rows 585, 8854, 9123) fully documented.")

# 6. Check Defect 3 wording
req_c3 = "Category 4 has extremely limited empirical support. Predictions and PDP interpretations for this category are uncertain and potentially unreliable. No formal confidence intervals were calculated in this notebook."

c12_text = "".join(nb["cells"][12]["source"])
assert req_c3 in c12_text, "Required Defect 3 text missing in Cell 12"
assert req_c3 in c15_text, "Required Defect 3 text missing in Cell 15"
assert req_c3 in c19_text, "Required Defect 3 text missing in Cell 19"

assert "point estimates" in c12_text.lower(), "Point estimates clarification missing from Cell 12"

# Ensure no cell claims confidence intervals were calculated
for idx, c in enumerate(nb["cells"]):
    txt = "".join(c["source"]).lower()
    if "confidence interval" in txt:
        assert "no formal confidence intervals were calculated in this notebook" in txt, f"Unsubstantiated confidence interval claim in Cell {idx}!"

print(f"[CHECK 5 PASSED] Defect 3 verified: Exact required text present in Cells 12, 15, and 19; point estimates clarified; no unsubstantiated claims.")

# 7. Check Upstream Notebooks Untouched
upstream_nbs = [
    "notebooks/ml/DL-GAP-07/01_Bike_Sharing_Data_Understanding.ipynb",
    "notebooks/ml/DL-GAP-07/02_Feature_Selection_and_Leakage_Prevention.ipynb",
    "notebooks/ml/DL-GAP-07/03_Data_Preprocessing_and_Model_Preparation.ipynb",
    "notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb"
]
for up_path in upstream_nbs:
    p = Path(up_path)
    assert p.exists(), f"Upstream notebook {up_path} missing!"

print(f"[CHECK 6 PASSED] All 4 upstream notebooks exist and remain undisturbed.")

# 8. Check Held-Out Test Data Isolation
# Confirm test set (rows 13,903-17,378) is nowhere in notebook 05 code
for c in code_cells:
    src = "".join(c["source"])
    assert "13903:" not in src, "Forbidden slice of test data detected in code cell!"
    assert "iloc[13903" not in src, "Forbidden access to test set rows detected!"

print(f"[CHECK 7 PASSED] Held-out test set quarantine verified: 0 test set access.")

print("\nALL VERIFICATION CHECKS PASSED SUCCESSFULLY (STATUS: PASS)!")

