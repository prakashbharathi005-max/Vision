"""Stage A.4 tests: Conversational Memory & Fallback Intelligence."""

from app.agents.orchestrator import VisionOrchestrator
from app.models.core import AgentMemory
from app.services.memory_service import list_conversation_messages, list_memories


def test_exact_reproduction_study_time_and_update(client):
    """A & B: Exact reproduction + updating preference replaces existing record without duplicates."""
    test_client, SessionLocal = client

    # A. Exact reproduction
    r1 = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "My preferred study time is 6 PM to 10 PM.", "channel": "dashboard"},
    )
    assert r1.status_code == 200
    assert r1.json()["intent"] == "memory_capture"
    assert "6 PM to 10 PM" in r1.json()["reply"]

    r2 = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "What study time did I tell you?", "channel": "dashboard"},
    )
    assert r2.status_code == 200
    assert r2.json()["intent"] == "memory_recall"
    assert "6 PM to 10 PM" in r2.json()["reply"]

    # B. Update study time -> 7 PM to 11 PM (one record, no duplicates)
    r3 = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "My preferred study time is 7 PM to 11 PM.", "channel": "dashboard"},
    )
    assert r3.status_code == 200
    assert "7 PM to 11 PM" in r3.json()["reply"]

    r4 = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "What is my preferred study time?", "channel": "dashboard"},
    )
    assert "7 PM to 11 PM" in r4.json()["reply"]

    with SessionLocal() as db:
        mems = [m for m in list_memories(db, category="preference") if m.memory_key == "preferred_study_time"]
        assert len(mems) == 1
        assert mems[0].memory_value == "7 PM to 11 PM"


def test_multiple_preferences_negative_recall_and_cross_channel(client):
    """C, D, E, F: Multiple preferences, negative recall, cross-channel recall, and history persistence."""
    test_client, SessionLocal = client

    # D. Negative recall before anything is stored
    neg = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "What study time did I tell you?", "channel": "dashboard"},
    )
    assert neg.status_code == 200
    assert "not been recorded" in neg.json()["reply"].lower()

    # C. Multiple preferences via dashboard
    msgs = [
        "My preferred study time is 6 PM to 10 PM.",
        "My preferred language is Tamil.",
        "My career preference is core ECE.",
        "I prefer English explanations.",
        "My daily study target is four hours.",
    ]
    for m in msgs:
        resp = test_client.post("/api/v1/assistant/chat", json={"message": m, "channel": "dashboard"})
        assert resp.status_code == 200
        assert resp.json()["mode"] == "memory_saved"

    # E. Cross-channel recall via Telegram handler/orchestrator (no live Telegram call)
    orch = VisionOrchestrator()
    with SessionLocal() as db:
        tg_study = orch.handle_message(db, "What study time did I tell you?", channel="telegram")
        tg_career = orch.handle_message(db, "Do you remember my career preference?", channel="telegram")
        tg_lang = orch.handle_message(db, "What language do I prefer?", channel="telegram")
        tg_all = orch.handle_message(db, "What preferences have I told you?", channel="telegram")

        assert "6 PM to 10 PM" in tg_study.reply
        assert "core ECE" in tg_career.reply
        assert "English" in tg_lang.reply
        assert "6 PM to 10 PM" in tg_all.reply
        assert "core ECE" in tg_all.reply

        # F. Conversation history persists across channels and memory API can inspect/edit/delete
        turns = list_conversation_messages(db, limit=50)
        assert len(turns) >= 10
        assert len([m for m in db.query(AgentMemory).all() if m.category == "preference"]) == 4

    # Memory API inspection & edit
    listed = test_client.get("/api/v1/memory?category=preference").json()
    assert len(listed) == 4


