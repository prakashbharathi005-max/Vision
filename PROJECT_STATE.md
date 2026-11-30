# VISION – Project State

- **Project Name**: VISION (Personal Intelligence & Career Assistant)
- **Current Version**: `0.1.0-alpha` (Phase 1 Complete)
- **Current Phase**: Phase 1 – Core Foundation (Completed & Tested; Phase 1 chat fallback fix & Cloud Architecture pending owner approval)
- **Workspace Path**: `c:\Users\praka\.gemini\antigravity\scratch\VISION`
- **Last Updated**: 2026-12-01

## New Owner Requirement Recorded
- **24/7 Cloud-Based Personal AI Assistant**: VISION must deliver notifications (via Telegram Bot API, dashboard, and optional audio alerts) even when the owner's Windows 11 laptop is shut down or sleeping, while keeping local Windows development intact and avoiding vendor lock-in or unapproved paid services.


## Completed in Phase 1 (Core v0.1)
- Python 3.12.10 installed and `.venv` configured.
- FastAPI backend (`app/main.py`, `app/routes/api.py`) bound to `127.0.0.1:8000`.
- SQLite database + SQLAlchemy ORM (`app/models/core.py`) + Alembic initial migration (`alembic/versions/24a89e7894e0_initial_core_v0_1.py`).
- Editable User Profile seeded with `TNPSC Technical Services` as initial primary exam and `Final-year B.E. ECE – degree pending (expected 2027)`.
- Responsive dark-mode Bootstrap 5 Web Dashboard (`app/templates/index.html`, `app/static/js/dashboard.js`, `app/static/css/dashboard.css`).
- Basic Orchestrator & configurable AI Provider (`app/agents/orchestrator.py`, `app/integrations/ai/provider.py`) with safe fallback mode.
- Telegram Bot module (`app/integrations/telegram/bot.py`) safely disabled when credentials are absent, with strict User ID allowlist.
- Approval Gate service (`app/services/approval_service.py`) enforcing `DRAFT -> PENDING_APPROVAL -> APPROVED -> EXECUTING -> COMPLETED` (plus `REJECTED`/`EXPIRED`).
- `pytest` suite: 5/5 tests passing.
