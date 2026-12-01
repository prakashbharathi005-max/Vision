"""Official source monitoring, PDF extraction, and change-detection service (Stage 3.3)."""

from datetime import datetime, timedelta, timezone
import hashlib
import re
from typing import Optional
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
import fitz  # PyMuPDF
import requests
from sqlalchemy.orm import Session

from app.integrations.web_sources.registry import (
    VERIFIED_OFFICIAL_SOURCES,
    is_domain_allowed,
)
from app.models.core import (
    NotificationPriority,
    OfficialNotice,
    OfficialSource,
    SourceCheckLog,
)
from app.security.audit import record_audit
from app.services.notification_service import create_notification

USER_AGENT = "VISION-Personal-Monitor/0.3 (+local-private-assistant)"
MAX_HTML_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_PDF_BYTES = 5 * 1024 * 1024   # 5 MB
REQUEST_TIMEOUT_SECONDS = 10
MAX_REDIRECTS = 3

INJECTION_PATTERNS = (
    r"ignore\s+previous\s+instructions",
    r"ignore\s+all\s+instructions",
    r"override\s+system\s+prompt",
    r"you\s+are\s+now\s+",
    r"<\s*script\b",
)


class MonitorSecurityError(Exception):
    """Raised when a URL, redirect, robots.txt, or file type violates security policy."""


