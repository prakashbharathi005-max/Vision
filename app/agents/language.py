"""Lightweight language detection for English, Tamil, and Tanglish."""

import re

TAMIL_UNICODE_RE = re.compile(r"[\u0B80-\u0BFF]")

TANGLISH_MARKERS = {
    "enna",
    "eppadi",
    "eppo",
    "sollunga",
    "pannalam",
    "padikanum",
    "naan",
    "enakku",
    "venum",
    "pannungga",
    "pannunga",
    "illai",
    "aama",
    "irukku",
    "iruka",
    "mudiyuma",
    "theriyuma",
    "nallathu",
    "vanakkam",
    "nandri",
}


def detect_language(text: str) -> str:
    """Return 'ta' for Tamil script, 'tanglish' for Tamil-in-English, else 'en'."""
    if TAMIL_UNICODE_RE.search(text):
        return "ta"
    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    if tokens & TANGLISH_MARKERS:
        return "tanglish"
    return "en"
