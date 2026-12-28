with open("backend/tests/test_predictive_engine.py", "r", encoding="utf-8") as f:
    lines = f.readlines()

for i, l in enumerate(lines):
    if "calibrat" in l.lower() or "probabilit" in l.lower():
        print(f"L{i+1}: {l.strip()}")

with open("backend/services/ml/predictive_engine.py", "r", encoding="utf-8") as f:
    lines = f.readlines()

for i, l in enumerate(lines):
    if "calibrat" in l.lower() or "probabilit" in l.lower():
        print(f"PE L{i+1}: {l.strip()}")