def sanitize_untrusted_text(raw: str, max_len: int = 1200) -> str:
    """Strip control chars and neutralize prompt-injection phrases in external text."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", raw or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    for pat in INJECTION_PATTERNS:
        cleaned = re.sub(pat, "[FILTERED_UNTRUSTED_PHRASE]", cleaned, flags=re.IGNORECASE)
    return cleaned[:max_len]


def seed_official_sources(db: Session) -> list[OfficialSource]:
    """Idempotently register all verified official government sources."""
    existing_urls = {row.official_url for row in db.query(OfficialSource).all()}
    added = False
    for spec in VERIFIED_OFFICIAL_SOURCES:
        if spec.official_url not in existing_urls:
            db.add(
                OfficialSource(
                    body_name=spec.body_name,
                    name=spec.name,
                    official_url=spec.official_url,
                    allowed_domain=spec.allowed_domain,
                    category=spec.category,
                    is_official=True,
                    is_enabled=True,
                )
            )
            added = True
    if added:
        db.commit()
    return db.query(OfficialSource).order_by(OfficialSource.id.asc()).all()


def _check_robots_txt(url: str, allowed_domain: str, http_session: requests.Session) -> None:
    parsed = urlparse(url)
    robots_url = f"https://{parsed.netloc}/robots.txt"
    if not is_domain_allowed(robots_url, allowed_domain):
        raise MonitorSecurityError("Invalid domain for robots.txt")
    try:
        resp = http_session.get(
            robots_url,
            headers={"User-Agent": USER_AGENT},
            timeout=5,
            allow_redirects=False,
        )
        if resp.status_code == 200 and resp.text:
            rp = RobotFileParser()
            rp.parse(resp.text.splitlines())
            if not rp.can_fetch(USER_AGENT, url):
                raise MonitorSecurityError(f"Blocked by robots.txt on {parsed.netloc}")
    except MonitorSecurityError:
        raise
    except requests.RequestException:
        # If robots.txt is unreachable or 404, proceed cautiously within rate limits
        return


def safe_fetch_url(
    url: str,
    allowed_domain: str,
    *,
    http_session: Optional[requests.Session] = None,
    expected_kind: str = "html",
) -> tuple[bytes, int, str]:
    """
    Fetch an approved HTTPS URL with redirect domain validation,
    robots.txt check, content-type validation, and size limits.
    Returns (content_bytes, status_code, final_url).
    """
    session = http_session or requests.Session()
    current_url = url
    if not is_domain_allowed(current_url, allowed_domain):
        raise MonitorSecurityError(f"Blocked non-official or non-HTTPS URL: {current_url}")

    _check_robots_txt(current_url, allowed_domain, session)

    resp = None
    for _ in range(MAX_REDIRECTS + 1):
        resp = session.get(
            current_url,
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
        if resp.status_code in {301, 302, 303, 307, 308}:
            location = resp.headers.get("Location", "")
            next_url = urljoin(current_url, location)
            if not is_domain_allowed(next_url, allowed_domain):
                raise MonitorSecurityError(
                    f"Blocked unsafe redirect outside official domain '{allowed_domain}': {next_url}"
                )
            current_url = next_url
            continue
        break
    else:
        raise MonitorSecurityError("Too many redirects")

    assert resp is not None
    if resp.status_code >= 400:
        raise requests.HTTPError(f"HTTP {resp.status_code} for {current_url}", response=resp)

    content_type = (resp.headers.get("Content-Type") or "").lower()
    raw_bytes = resp.content or b""

    if expected_kind == "pdf":
        if len(raw_bytes) > MAX_PDF_BYTES:
            raise MonitorSecurityError("PDF exceeds maximum allowed size limit")
        if "pdf" not in content_type and not raw_bytes.startswith(b"%PDF-"):
            raise MonitorSecurityError(f"Invalid PDF content-type '{content_type}' or header")
    elif expected_kind == "json":
        if len(raw_bytes) > MAX_HTML_BYTES:
            raise MonitorSecurityError("JSON feed exceeds maximum allowed size limit")
        if content_type and not any(t in content_type for t in ("application/json", "text/plain")):
            raise MonitorSecurityError(f"Unsupported JSON content-type: '{content_type}'")
    elif expected_kind == "xml":
        if len(raw_bytes) > MAX_HTML_BYTES:
            raise MonitorSecurityError("RSS/XML feed exceeds maximum allowed size limit")
        if content_type and not any(t in content_type for t in ("xml", "text/plain")):
            raise MonitorSecurityError(f"Unsupported XML/RSS content-type: '{content_type}'")
    else:
        if len(raw_bytes) > MAX_HTML_BYTES:
            raise MonitorSecurityError("HTML page exceeds maximum allowed size limit")
        if content_type and not any(t in content_type for t in ("text/html", "text/plain", "application/xhtml")):
            raise MonitorSecurityError(f"Unsupported HTML content-type: '{content_type}'")

    return raw_bytes, resp.status_code, current_url


def extract_pdf_notice_details(
    pdf_bytes: bytes,
    *,
    source_url: str,
    document_url: str,
) -> dict[str, str]:
    """
    Extract notification metadata from an official PDF using PyMuPDF.
    Never fabricates missing details; marks absent fields as 'unknown'.
    """
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        pages_text = [page.get_text("text") for page in doc[:5]]
    full_text = "\n".join(pages_text)
    safe_text = sanitize_untrusted_text(full_text, max_len=3000)

    lines = [sanitize_untrusted_text(ln, max_len=250) for ln in full_text.splitlines() if ln.strip()]
    title = lines[0] if lines else "Official PDF Notification"

    # Extract explicit date if present (DD.MM.YYYY, DD/MM/YYYY, DD-MM-YYYY, or YYYY-MM-DD)
    date_match = re.search(
        r"\b(\d{2}[./-]\d{2}[./-]\d{4}|\d{4}-\d{2}-\d{2})\b",
        full_text,
    )
    published_date = date_match.group(1) if date_match else "unknown"

    # Extract explicit vacancy count only if clearly stated
    vac_match = re.search(
        r"(?:vacanc(?:y|ies)|total\s+posts?)\s*[:\-]?\s*(\d{1,6})",
        full_text,
        flags=re.IGNORECASE,
    )
    vacancy_details = f"{vac_match.group(1)} posts" if vac_match else "unknown"

    start_match = re.search(
        r"(?:start\s+date|commencement\s+of\s+online\s+application|opening\s+date)\s*[:\-]?\s*(\d{2}[./-]\d{2}[./-]\d{4}|\d{4}-\d{2}-\d{2})",
        full_text,
        flags=re.IGNORECASE,
    )
    end_match = re.search(
        r"(?:last\s+date|closing\s+date|end\s+date)\s*[:\-]?\s*(\d{2}[./-]\d{2}[./-]\d{4}|\d{4}-\d{2}-\d{2})",
        full_text,
        flags=re.IGNORECASE,
    )

    return {
        "title": title[:280],
        "published_date": published_date,
        "vacancy_details": vacancy_details,
        "application_start": start_match.group(1) if start_match else "unknown",
        "application_end": end_match.group(1) if end_match else "unknown",
        "document_url": document_url,
        "source_url": source_url,
        "excerpt": safe_text[:400],
    }


def _extract_page_text_and_pdf_links(
    html_bytes: bytes,
    base_url: str,
    allowed_domain: str,
) -> tuple[str, list[tuple[str, str]]]:
    soup = BeautifulSoup(html_bytes.decode("utf-8", errors="replace"), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    visible_text = sanitize_untrusted_text(soup.get_text(" ", strip=True), max_len=20000)
    pdf_links: list[tuple[str, str]] = []
    seen_urls: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        abs_url = urljoin(base_url, href)
        if ".pdf" in abs_url.lower() and is_domain_allowed(abs_url, allowed_domain):
            if abs_url not in seen_urls:
                seen_urls.add(abs_url)
                link_title = sanitize_untrusted_text(a.get_text(" ", strip=True), max_len=250)
                pdf_links.append((link_title or "Official PDF Notice", abs_url))

    return visible_text, pdf_links[:10]


def check_source(
    db: Session,
    source_id: int,
    *,
    http_session: Optional[requests.Session] = None,
    force: bool = False,
    now_utc: Optional[datetime] = None,
) -> SourceCheckLog:
    """
    Check a single official source, detect changes via SHA-256,
    extract official PDF notices safely, and queue notifications via notification_service.py.
    """
    now = now_utc or datetime.now(timezone.utc)
    source = db.get(OfficialSource, source_id)
    if source is None:
        raise ValueError(f"OfficialSource {source_id} not found")

    if not source.is_enabled:
        log = SourceCheckLog(source_id=source.id, status="DISABLED", error_message="Source is disabled", checked_at=now)
        db.add(log)
        db.commit()
        return log

    if not force and source.last_checked_at is not None:
        last_chk = source.last_checked_at
        if last_chk.tzinfo is None:
            last_chk = last_chk.replace(tzinfo=timezone.utc)
        if (now - last_chk) < timedelta(seconds=source.min_interval_seconds):
            log = SourceCheckLog(
                source_id=source.id,
                status="RATE_LIMITED",
                error_message="Minimum request interval not yet elapsed.",
                checked_at=now,
            )
            db.add(log)
            db.commit()
            return log

    session = http_session or requests.Session()
    source.last_checked_at = now

    try:
        html_bytes, status_code, final_url = safe_fetch_url(
            source.official_url,
            source.allowed_domain,
            http_session=session,
            expected_kind="html",
        )
        visible_text, pdf_links = _extract_page_text_and_pdf_links(
            html_bytes,
            final_url,
            source.allowed_domain,
        )
        page_hash = hashlib.sha256(visible_text.encode("utf-8")).hexdigest()

        if source.last_hash == page_hash:
            source.last_success_at = now
            source.last_status = "UNCHANGED"
            source.last_error = ""
            log = SourceCheckLog(
                source_id=source.id,
                status="UNCHANGED",
                http_status=status_code,
                content_hash=page_hash,
                checked_at=now,
            )
            db.add(log)
            db.commit()
            db.refresh(log)
            return log

        # Meaningful change detected
        source.last_hash = page_hash
        source.last_success_at = now
        source.last_status = "CHANGED"
        source.last_error = ""

        created_notices = 0
        for link_title, pdf_url in pdf_links:
            try:
                pdf_bytes, _, _ = safe_fetch_url(
                    pdf_url,
                    source.allowed_domain,
                    http_session=session,
                    expected_kind="pdf",
                )
                details = extract_pdf_notice_details(
                    pdf_bytes,
                    source_url=source.official_url,
                    document_url=pdf_url,
                )
                notice_hash = hashlib.sha256(pdf_bytes).hexdigest()
                notice_title = details["title"] if details["title"] != "Official PDF Notification" else link_title
            except Exception:
                # Fallback to recording the PDF URL with unknown extracted fields if PDF fetch fails
                notice_hash = hashlib.sha256(f"{source.id}:{pdf_url}".encode("utf-8")).hexdigest()
                details = {
                    "published_date": "unknown",
                    "vacancy_details": "unknown",
                    "application_start": "unknown",
                    "application_end": "unknown",
                    "excerpt": "",
                }
                notice_title = link_title

            if db.query(OfficialNotice).filter(OfficialNotice.content_hash == notice_hash).first() is None:
                notice = OfficialNotice(
                    source_id=source.id,
                    notice_type="new_notice",
                    title=notice_title[:300],
                    published_date=details["published_date"],
                    vacancy_details=details["vacancy_details"],
                    application_start=details["application_start"],
                    application_end=details["application_end"],
                    document_url=pdf_url,
                    source_url=source.official_url,
                    content_hash=notice_hash,
                    extracted_excerpt=f"[UNTRUSTED_EXTERNAL_DATA] {details['excerpt']}"[:450],
                    is_confirmed=True,
                    detected_at=now,
                )
                db.add(notice)
                created_notices += 1
                create_notification(
                    db,
                    title=f"{source.body_name} Official Notice: {notice.title[:120]}",
                    message=(
                        f"Source: {source.official_url}\n"
                        f"Document: {pdf_url}\n"
                        f"Vacancies: {notice.vacancy_details} | Last Date: {notice.application_end}"
                    ),
                    channel="dashboard",
                    source_agent="exam_agent",
                    priority=NotificationPriority.HIGH.value,
                    idempotency_key=f"official-notice-{notice_hash}",
                )

        if created_notices == 0:
            change_hash = hashlib.sha256(f"page:{source.id}:{page_hash}".encode("utf-8")).hexdigest()
            if db.query(OfficialNotice).filter(OfficialNotice.content_hash == change_hash).first() is None:
                db.add(
                    OfficialNotice(
                        source_id=source.id,
                        notice_type="page_change",
                        title=f"{source.body_name} Official Page Updated",
                        published_date="unknown",
                        vacancy_details="unknown",
                        application_start="unknown",
                        application_end="unknown",
                        document_url="",
                        source_url=source.official_url,
                        content_hash=change_hash,
                        extracted_excerpt=f"[UNTRUSTED_EXTERNAL_DATA] {visible_text[:350]}",
                        is_confirmed=True,
                        detected_at=now,
                    )
                )
                create_notification(
                    db,
                    title=f"{source.body_name} Page Update Detected",
                    message=f"Official page changed at {source.official_url}. Check verified portal.",
                    channel="dashboard",
                    source_agent="exam_agent",
                    priority=NotificationPriority.MEDIUM.value,
                    idempotency_key=f"official-change-{change_hash}",
                )

        log = SourceCheckLog(
            source_id=source.id,
            status="CHANGED",
            http_status=status_code,
            content_hash=page_hash,
            checked_at=now,
        )
        db.add(log)
        record_audit(
            db,
            actor="official_monitor",
            action="source.changed",
            entity_type="official_source",
            entity_id=source.id,
            details=f"{source.body_name}: detected update (new_notices={created_notices})",
        )
        db.commit()
        db.refresh(log)
        return log

    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {str(exc)[:400]}"
        source.last_status = "ERROR"
        source.last_error = err_msg
        log = SourceCheckLog(
            source_id=source.id,
            status="ERROR",
            http_status=getattr(getattr(exc, "response", None), "status_code", None),
            error_message=err_msg,
            checked_at=now,
        )
        db.add(log)
        record_audit(
            db,
            actor="official_monitor",
            action="source.error",
            entity_type="official_source",
            entity_id=source.id,
            details=err_msg,
        )
        db.commit()
        db.refresh(log)
        return log
