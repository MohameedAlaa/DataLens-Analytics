import os

for root, _, files in os.walk("backend"):
    if ".venv" in root or "__pycache__" in root:
        continue
    for f in files:
        if f.endswith((".py", ".txt", ".md")):
            p = os.path.join(root, f)
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as file:
                    txt = file.read()
                if "calibrated" in txt.lower():
                    print(f"Match in {p}")
                    for idx, line in enumerate(txt.split("\n")):
                        if "calibrated" in line.lower():
                            print(f"  Line {idx+1}: {line.strip()}")
            except Exception as e:
                pass
