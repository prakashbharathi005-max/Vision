# VISION – Task Board

## Phase 1: Core v0.1 (Completed)
- [x] Install and verify Python 3.12 (`3.12.10`)
- [x] Create multi-AI documentation files
- [x] Initialize `.gitignore`, `.env.example`, `requirements.txt`, `pytest.ini`
- [x] Create FastAPI config, database, and SQLAlchemy models
- [x] Configure Alembic migrations and apply initial migration
- [x] Implement REST API routes (`/api/v1/*`)
- [x] Implement configurable AI provider layer (Gemini SDK + safe fallback/demo mode)
- [x] Implement Telegram bot module (safe disabled state + User ID restriction)
- [x] Build responsive dark-mode Bootstrap 5 Web Dashboard
- [x] Write `README.md` with Windows 11 PowerShell, BotFather, and Gemini setup instructions
- [x] Run `pytest` automated tests (5/5 passed)
- [x] Create Phase 1 Git checkpoint

## Next Phase
- [x] Phase 1.1: Context-aware local fallback for eligibility/study/tasks + 3 new tests (`6761af9`)
- [~] Phase 2: AI Foundation & Orchestrator (AI abstraction, Persistent Conversation History, Long-Term Agent Memory, Structured Clarifications, Tamil/English/Tanglish, Memory Controls & Export)

## Planned Cloud Deployment Track (Blocked until Owner Approval & Core Phases)
- [ ] Design & approve portable 24/7 cloud architecture (no paid services without approval)
- [ ] Add Dashboard Authentication + HTTPS readiness + Cloud Secret Manager support
- [ ] Add Notification Reliability Engine (recurring, snooze, retry, deduplication, history, optional voice/audio)
- [ ] Add PostgreSQL support & SQLite-to-PostgreSQL migration test alongside local SQLite dev
- [ ] Containerize (Dockerfile) for provider-neutral deployment & health monitoring

