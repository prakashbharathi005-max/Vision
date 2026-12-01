"""Transparent Job Scoring & Duplicate Detection Service (Stage 4.2)."""

import hashlib
import json
import re
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.core import (
    CandidateProfile,
    EligibilityCheck,
    EligibilityStatus,
    Opportunity,
    Resume,
)
from app.schemas.core import EligibilityEvaluateRequest, OpportunityCreate
from app.security.audit import record_audit
from app.services.candidate_service import get_or_create_candidate_profile
from app.services.eligibility_service import evaluate_eligibility

TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "source", "fbclid", "gclid"}


def _load_json_list(raw: str) -> list[str]:
    try:
        data = json.loads(raw or "[]")
        return [str(x).strip() for x in data if str(x).strip()]
    except ValueError:
        return []


def canonicalize_url(url: str) -> Optional[str]:
    raw = (url or "").strip()
    if not raw:
        return None
    try:
        parsed = urlparse(raw)
    except ValueError:
        return raw
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path.rstrip("/") or ""
    clean_qs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS
    ]
    return urlunparse((scheme, netloc, path, "", urlencode(clean_qs), ""))


def _normalize_company(name: str) -> str:
    s = (name or "").lower().strip()
    s = re.sub(r"\b(private\s+limited|pvt\.?\s*ltd\.?|ltd\.?|llp|inc\.?|llc|corp\.?)\b", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _normalize_text(val: str) -> str:
    s = re.sub(r"[^a-z0-9]+", " ", (val or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def compute_opportunity_dedup_hash(company: str, role_title: str, location: str) -> str:
    norm = f"{_normalize_company(company)}|{_normalize_text(role_title)}|{_normalize_text(location)}"
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:48]


def _skill_in_set(skill: str, candidate_skills: set[str]) -> bool:
    sl = skill.strip().lower()
    if not sl:
        return False
    for cs in candidate_skills:
        if cs == sl:
            return True
        if len(cs) >= 3 and re.search(rf"\b{re.escape(cs)}\b", sl):
            return True
        if len(sl) >= 3 and re.search(rf"\b{re.escape(sl)}\b", cs):
            return True
    return False


def compute_transparent_score(
    opp: Opportunity,
    profile: CandidateProfile,
    eligibility: EligibilityCheck,
    resume: Optional[Resume] = None,
) -> tuple[float, dict[str, Any]]:
    """
    Compute a transparent 0-100 suitability score with per-category contributions,
    explicit MATCH / PARTIAL / MISMATCH / UNKNOWN statuses, and information coverage.
    Never invents missing job requirements or candidate skills.
    """
    breakdown: dict[str, Any] = {}

    # 1. Qualification (25 pts)
    if eligibility.status == EligibilityStatus.ELIGIBLE.value:
        qual_score, qual_status = 25.0, "MATCH"
        qual_reason = "Qualification and degree-pending status satisfy role requirements."
    elif eligibility.status == EligibilityStatus.NEEDS_CLARIFICATION.value:
        qual_score, qual_status = 12.0, "UNKNOWN"
        qual_reason = "Qualification may fit, but final-year/degree rule needs clarification."
    elif eligibility.status == EligibilityStatus.INSUFFICIENT_INFORMATION.value:
        qual_score, qual_status = 0.0, "UNKNOWN"
        qual_reason = "Job did not specify qualification requirements."
    else:
        qual_score, qual_status = 0.0, "MISMATCH"
        qual_reason = "Qualification or mandatory degree-completion requirement failed."
    breakdown["qualification"] = {"score": qual_score, "max": 25, "status": qual_status, "reason": qual_reason}

    # 2. Technical Skills (25 pts)
    cand_skills = {
        s.lower()
        for s in (
            _load_json_list(profile.technical_skills_json)
            + _load_json_list(profile.programming_skills_json)
        )
    }
    if resume is not None:
        try:
            rdata = json.loads(resume.extracted_data_json or "{}")
            for s in rdata.get("technical_skills", []) + rdata.get("programming_languages", []):
                cand_skills.add(str(s).strip().lower())
        except ValueError:
            pass

    job_skills = _load_json_list(opp.mandatory_skills_json) + _load_json_list(opp.preferred_skills_json)
    if not job_skills:
        skill_score, skill_status = 0.0, "UNKNOWN"
        skill_reason = "No technical skills specified in job posting."
    else:
        matched_skills = [s for s in job_skills if _skill_in_set(s, cand_skills)]
        ratio = len(matched_skills) / len(job_skills)
        skill_score = round(25.0 * ratio, 1)
        skill_status = "MATCH" if ratio == 1.0 else ("PARTIAL" if ratio > 0 else "MISMATCH")
        skill_reason = f"Matched {len(matched_skills)}/{len(job_skills)} listed skills ({', '.join(matched_skills) or 'none'})."
    breakdown["technical_skills"] = {"score": skill_score, "max": 25, "status": skill_status, "reason": skill_reason}

    # 3. Fresher / Final-Year Eligibility (20 pts)
    if opp.fresher_accepted is False or (opp.min_experience_years is not None and opp.min_experience_years > 0):
        fresh_score, fresh_status = 0.0, "MISMATCH"
        fresh_reason = "Role requires prior work experience or excludes freshers."
    elif opp.final_year_accepted is True and opp.fresher_accepted is not False:
        fresh_score, fresh_status = 20.0, "MATCH"
        fresh_reason = "Explicitly welcomes final-year / fresher candidates."
    elif opp.fresher_accepted is True:
        fresh_score, fresh_status = 15.0, "PARTIAL"
        fresh_reason = "Fresher-friendly; final-year acceptance not explicitly stated."
    else:
        fresh_score, fresh_status = 0.0, "UNKNOWN"
        fresh_reason = "Fresher and final-year eligibility not specified."
    breakdown["fresher_eligibility"] = {"score": fresh_score, "max": 20, "status": fresh_status, "reason": fresh_reason}

    # 4. Domain & Role Relevance (15 pts)
    pref_domains = [d.lower() for d in _load_json_list(profile.preferred_domains_json)]
    role_text = f"{opp.role_title} {opp.domain} {opp.description_excerpt}".lower()
    matched_domains = [d for d in pref_domains if d in role_text]
    if matched_domains:
        dom_score, dom_status = 15.0, "MATCH"
        dom_reason = f"Matches preferred ECE/hardware domain(s): {', '.join(matched_domains)}."
    elif any(k in role_text for k in ("ece", "electronics", "hardware", "vlsi", "pcb", "embedded", "semiconductor")):
        dom_score, dom_status = 12.0, "MATCH"
        dom_reason = "Relevant to core ECE / hardware / embedded engineering."
    elif not opp.domain and not opp.description_excerpt:
        dom_score, dom_status = 0.0, "UNKNOWN"
        dom_reason = "Role domain details are sparse or not specified."
    else:
        dom_score, dom_status = 0.0, "MISMATCH"
        dom_reason = "Role domain does not clearly match preferred ECE/hardware/VLSI/embedded tracks."
    breakdown["domain_relevance"] = {"score": dom_score, "max": 15, "status": dom_status, "reason": dom_reason}

    # 5. Location & Work Mode (10 pts)
    pref_locs = [l.lower() for l in _load_json_list(profile.preferred_locations_json)]
    pref_modes = [m.lower() for m in _load_json_list(profile.preferred_work_modes_json)]
    loc_text = (opp.location or "").lower()
    mode_text = (opp.work_mode or "").lower()
    loc_ok = bool(loc_text and any(l in loc_text for l in pref_locs)) or mode_text == "remote"
    mode_ok = bool(mode_text and any(m in mode_text for m in pref_modes))
    if not loc_text and not mode_text:
        loc_score, loc_status = 0.0, "UNKNOWN"
        loc_reason = "Location and work mode not specified."
    elif loc_ok and (mode_ok or not mode_text):
        loc_score, loc_status = 10.0, "MATCH"
        loc_reason = f"Location '{opp.location or opp.work_mode}' matches preferences."
    elif loc_ok or mode_ok:
        loc_score, loc_status = 6.0, "PARTIAL"
        loc_reason = "Partially matches preferred location or work mode."
    else:
        loc_score, loc_status = 2.0, "MISMATCH"
        loc_reason = f"Location '{opp.location}' / mode '{opp.work_mode}' outside primary preferences."
    breakdown["location_mode"] = {"score": loc_score, "max": 10, "status": loc_status, "reason": loc_reason}

    # 6. Salary (5 pts)
    min_target = profile.minimum_salary_inr or 20000
    sal_ref = opp.salary_max_inr if opp.salary_max_inr is not None else opp.salary_min_inr
    if sal_ref is None:
        sal_score, sal_status = 0.0, "UNKNOWN"
        sal_reason = "Salary not specified in job posting."
    elif sal_ref >= min_target:
        sal_score, sal_status = 5.0, "MATCH"
        sal_reason = f"Salary ({sal_ref} INR/mo) meets or exceeds target ({min_target} INR/mo)."
    else:
        sal_score, sal_status = 1.0, "MISMATCH"
        sal_reason = f"Salary ({sal_ref} INR/mo) is below target ({min_target} INR/mo)."
    breakdown["salary"] = {"score": sal_score, "max": 5, "status": sal_status, "reason": sal_reason}

    categories = ("qualification", "technical_skills", "fresher_eligibility", "domain_relevance", "location_mode", "salary")
    missing_fields = [k for k in categories if breakdown[k]["status"] == "UNKNOWN"]
    known_count = len(categories) - len(missing_fields)
    breakdown["_coverage"] = {
        "known_fields": known_count,
        "total_fields": len(categories),
        "coverage_pct": round((known_count / len(categories)) * 100.0, 1),
        "missing_fields": missing_fields,
    }

    total = round(sum(breakdown[k]["score"] for k in categories), 1)
    return total, breakdown


def evaluate_opportunity(
    db: Session,
    opportunity_id: int,
    *,
    resume_id: Optional[int] = None,
    actor: str = "dashboard",
) -> EligibilityCheck:
    opp = db.get(Opportunity, opportunity_id)
    if opp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Opportunity not found")

    profile = get_or_create_candidate_profile(db)
    if resume_id is None:
        primary_resume = db.query(Resume).filter(Resume.is_primary.is_(True)).first()
        resume_id = primary_resume.id if primary_resume else None
    resume = db.get(Resume, resume_id) if resume_id else None

    elig_req = EligibilityEvaluateRequest(
        resume_id=resume_id,
        required_qualification=opp.required_qualification,
        requires_completed_degree=opp.requires_completed_degree,
        final_year_accepted=opp.final_year_accepted,
        fresher_accepted=opp.fresher_accepted,
        min_experience_years=opp.min_experience_years,
        mandatory_skills=_load_json_list(opp.mandatory_skills_json),
        preferred_skills=_load_json_list(opp.preferred_skills_json),
    )
    chk = evaluate_eligibility(db, elig_req, actor=actor)
    score_total, breakdown = compute_transparent_score(opp, profile, chk, resume=resume)

    # Strict separation: INELIGIBLE / NEEDS_CLARIFICATION / INSUFFICIENT_INFORMATION are NEVER recommended
    if chk.status == EligibilityStatus.INELIGIBLE.value:
        is_recommended = False
        suitability_verdict = "NOT_RECOMMENDED (INELIGIBLE)"
    elif chk.status == EligibilityStatus.NEEDS_CLARIFICATION.value:
        is_recommended = False
        suitability_verdict = "HOLD_NEEDS_CLARIFICATION"
    elif chk.status == EligibilityStatus.INSUFFICIENT_INFORMATION.value:
        is_recommended = False
        suitability_verdict = "HOLD_INSUFFICIENT_INFORMATION"
    else:
        is_recommended = score_total >= 50.0
        suitability_verdict = "RECOMMENDED" if is_recommended else "ELIGIBLE_LOW_FIT"

    chk.opportunity_id = opp.id
    chk.score_total = score_total
    chk.score_breakdown_json = json.dumps(breakdown, ensure_ascii=False)
    chk.suitability_verdict = suitability_verdict
    chk.is_recommended = is_recommended
    db.commit()
    db.refresh(chk)
    return chk


def create_or_detect_duplicate_opportunity(
    db: Session,
    payload: OpportunityCreate,
    *,
    actor: str = "dashboard",
) -> tuple[Opportunity, EligibilityCheck, bool]:
    """
    Create a new Opportunity or detect an existing duplicate.
    Returns (opportunity, latest_evaluation, is_duplicate).
    """
    canon_url = canonicalize_url(payload.application_url)
    dedup_hash = compute_opportunity_dedup_hash(
        payload.company,
        payload.role_title,
        payload.location,
    )

    existing = db.query(Opportunity).filter(Opportunity.dedup_hash == dedup_hash).first()
    if existing is None and canon_url:
        # Match by canonical URL only if company also matches (avoids false merges on generic career root URLs)
        by_url = db.query(Opportunity).filter(Opportunity.canonical_url == canon_url).all()
        for cand in by_url:
            if _normalize_company(cand.company) == _normalize_company(payload.company) and _normalize_text(cand.role_title) == _normalize_text(payload.role_title):
                existing = cand
                break
    if existing is None and payload.source_job_id.strip():
        existing = (
            db.query(Opportunity)
            .filter(
                Opportunity.source_name == payload.source_name,
                Opportunity.source_job_id == payload.source_job_id.strip(),
            )
            .first()
        )

    if existing is not None:
        latest_eval = (
            db.query(EligibilityCheck)
            .filter(EligibilityCheck.opportunity_id == existing.id)
            .order_by(EligibilityCheck.evaluated_at.desc(), EligibilityCheck.id.desc())
            .first()
        )
        if latest_eval is None:
            latest_eval = evaluate_opportunity(db, existing.id, actor=actor)
        return existing, latest_eval, True

    opp = Opportunity(
        source_name=payload.source_name.strip() or "manual",
        source_job_id=payload.source_job_id.strip(),
        company=payload.company.strip(),
        role_title=payload.role_title.strip(),
        location=payload.location.strip(),
        work_mode=payload.work_mode.strip(),
        job_type=payload.job_type.strip() or "Full-time",
        domain=payload.domain.strip(),
        salary_min_inr=payload.salary_min_inr,
        salary_max_inr=payload.salary_max_inr,
        salary_text=payload.salary_text.strip(),
        required_qualification=payload.required_qualification.strip(),
        requires_completed_degree=payload.requires_completed_degree,
        final_year_accepted=payload.final_year_accepted,
        fresher_accepted=payload.fresher_accepted,
        min_experience_years=payload.min_experience_years,
        mandatory_skills_json=json.dumps(payload.mandatory_skills, ensure_ascii=False),
        preferred_skills_json=json.dumps(payload.preferred_skills, ensure_ascii=False),
        application_url=payload.application_url.strip(),
        canonical_url=canon_url,
        dedup_hash=dedup_hash,
        posted_at=payload.posted_at.strip() or "unknown",
        deadline=payload.deadline.strip() or "unknown",
        description_excerpt=payload.description_excerpt.strip()[:1000],
    )
    db.add(opp)
    db.flush()
    record_audit(
        db,
        actor=actor,
        action="opportunity.created",
        entity_type="opportunity",
        entity_id=opp.id,
        details=f"{opp.company} - {opp.role_title} ({opp.source_name})",
    )
    db.commit()
    db.refresh(opp)

    evaluation = evaluate_opportunity(db, opp.id, actor=actor)
    return opp, evaluation, False
