import os

FILES_TO_CLEAN = [
    r"backend/security.py",
    r"frontend/src/utils/apiClient.js",
    r"frontend/src/context/DataContext.jsx",
    r"frontend/src/hooks/useChat.js",
    r"frontend/src/hooks/useDataset.js",
    r"frontend/src/components/Upload/WorkspaceHero.jsx",
    r"frontend/src/components/Chatbot/Chatbot.jsx",
    r"frontend/src/components/Insights/AIInsightsSection.jsx",
    r"frontend/src/components/Common/ErrorRecoveryCard.jsx",
    r"backend/tests/test_error_recovery_contracts.py",
    r"frontend/src/components/Common/ErrorRecoveryCard.test.js",
    r"frontend/e2e/error_recovery_cards.test.js",
]

for file_rel in FILES_TO_CLEAN:
    file_path = os.path.normpath(file_rel)
    if not os.path.exists(file_path):
        continue
    with open(file_path, "rb") as f:
        content = f.read().decode("utf-8")
    
    # Strip trailing whitespace on each line, keep newline character
    lines = content.splitlines(keepends=True)
    cleaned_lines = []
    for line in lines:
        ending = ""
        if line.endswith("\r\n"):
            ending = "\r\n"
            stripped = line[:-2].rstrip(" \t")
        elif line.endswith("\n"):
            ending = "\n"
            stripped = line[:-1].rstrip(" \t")
        else:
            stripped = line.rstrip(" \t")
        cleaned_lines.append(stripped + ending)
    
    cleaned_content = "".join(cleaned_lines)
    with open(file_path, "wb") as f:
        f.write(cleaned_content.encode("utf-8"))
    print(f"Cleaned {file_rel}")

