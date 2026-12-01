"""Stage 4.2 tests: Transparent Job Scoring, Eligibility Separation, Duplicate Detection, and Migration."""

from pathlib import Path

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, text


def test_stage4_2_migration_reversible_and_preserves_data(tmp_path: Path):
    db_path = tmp_path / "stage4_2_mig.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = AlembicConfig("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)

    alembic_command.upgrade(cfg, "065172da337e")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO candidate_profiles (name, qualification, degree, specialization, "
                "academic_status, expected_graduation_year, technical_skills_json, programming_skills_json, "
                "projects_json, internships_json, certifications_json, experience_level, "
                "preferred_domains_json, preferred_locations_json, preferred_work_modes_json, "
                "minimum_salary_inr, email, phone, college, university, created_at, updated_at) "
                "VALUES ('Test', 'B.E. ECE', 'B.E.', 'ECE', 'Final-year', 2027, '[]', '[]', "
                "'[]', '[]', '[]', 'Fresher', '[]', '[]', '[]', 20000, '', '', '', '', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO eligibility_checks (candidate_profile_id, status, qualification_verdict, "
                "matched_requirements_json, failed_requirements_json, missing_information_json, "
                "explanation, evidence_json, evaluated_at) "
                "VALUES (1, 'ELIGIBLE', 'OK', '[]', '[]', '[]', 'Preserved', '{}', CURRENT_TIMESTAMP)"
            )
        )

    alembic_command.upgrade(cfg, "head")
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT explanation, score_total, suitability_verdict FROM eligibility_checks WHERE id=1")
        ).fetchone()
        assert row is not None
        assert row[0] == "Preserved"
        assert row[1] == 0.0
        assert row[2] == "UNSCORED"

    alembic_command.downgrade(cfg, "065172da337e")
    alembic_command.upgrade(cfg, "head")
    engine.dispose()


def test_transparent_scoring_and_eligibility_separation(client):
    test_client, _ = client

    # 1. Eligible fresher VLSI role -> RECOMMENDED with transparent breakdown
    elig_res = test_client.post(
        "/api/v1/jobs",
        json={
            "source_name": "company_career_page",
            "company": "SiliconCore Pvt. Ltd.",
            "role_title": "VLSI Design Trainee (Fresher)",
            "location": "Chennai",
            "work_mode": "On-site",
            "domain": "VLSI",
            "salary_min_inr": 25000,
            "salary_max_inr": 30000,
            "required_qualification": "B.E. ECE",
            "requires_completed_degree": False,
            "final_year_accepted": True,
            "fresher_accepted": True,
            "min_experience_years": 0,
            "mandatory_skills": ["VLSI", "Verilog"],
            "application_url": "https://careers.siliconcore.example/jobs/vlsi-trainee?utm_source=portal",
            "posted_at": "2026-12-01",
        },
    )
    assert elig_res.status_code == 201
    d1 = elig_res.json()
    assert d1["is_duplicate"] is False
    ev1 = d1["evaluation"]
    assert ev1["status"] == "ELIGIBLE"
    assert ev1["is_recommended"] is True
    assert ev1["suitability_verdict"] == "RECOMMENDED"
    assert ev1["score_total"] == 100.0
    breakdown = ev1["score_breakdown"]
    assert set(breakdown.keys()) == {
        "qualification",
        "technical_skills",
        "fresher_eligibility",
        "domain_relevance",
        "location_mode",
        "salary",
        "_coverage",
    }
    assert breakdown["_coverage"]["coverage_pct"] == 100.0
    assert breakdown["salary"]["status"] == "MATCH"
    assert sum(v["score"] for k, v in breakdown.items() if k != "_coverage") == ev1["score_total"]

    # 2. High skill match BUT completed degree required (final-year 2027 NOT accepted) -> NEVER recommended!
    inelig_res = test_client.post(
        "/api/v1/jobs",
        json={
            "company": "SemiWorks India",
            "role_title": "RTL Engineer",
            "location": "Bengaluru",
            "work_mode": "Hybrid",
            "domain": "Semiconductor",
            "salary_min_inr": 45000,
            "required_qualification": "B.E. ECE",
            "requires_completed_degree": True,
            "final_year_accepted": False,
            "fresher_accepted": True,
            "mandatory_skills": ["VLSI", "Verilog"],
            "application_url": "https://semiworks.example/jobs/rtl-1",
        },
    )
    assert inelig_res.status_code == 201
    ev2 = inelig_res.json()["evaluation"]
    assert ev2["status"] == "INELIGIBLE"
    assert ev2["is_recommended"] is False
    assert ev2["suitability_verdict"] == "NOT_RECOMMENDED (INELIGIBLE)"
    assert ev2["score_breakdown"]["qualification"]["status"] == "MISMATCH"

    # 3. Missing salary/skills/location -> UNKNOWN (not MISMATCH), coverage reported, NEEDS_CLARIFICATION
    sparse_res = test_client.post(
        "/api/v1/jobs",
        json={
            "company": "BoardTech Labs",
            "role_title": "Hardware Engineer",
            "required_qualification": "B.E. ECE",
        },
    )
    assert sparse_res.status_code == 201
    ev3 = sparse_res.json()["evaluation"]
    assert ev3["status"] == "NEEDS_CLARIFICATION"
    assert ev3["is_recommended"] is False
    assert ev3["score_breakdown"]["salary"]["status"] == "UNKNOWN"
    assert ev3["score_breakdown"]["_coverage"]["coverage_pct"] < 50.0

    # 4. Eligible job below 50-point threshold -> ELIGIBLE_LOW_FIT (is_recommended=False)
    low_fit = test_client.post(
        "/api/v1/jobs",
        json={
            "company": "Generic Ops",
            "role_title": "Technical Coordinator",
            "domain": "Operations",
            "location": "Pune",
            "work_mode": "Field",
            "salary_max_inr": 15000,
            "required_qualification": "B.E. ECE",
            "final_year_accepted": True,
            "fresher_accepted": True,
        },
    )
    assert low_fit.status_code == 201
    ev4 = low_fit.json()["evaluation"]
    assert ev4["status"] == "ELIGIBLE"
    assert ev4["score_total"] < 50.0
    assert ev4["is_recommended"] is False
    assert ev4["suitability_verdict"] == "ELIGIBLE_LOW_FIT"

    # 5. Invalid salary range rejected with 422
    bad_sal = test_client.post(
        "/api/v1/jobs",
        json={
            "company": "BadSalary Co",
            "role_title": "ECE Trainee",
            "salary_min_inr": 35000,
            "salary_max_inr": 20000,
        },
    )
    assert bad_sal.status_code == 422


