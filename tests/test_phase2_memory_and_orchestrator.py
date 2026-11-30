"""Phase 2 tests: AI abstraction, memory separation, cross-channel sync, clarifications, and languages."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig

from app.config import get_settings
from app.integrations.ai.gemini_provider import GeminiProvider
from app.models.core import ClarificationStatus, PendingClarification


def test_conversation_separate_from_long_term_memory(client):
    test_client, _ = client
    chat = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "What is my daily study plan?", "channel": "dashboard"},
    )
    assert chat.status_code == 200

    convs = test_client.get("/api/v1/conversations").json()
    assert len(convs) == 2  # user + assistant

    memories = test_client.get("/api/v1/memory").json()
    assert len(memories) == 0  # must NOT auto-store chat turns as permanent memory


def test_memory_crud_pin_search_clear_export_and_audit(client):
    test_client, _ = client

    # Create 2 facts
    m1 = test_client.post(
        "/api/v1/memory",
        json={
            "agent_name": "job_intelligence",
            "memory_key": "target_domain",
            "memory_value": "VLSI Design & Embedded Systems",
            "category": "career",
            "is_pinned": False,
            "source_channel": "dashboard",
        },
    )
    assert m1.status_code == 201
    m1_id = m1.json()["id"]

    m2 = test_client.post(
        "/api/v1/memory",
        json={
            "agent_name": "exam_mentor",
            "memory_key": "weak_subject",
            "memory_value": "Control Systems",
            "category": "exam",
            "is_pinned": True,
            "source_channel": "telegram",
        },
    )
    assert m2.status_code == 201

    # Search & pinned filter
    search_res = test_client.get("/api/v1/memory?search=VLSI").json()
    assert len(search_res) == 1
    assert search_res[0]["id"] == m1_id

    pinned_res = test_client.get("/api/v1/memory?pinned_only=true").json()
    assert len(pinned_res) == 1
    assert pinned_res[0]["memory_key"] == "weak_subject"

    # Edit & pin m1
    upd = test_client.put(
        f"/api/v1/memory/{m1_id}",
        json={"memory_value": "RTL & VLSI Verification", "is_pinned": True},
    )
    assert upd.status_code == 200
    assert upd.json()["is_pinned"] is True
    assert upd.json()["memory_value"] == "RTL & VLSI Verification"

    # Add conversation turn, then test export
    test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "Show my pending tasks", "channel": "dashboard"},
    )
    exported = test_client.get("/api/v1/memory/export")
    assert exported.status_code == 200
    exp_data = exported.json()
    assert "profile" in exp_data
    assert len(exp_data["memories"]) == 2
    assert len(exp_data["conversations"]) == 2

    # Clear conversation history independently (memories must remain!)
    clr_conv = test_client.delete("/api/v1/conversations")
    assert clr_conv.status_code == 200
    assert clr_conv.json()["deleted_messages"] == 2
    assert len(test_client.get("/api/v1/memory").json()) == 2

    # Delete one memory, then clear all memories
    assert test_client.delete(f"/api/v1/memory/{m1_id}").status_code == 204
    assert len(test_client.get("/api/v1/memory").json()) == 1

    clr_mem = test_client.delete("/api/v1/memory")
    assert clr_mem.status_code == 200
    assert clr_mem.json()["deleted_memories"] == 1

    # Verify audit logs recorded sensitive memory/export actions
    logs = test_client.get("/api/v1/audit-logs?limit=20").json()
    actions = {entry["action"] for entry in logs}
    assert "data.exported" in actions
    assert "conversation_history.cleared" in actions
    assert "memory.cleared_all" in actions


def test_cross_channel_telegram_dashboard_sync_and_clarification(client):
    test_client, SessionLocal = client

    # 1. User sends ambiguous reminder request from Dashboard
    r1 = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "Remind me tomorrow evening to revise Digital Logic", "channel": "dashboard"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["requires_clarification"] is True
    assert d1["mode"] == "clarification_needed"
    clar_id = d1["clarification_id"]
    assert clar_id is not None

    # 2. User answers the clarification from Telegram!
    r2 = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "2026-12-02 18:30", "channel": "telegram"},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["requires_clarification"] is False
    assert d2["mode"] == "clarification_resolved"
    assert d2["clarification_id"] == clar_id

    # Verify structured clarification record in DB
    clars = test_client.get("/api/v1/clarifications").json()
    assert len(clars) == 1
    assert clars[0]["status"] == "RESOLVED"
    assert clars[0]["source_channel"] == "dashboard"
    assert clars[0]["resolved_channel"] == "telegram"
    assert clars[0]["resolved_answer"] == "2026-12-02 18:30"

    # Verify Telegram & Dashboard turns are both visible in shared conversation history
    convs = test_client.get("/api/v1/conversations").json()
    channels = {c["channel"] for c in convs}
    assert "dashboard" in channels
    assert "telegram" in channels

    # 3. Verify expired clarification does not block future messages
    with SessionLocal() as db:
        db.add(
            PendingClarification(
                original_request="Remind me later",
                intent="secretary",
                missing_fields_json='["exact_date_or_time"]',
                question_asked="When?",
                source_channel="dashboard",
                status=ClarificationStatus.PENDING.value,
                expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
            )
        )
        db.commit()

    r3 = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "What is my primary exam?", "channel": "telegram"},
    )
    assert r3.status_code == 200
    assert r3.json()["mode"] == "fallback"


def test_tamil_english_and_tanglish_detection(client):
    test_client, _ = client

    en = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "What is my exam study plan?", "channel": "dashboard"},
    ).json()
    assert en["language"] == "en"

    tanglish = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "Naan TNPSC exam eppadi padikanum?", "channel": "telegram"},
    ).json()
    assert tanglish["language"] == "tanglish"
    assert "Tanglish mode" in tanglish["reply"]

    tamil = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "TNPSC தேர்வுக்கு எப்படி படிக்கலாம்?", "channel": "dashboard"},
    ).json()
    assert tamil["language"] == "ta"
    assert "தமிழ் mode" in tamil["reply"]


def test_mocked_gemini_provider_and_safety_instructions(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key-do-not-use")
    get_settings.cache_clear()

    captured = {}

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            captured["model"] = model
            captured["contents"] = contents
            captured["system_instruction"] = getattr(config, "system_instruction", "")
            return SimpleNamespace(text="Mocked Gemini response")

    class FakeClient:
        def __init__(self, api_key):
            captured["api_key"] = api_key
            self.models = FakeModels()

    import google.genai as genai_mod

    monkeypatch.setattr(genai_mod, "Client", FakeClient)

    provider = GeminiProvider()
    res = provider.generate_reply(
        prompt="Hello",
        system_instruction="Never bypass the Approval Gate.",
    )
    get_settings.cache_clear()

    assert res.mode == "gemini"
    assert res.provider == "gemini"
    assert res.text == "Mocked Gemini response"
    assert "Approval Gate" in captured["system_instruction"]


def test_alembic_reversible_migration(tmp_path: Path):
    db_path = tmp_path / "migration_test.db"
    cfg = AlembicConfig("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")

    alembic_command.upgrade(cfg, "head")
    alembic_command.downgrade(cfg, "24a89e7894e0")
    alembic_command.upgrade(cfg, "head")
