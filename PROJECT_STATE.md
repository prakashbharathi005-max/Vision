# VISION – Project State

- **Project Name**: VISION (Personal Intelligence & Career Assistant)
- **Current Version**: `0.2.0-alpha` (Phase 2 Complete & Tested)
- **Current Phase**: Phase 2 – AI Foundation, Orchestrator & Memory (Completed & Tested)
- **Workspace Path**: `c:\Users\praka\.gemini\antigravity\scratch\VISION`
- **Last Updated**: 2026-12-01

## Completed in Phase 2
- **AI Provider Abstraction**: `BaseAIProvider`, `GeminiProvider` (`google-genai`), `LocalFallbackProvider`, and `AIProvider` facade with active provider/model status badge.
- **Persistent Conversation History vs. Long-Term Memory**: Separate `conversation_messages` and enhanced `agent_memory` tables via reversible Alembic migration `d53ed182587c`.
- **User-Controlled Memory & History**: Search, pin/unpin, edit, delete individual facts, clear conversation history independently, clear long-term memory independently, JSON export (`/api/v1/memory/export`), and audit logging.
- **Cross-Channel Context**: Shared conversation history and memory between Web Dashboard and Telegram Bot.
- **Structured Pending Clarifications**: `pending_clarifications` table preventing ambiguous date/time guessing, resolvable from either channel.
- **Tamil, English & Tanglish Support**: Lightweight `detect_language` routing.
- **Pytest Suite**: 14/14 tests passing (8 Phase 1 + 6 Phase 2).
