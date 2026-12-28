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
    
    # Strip any extra trailing lines at EOF
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip(" \t") for line in normalized.splitlines()]
    # Remove empty lines at the very end
    while lines and lines[-1] == "":
        lines.pop()
    cleaned = "\n".join(lines) + "\n"
    
    with open(file_path, "wb") as f:
        f.write(cleaned.encode("utf-8"))
    print(f"Cleaned EOF: {file_rel}")
