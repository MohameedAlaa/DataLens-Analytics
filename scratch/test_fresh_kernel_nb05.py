import sys
import json
import time
from pathlib import Path

def run_fresh_kernel_test():
    nb_path = Path("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb")
    print(f"=== TESTING FRESH KERNEL EXECUTION: {nb_path} ===")
    
    if not nb_path.exists():
        print(f"ERROR: Notebook file does not exist: {nb_path}")
        sys.exit(1)
        
    with open(nb_path, "r", encoding="utf-8") as f:
        nb_data = json.load(f)
        
    code_cells = [c for c in nb_data.get("cells", []) if c.get("cell_type") == "code"]
    print(f"Total cells: {len(nb_data.get('cells', []))}")
    print(f"Code cells to execute: {len(code_cells)}")
    
    # Global execution namespace
    from IPython.display import display
    exec_globals = {
        "__name__": "__main__",
        "__file__": str(nb_path),
        "display": display
    }
    
    # Pre-inject headless matplotlib configuration to prevent GUI blocking
    setup_code = """
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.show = lambda *args, **kwargs: None
"""
    exec(setup_code, exec_globals)
    
    total_start = time.time()
    for idx, cell in enumerate(code_cells, 1):
        cell_src = "".join(cell.get("source", []))
        cell_start = time.time()
        print(f"--> Executing Code Cell {idx}/{len(code_cells)} ...", end=" ", flush=True)
        try:
            exec(cell_src, exec_globals)
            cell_dur = time.time() - cell_start
            print(f"PASSED ({cell_dur:.2f}s)")
        except Exception as e:
            cell_dur = time.time() - cell_start
            print(f"FAILED ({cell_dur:.2f}s)")
            print(f"\n--- EXCEPTION IN CODE CELL {idx} ---")
            print(f"Exception Type: {type(e).__name__}")
            print(f"Exception Message: {e}")
            import traceback
            traceback.print_exc()
            sys.exit(1)
            
    total_dur = time.time() - total_start
    print(f"\n=== ALL {len(code_cells)} CODE CELLS EXECUTED SUCCESSFULLY ({total_dur:.2f}s) ===")
    
    # Verify critical state variables
    assert "oof_df" in exec_globals, "oof_df missing from namespace"
    assert len(exec_globals["oof_df"]) == 10425, f"Expected 10,425 OOF records, got {len(exec_globals['oof_df'])}"
    assert "source_position" in exec_globals["oof_df"].columns, "source_position column missing from oof_df"
    assert exec_globals["oof_df"]["source_position"].nunique() == 10425, "Duplicate source positions in oof_df"
    assert "pivot_perm" in exec_globals, "pivot_perm missing"
    assert "grouped_df" in exec_globals, "grouped_df missing"
    print("All namespace validations passed.")

if __name__ == "__main__":
    run_fresh_kernel_test()
