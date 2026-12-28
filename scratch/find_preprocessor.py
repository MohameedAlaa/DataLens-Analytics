import sys
sys.stdout.reconfigure(encoding='utf-8')

for enc in ['utf-16', 'utf-8', 'cp1252']:
    try:
        with open('scratch/nb03_dump.txt', 'r', encoding=enc) as f:
            text = f.read()
        print(f"Read successfully with {enc}, length={len(text)}")
        break
    except Exception as e:
        continue

cells = text.split("==================== Cell ")
for c in cells:
    if "build_preprocessor" in c:
        print(f"=== Cell {c[:40]} ===")
        print(c)
