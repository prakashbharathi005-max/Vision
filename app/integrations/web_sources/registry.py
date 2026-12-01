"""Verified official government source registry and domain validation."""

from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class OfficialSourceSpec:
    body_name: str
    name: str
    official_url: str
    allowed_domain: str
    category: str
    access_method: str


VERIFIED_OFFICIAL_SOURCES: tuple[OfficialSourceSpec, ...] = (
    OfficialSourceSpec(
        body_name="TNPSC",
        name="Tamil Nadu Public Service Commission (Official Portal)",
        official_url="https://www.tnpsc.gov.in/",
        allowed_domain="tnpsc.gov.in",
        category="government_exam",
        access_method="Public HTTPS HTML + official PDF links on tnpsc.gov.in (respects robots.txt)",
    ),
    OfficialSourceSpec(
        body_name="TNUSRB",
        name="Tamil Nadu Uniformed Services Recruitment Board",
        official_url="https://www.tnusrb.tn.gov.in/",
        allowed_domain="tnusrb.tn.gov.in",
        category="government_exam",
        access_method="Public HTTPS HTML + official PDF links on tnusrb.tn.gov.in (respects robots.txt)",
    ),
    OfficialSourceSpec(
        body_name="SSC",
        name="Staff Selection Commission (Government of India)",
        official_url="https://ssc.gov.in/",
        allowed_domain="ssc.gov.in",
        category="government_exam",
        access_method="Public HTTPS HTML + official PDF links on ssc.gov.in (respects robots.txt)",
    ),
    OfficialSourceSpec(
        body_name="UPSC",
        name="Union Public Service Commission",
        official_url="https://upsc.gov.in/",
        allowed_domain="upsc.gov.in",
        category="government_exam",
        access_method="Public HTTPS HTML + official PDF links on upsc.gov.in (respects robots.txt)",
    ),
    OfficialSourceSpec(
        body_name="RRB",
        name="Railway Recruitment Board Chennai (Official Indian Railways)",
        official_url="https://www.rrbchennai.gov.in/",
        allowed_domain="rrbchennai.gov.in",
        category="government_exam",
        access_method="Public HTTPS HTML + official PDF links on rrbchennai.gov.in (respects robots.txt)",
    ),
    OfficialSourceSpec(
        body_name="NCS",
        name="National Career Service (Ministry of Labour & Employment)",
        official_url="https://www.ncs.gov.in/",
        allowed_domain="ncs.gov.in",
        category="government_job",
        access_method="Public HTTPS HTML on ncs.gov.in (respects robots.txt)",
    ),
)


def is_domain_allowed(url: str, allowed_domain: str) -> bool:
    """Strictly allow HTTPS URLs on the exact approved official domain or its subdomains."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    domain = allowed_domain.strip().lower()
    if not host or not domain:
        return False
    return host == domain or host.endswith("." + domain)
