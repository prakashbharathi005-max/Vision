"""Deterministic Strict Job Eligibility Engine (Stage 4.1)."""

import json
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.models.core import CandidateProfile, EligibilityCheck, EligibilityStatus, Resume
from app.schemas.core import EligibilityEvaluateRequest
from app.security.audit import record_audit
from app.services.candidate_service import get_or_create_candidate_profile


def _load_json_list(raw: str) -> list[str]:
    try:
        data = json.loads(raw or "[]")
        return [str(x).strip() for x in data if str(x).strip()]
    except ValueError:
        return []


def _candidate_has_ece_qualification(profile: CandidateProfile) -> bool:
    combined = f"{profile.qualification} {profile.degree} {profile.specialization}".lower()
    return any(k in combined for k in ("ece", "electronics", "b.e", "engineering"))


def _qualification_matches(required_qual: str, profile: CandidateProfile) -> tuple[bool, bool]:
    """
    Return (is_match, is_ambiguous).
    Supports B.E. ECE / Electronics / Engineering; rejects unrelated degrees (e.g. MBBS, Civil-only).
    """
    req = required_qual.strip().lower()
    if not req:
        return True, False

    ece_keywords = (
        "ece",
        "electronics",
        "communication",
        "vlsi",
        "embedded",
        "hardware",
        "b.e",
        "b.tech",
        "bachelor of engineering",
        "any graduate",
        "engineering",
    )
    if any(k in req for k in ece_keywords):
        return _candidate_has_ece_qualification(profile), False

    unrelated_keywords = ("mbbs", "b.pharm", "b.com", "bba", "mba", "civil", "mechanical only", "ca ")
    if any(k in req for k in unrelated_keywords):
        return False, False

    return False, True


