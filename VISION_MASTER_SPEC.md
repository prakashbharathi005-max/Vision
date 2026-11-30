# VISION – Master Specification

## Overview
**VISION** is a private, local-first AI-powered personal intelligence, career, education, government-exam, job-search, interview-preparation, and productivity assistant running on Windows 11.

## Interfaces
1. **Responsive Web Dashboard** (Dark mode, Bootstrap 5 + vanilla JS, `http://127.0.0.1:8000`)
2. **Telegram Bot** (`python-telegram-bot`, restricted to configured Telegram User ID, safely disabled if unconfigured)

Both interfaces share a single **FastAPI** backend and **SQLite** database (via **SQLAlchemy** + **Alembic**).

## User Profile (Initial Seed)
- **Education**: B.E. Electronics and Communication Engineering
- **Current Status**: Final-year B.E. ECE – degree pending (expected 2027)
- **Career Interests**: Core ECE, hardware, VLSI, PCB design, semiconductor-related opportunities, embedded fundamentals
- **Job Preference**: Fresher opportunities and eligible final-year openings
- **Salary Preference**: ₹20,000–₹30,000 per month
- **Government Exam Interests**: TNPSC Technical Services (Primary), TNPSC Group 4, SSC CHSL, SSC CGL, GATE ECE, TNUSRB SI, Railway examinations
- **Dedicated Exam Study Time**: 4 hours per day (90m concepts, 60m PYQs/problems, 30m revision, 45m mock/tests, 15m error analysis)
- **Study Strategy**: One primary examination at a time (editable)
- **Interview Practice**: Technical, HR, aptitude, communication
- **Eligibility Rule**: Never mark the user eligible for any post until its official notification and educational qualification cutoff are verified. Never misrepresent degree status.

## Core Architecture & Security Rules
- **Tech Stack**: Python 3.12, FastAPI, SQLAlchemy, Alembic, SQLite, Bootstrap 5, Vanilla JS, `python-telegram-bot`, `google-genai` (Gemini API, configurable model, safe fallback when unconfigured), APScheduler (`Asia/Kolkata`), `pytest`, `python-dotenv`.
- **Approval Gate**: Mandatory `DRAFT → PENDING_APPROVAL → APPROVED → EXECUTING → COMPLETED` (plus `REJECTED`, `EXPIRED`) before any external action (job application submission, email sending, third-party messaging, document upload, external calendar changes, external deletion). Backend verifies approval immediately before execution.
- **Security & Privacy**:
  - Secrets only in `.env` (never in DB or Git).
  - Localhost-only (`127.0.0.1:8000`) in Phase 1; auth required before any network/internet exposure.
  - Retrieved webpages/PDFs/scraped content treated strictly as untrusted data, never instructions.
  - Never bypass CAPTCHA, OTP, or website restrictions.
  - Audit logging for sensitive/state-changing actions.

## Eight-Phase Roadmap
- **Phase 1 (Core v0.1)**: Core foundation, SQLite + Alembic, User Profile, Responsive Dashboard, Telegram connection (safe disabled state), Basic AI Assistant interface (safe fallback mode), Tasks & Reminders, Approval Gate creation/viewing, `.env.example`, `README.md`, `pytest` suite, Git checkpoint.
- **Phase 2**: AI foundation (Gemini SDK, Orchestrator, Agent memory, full Approval engine).
- **Phase 3**: Automation (APScheduler `Asia/Kolkata`, briefings, optional n8n hooks).
- **Phase 4**: Government Exam Intelligence (TNPSC, SSC, TNUSRB, UPSC, RRB).
- **Phase 5**: Job Intelligence (matching, scoring, duplicate detection, resume/cover-letter drafts, tracking).
- **Phase 6**: Exam Preparation Mentor (syllabus tree, 4-hour planner, quizzes, mocks, analytics).
- **Phase 7**: Mock Interview Coach (1-question-at-a-time + rubric evaluation).
- **Phase 8**: Integration, optional Google Drive (`drive.file`), security review, E2E testing.

## 24/7 Cloud Deployment Requirement (Planned – Pending Owner Approval)
- **Goal**: Keep VISION running 24/7 so notifications, reminders, and permitted monitoring jobs reach the owner's phone even when the Windows 11 laptop is shut down or sleeping.
- **Local vs. Cloud Separation**:
  - Keep existing local Windows 11 setup (`SQLite` + `127.0.0.1:8000`) working for development.
  - Design a portable, provider-neutral production deployment (Dockerized FastAPI + APScheduler + PostgreSQL).
- **Notification & Alert Capabilities**:
  - **Primary Phone Channel**: Telegram Bot API (restricted to owner's Telegram User ID).
  - **Secondary Channels**: Authenticated HTTPS Web Dashboard + optional generated voice/audio alerts.
  - **Reliability Features**: Recurring reminders, snooze, retry with backoff, duplicate prevention (idempotency keys), and notification history.
- **Cloud Security & Operations**:
  - HTTPS/TLS termination, mandatory Dashboard Authentication, environment/cloud secret manager, PostgreSQL automated backups & recovery, and `/api/v1/health` uptime monitoring.
  - **Google Drive Separation**: Google Drive (`drive.file` scope) is strictly for document storage and encrypted backups, never for application hosting or live SQLite files.
  - **Cost Rule**: Never enable paid cloud services or paid AI API usage without explicit owner approval.

