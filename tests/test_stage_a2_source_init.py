"""Stage A.2 tests: Automatic Idempotent Source Registry Initialization."""

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app import main as app_main
from app.database import Base, create_db_engine
from app.models.core import JobSource, OfficialSource
from app.scheduler.runner import start_scheduler, stop_scheduler
from app.services.source_init_service import initialize_source_registries


def _isolated_session_factory(tmp_path: Path, name: str = "stage_a2.db"):
    db_file = tmp_path / name
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    return engine, factory


def test_lifespan_initializes_registries_idempotently_and_preserves_ncs_and_edits(tmp_path: Path, monkeypatch):
    engine, TestingSessionLocal = _isolated_session_factory(tmp_path, "lifespan.db")
    monkeypatch.setattr(app_main, "engine", engine)
    monkeypatch.setattr(app_main, "SessionLocal", TestingSessionLocal)

    # First startup populates both registries automatically
    with TestClient(app_main.app):
        pass

    with TestingSessionLocal() as db:
        official_count = db.query(OfficialSource).count()
        job_count = db.query(JobSource).count()
        assert official_count > 0
        assert job_count > 0

        ncs = db.query(JobSource).filter(JobSource.source_url == "https://www.ncs.gov.in/").first()
        assert ncs is not None
        assert ncs.is_enabled is False
        assert ncs.compliance_status == "NEEDS_REVIEW"

        # Modify an official source (disable it) & add a user-created JobSource
        first_official = db.query(OfficialSource).order_by(OfficialSource.id.asc()).first()
        first_official.is_enabled = False
        first_official.name = "Custom Renamed Official Source"
        db.add(
            JobSource(
                name="Custom User RSS",
                source_url="https://careers.example.org/jobs.xml",
                source_type="company_rss",
                allowed_domain="careers.example.org",
                access_method="rss",
                is_enabled=False,
                compliance_status="APPROVED",
                min_interval_seconds=3600,
            )
        )
        db.commit()

    # Repeated startup must not duplicate or overwrite user edits/disabled flags
    with TestClient(app_main.app):
        pass

    with TestingSessionLocal() as db:
        assert db.query(OfficialSource).count() == official_count
        assert db.query(JobSource).count() == job_count + 1

        edited = db.query(OfficialSource).order_by(OfficialSource.id.asc()).first()
        assert edited.is_enabled is False
        assert edited.name == "Custom Renamed Official Source"

        custom_js = db.query(JobSource).filter(JobSource.source_url == "https://careers.example.org/jobs.xml").first()
        assert custom_js is not None
        assert custom_js.is_enabled is False

        ncs = db.query(JobSource).filter(JobSource.source_url == "https://www.ncs.gov.in/").first()
        assert ncs.is_enabled is False
        assert ncs.compliance_status == "NEEDS_REVIEW"

    engine.dispose()


def test_scheduler_startup_initializes_registries_without_dashboard(tmp_path: Path):
    engine, TestingSessionLocal = _isolated_session_factory(tmp_path, "sched_init.db")
    lock_file = tmp_path / "sched.lock"

    scheduler, lock = start_scheduler(session_factory=TestingSessionLocal, lock_path=lock_file)
    try:
        with TestingSessionLocal() as db:
            assert db.query(OfficialSource).count() > 0
            ncs = db.query(JobSource).filter(JobSource.source_url == "https://www.ncs.gov.in/").first()
            assert ncs is not None
            assert ncs.is_enabled is False
            assert ncs.compliance_status == "NEEDS_REVIEW"
    finally:
        stop_scheduler(scheduler, lock)
        engine.dispose()


def test_source_init_logs_failure_safely_without_secrets(caplog):
    class BrokenSession:
        def query(self, *_args, **_kwargs):
            raise RuntimeError("db error with secret=topsecret_value")

        def rollback(self):
            pass

    official_n, job_n = initialize_source_registries(BrokenSession())
    assert (official_n, job_n) == (0, 0)
    assert "topsecret_value" not in caplog.text