def evaluate_eligibility(
    db: Session,
    payload: EligibilityEvaluateRequest,
    actor: str = "dashboard",
) -> EligibilityCheck:
    """
    Deterministically evaluate job requirements against CandidateProfile (and optional Resume).
    Never classifies a 2027 final-year B.E. ECE student as a graduated degree-holder.
    Never lets preferred skills override a failed mandatory requirement.
    """
    profile = get_or_create_candidate_profile(db)
    resume: Optional[Resume] = None
    if payload.resume_id is not None:
        resume = db.get(Resume, payload.resume_id)
        if resume is None:
            from fastapi import HTTPException, status

            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found")

    matched: list[str] = []
    failed: list[str] = []
    missing: list[str] = []

    # Check if job requirements are too sparse to evaluate
    has_any_req = bool(
        payload.required_qualification.strip()
        or payload.requires_completed_degree is not None
        or payload.final_year_accepted is not None
        or payload.min_experience_years is not None
        or payload.mandatory_skills
        or payload.other_mandatory_requirements
    )
    if not has_any_req:
        missing.append("No explicit qualification, degree-completion, or skill requirements provided.")
        check = EligibilityCheck(
            opportunity_id=None,
            resume_id=resume.id if resume else None,
            candidate_profile_id=profile.id,
            status=EligibilityStatus.INSUFFICIENT_INFORMATION.value,
            qualification_verdict="Insufficient job requirements to evaluate.",
            matched_requirements_json="[]",
            failed_requirements_json="[]",
            missing_information_json=json.dumps(missing, ensure_ascii=False),
            explanation=(
                "Cannot determine eligibility because key job requirements (qualification, "
                "degree-completion rule, and mandatory skills) are missing."
            ),
            evidence_json=json.dumps(
                {
                    "candidate_qualification": profile.qualification,
                    "candidate_academic_status": profile.academic_status,
                    "expected_graduation_year": profile.expected_graduation_year,
                },
                ensure_ascii=False,
            ),
        )
        db.add(check)
        db.commit()
        db.refresh(check)
        return check

    # 1. Critical Degree-Pending / Final-Year Rule
    is_final_year = "final" in profile.academic_status.lower() or "pending" in profile.academic_status.lower()
    if is_final_year:
        if payload.requires_completed_degree is True and payload.final_year_accepted is not True:
            failed.append(
                f"Degree completion required: candidate is {profile.academic_status} "
                f"(expected {profile.expected_graduation_year}), and final-year candidates are not accepted."
            )
            qual_verdict = "REJECTED: Completed degree required (degree pending until 2027)."
        elif payload.final_year_accepted is True:
            matched.append(
                f"Final-year eligibility permitted (candidate: {profile.academic_status}, expected {profile.expected_graduation_year})."
            )
            qual_verdict = "PERMITTED: Final-year candidates explicitly accepted."
        else:
            missing.append(
                "Unclear whether final-year (degree pending) candidates are accepted for this role."
            )
            qual_verdict = "AMBIGUOUS: Final-year eligibility not specified."
    else:
        matched.append(f"Academic status: {profile.academic_status}")
        qual_verdict = "VERIFIED"

    # 2. Expected graduation year
    if payload.required_graduation_year is not None:
        if payload.required_graduation_year == profile.expected_graduation_year:
            matched.append(f"Graduation year matches ({profile.expected_graduation_year}).")
        else:
            failed.append(
                f"Graduation year mismatch: role requires {payload.required_graduation_year}, "
                f"candidate expects {profile.expected_graduation_year}."
            )

    # 3. Qualification & Specialization
    if payload.required_qualification.strip():
        q_ok, q_ambig = _qualification_matches(payload.required_qualification, profile)
        if q_ok:
            matched.append(f"Qualification matches: {profile.qualification} ({profile.specialization}).")
        elif q_ambig:
            missing.append(f"Clarify whether '{payload.required_qualification}' accepts {profile.qualification}.")
        else:
            failed.append(
                f"Qualification mismatch: role requires '{payload.required_qualification}', "
                f"candidate has '{profile.qualification} ({profile.specialization})'."
            )

    if payload.allowed_specializations:
        cand_spec = f"{profile.qualification} {profile.specialization}".lower()
        if any(s.strip().lower() in cand_spec or "ece" in s.lower() or "electronics" in s.lower() for s in payload.allowed_specializations):
            matched.append(f"Specialization '{profile.specialization}' is in allowed list.")
        else:
            failed.append(
                f"Specialization mismatch: allowed={payload.allowed_specializations}, "
                f"candidate='{profile.specialization}'."
            )

    # 4. Fresher & Experience
    if payload.fresher_accepted is False:
        failed.append(f"Freshers not accepted (candidate experience: {profile.experience_level}).")
    elif payload.fresher_accepted is True:
        matched.append("Fresher candidates accepted.")

    if payload.min_experience_years is not None:
        if payload.min_experience_years > 0:
            failed.append(
                f"Minimum {payload.min_experience_years} year(s) experience required; candidate is Fresher (0 years)."
            )
        else:
            matched.append("Experience requirement (0 years) satisfied.")

    # 5. Mandatory Technical Skills (combine CandidateProfile + optional Resume skills)
    candidate_skills = set(
        s.lower()
        for s in (
            _load_json_list(profile.technical_skills_json)
            + _load_json_list(profile.programming_skills_json)
        )
    )
    if resume is not None:
        try:
            rdata = json.loads(resume.extracted_data_json or "{}")
            for s in rdata.get("technical_skills", []) + rdata.get("programming_languages", []):
                candidate_skills.add(str(s).strip().lower())
        except ValueError:
            pass

    def _skill_matches(req: str) -> bool:
        req_l = req.lower()
        for cs in candidate_skills:
            if cs == req_l:
                return True
            if len(cs) >= 3 and re.search(rf"\b{re.escape(cs)}\b", req_l):
                return True
            if len(req_l) >= 3 and re.search(rf"\b{re.escape(req_l)}\b", cs):
                return True
        return False

    for req_skill in payload.mandatory_skills:
        skill_clean = req_skill.strip()
        if not skill_clean:
            continue
        if _skill_matches(skill_clean):
            matched.append(f"Mandatory skill matched: {skill_clean}")
        else:
            failed.append(f"Missing mandatory technical skill: {skill_clean}")

    # 6. Preferred skills (informational ONLY - never fail or override mandatory checks)
    for pref in payload.preferred_skills:
        pref_clean = pref.strip()
        if pref_clean and _skill_matches(pref_clean):
            matched.append(f"Preferred skill matched (non-mandatory): {pref_clean}")

    # Final deterministic verdict
    if failed:
        final_status = EligibilityStatus.INELIGIBLE.value
        explanation = (
            f"INELIGIBLE: {len(failed)} mandatory requirement(s) failed. "
            + " ".join(failed)
        )
    elif missing:
        final_status = EligibilityStatus.NEEDS_CLARIFICATION.value
        explanation = (
            "NEEDS_CLARIFICATION: Mandatory requirements did not fail, but critical details "
            "need confirmation: " + " ".join(missing)
        )
    else:
        final_status = EligibilityStatus.ELIGIBLE.value
        explanation = (
            f"ELIGIBLE: All {len(matched)} checked requirement(s) are satisfied for "
            f"{profile.qualification} ({profile.academic_status})."
        )

    evidence = {
        "candidate_qualification": profile.qualification,
        "candidate_specialization": profile.specialization,
        "candidate_academic_status": profile.academic_status,
        "expected_graduation_year": profile.expected_graduation_year,
        "experience_level": profile.experience_level,
        "resume_id": resume.id if resume else None,
    }

    check = EligibilityCheck(
        opportunity_id=None,
        resume_id=resume.id if resume else None,
        candidate_profile_id=profile.id,
        status=final_status,
        qualification_verdict=qual_verdict,
        matched_requirements_json=json.dumps(matched, ensure_ascii=False),
        failed_requirements_json=json.dumps(failed, ensure_ascii=False),
        missing_information_json=json.dumps(missing, ensure_ascii=False),
        explanation=explanation,
        evidence_json=json.dumps(evidence, ensure_ascii=False),
    )
    db.add(check)
    db.flush()
    record_audit(
        db,
        actor=actor,
        action="eligibility.evaluated",
        entity_type="eligibility_check",
        entity_id=check.id,
        details=f"status={final_status}",
    )
    db.commit()
    db.refresh(check)
    return check
