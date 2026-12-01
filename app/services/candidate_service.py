"""Candidate Profile Service for Job Intelligence (Stage 4.1)."""

import json
from sqlalchemy.orm import Session

from app.models.core import CandidateProfile
from app.schemas.core import CandidateProfileUpdate
from app.security.audit import record_audit

LIST_FIELD_MAP = {
    "technical_skills": "technical_skills_json",
    "programming_skills": "programming_skills_json",
    "projects": "projects_json",
    "internships": "internships_json",
    "certifications": "certifications_json",
    "preferred_domains": "preferred_domains_json",
    "preferred_locations": "preferred_locations_json",
    "preferred_work_modes": "preferred_work_modes_json",
}


def get_or_create_candidate_profile(db: Session) -> CandidateProfile:
    """Return the singleton candidate profile, seeding known non-sensitive defaults."""
    profile = db.query(CandidateProfile).order_by(CandidateProfile.id.asc()).first()
    if profile is None:
        profile = CandidateProfile()
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


def update_candidate_profile(
    db: Session,
    payload: CandidateProfileUpdate,
    actor: str = "dashboard",
) -> CandidateProfile:
    profile = get_or_create_candidate_profile(db)
    updates = payload.model_dump(exclude_unset=True)
    updated_keys: list[str] = []

    for field, value in updates.items():
        if field in LIST_FIELD_MAP:
            setattr(profile, LIST_FIELD_MAP[field], json.dumps(value, ensure_ascii=False))
        else:
            setattr(profile, field, value)
        updated_keys.append(field)

    record_audit(
        db,
        actor=actor,
        action="candidate_profile.updated",
        entity_type="candidate_profile",
        entity_id=profile.id,
        details=f"Updated fields: {', '.join(sorted(updated_keys))}",
    )
    db.commit()
    db.refresh(profile)
    return profile
