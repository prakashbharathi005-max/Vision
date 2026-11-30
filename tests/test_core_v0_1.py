"""Automated tests for VISION Core v0.1."""

from datetime import datetime, timedelta, timezone

from app.config import get_settings
from app.integrations.telegram.bot import build_telegram_application, is_authorized_user
from app.models.core import Approval, ApprovalStatus


def test_dashboard_and_health(client):
    test_client, _ = client
    res = test_client.get("/")
    assert res.status_code == 200
    assert "VISION" in res.text

    health = test_client.get("/api/v1/health")
    assert health.status_code == 200
    data = health.json()
    assert data["status"] == "ok"
    assert data["timezone"] == "Asia/Kolkata"


def test_profile_seed_and_update(client):
    test_client, _ = client
    res = test_client.get("/api/v1/profile")
    assert res.status_code == 200
    profile = res.json()
    assert profile["primary_exam"] == "TNPSC Technical Services"
    assert "Final-year B.E. ECE" in profile["current_status"]
    assert profile["eligibility_strict_mode"] is True
    assert profile["daily_exam_study_hours"] == 4

    upd = test_client.put(
        "/api/v1/profile",
        json={"primary_exam": "GATE ECE", "daily_exam_study_hours": 5},
    )
    assert upd.status_code == 200
    assert upd.json()["primary_exam"] == "GATE ECE"
    assert upd.json()["daily_exam_study_hours"] == 5


def test_tasks_and_reminders_crud(client):
    test_client, _ = client
    created = test_client.post(
        "/api/v1/tasks",
        json={"title": "Revise Digital Logic", "category": "exam", "priority": "high"},
    )
    assert created.status_code == 201
    task_id = created.json()["id"]

    patched = test_client.patch(f"/api/v1/tasks/{task_id}", json={"status": "completed"})
    assert patched.status_code == 200
    assert patched.json()["status"] == "completed"

    past_time = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    rem = test_client.post(
        "/api/v1/reminders",
        json={"title": "Study Session", "remind_at": past_time, "task_id": task_id},
    )
    assert rem.status_code == 201

    due = test_client.get("/api/v1/notifications/due")
    assert due.status_code == 200
    assert len(due.json()) == 1

    deleted = test_client.delete(f"/api/v1/tasks/{task_id}")
    assert deleted.status_code == 204


def test_approval_gate_security_flow(client):
    test_client, SessionLocal = client

    # 1. Create pending approval
    req = test_client.post(
        "/api/v1/approvals",
        json={
            "action_type": "submit_job_application",
            "target": "ChipCorp Careers",
            "summary": "Submit VLSI Intern application",
            "payload": {"role": "VLSI Intern"},
            "submit_for_approval": True,
        },
    )
    assert req.status_code == 201
    app_id = req.json()["id"]
    assert req.json()["status"] == "PENDING_APPROVAL"

    # 2. Execution MUST be blocked before explicit approval
    blocked = test_client.post(f"/api/v1/approvals/{app_id}/execute")
    assert blocked.status_code == 403

    # 3. Approve and then execute
    approved = test_client.post(f"/api/v1/approvals/{app_id}/approve", json={"decision_note": "OK"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"

    executed = test_client.post(f"/api/v1/approvals/{app_id}/execute")
    assert executed.status_code == 200
    assert executed.json()["status"] == "COMPLETED"

    # 4. Rejected request cannot be executed
    req2 = test_client.post(
        "/api/v1/approvals",
        json={
            "action_type": "send_email",
            "target": "hr@example.com",
            "summary": "Send follow-up email",
        },
    )
    app_id_2 = req2.json()["id"]
    rej = test_client.post(f"/api/v1/approvals/{app_id_2}/reject", json={"decision_note": "No"})
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"
    blocked_2 = test_client.post(f"/api/v1/approvals/{app_id_2}/execute")
    assert blocked_2.status_code == 403

    # 5. Expired approval cannot be approved or executed
    with SessionLocal() as db:
        expired_row = Approval(
            action_type="upload_document",
            target="Drive",
            summary="Expired test",
            status=ApprovalStatus.PENDING_APPROVAL.value,
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
        db.add(expired_row)
        db.commit()
        db.refresh(expired_row)
        expired_id = expired_row.id

    exp_res = test_client.post(f"/api/v1/approvals/{expired_id}/approve")
    assert exp_res.status_code == 409


def test_ai_fallback_mode_and_telegram_safety(client):
    test_client, _ = client
    chat = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "What is my exam study plan?", "channel": "dashboard"},
    )
    assert chat.status_code == 200
    data = chat.json()
    assert data["mode"] == "fallback"
    assert data["intent"] == "exam_mentor"
    assert "TNPSC Technical Services" in data["reply"]
    assert "90m concepts" in data["reply"]

    # Telegram stays safely disabled when unconfigured and rejects unknown users
    settings = get_settings()
    if not settings.is_telegram_configured:
        assert build_telegram_application() is None
        assert is_authorized_user(123456789) is False


def test_chat_fallback_tnpsc_eligibility_question(client):
    test_client, _ = client
    res = test_client.post(
        "/api/v1/assistant/chat",
        json={
            "message": (
                "I am currently in my final year of B.E. ECE and expect to graduate in 2027. "
                "Can I apply for TNPSC Technical Services now? Explain what I should verify before applying."
            ),
            "channel": "dashboard",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "fallback"
    assert data["intent"] == "exam_eligibility"
    assert "Final-year B.E. ECE" in data["reply"]
    assert "official notification" in data["reply"].lower()
    assert "educational qualification" in data["reply"].lower()
    assert "crucial cutoff date" in data["reply"].lower()
    assert "90m concepts" not in data["reply"]


def test_chat_fallback_task_and_reminder_question(client):
    test_client, _ = client
    test_client.post(
        "/api/v1/tasks",
        json={"title": "Solve 20 PYQs", "category": "exam", "priority": "high"},
    )
    future_time = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    test_client.post(
        "/api/v1/reminders",
        json={"title": "Evening Revision", "remind_at": future_time},
    )

    res = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "How many pending tasks and reminders do I have?", "channel": "dashboard"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "fallback"
    assert data["intent"] == "secretary"
    assert "1 pending task(s)" in data["reply"]
    assert "1 upcoming reminder(s)" in data["reply"]


def test_chat_fallback_open_ended_limitation(client):
    test_client, _ = client
    res = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "Explain semiconductor EUV lithography physics.", "channel": "dashboard"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "fallback"
    assert data["intent"] == "general"
    assert "limitation" in data["reply"].lower()
    assert "gemini_api_key" in data["reply"].lower()