def test_duplicate_detection_and_false_merge_prevention(client):
    test_client, _ = client

    first = test_client.post(
        "/api/v1/jobs",
        json={
            "source_name": "official_career_site",
            "company": "ChipDesign Pvt. Ltd.",
            "role_title": "PCB Design Intern",
            "location": "Chennai",
            "application_url": "https://chipdesign.example/careers/pcb-intern?utm_source=web",
            "posted_at": "2026-11-28",
            "required_qualification": "B.E. ECE",
            "final_year_accepted": True,
        },
    )
    assert first.status_code == 201
    assert first.json()["is_duplicate"] is False
    orig_id = first.json()["opportunity"]["id"]

    # Duplicate from another portal with "Private Limited" & different tracking params
    dup = test_client.post(
        "/api/v1/jobs",
        json={
            "source_name": "aggregator_portal",
            "company": "ChipDesign Private Limited",
            "role_title": "PCB Design Intern",
            "location": "Chennai",
            "application_url": "https://chipdesign.example/careers/pcb-intern/?ref=jobboard",
            "posted_at": "2026-12-01",
        },
    )
    assert dup.status_code == 201
    assert dup.json()["is_duplicate"] is True
    assert dup.json()["opportunity"]["id"] == orig_id
    # Original source & posting date preserved
    assert dup.json()["opportunity"]["source_name"] == "official_career_site"
    assert dup.json()["opportunity"]["posted_at"] == "2026-11-28"

    # Different company with same role title -> NOT a duplicate
    diff_co = test_client.post(
        "/api/v1/jobs",
        json={
            "company": "OtherTech Systems",
            "role_title": "PCB Design Intern",
            "location": "Chennai",
        },
    )
    assert diff_co.status_code == 201
    assert diff_co.json()["is_duplicate"] is False

    # Different location at same company -> NOT a duplicate
    diff_loc = test_client.post(
        "/api/v1/jobs",
        json={
            "company": "ChipDesign Pvt. Ltd.",
            "role_title": "PCB Design Intern",
            "location": "Bengaluru",
        },
    )
    assert diff_loc.status_code == 201
    assert diff_loc.json()["is_duplicate"] is False

    # Different role at same company & location -> NOT a duplicate
    diff_role = test_client.post(
        "/api/v1/jobs",
        json={
            "company": "ChipDesign Pvt. Ltd.",
            "role_title": "Hardware Test Engineer",
            "location": "Chennai",
        },
    )
    assert diff_role.status_code == 201
    assert diff_role.json()["is_duplicate"] is False

    # Same source_job_id on same source -> detected as duplicate
    by_sid_1 = test_client.post(
        "/api/v1/jobs",
        json={
            "source_name": "ncs_portal",
            "source_job_id": "NCS-2026-8841",
            "company": "Bharat Electronics",
            "role_title": "Graduate Apprentice (ECE)",
            "location": "Bengaluru",
        },
    )
    assert by_sid_1.status_code == 201
    assert by_sid_1.json()["is_duplicate"] is False

    by_sid_2 = test_client.post(
        "/api/v1/jobs",
        json={
            "source_name": "ncs_portal",
            "source_job_id": "NCS-2026-8841",
            "company": "Bharat Electronics",
            "role_title": "Graduate Apprentice - ECE",
            "location": "Bengaluru, KA",
        },
    )
    assert by_sid_2.status_code == 201
    assert by_sid_2.json()["is_duplicate"] is True
    assert by_sid_2.json()["opportunity"]["id"] == by_sid_1.json()["opportunity"]["id"]


def test_job_list_filters_detail_and_dashboard_ui(client):
    test_client, _ = client

    html = test_client.get("/").text
    assert "addJobForm" in html
    assert "jobsList" in html

    test_client.post(
        "/api/v1/jobs",
        json={
            "company": "EmbedSys",
            "role_title": "Embedded Intern",
            "location": "Chennai",
            "domain": "Embedded",
            "required_qualification": "B.E. ECE",
            "final_year_accepted": True,
            "fresher_accepted": True,
            "mandatory_skills": ["Embedded C"],
            "salary_min_inr": 22000,
        },
    )

    rec = test_client.get("/api/v1/jobs?recommended_only=true")
    assert rec.status_code == 200
    assert len(rec.json()) == 1
    opp_id = rec.json()[0]["opportunity"]["id"]

    detail = test_client.get(f"/api/v1/jobs/{opp_id}")
    assert detail.status_code == 200
    assert detail.json()["evaluation"]["is_recommended"] is True

    assert test_client.get("/api/v1/jobs/99999").status_code == 404
