"""Truthful Resume Tailoring & Cover Letter Generator (Stage 4.4)."""

import json
from pathlib import Path
import re
from typing import Any, Optional
from uuid import uuid4

import fitz  # PyMuPDF

from app.config import BASE_DIR
from app.models.core import CandidateProfile, EligibilityCheck, EligibilityStatus, Opportunity, Resume

DEFAULT_TAILORED_DIR = BASE_DIR / "data" / "resumes" / "tailored"


def _load_list(raw: str) -> list[str]:
    try:
        return [str(x).strip() for x in json.loads(raw or "[]") if str(x).strip()]
    except ValueError:
        return []


def _skill_matches(skill: str, pool: set[str]) -> bool:
    sl = skill.strip().lower()
    if not sl:
        return False
    for item in pool:
        if item == sl:
            return True
        if len(item) >= 3 and re.search(rf"\b{re.escape(item)}\b", sl):
            return True
        if len(sl) >= 3 and re.search(rf"\b{re.escape(sl)}\b", item):
            return True
    return False


def build_job_resume_match(
    opp: Opportunity,
    profile: CandidateProfile,
    evaluation: Optional[EligibilityCheck],
    resume: Optional[Resume] = None,
) -> dict[str, Any]:
    """Compare opportunity against CandidateProfile + Resume truthfully."""
    cand_skills = _load_list(profile.technical_skills_json) + _load_list(profile.programming_skills_json)
    if resume is not None:
        try:
            rdata = json.loads(resume.extracted_data_json or "{}")
            for s in rdata.get("technical_skills", []) + rdata.get("programming_languages", []):
                if str(s).strip() and str(s).strip() not in cand_skills:
                    cand_skills.append(str(s).strip())
        except ValueError:
            pass

    cand_set = {s.lower() for s in cand_skills}
    job_skills = _load_list(opp.mandatory_skills_json) + _load_list(opp.preferred_skills_json)
    matching_skills = [s for s in job_skills if _skill_matches(s, cand_set)]
    missing_skills = [s for s in job_skills if not _skill_matches(s, cand_set)]

    elig_status = evaluation.status if evaluation else EligibilityStatus.INSUFFICIENT_INFORMATION.value
    qual_conflicts = json.loads(evaluation.failed_requirements_json or "[]") if evaluation else []
    exp_gaps = [f for f in qual_conflicts if "experience" in f.lower() or "fresher" in f.lower()]

    appropriate = elig_status in {EligibilityStatus.ELIGIBLE.value, EligibilityStatus.NEEDS_CLARIFICATION.value}
    return {
        "eligibility_status": elig_status,
        "score_total": evaluation.score_total if evaluation else 0.0,
        "matching_skills": matching_skills,
        "missing_skills": missing_skills,
        "experience_gaps": exp_gaps,
        "qualification_conflicts": qual_conflicts,
        "appropriate_for_application": appropriate,
        "explanation": evaluation.explanation if evaluation else "Not evaluated yet.",
    }


