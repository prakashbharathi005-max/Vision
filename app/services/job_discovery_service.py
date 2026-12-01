"""Job Discovery Engine for Official & Permitted Public Sources (Stage 4.3)."""

from datetime import datetime, timedelta, timezone
import ipaddress
import json
import re
import threading
from typing import Any, Optional
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from fastapi import HTTPException, status
import requests
from sqlalchemy.orm import Session

from app.integrations.web_sources.registry import is_domain_allowed
from app.models.core import (
    JobDiscoveryRun,
    JobSource,
    NotificationPriority,
    Opportunity,
)
from app.schemas.core import JobSourceCreate, JobSourceUpdate, OpportunityCreate
from app.security.audit import record_audit
from app.services.job_scoring_service import create_or_detect_duplicate_opportunity
from app.services.notification_service import create_notification
from app.services.official_monitor_service import (
    MonitorSecurityError,
    safe_fetch_url,
    sanitize_untrusted_text,
)

_SCAN_LOCK = threading.Lock()

KNOWN_SKILL_TOKENS = (
    "vlsi",
    "verilog",
    "systemverilog",
    "pcb",
    "pcb design",
    "embedded c",
    "embedded systems",
    "ece",
    "hardware",
    "semiconductor",
    "microcontrollers",
    "fpga",
    "python",
    "c++",
    "kicad",
    "altium",
)

DEFAULT_JOB_SOURCES = (
    {
        "name": "National Career Service (NCS)",
        "source_url": "https://www.ncs.gov.in/",
        "source_type": "government_portal",
        "allowed_domain": "ncs.gov.in",
        "access_method": "html",
        "is_enabled": False,
        "compliance_status": "NEEDS_REVIEW",
        "min_interval_seconds": 3600,
    },
)


def _validate_safe_public_url(source_url: str, allowed_domain: str) -> None:
    if not is_domain_allowed(source_url, allowed_domain):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="source_url must be HTTPS and match allowed_domain.",
        )
    host = (urlparse(source_url).hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Localhost URLs are blocked (SSRF guard).")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Private IP URLs are blocked (SSRF guard).")
    except ValueError:
        pass


def seed_job_sources(db: Session) -> list[JobSource]:
    existing = {r.source_url for r in db.query(JobSource).all()}
    added = False
    for spec in DEFAULT_JOB_SOURCES:
        if spec["source_url"] not in existing:
            db.add(JobSource(**spec))
            added = True
    if added:
        db.commit()
    return db.query(JobSource).order_by(JobSource.id.asc()).all()


def create_job_source(db: Session, payload: JobSourceCreate, actor: str = "dashboard") -> JobSource:
    _validate_safe_public_url(payload.source_url, payload.allowed_domain)
    if db.query(JobSource).filter(JobSource.source_url == payload.source_url.strip()).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Job source URL already registered.")
    src = JobSource(
        name=payload.name.strip(),
        source_url=payload.source_url.strip(),
        source_type=payload.source_type,
        allowed_domain=payload.allowed_domain.strip().lower(),
        access_method=payload.access_method,
        is_enabled=payload.is_enabled,
        compliance_status=payload.compliance_status,
        min_interval_seconds=payload.min_interval_seconds,
    )
    db.add(src)
    db.flush()
    record_audit(db, actor=actor, action="job_source.created", entity_type="job_source", entity_id=src.id, details=src.name)
    db.commit()
    db.refresh(src)
    return src


def update_job_source(db: Session, source_id: int, payload: JobSourceUpdate, actor: str = "dashboard") -> JobSource:
    src = db.get(JobSource, source_id)
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job source not found")
    updates = payload.model_dump(exclude_unset=True)
    for k, v in updates.items():
        setattr(src, k, v)
    record_audit(db, actor=actor, action="job_source.updated", entity_type="job_source", entity_id=src.id, details=f"Fields: {', '.join(sorted(updates))}")
    db.commit()
    db.refresh(src)
    return src


def _extract_skills_from_text(text: str) -> list[str]:
    lower = text.lower()
    found = []
    for tok in KNOWN_SKILL_TOKENS:
        if re.search(rf"\b{re.escape(tok)}\b", lower):
            found.append(tok.upper() if tok in {"vlsi", "pcb", "ece", "fpga"} else tok.title())
    return sorted(set(found))