def test_privacy_ambiguity_and_fallback_context(client):
    """Privacy filter, ambiguous preference clarification, and fallback context inclusion."""
    test_client, SessionLocal = client

    # Never store passwords/API keys/tokens
    sec = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "My preferred password is mySecret123!", "channel": "dashboard"},
    )
    assert sec.status_code == 200
    assert sec.json()["mode"] == "memory_blocked"
    with SessionLocal() as db:
        assert len(list_memories(db)) == 0

    # Ambiguous study time triggers clarification instead of storing vague value
    amb = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "My preferred study time is evening", "channel": "dashboard"},
    )
    assert amb.status_code == 200
    assert amb.json()["requires_clarification"] is True
    with SessionLocal() as db:
        assert len(list_memories(db)) == 0

    # Clarify -> stores exact value
    clar = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "6 PM to 10 PM", "channel": "dashboard"},
    )
    assert clar.status_code == 200
    assert clar.json()["requires_clarification"] is False
    assert "6 PM to 10 PM" in clar.json()["reply"]

    # Exam mentor fallback now includes saved preferred study time from fallback_context
    mentor = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "Give me my TNPSC study plan", "channel": "dashboard"},
    )
    assert mentor.status_code == 200
    assert "6 PM to 10 PM" in mentor.json()["reply"]


def test_sensitive_identifiers_word_boundaries_and_negative_cases(client):
    """Fix 1: Word-boundary blocking for PIN/PAN/UPI/IFSC without blocking unrelated words."""
    test_client, SessionLocal = client
    from app.agents.memory_intent import contains_sensitive_data

    # Direct sensitive identifier checks
    assert contains_sensitive_data("My preferred PIN is 1234.") is True
    assert contains_sensitive_data("My UPI ID is example@bank.") is True
    assert contains_sensitive_data("My PAN is ABCDE1234F.") is True
    assert contains_sensitive_data("My preferred IFSC is ABCD0123456.") is True

    # Negative checks: substrings inside unrelated words must NOT be blocked
    assert contains_sensitive_data("My preferred hobby is painting.") is False
    assert contains_sensitive_data("My preferred topic is spine anatomy.") is False
    assert contains_sensitive_data("My preferred topic is upcoming exams.") is False

    # Chat endpoint blocks storing sensitive preference statements in AgentMemory
    for msg in (
        "My preferred PIN is 1234.",
        "My preferred UPI ID is example@bank.",
        "My preferred PAN is ABCDE1234F.",
        "My preferred IFSC is ABCD0123456.",
    ):
        resp = test_client.post("/api/v1/assistant/chat", json={"message": msg, "channel": "dashboard"})
        assert resp.status_code == 200
        assert resp.json()["mode"] == "memory_blocked"

    # Unrelated word "painting" (contains "pin"?) / "spine" is allowed
    ok = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "My preferred hobby is painting.", "channel": "dashboard"},
    )
    assert ok.status_code == 200
    assert ok.json()["mode"] == "memory_saved"

    with SessionLocal() as db:
        mems = list_memories(db)
        assert len(mems) == 1
        assert mems[0].memory_key == "preferred_hobby"


def test_ambiguous_and_casual_statements_not_recalled_as_confirmed_memories(client):
    """Fix 2: Ambiguous statements and casual conversation are never recalled as confirmed preferences."""
    test_client, SessionLocal = client

    # 1. Casual unrelated conversation mentioning "study time" must not be recalled as a preference
    casual = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "I had a good study time with friends today.", "channel": "dashboard"},
    )
    assert casual.status_code == 200
    recall_after_casual = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "What study time did I tell you?", "channel": "dashboard"},
    )
    assert "not been recorded" in recall_after_casual.json()["reply"].lower()

    # 2. Ambiguous statement triggers clarification and is NOT recalled as confirmed
    amb = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "My preferred study time is evening", "channel": "dashboard"},
    )
    assert amb.status_code == 200
    assert amb.json()["requires_clarification"] is True

    # 3. After clarifying "6 PM to 10 PM", recall returns the confirmed value
    clar = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "6 PM to 10 PM", "channel": "dashboard"},
    )
    assert clar.status_code == 200
    assert clar.json()["requires_clarification"] is False

    recall_confirmed = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "What study time did I tell you?", "channel": "dashboard"},
    )
    assert "6 PM to 10 PM" in recall_confirmed.json()["reply"]
