with open("scratch/build_notebook_05.py", "r", encoding="utf-8") as f:
    lines = f.readlines()

print(f"Total lines in build_notebook_05.py: {len(lines)}")
for idx, line in enumerate(lines[:50]):
    print(f"{idx+1:3d}: {line.rstrip()}")

