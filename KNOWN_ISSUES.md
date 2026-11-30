# VISION – Known Issues

1. **Shell PATH refresh**: In an existing terminal opened before `winget install Python.Python.3.12`, `python` may still point to the Windows Store stub until a new PowerShell window is opened. Workaround: use `.\.venv\Scripts\python.exe` or `.\.venv\Scripts\uvicorn.exe` directly.
2. **Telegram & Gemini credentials not yet configured**: Both integrations remain in safe disabled/fallback mode until `.env` is configured by the owner.
3. **Open-ended AI reasoning unavailable in local fallback mode**: Without `GEMINI_API_KEY`, VISION uses a rule-based, profile-aware local fallback (`local-safe-fallback`). It handles structured queries (eligibility verification checklist, primary exam study plan, live task/reminder counts, approval gate status) and explicitly states its limitation on open-ended questions instead of inventing AI answers.
