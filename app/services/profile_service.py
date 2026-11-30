"""User profile service with safe initial seeding."""

from sqlalchemy.orm import Session

from app.models.core import UserProfile
from app.schemas.core import UserProfileUpdate
from app.security.audit import record_audit


def get_or_create_profile(db: Session) -> UserProfile:
    """Return the singleton user profile, seeding initial defaults if absent."""
    profile = db.query(UserProfile).order_by(UserProfile.id.asc()).first()
    if profile is None:
        profile = UserProfile()
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


def update_profile(
    db: Session,
    payload: UserProfileUpdate,
    actor: str = "dashboard",
) -> UserProfile:
    """Update editable user profile fields and log the change."""
    profile = get_or_create_profile(db)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(profile, field, value)

    record_audit(
        db,
        actor=actor,
        action="profile.updated",
        entity_type="user_profile",
        entity_id=profile.id,
        details=f"Updated fields: {', '.join(sorted(updates.keys()))}",
    )
    db.commit()
    db.refresh(profile)
    return profile
