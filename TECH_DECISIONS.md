# VISION – Technical Decisions

| ID | Date | Decision | Rationale | Status |
|---|---|---|---|---|
| TD-001 | 2026-12-01 | Python 3.12 via `winget` | Clean, modern Windows 11 install; avoids Windows Store stub issues | In Progress |
| TD-002 | 2026-12-01 | FastAPI + SQLite + SQLAlchemy + Alembic | Lightweight for 8 GB RAM, single shared backend, schema migrations | Approved |
| TD-003 | 2026-12-01 | Bootstrap 5 dark theme + Vanilla JS | Zero heavy frontend build step, fast on 8 GB RAM | Approved |
| TD-004 | 2026-12-01 | Localhost-only (`127.0.0.1:8000`) for Phase 1 | Safe local development; authentication required before any network/internet exposure | Approved |
| TD-005 | 2026-12-01 | Telegram Bot safely disabled if credentials missing | Prevents startup crashes; enforces User ID allowlist when enabled | Approved |
| TD-006 | 2026-12-01 | Configurable AI Provider with safe fallback/demo mode | Prevents crashes/charges without API key; uses free-tier-eligible Gemini model when configured | Approved |
| TD-007 | 2026-12-01 | Initial Primary Exam: `TNPSC Technical Services`; Status: `Final-year B.E. ECE – degree pending (expected 2027)` | Matches owner preference and strict eligibility verification rule | Approved |
| TD-008 | 2026-12-01 | Default Timezone: `Asia/Kolkata` | Matches owner location and schedule requirements | Approved |
