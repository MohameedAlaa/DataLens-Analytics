with open("scratch/build_notebook_05.py", "r", encoding="utf-8") as f:
    text = f.read()

for name, pos in [("Cell 1", 22090), ("Cell 12", 58575), ("Cell 15", 66229), ("Cell 19", 78400)]:
    print(f"=== {name} ===")
    snippet = text[max(0, pos-50):pos+600]
    print(snippet)

