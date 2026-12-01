"""Stage A.3 tests: Comprehensive Dashboard-Backend Integration Verification (Synthetic Data Only)."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz  # PyMuPDF

from app.config import get_settings
from app.services import resume_service, tailoring_service


def _build_synthetic_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (50, 50),
        "Synth Candidate\nEmail: synth@example.com\nPhone: 9876543210\n"
        "B.E. Electronics and Communication Engineering (2027)\n"
        "Skills: VLSI, Verilog, Python\nProject: Verilog 4-bit ALU",
        fontsize=11,
    )
    data = doc.tobytes()
    doc.close()
    return data


def test_stage_a3_home_chat_tasks_reminders_and_notifications(client):
    test_client, _ = client

    # 4A. Home dashboard summary APIs
    assert test_client.get("/").status_code == 200
    assert test_client.get("/api/v1/health").status_code == 200
    assert test_client.get("/api/v1/profile").status_code == 200
    assert test_client.get("/api/v1/settings").status_code == 200

    # 4B. Assistant chat: English, Tanglish, Tamil, persistence, clarification
    r_en = test_client.post("/api/v1/assistant/chat", json={"message": "List my pending tasks", "channel": "dashboard"})
    assert r_en.status_code == 200
    r_ta = test_client.post("/api/v1/assistant/chat", json={"message": "வணக்கம்", "channel": "dashboard"})
    assert r_ta.status_code == 200
    assert r_ta.json()["language"] == "ta"

    # Clarification flow
    c1 = test_client.post("/api/v1/assistant/chat", json={"message": "remind me to revise", "channel": "dashboard"})
    assert c1.status_code == 200
    assert c1.json()["requires_clarification"] is True
    c2 = test_client.post("/api/v1/assistant/chat", json={"message": "tomorrow 8 am", "channel": "dashboard"})
    assert c2.status_code == 200
    assert c2.json()["requires_clarification"] is False

    history = test_client.get("/api/v1/conversations").json()
    assert len(history) >= 6

    # 4C. Tasks & Reminders lifecycle
    t = test_client.post("/api/v1/tasks", json={"title": "Stage A3 Test Task", "priority": "high"}).json()
    t_done = test_client.patch(f"/api/v1/tasks/{t['id']}", json={"status": "completed"})
    assert t_done.status_code == 200
    assert t_done.json()["status"] == "completed"

    due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    rem = test_client.post(
        "/api/v1/reminders",
        json={"title": "Stage A3 Test Reminder", "remind_at": due, "priority": "medium"},
    ).json()
    assert test_client.post(f"/api/v1/reminders/{rem['id']}/snooze", json={"minutes": 30}).status_code == 200
    new_due = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    assert test_client.post(f"/api/v1/reminders/{rem['id']}/reschedule", json={"remind_at": new_due}).status_code == 200
    assert test_client.post(f"/api/v1/reminders/{rem['id']}/dismiss").status_code == 200

    # 4D. Notification Center
    notifs = test_client.get("/api/v1/notifications?filter_mode=all")
    assert notifs.status_code == 200
    assert isinstance(notifs.json(), list)


def test_stage_a3_resumes_eligibility_jobs_and_application_flow(client, tmp_path: Path, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(resume_service, "DEFAULT_RESUME_DIR", tmp_path / "resumes")
    monkeypatch.setattr(tailoring_service, "DEFAULT_TAILORED_DIR", tmp_path / "tailored")
    monkeypatch.setenv("VISION_API_TOKEN", "stage-a3-token")
    get_settings.cache_clear()
    headers = {"X-Vision-Token": "stage-a3-token"}

    try:
        # 4E. Resume Manager (with token attached on FormData upload)
        pdf_bytes = _build_synthetic_pdf()
        up = test_client.post(
            "/api/v1/resumes",
            headers=headers,
            files={"file": ("synth_resume.pdf", pdf_bytes, "application/pdf")},
            data={"label": "Synth Resume", "is_primary": "true"},
        )
        assert up.status_code == 201
        res_id = up.json()["id"]
        assert up.json()["parsing_status"] == "PARSED"

        # Invalid file rejection
        bad_up = test_client.post(
            "/api/v1/resumes",
            headers=headers,
            files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
            data={"label": "Bad", "is_primary": "false"},
        )
        assert bad_up.status_code == 422

        # Not publicly accessible via /static
        assert test_client.get(f"/static/resumes/synth_resume.pdf").status_code == 404

        # 4F. Candidate Profile & Strict Eligibility
        prof = test_client.put(
            "/api/v1/candidate-profile",
            headers=headers,
            json={
                "name": "Synth Candidate",
                "email": "synth@example.com",
                "phone": "9876543210",
                "college": "Synth Engineering College",
                "projects": ["Verilog 4-bit ALU"],
                "technical_skills": ["VLSI", "Verilog"],
                "programming_skills": ["Python"],
            },
        )
        assert prof.status_code == 200

        job_fy = test_client.post(
            "/api/v1/jobs",
            headers=headers,
            json={
                "company": "SynthChip",
                "role_title": "VLSI Trainee",
                "domain": "VLSI",
                "required_qualification": "B.E. ECE",
                "final_year_accepted": True,
                "fresher_accepted": True,
                "mandatory_skills": ["VLSI", "Verilog"],
                "application_url": "https://example.com/jobs/1",
            },
        ).json()
        assert job_fy["evaluation"]["status"] == "ELIGIBLE"

        # Duplicate job detection
        job_dup = test_client.post(
            "/api/v1/jobs",
            headers=headers,
            json={
                "company": "SynthChip",
                "role_title": "VLSI Trainee",
                "domain": "VLSI",
                "required_qualification": "B.E. ECE",
                "final_year_accepted": True,
                "fresher_accepted": True,
                "mandatory_skills": ["VLSI", "Verilog"],
                "application_url": "https://example.com/jobs/1?utm_source=test",
            },
        ).json()
        assert job_dup["is_duplicate"] is True

        job_grad = test_client.post(
            "/api/v1/jobs",
            headers=headers,
            json={
                "company": "GradOnlyCorp",
                "role_title": "Senior Engineer",
                "required_qualification": "B.E. ECE",
                "final_year_accepted": False,
                "fresher_accepted": False,
                "min_experience_years": 2,
                "application_url": "https://example.com/jobs/2",
            },
        ).json()
        assert job_grad["evaluation"]["status"] == "INELIGIBLE"

        # 4G. Job Sources (NCS remains disabled + NEEDS_REVIEW)
        sources = test_client.get("/api/v1/job-sources", headers=headers).json()
        ncs = next(s for s in sources if "ncs.gov.in" in s["source_url"])
        assert ncs["is_enabled"] is False
        assert ncs["compliance_status"] == "NEEDS_REVIEW"

        # 4H. Application Assistant: draft -> edit -> prepare -> approve -> edit invalidates -> re-approve -> manual handoff
        opp_id = job_fy["opportunity"]["id"]
        draft = test_client.post(
            "/api/v1/applications/draft",
            headers=headers,
            json={"opportunity_id": opp_id, "resume_id": res_id},
        ).json()
        app_id = draft["id"]
        assert test_client.post(f"/api/v1/applications/{app_id}/execute", headers=headers).status_code == 403

        prep = test_client.post(f"/api/v1/applications/{app_id}/prepare", headers=headers).json()
        assert prep["status"] == "PENDING_APPROVAL"
        appr = test_client.post(
            f"/api/v1/applications/{app_id}/approve",
            headers=headers,
            json={"expected_snapshot_hash": prep["snapshot_hash"]},
        ).json()
        assert appr["status"] == "APPROVED"

        edited = test_client.put(
            f"/api/v1/applications/{app_id}",
            headers=headers,
            json={"cover_letter_text": "Updated synthetic cover letter"},
        ).json()
        assert edited["status"] == "DRAFT"

        prep2 = test_client.post(f"/api/v1/applications/{app_id}/prepare", headers=headers).json()
        test_client.post(
            f"/api/v1/applications/{app_id}/approve",
            headers=headers,
            json={"expected_snapshot_hash": prep2["snapshot_hash"]},
        )
        exe = test_client.post(f"/api/v1/applications/{app_id}/execute", headers=headers).json()
        assert exe["status"] == "NEEDS_USER_ACTION"

        # Clean up synthetic resume
        assert test_client.delete(f"/api/v1/resumes/{res_id}", headers=headers).status_code == 204
    finally:
        monkeypatch.delenv("VISION_API_TOKEN", raising=False)
        get_settings.cache_clear()
