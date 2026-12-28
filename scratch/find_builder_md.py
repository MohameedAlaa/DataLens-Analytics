with open("scratch/build_notebook_05.py", "r", encoding="utf-8") as f:
    text = f.read()

terms = ["Environment Verification", "Partial Dependence Analysis", "Key Findings from Partial Dependence", "Structured Explainability Conclusions"]
for term in terms:
    pos = text.find(term)
    print(f"Term '{term}' at pos {pos}")

