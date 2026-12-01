"""Secure Resume Upload & PyMuPDF Extraction Service (Stage 4.1)."""

import json
from pathlib import Path
import re
from typing import Any, Optional
from uuid import uuid4

from fastapi import HTTPException, status
import fitz  # PyMuPDF
from sqlalchemy.orm import Session

from app.config import BASE_DIR
from app.models.core import Resume
from app.security.audit import record_audit

DEFAULT_RESUME_DIR = BASE_DIR / "data" / "resumes"
MAX_RESUME_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_RESUME_PAGES = 15
ALLOWED_MIME_TYPES = {"application/pdf", "application/octet-stream", "application/x-pdf"}

KNOWN_TECH_SKILLS = {
    "digital electronics": "Digital Electronics",
    "analog circuits": "Analog Circuits",
    "vlsi": "VLSI",
    "verilog": "Verilog",
    "systemverilog": "SystemVerilog",
    "pcb design": "PCB Design",
    "kicad": "KiCad",
    "altium": "Altium",
    "embedded systems": "Embedded Systems",
    "microcontrollers": "Microcontrollers",
    "arm": "ARM",
    "fpga": "FPGA",
    "rtos": "RTOS",
    "semiconductor": "Semiconductor",
    "cmos": "CMOS",
    "signal processing": "Signal Processing",
    "matlab": "MATLAB",
    "uart": "UART",
    "spi": "SPI",
    "i2c": "I2C",
}

KNOWN_PROGRAMMING_LANGUAGES = {
    "python": "Python",
    "embedded c": "Embedded C",
    "c++": "C++",
    "c": "C",
    "verilog": "Verilog",
    "vhdl": "VHDL",
    "bash": "Bash",
    "sql": "SQL",
}


def _extract_structured_fields(text: str) -> dict[str, Any]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    phone_m = re.search(r"(?:\+91[\s-]?)?[6-9]\d{9}\b", text)
    grad_m = re.search(r"\b(202[4-9]|203\d)\b", text)

    name = lines[0][:120] if lines and "@" not in lines[0] and len(lines[0].split()) <= 5 else "unknown"
    lower = text.lower()

    tech_skills = [display for key, display in KNOWN_TECH_SKILLS.items() if key in lower]
    prog_langs = []
    for key, display in KNOWN_PROGRAMMING_LANGUAGES.items():
        if re.search(rf"\b{re.escape(key)}\b", lower):
            prog_langs.append(display)

    education_lines = [
        ln for ln in lines if any(k in ln.lower() for k in ("b.e", "b.tech", "electronics", "ece", "university", "college"))
    ]
    project_lines = [ln for ln in lines if "project" in ln.lower()][:5]
    internship_lines = [ln for ln in lines if "intern" in ln.lower()][:5]
    cert_lines = [ln for ln in lines if any(k in ln.lower() for k in ("certif", "nptel", "coursera"))][:5]

    degree = "B.E." if "b.e" in lower else ("B.Tech" if "b.tech" in lower else "unknown")
    specialization = (
        "Electronics and Communication Engineering"
        if ("electronics and communication" in lower or re.search(r"\bece\b", lower))
        else "unknown"
    )

    data = {
        "name": name,
        "email": email_m.group(0) if email_m else "unknown",
        "phone": phone_m.group(0) if phone_m else "unknown",
        "education": education_lines[0][:200] if education_lines else "unknown",
        "degree": degree,
        "specialization": specialization,
        "college": next((ln[:200] for ln in education_lines if "college" in ln.lower() or "institute" in ln.lower()), "unknown"),
        "graduation_year": int(grad_m.group(1)) if grad_m else "unknown",
        "technical_skills": sorted(set(tech_skills)),
        "programming_languages": sorted(set(prog_langs)),
        "projects": project_lines,
        "internships": internship_lines,
        "certifications": cert_lines,
        "work_experience": [],
    }
    uncertain = [k for k in ("name", "email", "phone", "education", "degree", "specialization", "college", "graduation_year") if data[k] == "unknown"]
    data["uncertain_fields"] = uncertain
    return data


def parse_resume_pdf_bytes(pdf_bytes: bytes) -> tuple[str, dict[str, Any], str, str]:
    """
    Extract text and structured fields from PDF bytes without inventing missing data.
    Returns (extracted_text, extracted_data_dict, parsing_status, parsing_error).
    """
    if not pdf_bytes:
        return "", {"uncertain_fields": []}, "EMPTY", "Uploaded PDF is empty (0 bytes)."

    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        return "", {"uncertain_fields": []}, "FAILED", f"Corrupted or unreadable PDF ({type(exc).__name__})."

    try:
        if doc.is_encrypted:
            return "", {"uncertain_fields": []}, "FAILED", "Password-protected PDF cannot be parsed."
        if doc.page_count == 0:
            return "", {"uncertain_fields": []}, "EMPTY", "PDF contains 0 pages."
        if doc.page_count > MAX_RESUME_PAGES:
            return (
                "",
                {"uncertain_fields": []},
                "FAILED",
                f"PDF exceeds maximum allowed page count ({MAX_RESUME_PAGES}).",
            )

        pages_text = [page.get_text("text") for page in doc]
        full_text = "\n".join(pages_text).strip()
        if not full_text:
            return (
                "",
                {"uncertain_fields": []},
                "SCANNED_NO_OCR",
                "Scanned or image-only PDF detected. Text could not be extracted because OCR is unavailable.",
            )

        extracted = _extract_structured_fields(full_text)
        return full_text, extracted, "PARSED", ""
    finally:
        doc.close()


