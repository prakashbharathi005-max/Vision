# VISION – Personal Intelligence & Career Assistant (Core v0.1)

VISION is a private, local-first AI assistant for career preparation, government-exam tracking, tasks/reminders, and approval-gated automation, built with **FastAPI**, **SQLite**, **SQLAlchemy**, **Alembic**, **Bootstrap 5**, **python-telegram-bot**, and the **Gemini API SDK**.

---

## 1. Windows 11 Quick Start (PowerShell)

Open PowerShell in `c:\Users\praka\.gemini\antigravity\scratch\VISION`:

```powershell
# 1. Create environment file from template
Copy-Item .env.example .env

# 2. Apply database migrations (SQLite)
.\.venv\Scripts\alembic.exe upgrade head

# 3. Run automated tests
.\.venv\Scripts\pytest.exe

# 4. Start VISION locally (localhost-only)
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```

Then open your browser to: **http://127.0.0.1:8000**

> **Security Note:** VISION Core v0.1 binds strictly to `127.0.0.1:8000` (localhost-only). Do not expose it to your local network or the internet without adding authentication first.

---

## 2. How to Configure Telegram Bot (Optional)

VISION keeps the Telegram module safely disabled until both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_ID` are set in `.env`.

1. Open Telegram and search for **`@BotFather`**.
2. Send `/newbot`, choose a name (e.g., `VISION Personal Assistant`) and a username ending in `bot`.
3. Copy the **Bot Token** given by BotFather.
4. Search for **`@userinfobot`** on Telegram and send `/start` to get your numeric **User ID** (e.g., `123456789`).
5. Open `.env` and fill in:
   ```env
   TELEGRAM_BOT_TOKEN=your_bot_token_here
   TELEGRAM_ALLOWED_USER_ID=your_numeric_user_id_here
   ```
6. Restart VISION (`uvicorn`). Only your Telegram User ID will be allowed to talk to the bot.

---

## 3. How to Configure Gemini API Key (Optional, Free Tier Available)

Without a key, VISION runs in **Safe Fallback / Demo Mode** with zero API cost.

1. Visit **Google AI Studio**: https://aistudio.google.com/
2. Sign in and click **Get API key** -> **Create API key**.
3. Open `.env` and set:
   ```env
   GEMINI_API_KEY=your_gemini_api_key_here
   GEMINI_MODEL=gemini-2.5-flash
   ```
4. Restart VISION. Keep billing disabled in Google Cloud / AI Studio if you want to stay strictly on the free tier.

---

## 4. Backup & Troubleshooting

- **Database Location**: `data\vision.db` (ignored by Git via `.gitignore`).
- **Manual Backup (PowerShell)**:
  ```powershell
  Copy-Item .\data\vision.db ".\data\vision_backup_$(Get-Date -Format 'yyyyMMdd_HHmm').db"
  ```
- **If `python` command is not recognized**: Open a fresh PowerShell window after installing Python 3.12, or use `.\.venv\Scripts\python.exe` directly inside this project folder.

---

## 5. Standalone Background Scheduler (Stage 3.4)

Run the APScheduler worker independently of the web dashboard (`Asia/Kolkata` timezone):

```powershell
# Start standalone scheduler (uses single-instance lock in data\vision_scheduler.lock)
.\.venv\Scripts\python.exe -m app.scheduler.runner
```

- **Stop cleanly**: Press `Ctrl+C` in the PowerShell window.
- **Inspect logs**: View `logs\scheduler.log` (secrets/tokens are never logged).
- **Default Schedules (`Asia/Kolkata`)**:
  - `06:30` daily: Morning briefing
  - `07:00` daily: Official exam-source scan
  - `21:00` daily: Daily progress check
  - `Sunday 19:00`: Weekly review
  - Every `60s`: Due reminder & notification dispatcher
- **Run full test suite**: `.\.venv\Scripts\pytest.exe -v`
- **Laptop Sleep / Shutdown Limitation**: While running locally on Windows 11, scheduled jobs and Telegram alerts pause if your laptop sleeps or shuts down. True 24/7 phone delivery when your laptop is off will activate only after cloud deployment in a later phase.