def _extract_salary_inr(text: str) -> tuple[Optional[int], Optional[int], str]:
    m = re.search(r"(?:₹|rs\.?|inr)\s*([\d,]{4,7})(?:\s*[-–to]+\s*(?:₹|rs\.?|inr)?\s*([\d,]{4,7}))?", text, flags=re.IGNORECASE)
    if not m:
        return None, None, ""
    s_min = int(m.group(1).replace(",", ""))
    s_max = int(m.group(2).replace(",", "")) if m.group(2) else s_min
    if s_min > s_max:
        s_min, s_max = s_max, s_min
    return s_min, s_max, m.group(0)[:100]


def _normalize_extracted_posting(raw: dict[str, Any], source: JobSource) -> Optional[OpportunityCreate]:
    title = sanitize_untrusted_text(str(raw.get("role_title") or raw.get("title") or ""), max_len=190)
    company = sanitize_untrusted_text(str(raw.get("company") or source.name), max_len=150)
    if not title or len(title) < 3:
        return None

    desc = sanitize_untrusted_text(str(raw.get("description") or ""), max_len=900)
    combined = f"{title} {desc}".lower()

    # Never label fresher/final-year unless source text/fields explicitly support it
    fresher_val = raw.get("fresher_accepted")
    if fresher_val is None and any(w in combined for w in ("fresher", "graduate engineer trainee", "0 years", "0-1 year")):
        fresher_val = True

    final_year_val = raw.get("final_year_accepted")
    if final_year_val is None and any(w in combined for w in ("final year", "final-year", "2027 batch", "2027 graduate")):
        final_year_val = True

    req_completed = raw.get("requires_completed_degree")
    if req_completed is None and any(w in combined for w in ("degree completed", "must have graduated", "only graduates")):
        req_completed = True

    s_min = raw.get("salary_min_inr")
    s_max = raw.get("salary_max_inr")
    s_text = sanitize_untrusted_text(str(raw.get("salary_text") or ""), max_len=100)
    if s_min is None and desc:
        s_min, s_max, s_text = _extract_salary_inr(desc)

    skills = raw.get("mandatory_skills") or _extract_skills_from_text(f"{title} {desc}")
    app_url = str(raw.get("application_url") or raw.get("url") or source.source_url).strip()
    if app_url and not is_domain_allowed(app_url, source.allowed_domain):
        app_url = source.source_url

    return OpportunityCreate(
        source_name=source.name,
        source_job_id=sanitize_untrusted_text(str(raw.get("source_job_id") or raw.get("id") or ""), max_len=100),
        company=company or source.name,
        role_title=title,
        location=sanitize_untrusted_text(str(raw.get("location") or ""), max_len=150),
        work_mode=sanitize_untrusted_text(str(raw.get("work_mode") or ""), max_len=60),
        job_type=sanitize_untrusted_text(str(raw.get("job_type") or "Full-time"), max_len=60),
        domain=sanitize_untrusted_text(str(raw.get("domain") or ""), max_len=100),
        salary_min_inr=s_min,
        salary_max_inr=s_max,
        salary_text=s_text,
        required_qualification=sanitize_untrusted_text(str(raw.get("required_qualification") or ""), max_len=180),
        requires_completed_degree=req_completed,
        final_year_accepted=final_year_val,
        fresher_accepted=fresher_val,
        min_experience_years=raw.get("min_experience_years"),
        mandatory_skills=skills,
        preferred_skills=raw.get("preferred_skills") or [],
        application_url=app_url,
        posted_at=sanitize_untrusted_text(str(raw.get("posted_at") or "unknown"), max_len=60),
        deadline=sanitize_untrusted_text(str(raw.get("deadline") or "unknown"), max_len=60),
        description_excerpt=f"[UNTRUSTED_EXTERNAL_DATA] {desc}"[:950],
    )


def parse_api_or_json_feed(raw_bytes: bytes, source: JobSource) -> list[OpportunityCreate]:
    payload = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    items = payload if isinstance(payload, list) else payload.get("jobs", payload.get("results", []))
    out: list[OpportunityCreate] = []
    for item in items[:50]:
        if isinstance(item, dict):
            parsed = _normalize_extracted_posting(item, source)
            if parsed is not None:
                out.append(parsed)
    return out


