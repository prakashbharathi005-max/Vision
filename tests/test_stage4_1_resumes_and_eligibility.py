"""Stage 4.1 tests: Resume Parser, Candidate Profile, Strict Eligibility Engine, and Migration."""

from pathlib import Path

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
import fitz

from app.services import resume_service


def _make_resume_pdf(lines: list[str]) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line)
        y += 18
    data = doc.tobytes()
    doc.close()
    return data


def _make_blank_pdf() -> bytes:
    doc = fitz.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def test_stage4_1_migration_reversible(tmp_path: Path):
    db_path = tmp_path / "stage4_1_mig.db"
    cfg = AlembicConfig("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")

    alembic_command.upgrade(cfg, "fe65055c5f5d")
    alembic_command.upgrade(cfg, "head")
    alembic_command.downgrade(cfg, "fe65055c5f5d")
    alembic_command.upgrade(cfg, "head")


def test_resume_upload_extraction_validation_and_lifecycle(client, tmp_path: Path, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(resume_service, "DEFAULT_RESUME_DIR", tmp_path / "resumes")

    # 1. Invalid extension / MIME / signature rejected
    bad_ext = test_client.post(
        "/api/v1/resumes",
        data={"label": "Bad"},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert bad_ext.status_code == 422

    bad_sig = test_client.post(
        "/api/v1/resumes",
        data={"label": "FakePDF"},
        files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")},
    )
    assert bad_sig.status_code == 422

    # 2. Empty file (0 bytes) rejected
    empty_file = test_client.post(
        "/api/v1/resumes",
        data={"label": "Empty"},
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty_file.status_code == 422

    # 3. Oversized file rejected (413)
    monkeypatch.setattr(resume_service, "MAX_RESUME_BYTES", 200)
    big_pdf = _make_resume_pdf(["Test Resume Line"] * 10)
    too_big = test_client.post(
        "/api/v1/resumes",
        data={"label": "Big"},
        files={"file": ("big.pdf", big_pdf, "application/pdf")},
    )
    assert too_big.status_code == 413
    monkeypatch.setattr(resume_service, "MAX_RESUME_BYTES", 5 * 1024 * 1024)

    # 4. Corrupted PDF handled safely
    corrupt = test_client.post(
        "/api/v1/resumes",
        data={"label": "Corrupt"},
        files={"file": ("corrupt.pdf", b"%PDF-1.4\ncorrupted-bytes", "application/pdf")},
    )
    assert corrupt.status_code == 201
    assert corrupt.json()["parsing_status"] == "FAILED"

    # 5. Scanned/image-only PDF (no text) -> SCANNED_NO_OCR without inventing text
    scanned = test_client.post(
        "/api/v1/resumes",
        data={"label": "Scanned"},
        files={"file": ("scanned.pdf", _make_blank_pdf(), "application/pdf")},
    )
    assert scanned.status_code == 201
    assert scanned.json()["parsing_status"] == "SCANNED_NO_OCR"
    assert "ocr is unavailable" in scanned.json()["parsing_error"].lower()

    # 6. Valid PDF upload & extraction (with missing phone/email marked unknown)
    valid_pdf = _make_resume_pdf(
        [
            "Prakash K",
            "B.E. Electronics and Communication Engineering (2027)",
            "Skills: VLSI, Verilog, PCB Design, Embedded C, Python",
            "Project: 4-bit ALU Design in Verilog",
        ]
    )
    up = test_client.post(
        "/api/v1/resumes",
        data={"label": "VLSI Resume v1", "is_primary": "true"},
        files={"file": ("my_vlsi_resume.pdf", valid_pdf, "application/pdf")},
    )
    assert up.status_code == 201
    r_data = up.json()
    assert r_data["parsing_status"] == "PARSED"
    assert r_data["is_primary"] is True
    assert "VLSI" in r_data["extracted_data"]["technical_skills"]
    assert "Python" in r_data["extracted_data"]["programming_languages"]
    assert r_data["extracted_data"]["email"] == "unknown"
    assert "email" in r_data["extracted_data"]["uncertain_fields"]
    r_id = r_data["id"]

    # Manual correction + reprocess + set-primary + delete + 404 check
    upd = test_client.put(
        f"/api/v1/resumes/{r_id}",
        json={"label": "VLSI Resume Corrected", "extracted_data": {"college": "Anna University CEG"}},
    )
    assert upd.status_code == 200
    assert upd.json()["extracted_data"]["college"] == "Anna University CEG"

    reproc = test_client.post(f"/api/v1/resumes/{r_id}/reprocess")
    assert reproc.status_code == 200

    assert test_client.delete(f"/api/v1/resumes/{r_id}").status_code == 204
    assert test_client.get(f"/api/v1/resumes/{r_id}").status_code == 404


def test_candidate_profile_crud_and_validation(client):
    test_client, _ = client

    p = test_client.get("/api/v1/candidate-profile")
    assert p.status_code == 200
    data = p.json()
    assert data["qualification"] == "B.E. ECE"
    assert "Final-year" in data["academic_status"]
    assert data["expected_graduation_year"] == 2027
    assert data["experience_level"] == "Fresher"
    assert data["minimum_salary_inr"] == 20000

    upd = test_client.put(
        "/api/v1/candidate-profile",
        json={
            "college": "Government College of Engineering",
            "minimum_salary_inr": 25000,
            "technical_skills": ["VLSI", "Verilog", "PCB Design", "Embedded Systems"],
        },
    )
    assert upd.status_code == 200
    assert upd.json()["minimum_salary_inr"] == 25000
    assert "Verilog" in upd.json()["technical_skills"]

    bad = test_client.put("/api/v1/candidate-profile", json={"expected_graduation_year": 1990})
    assert bad.status_code == 422


def test_strict_eligibility_engine_rules_and_dashboard_ui(client):
    test_client, _ = client

    # Dashboard UI contains Stage 4.1 Job Intelligence elements
    html = test_client.get("/").text
    assert "tab-jobs" in html
    assert "resumeUploadForm" in html
    assert "candidateProfileForm" in html
    assert "eligibilityForm" in html

    # 1. Graduate-only role rejecting final-year 2027 student -> INELIGIBLE
    grad_only = test_client.post(
        "/api/v1/eligibility/evaluate",
        json={
            "required_qualification": "B.E. ECE",
            "requires_completed_degree": True,
            "final_year_accepted": False,
            "fresher_accepted": True,
            "mandatory_skills": ["VLSI"],
        },
    )
    assert grad_only.status_code == 200
    assert grad_only.json()["status"] == "INELIGIBLE"
    assert "REJECTED" in grad_only.json()["qualification_verdict"]

    # 2. Final-year explicitly permitted -> ELIGIBLE
    fy_ok = test_client.post(
        "/api/v1/eligibility/evaluate",
        json={
            "required_qualification": "B.E. ECE",
            "requires_completed_degree": False,
            "final_year_accepted": True,
            "fresher_accepted": True,
            "min_experience_years": 0,
            "mandatory_skills": ["VLSI", "Embedded C"],
            "preferred_skills": ["Kubernetes"],  # missing preferred skill must NOT fail!
        },
    )
    assert fy_ok.status_code == 200
    assert fy_ok.json()["status"] == "ELIGIBLE"

    # 3. Ambiguous final-year rule -> NEEDS_CLARIFICATION
    ambig = test_client.post(
        "/api/v1/eligibility/evaluate",
        json={
            "required_qualification": "B.E. ECE",
            "fresher_accepted": True,
        },
    )
    assert ambig.status_code == 200
    assert ambig.json()["status"] == "NEEDS_CLARIFICATION"

    # 4. Missing requirements -> INSUFFICIENT_INFORMATION
    insuff = test_client.post("/api/v1/eligibility/evaluate", json={})
    assert insuff.status_code == 200
    assert insuff.json()["status"] == "INSUFFICIENT_INFORMATION"

    # 5. Missing mandatory skill fails even if preferred skills match
    miss_mand = test_client.post(
        "/api/v1/eligibility/evaluate",
        json={
            "required_qualification": "B.E. ECE",
            "final_year_accepted": True,
            "mandatory_skills": ["Cadence Virtuoso"],
            "preferred_skills": ["VLSI", "Python"],
        },
    )
    assert miss_mand.status_code == 200
    assert miss_mand.json()["status"] == "INELIGIBLE"

    # 6. Invalid resume_id returns 404
    bad_res = test_client.post(
        "/api/v1/eligibility/evaluate",
        json={"resume_id": 99999, "required_qualification": "B.E. ECE"},
    )
    assert bad_res.status_code == 404
