import sys

with open('scratch/build_notebook_04.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

print(f"Total lines in build_notebook_04.py: {len(lines)}")
# Print lines around cell 24-26
for idx, line in enumerate(lines):
    if "Cell 24" in line or "Cell 25" in line or "Cell 26" in line or "Non-negative" in line:
        print(f"Line {idx}: {line.strip()}")

