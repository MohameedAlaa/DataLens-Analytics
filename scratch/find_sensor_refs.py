import glob

search_terms = ["sensor", "outage", "maintenance", "165"]

for fpath in glob.glob("notebooks/ml/DL-GAP-07/*.ipynb") + glob.glob("scratch/*.py"):
    try:
        with open(fpath, "r", encoding="utf-8") as f:
            content = f.read()
        for term in search_terms:
            if term.lower() in content.lower():
                print(f"Match '{term}' in {fpath}")
    except Exception as e:
        pass