def parse_rss_feed(raw_bytes: bytes, source: JobSource) -> list[OpportunityCreate]:
    xml_text = raw_bytes.decode("utf-8", errors="replace")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)\b", xml_text, flags=re.IGNORECASE):
        raise MonitorSecurityError("Unsafe XML DTD/ENTITY declaration rejected.")
    root = ET.fromstring(xml_text)
    out: list[OpportunityCreate] = []
    for item in root.findall(".//item")[:50]:
        raw = {
            "title": (item.findtext("title") or "").strip(),
            "url": (item.findtext("link") or "").strip(),
            "description": (item.findtext("description") or "").strip(),
            "posted_at": (item.findtext("pubDate") or "unknown").strip(),
            "source_job_id": (item.findtext("guid") or "").strip(),
        }
        parsed = _normalize_extracted_posting(raw, source)
        if parsed is not None:
            out.append(parsed)
    return out


def parse_html_job_listings(raw_bytes: bytes, source: JobSource) -> list[OpportunityCreate]:
    soup = BeautifulSoup(raw_bytes.decode("utf-8", errors="replace"), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    out: list[OpportunityCreate] = []
    cards = soup.select(".job-card, article.job, .career-item, tr.job-row")
    if cards:
        for card in cards[:50]:
            title_el = card.select_one("h2, h3, .job-title, a")
            comp_el = card.select_one(".company")
            loc_el = card.select_one(".location")
            link_el = card.select_one("a[href]")
            raw = {
                "title": title_el.get_text(" ", strip=True) if title_el else "",
                "company": comp_el.get_text(" ", strip=True) if comp_el else source.name,
                "location": loc_el.get_text(" ", strip=True) if loc_el else "",
                "description": card.get_text(" ", strip=True),
                "url": urljoin(source.source_url, link_el["href"]) if link_el else source.source_url,
            }
            parsed = _normalize_extracted_posting(raw, source)
            if parsed is not None:
                out.append(parsed)
    return out


def _enrich_existing_opportunity(existing: Opportunity, incoming: OpportunityCreate) -> bool:
    """Safely fill missing/unknown fields on an existing Opportunity without overwriting useful data."""
    changed = False
    if (not existing.deadline or existing.deadline == "unknown") and incoming.deadline and incoming.deadline != "unknown":
        existing.deadline = incoming.deadline
        changed = True
    if existing.salary_min_inr is None and incoming.salary_min_inr is not None:
        existing.salary_min_inr = incoming.salary_min_inr
        existing.salary_max_inr = incoming.salary_max_inr
        existing.salary_text = incoming.salary_text
        changed = True
    if not existing.work_mode and incoming.work_mode:
        existing.work_mode = incoming.work_mode
        changed = True
    if not existing.domain and incoming.domain:
        existing.domain = incoming.domain
        changed = True
    return changed


def scan_job_source(
    db: Session,
    source_id: int,
    *,
    http_session: Optional[requests.Session] = None,
    force: bool = False,
    now_utc: Optional[datetime] = None,
) -> JobDiscoveryRun:
    now = now_utc or datetime.now(timezone.utc)
    src = db.get(JobSource, source_id)
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job source not found")

    if not src.is_enabled or src.compliance_status != "PERMITTED":
        run = JobDiscoveryRun(
            source_id=src.id,
            status="BLOCKED",
            error_message=f"Source disabled or compliance={src.compliance_status}",
            started_at=now,
            finished_at=now,
        )
        db.add(run)
        db.commit()
        return run

    if not force and src.last_checked_at is not None:
        last_chk = src.last_checked_at.replace(tzinfo=timezone.utc) if src.last_checked_at.tzinfo is None else src.last_checked_at
        if (now - last_chk) < timedelta(seconds=src.min_interval_seconds):
            run = JobDiscoveryRun(
                source_id=src.id,
                status="RATE_LIMITED",
                error_message="Minimum scan interval has not elapsed.",
                started_at=now,
                finished_at=now,
            )
            db.add(run)
            db.commit()
            return run

    run = JobDiscoveryRun(source_id=src.id, status="RUNNING", started_at=now)
    db.add(run)
    db.commit()
    db.refresh(run)

    src.last_checked_at = now
    session = http_session or requests.Session()

    try:
        kind = "json" if src.access_method in {"api", "structured_json"} else ("xml" if src.access_method == "rss" else "html")
        raw_bytes, _, _ = safe_fetch_url(
            src.source_url,
            src.allowed_domain,
            http_session=session,
            expected_kind=kind,
        )
    except MonitorSecurityError as sec_exc:
        if "robots.txt" in str(sec_exc).lower():
            src.compliance_status = "PROHIBITED_ROBOTS"
            src.is_enabled = False
        src.last_scan_status = "BLOCKED"
        src.last_error = str(sec_exc)[:400]
        run.status = "BLOCKED"
        run.error_message = src.last_error
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run
    except requests.HTTPError as http_exc:
        code = getattr(getattr(http_exc, "response", None), "status_code", None)
        if code == 429:
            retry_after = getattr(http_exc.response, "headers", {}).get("Retry-After", "unknown")
            src.last_scan_status = "RATE_LIMITED"
            src.last_error = f"HTTP 429 Too Many Requests (Retry-After: {retry_after})"
            run.status = "RATE_LIMITED"
        else:
            src.last_scan_status = "ERROR"
            src.last_error = f"HTTP {code}"
            run.status = "FAILED"
        run.error_message = src.last_error
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:
        src.last_scan_status = "ERROR"
        src.last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
        run.status = "FAILED"
        run.error_message = src.last_error
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run

    try:
        if src.access_method in {"api", "structured_json"}:
            postings = parse_api_or_json_feed(raw_bytes, src)
        elif src.access_method == "rss":
            postings = parse_rss_feed(raw_bytes, src)
        else:
            postings = parse_html_job_listings(raw_bytes, src)

        run.jobs_found = len(postings)
        for p in postings:
            opp, evaluation, is_dup = create_or_detect_duplicate_opportunity(db, p, actor="job_discovery")
            opp.last_verified_at = now
            if is_dup:
                if _enrich_existing_opportunity(opp, p):
                    opp.discovery_state = "UPDATED"
                    run.updated_jobs += 1
                else:
                    run.duplicate_jobs += 1
            else:
                opp.discovery_state = "NEW"
                run.new_jobs += 1
                if evaluation.is_recommended:
                    create_notification(
                        db,
                        title=f"Recommended Job: {opp.role_title} at {opp.company}",
                        message=(
                            f"Location: {opp.location or 'Unspecified'}\n"
                            f"Eligibility: {evaluation.status} | Score: {evaluation.score_total}/100\n"
                            f"Apply URL: {opp.application_url}"
                        ),
                        channel="dashboard",
                        source_agent="job_agent",
                        priority=NotificationPriority.HIGH.value,
                        idempotency_key=f"job-rec-{opp.dedup_hash}",
                    )
        src.last_success_at = now
        src.last_scan_status = "COMPLETED"
        src.last_error = ""
        run.status = "COMPLETED"
        run.finished_at = datetime.now(timezone.utc)
        record_audit(
            db,
            actor="job_discovery",
            action="job_discovery.scan_completed",
            entity_type="job_source",
            entity_id=src.id,
            details=f"found={run.jobs_found}, new={run.new_jobs}, dup={run.duplicate_jobs}",
        )
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:
        src.last_scan_status = "ERROR"
        src.last_error = f"ParseError({type(exc).__name__})"
        run.status = "FAILED"
        run.error_message = src.last_error
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run


def run_job_discovery_scan(
    db: Session,
    *,
    source_id: Optional[int] = None,
    http_session: Optional[requests.Session] = None,
    force: bool = False,
    now_utc: Optional[datetime] = None,
) -> list[JobDiscoveryRun]:
    """Run discovery scan with concurrent-scan protection."""
    if not _SCAN_LOCK.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A job discovery scan is already in progress.",
        )
    try:
        active_run = db.query(JobDiscoveryRun).filter(JobDiscoveryRun.status == "RUNNING").first()
        if active_run is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A job discovery scan is already running in database.",
            )
        sources = seed_job_sources(db)
        targets = [s for s in sources if source_id is None or s.id == source_id]
        if source_id is not None and not targets:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job source not found")
        return [
            scan_job_source(db, s.id, http_session=http_session, force=force, now_utc=now_utc)
            for s in targets
        ]
    finally:
        _SCAN_LOCK.release()
