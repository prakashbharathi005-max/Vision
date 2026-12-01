"""Stage 4.4 tests: Resume Tailoring, Cover Letter, Application Drafting, Approval Gate & Tracking."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi import HTTPException
import pytest

from app.models.core import ApplicationStatus, Approval, Notification, Reminder
from app.services import tailoring_service
from app.services.application_service import (
    PortalSubmissionAdapter,
    PortalSubmissionResult,
    execute_application_submission,
)


class MockPortalAdapter(PortalSubmissionAdapter):
    def __init__(self, result: PortalSubmissionResult):
        self.result = result

    def submit(self, application):
        return self.result


def _seed_candidate_and_job(test_client, *, complete_contact=True):
    if complete_contact:
        test_client.put(
            "/api/v1/candidate-profile",
            json={
                "name": "Prakash K",
                "email": "prakash@example.com",
                "phone": "9876543210",
                "college": "GCE ECE",
                "projects": ["Verilog 4-bit ALU"],
            },
        )
    opp = test_client.post(
        "/api/v1/jobs",
        json={
            "company": "SiliconCore",
            "role_title": "VLSI Design Trainee",
            "location": "Chennai",
            "domain": "VLSI",
            "required_qualification": "B.E. ECE",
            "final_year_accepted": True,
            "fresher_accepted": True,
            "mandatory_skills": ["VLSI", "Verilog"],
            "salary_min_inr": 25000,
            "application_url": "https://careers.siliconcore.example/apply/1",
        },
    ).json()["opportunity"]
    return opp["id"]


def test_stage4_4_migration_reversible(tmp_path: Path):
    db_path = tmp_path / "stage4_4_mig.db"
    cfg = AlembicConfig("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")

    alembic_command.upgrade(cfg, "19ea10b1dada")
    alembic_command.upgrade(cfg, "head")
    alembic_command.downgrade(cfg, "19ea10b1dada")
    alembic_command.upgrade(cfg, "head")


def test_tailoring_cover_letter_missing_fields_and_approval_invalidation(client, tmp_path: Path, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(tailoring_service, "DEFAULT_TAILORED_DIR", tmp_path / "tailored")

    # 1. Missing candidate contact info -> draft flags missing_fields & prepare_for_approval blocks (422)
    opp_id = _seed_candidate_and_job(test_client, complete_contact=False)
    draft_missing = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id})
    assert draft_missing.status_code == 201
    dm = draft_missing.json()
    assert "email" in dm["missing_fields"]
    assert dm["form_payload"]["legal_declarations_consent"] == "REQUIRES_EXPLICIT_USER_INPUT"
    assert test_client.post(f"/api/v1/applications/{dm['id']}/prepare").status_code == 422

    # 2. Complete candidate profile -> truthful tailoring & cover letter
    test_client.put(
        "/api/v1/candidate-profile",
        json={
            "name": "Prakash K",
            "email": "prakash@example.com",
            "phone": "9876543210",
            "college": "GCE ECE",
            "projects": ["Verilog 4-bit ALU"],
        },
    )
    draft = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()
    app_id = draft["id"]
    assert draft["status"] == "DRAFT"
    assert "Final-year student" in draft["tailored_resume_text"]
    assert "SiliconCore" in draft["cover_letter_text"]
    assert "Verilog 4-bit ALU" in draft["cover_letter_text"]

    # Unauthorized execution before approval -> 403
    assert test_client.post(f"/api/v1/applications/{app_id}/execute").status_code == 403

    # Request approval -> PENDING_APPROVAL -> Approve -> APPROVED
    prep = test_client.post(f"/api/v1/applications/{app_id}/prepare")
    assert prep.status_code == 200
    assert prep.json()["status"] == "PENDING_APPROVAL"

    appr = test_client.post(
        f"/api/v1/applications/{app_id}/approve",
        json={"expected_snapshot_hash": prep.json()["snapshot_hash"]},
    )
    assert appr.status_code == 200
    assert appr.json()["status"] == "APPROVED"

    # Edit cover letter AFTER approval -> MUST invalidate approval and reset to DRAFT!
    edited = test_client.put(
        f"/api/v1/applications/{app_id}",
        json={"cover_letter_text": "Edited cover letter text after approval"},
    )
    assert edited.status_code == 200
    assert edited.json()["status"] == "DRAFT"
    assert edited.json()["cover_letter_version"] == 2
    assert test_client.post(f"/api/v1/applications/{app_id}/execute").status_code == 403

    history = test_client.get(f"/api/v1/applications/{app_id}/history").json()
    assert any(ev["event_type"] == "APPROVAL_INVALIDATED" for ev in history)


def test_portal_confirmed_submission_handoff_expiry_rejection_and_followup(client, tmp_path: Path, monkeypatch):
    test_client, SessionLocal = client
    monkeypatch.setattr(tailoring_service, "DEFAULT_TAILORED_DIR", tmp_path / "tailored")
    opp_id = _seed_candidate_and_job(test_client, complete_contact=True)

    # 1. Confirmed submission + duplicate submission prevention + follow-up reminder
    app1 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()
    app1_id = app1["id"]
    test_client.post(f"/api/v1/applications/{app1_id}/prepare")
    test_client.post(f"/api/v1/applications/{app1_id}/approve", json={})

    with SessionLocal() as db:
        submitted = execute_application_submission(
            db,
            app1_id,
            portal_adapter=MockPortalAdapter(
                PortalSubmissionResult(status="SUBMITTED", portal_reference_id="SC-2026-991")
            ),
        )
        assert submitted.status == ApplicationStatus.SUBMITTED.value
        assert submitted.portal_reference_id == "SC-2026-991"

        # Duplicate submission blocked (409)
        with pytest.raises(HTTPException) as exc:
            execute_application_submission(db, app1_id)
        assert exc.value.status_code == 409

    # Follow-up reminder (+7 days) + ambiguity check (422 if no timing)
    assert test_client.post(f"/api/v1/applications/{app1_id}/follow-up", json={}).status_code == 422
    fu = test_client.post(f"/api/v1/applications/{app1_id}/follow-up", json={"days_after": 7})
    assert fu.status_code == 200
    assert fu.json()["created"] is True

    # 2. CAPTCHA / OTP handoff -> NEEDS_USER_ACTION (never claims SUBMITTED)
    app2 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()
    app2_id = app2["id"]
    test_client.post(f"/api/v1/applications/{app2_id}/prepare")
    test_client.post(f"/api/v1/applications/{app2_id}/approve", json={})
    with SessionLocal() as db:
        handoff = execute_application_submission(
            db,
            app2_id,
            portal_adapter=MockPortalAdapter(
                PortalSubmissionResult(status="NEEDS_USER_ACTION", reason="CAPTCHA verification required")
            ),
        )
        assert handoff.status == ApplicationStatus.NEEDS_USER_ACTION.value
        assert "CAPTCHA" in handoff.action_required_reason

    # 3. Rejection blocks execution
    app3 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()
    app3_id = app3["id"]
    test_client.post(f"/api/v1/applications/{app3_id}/prepare")
    rej = test_client.post(f"/api/v1/applications/{app3_id}/reject", json={"decision_note": "Not now"})
    assert rej.json()["status"] == "REJECTED"
    assert test_client.post(f"/api/v1/applications/{app3_id}/execute").status_code == 403

    # 4. Expired approval blocks execution
    app4 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()
    app4_id = app4["id"]
    prep4 = test_client.post(f"/api/v1/applications/{app4_id}/prepare").json()
    test_client.post(f"/api/v1/applications/{app4_id}/approve", json={})
    with SessionLocal() as db:
        appr_row = db.get(Approval, prep4["approval_id"])
        appr_row.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    assert test_client.post(f"/api/v1/applications/{app4_id}/execute").status_code == 403

    # 5. Dashboard UI includes Application Assistant
    assert "applicationsList" in test_client.get("/").text


def test_approval_gate_all_security_cases(client, tmp_path: Path, monkeypatch):
    """Independently test all 10 Approval Gate security scenarios."""
    test_client, SessionLocal = client
    monkeypatch.setattr(tailoring_service, "DEFAULT_TAILORED_DIR", tmp_path / "tailored")
    opp_id = _seed_candidate_and_job(test_client, complete_contact=True)

    # 1. Execute without approval -> 403
    a1 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    assert test_client.post(f"/api/v1/applications/{a1}/execute").status_code == 403

    # 2. Execute with expired approval -> 403
    a2 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    p2 = test_client.post(f"/api/v1/applications/{a2}/prepare").json()
    test_client.post(f"/api/v1/applications/{a2}/approve", json={})
    with SessionLocal() as db:
        appr = db.get(Approval, p2["approval_id"])
        appr.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    assert test_client.post(f"/api/v1/applications/{a2}/execute").status_code == 403

    # 3. Execute with rejected approval -> 403
    a3 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    test_client.post(f"/api/v1/applications/{a3}/prepare")
    test_client.post(f"/api/v1/applications/{a3}/reject", json={"decision_note": "Reject"})
    assert test_client.post(f"/api/v1/applications/{a3}/execute").status_code == 403

    # 4. Execute with revoked/invalidated approval -> 403
    a4 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    p4 = test_client.post(f"/api/v1/applications/{a4}/prepare").json()
    test_client.post(f"/api/v1/applications/{a4}/approve", json={})
    with SessionLocal() as db:
        appr = db.get(Approval, p4["approval_id"])
        appr.status = "EXPIRED"
        db.commit()
    assert test_client.post(f"/api/v1/applications/{a4}/execute").status_code == 403

    # 5. Execute after application edits -> 403
    a5 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    test_client.post(f"/api/v1/applications/{a5}/prepare")
    test_client.post(f"/api/v1/applications/{a5}/approve", json={})
    test_client.put(f"/api/v1/applications/{a5}", json={"form_payload": {"college": "Updated College"}})
    assert test_client.post(f"/api/v1/applications/{a5}/execute").status_code == 403

    # 6. Execute with mismatched snapshot hash -> 403
    a6 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    test_client.post(f"/api/v1/applications/{a6}/prepare")
    test_client.post(f"/api/v1/applications/{a6}/approve", json={})
    with SessionLocal() as db:
        from app.models.core import Application
        row = db.get(Application, a6)
        row.snapshot_hash = "0" * 64
        db.commit()
    assert test_client.post(f"/api/v1/applications/{a6}/execute").status_code == 403

    # 7. Execute another application's approval -> 403
    a7 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    a7_other = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    p_other = test_client.post(f"/api/v1/applications/{a7_other}/prepare").json()
    test_client.post(f"/api/v1/applications/{a7_other}/approve", json={})
    with SessionLocal() as db:
        from app.models.core import Application
        row7 = db.get(Application, a7)
        row7.approval_id = p_other["approval_id"]
        row7.status = ApplicationStatus.APPROVED.value
        db.commit()
    assert test_client.post(f"/api/v1/applications/{a7}/execute").status_code == 403

    # 8. Execute twice concurrently (simulated via SUBMITTING state) -> 409
    a8 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    test_client.post(f"/api/v1/applications/{a8}/prepare")
    test_client.post(f"/api/v1/applications/{a8}/approve", json={})
    with SessionLocal() as db:
        from app.models.core import Application
        row8 = db.get(Application, a8)
        row8.status = ApplicationStatus.SUBMITTING.value
        db.commit()
    assert test_client.post(f"/api/v1/applications/{a8}/execute").status_code == 409

    # 9. Retry after uncertain/failed outcome -> no blind duplicate submission (403)
    a9 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    test_client.post(f"/api/v1/applications/{a9}/prepare")
    test_client.post(f"/api/v1/applications/{a9}/approve", json={})
    with SessionLocal() as db:
        uncertain = execute_application_submission(
            db,
            a9,
            portal_adapter=MockPortalAdapter(PortalSubmissionResult(status="SUBMITTED", portal_reference_id="")),
        )
        assert uncertain.status == ApplicationStatus.NEEDS_USER_ACTION.value
        with pytest.raises(HTTPException) as exc:
            execute_application_submission(db, a9)
        assert exc.value.status_code == 403

    # 10. Default ManualHandoffPortalAdapter never claims SUBMITTED
    a10 = test_client.post("/api/v1/applications/draft", json={"opportunity_id": opp_id}).json()["id"]
    test_client.post(f"/api/v1/applications/{a10}/prepare")
    test_client.post(f"/api/v1/applications/{a10}/approve", json={})
    res10 = test_client.post(f"/api/v1/applications/{a10}/execute")
    assert res10.status_code == 200
    assert res10.json()["status"] == "NEEDS_USER_ACTION"
    assert res10.json()["portal_reference_id"] == ""


def test_authorization_csrf_and_resume_accuracy(client, tmp_path: Path, monkeypatch):
    """Test single-user token/CSRF safeguards, PDF readability, and follow-up lifecycle."""
    test_client, SessionLocal = client
    monkeypatch.setattr(tailoring_service, "DEFAULT_TAILORED_DIR", tmp_path / "tailored")
    opp_id = _seed_candidate_and_job(test_client, complete_contact=True)

    # Cross-origin mutating request blocked (403)
    csrf_resp = test_client.post(
        "/api/v1/applications/draft",
        json={"opportunity_id": opp_id},
        headers={"Origin": "https://evil.example"},
    )
    assert csrf_resp.status_code == 403

    # Operator API token enforcement when VISION_API_TOKEN is set
    from app.config import get_settings
    monkeypatch.setenv("VISION_API_TOKEN", "secret-vision-token-123")
    get_settings.cache_clear()
    try:
        assert test_client.get("/api/v1/applications").status_code == 401
        assert test_client.get("/api/v1/applications", headers={"Authorization": "Bearer wrong"}).status_code == 403
        ok = test_client.post(
            "/api/v1/applications/draft",
            json={"opportunity_id": opp_id},
            headers={"Authorization": "Bearer secret-vision-token-123"},
        )
        assert ok.status_code == 201
        app_id = ok.json()["id"]
    finally:
        monkeypatch.delenv("VISION_API_TOKEN", raising=False)
        get_settings.cache_clear()

    # Generated tailored PDF is valid and readable, and path is not exposed in API output
    assert "tailored_resume_path" not in ok.json()
    pdfs = list((tmp_path / "tailored").glob("tailored_*.pdf"))
    assert len(pdfs) == 1
    import fitz
    with fitz.open(pdfs[0]) as doc:
        text = "\n".join(page.get_text() for page in doc)
    assert "Prakash K" in text
    assert "Verilog 4-bit ALU" in text

    # Audit logs / events do not leak phone/email PII
    hist = test_client.get(f"/api/v1/applications/{app_id}/history").json()
    assert all("9876543210" not in ev["details"] and "prakash@example.com" not in ev["details"] for ev in hist)

    # Follow-up duplicate prevention, rescheduling, and dismissal
    dt = (datetime.now(timezone.utc) + timedelta(days=5)).replace(second=0, microsecond=0).isoformat()
    fu1 = test_client.post(f"/api/v1/applications/{app_id}/follow-up", json={"remind_at": dt}).json()
    fu2 = test_client.post(f"/api/v1/applications/{app_id}/follow-up", json={"remind_at": dt}).json()
    assert fu1["created"] is True
    assert fu2["created"] is False
    assert fu1["reminder_id"] == fu2["reminder_id"]

    new_dt = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    resched = test_client.post(f"/api/v1/reminders/{fu1['reminder_id']}/reschedule", json={"remind_at": new_dt})
    assert resched.status_code == 200
    dismissed = test_client.post(f"/api/v1/reminders/{fu1['reminder_id']}/dismiss")
    assert dismissed.status_code == 200
    assert dismissed.json()["status"] == "DISMISSED"