def upload_resume(
    db: Session,
    *,
    label: str,
    original_filename: str,
    mime_type: str,
    file_bytes: bytes,
    is_primary: bool = False,
    resume_dir: Optional[Path] = None,
    actor: str = "dashboard",
) -> Resume:
    safe_orig = Path(original_filename or "resume.pdf").name
    if not safe_orig.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only PDF (.pdf) resumes are supported.",
        )
    if mime_type and mime_type.lower() not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported MIME type '{mime_type}'. Expected application/pdf.",
        )
    if len(file_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded file is empty.",
        )
    if len(file_bytes) > MAX_RESUME_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Resume exceeds maximum size of {MAX_RESUME_BYTES // (1024 * 1024)} MB.",
        )
    if not file_bytes.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid file signature: file is not a valid PDF.",
        )

    target_dir = (resume_dir or DEFAULT_RESUME_DIR).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    stored_filename = f"{uuid4().hex}.pdf"
    target_path = (target_dir / stored_filename).resolve()
    # Prevent path traversal
    target_path.relative_to(target_dir)
    target_path.write_bytes(file_bytes)

    extracted_text, extracted_data, parsing_status, parsing_error = parse_resume_pdf_bytes(file_bytes)

    has_existing = db.query(Resume).count() > 0
    make_primary = is_primary or not has_existing
    if make_primary:
        db.query(Resume).update({"is_primary": False})

    resume = Resume(
        label=label.strip() or safe_orig,
        original_filename=safe_orig[:255],
        stored_filename=stored_filename,
        file_path=str(target_path),
        mime_type=mime_type or "application/pdf",
        file_size=len(file_bytes),
        extracted_text=extracted_text,
        extracted_data_json=json.dumps(extracted_data, ensure_ascii=False),
        is_primary=make_primary,
        parsing_status=parsing_status,
        parsing_error=parsing_error,
    )
    db.add(resume)
    db.flush()
    record_audit(
        db,
        actor=actor,
        action="resume.uploaded",
        entity_type="resume",
        entity_id=resume.id,
        details=f"label={resume.label}, status={parsing_status}, size={resume.file_size}",
    )
    db.commit()
    db.refresh(resume)
    return resume


def list_resumes(db: Session) -> list[Resume]:
    return db.query(Resume).order_by(Resume.is_primary.desc(), Resume.created_at.desc()).all()


def get_resume_or_404(db: Session, resume_id: int) -> Resume:
    resume = db.get(Resume, resume_id)
    if resume is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found")
    return resume


def update_resume_extracted_data(
    db: Session,
    resume_id: int,
    *,
    label: Optional[str] = None,
    extracted_data: Optional[dict[str, Any]] = None,
    actor: str = "dashboard",
) -> Resume:
    resume = get_resume_or_404(db, resume_id)
    if label is not None:
        resume.label = label.strip()
    if extracted_data is not None:
        current = json.loads(resume.extracted_data_json or "{}")
        current.update(extracted_data)
        resume.extracted_data_json = json.dumps(current, ensure_ascii=False)
    record_audit(
        db,
        actor=actor,
        action="resume.updated",
        entity_type="resume",
        entity_id=resume.id,
        details=f"label={resume.label}",
    )
    db.commit()
    db.refresh(resume)
    return resume


def set_primary_resume(db: Session, resume_id: int, actor: str = "dashboard") -> Resume:
    resume = get_resume_or_404(db, resume_id)
    db.query(Resume).update({"is_primary": False})
    resume.is_primary = True
    record_audit(
        db,
        actor=actor,
        action="resume.set_primary",
        entity_type="resume",
        entity_id=resume.id,
        details=f"label={resume.label}",
    )
    db.commit()
    db.refresh(resume)
    return resume


def reprocess_resume(
    db: Session,
    resume_id: int,
    *,
    resume_dir: Optional[Path] = None,
    actor: str = "dashboard",
) -> Resume:
    resume = get_resume_or_404(db, resume_id)
    base_dir = (resume_dir or Path(resume.file_path).parent).resolve()
    file_path = (base_dir / resume.stored_filename).resolve()
    file_path.relative_to(base_dir)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored resume file not found")

    pdf_bytes = file_path.read_bytes()
    extracted_text, extracted_data, parsing_status, parsing_error = parse_resume_pdf_bytes(pdf_bytes)
    resume.extracted_text = extracted_text
    resume.extracted_data_json = json.dumps(extracted_data, ensure_ascii=False)
    resume.parsing_status = parsing_status
    resume.parsing_error = parsing_error
    record_audit(
        db,
        actor=actor,
        action="resume.reprocessed",
        entity_type="resume",
        entity_id=resume.id,
        details=f"status={parsing_status}",
    )
    db.commit()
    db.refresh(resume)
    return resume


def delete_resume(
    db: Session,
    resume_id: int,
    *,
    resume_dir: Optional[Path] = None,
    actor: str = "dashboard",
) -> None:
    resume = get_resume_or_404(db, resume_id)
    base_dir = (resume_dir or Path(resume.file_path).parent).resolve()
    file_path = (base_dir / resume.stored_filename).resolve()
    file_path.relative_to(base_dir)
    if file_path.exists():
        file_path.unlink()

    was_primary = resume.is_primary
    record_audit(
        db,
        actor=actor,
        action="resume.deleted",
        entity_type="resume",
        entity_id=resume.id,
        details=f"label={resume.label}",
    )
    db.delete(resume)
    db.flush()

    if was_primary:
        next_resume = db.query(Resume).order_by(Resume.created_at.desc()).first()
        if next_resume is not None:
            next_resume.is_primary = True
    db.commit()
