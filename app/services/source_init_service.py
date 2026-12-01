"""Idempotent startup initialization for OfficialSource and JobSource registries (Stage A.2)."""

import logging

from sqlalchemy.orm import Session

from app.services.job_discovery_service import seed_job_sources
from app.services.official_monitor_service import seed_official_sources

logger = logging.getLogger("vision.startup")


def initialize_source_registries(db: Session) -> tuple[int, int]:
    """
    Idempotently initialize OfficialSource and JobSource registries on startup.

    Preserves all user-created sources, modifications, disabled flags, and
    NEEDS_REVIEW statuses. Logs failures safely without exposing secrets.
    """
    try:
        official = seed_official_sources(db)
        job_sources = seed_job_sources(db)
        logger.info(
            "Source registries initialized (official_sources=%d, job_sources=%d).",
            len(official),
            len(job_sources),
        )
        return len(official), len(job_sources)
    except Exception as exc:
        db.rollback()
        logger.error("Source registry initialization failed (%s).", type(exc).__name__)
        return 0, 0
