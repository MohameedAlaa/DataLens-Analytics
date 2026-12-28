import os

for root, dirs, files in os.walk("."):
    if ".git" in root or ".venv" in root or "node_modules" in root:
        continue
    for f in files:
        if f.endswith((".md", ".py", ".ipynb")):
            path = os.path.join(root, f)
            try:
                with open(path, "r", encoding="utf-8") as file:
                    txt = file.read()
                if "165" in txt and ("hourly" in txt or "timestamp" in txt or "gap" in txt or "absent" in txt or "missing" in txt):
                    print(f"Match in {path}")
                if "sensor outage" in txt.lower() or "maintenance gap" in txt.lower():
                    print(f"Match sensor outage in {path}")
            except Exception:
                pass