def generate_tailored_resume(
    opp: Opportunity,
    profile: CandidateProfile,
    *,
    resume: Optional[Resume] = None,
    tailored_dir: Optional[Path] = None,
) -> tuple[str, str]:
    """
    Create a truthful job-specific tailored resume copy (text + PDF) without
    modifying the original uploaded resume or fabricating skills/experience.
    """
    tech_skills = _load_list(profile.technical_skills_json)
    prog_skills = _load_list(profile.programming_skills_json)
    projects = _load_list(profile.projects_json)
    internships = _load_list(profile.internships_json)
    certs = _load_list(profile.certifications_json)

    if resume is not None:
        try:
            rdata = json.loads(resume.extracted_data_json or "{}")
            for p in rdata.get("projects", []):
                if p and p not in projects:
                    projects.append(str(p))
            for s in rdata.get("technical_skills", []):
                if s and s not in tech_skills:
                    tech_skills.append(str(s))
        except ValueError:
            pass

    job_terms = {s.lower() for s in _load_list(opp.mandatory_skills_json) + _load_list(opp.preferred_skills_json)}
    prioritized_tech = sorted(tech_skills, key=lambda s: (0 if _skill_matches(s, job_terms) else 1, s.lower()))
    prioritized_prog = sorted(prog_skills, key=lambda s: (0 if _skill_matches(s, job_terms) else 1, s.lower()))

    lines = [
        profile.name or "[Name Pending in Candidate Profile]",
        f"Email: {profile.email or '[Email Pending]'} | Phone: {profile.phone or '[Phone Pending]'}",
        f"Target Role: {opp.role_title} ({opp.company})",
        "",
        "EDUCATION",
        f"- {profile.qualification} ({profile.specialization})",
        f"- Status: {profile.academic_status} | Expected Graduation: {profile.expected_graduation_year}",
    ]
    if profile.college:
        lines.append(f"- College: {profile.college}")
    if profile.university:
        lines.append(f"- University: {profile.university}")

    lines.extend(["", "TECHNICAL & PROGRAMMING SKILLS (Verified)"])
    lines.append(f"- Core / Hardware Skills: {', '.join(prioritized_tech) or 'None listed'}")
    lines.append(f"- Programming / HDL: {', '.join(prioritized_prog) or 'None listed'}")

    lines.extend(["", "ACADEMIC PROJECTS"])
    if projects:
        for proj in projects:
            lines.append(f"- {proj}")
    else:
        lines.append("- [Add verified academic projects in Candidate Profile]")

    if internships:
        lines.extend(["", "INTERNSHIPS"])
        for intern in internships:
            lines.append(f"- {intern}")

    if certs:
        lines.extend(["", "CERTIFICATIONS"])
        for c in certs:
            lines.append(f"- {c}")

    tailored_text = "\n".join(lines)

    out_dir = (tailored_dir or DEFAULT_TAILORED_DIR).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_name = f"tailored_{opp.id}_{uuid4().hex[:12]}.pdf"
    pdf_path = (out_dir / pdf_name).resolve()
    pdf_path.relative_to(out_dir)

    doc = fitz.open()
    page = doc.new_page()
    y = 50
    for ln in lines:
        if y > 780:
            page = doc.new_page()
            y = 50
        page.insert_text((50, y), ln[:110], fontsize=10)
        y += 16
    doc.save(str(pdf_path))
    doc.close()

    return tailored_text, str(pdf_path)


def generate_cover_letter(
    opp: Opportunity,
    profile: CandidateProfile,
    match_summary: dict[str, Any],
) -> str:
    """Generate a truthful, editable cover letter using verified candidate facts only."""
    name = profile.name or "[Your Full Name]"
    matched_skills = match_summary.get("matching_skills") or _load_list(profile.technical_skills_json)[:4]
    skills_str = ", ".join(matched_skills) if matched_skills else f"core {profile.specialization or 'engineering'} fundamentals"
    projects = _load_list(profile.projects_json)
    project_sentence = (
        f"Through my academic project work ({'; '.join(projects[:2])}), I have built practical hands-on foundations."
        if projects
        else "I am actively strengthening my practical engineering foundations through coursework and lab projects."
    )

    return (
        f"Dear Hiring Team at {opp.company},\n\n"
        f"I am writing to express my sincere interest in the {opp.role_title} position at {opp.company}. "
        f"I am currently a {profile.academic_status} pursuing {profile.qualification} "
        f"({profile.specialization}), expecting to graduate in {profile.expected_graduation_year}.\n\n"
        f"My verified technical background includes {skills_str}. {project_sentence}\n\n"
        f"I would welcome the opportunity to contribute as a fresher candidate to your team and learn from "
        f"experienced engineers at {opp.company}. Thank you for your time and consideration.\n\n"
        f"Sincerely,\n{name}\n"
        f"Email: {profile.email or '[Email Pending]'} | Phone: {profile.phone or '[Phone Pending]'}"
    )
