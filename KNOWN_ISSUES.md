# VISION – Known Issues

1. **Shell PATH refresh**: In an existing terminal opened before `winget install Python.Python.3.12`, `python` may still point to the Windows Store stub until a new PowerShell window is opened. Workaround: use `.\.venv\Scripts\python.exe` or `.\.venv\Scripts\uvicorn.exe` directly.
2. **Telegram & Gemini credentials not yet configured**: Both integrations are intentionally in safe disabled/fallback mode until `.env` is configured by the owner.
