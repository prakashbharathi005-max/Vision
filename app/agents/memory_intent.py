"""Deterministic conversational preference capture and memory recall helpers (Stage A.4)."""

from dataclasses import dataclass
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.models.core import AgentMemory
from app.services.memory_service import list_conversation_messages, list_memories, upsert_memory

SENSITIVE_TERMS = (
    "password",
    "passcode",
    "secret",
    "api key",
    "api_key",
    "apikey",
    "token",
    "bearer",
    "otp",
    "cvv",
    "pin number",
    "bank account",
    "credit card",
    "debit card",
    "aadhaar",
    "pan card",
    "private key",
)

AMBIGUOUS_VALUE_TERMS = (
    "maybe",
    "probably",
    "not sure",
    "unsure",
    "something",
    "anything",
    "whatever",
    "whenever",
    "later",
    "soon",
)

KEY_ALIASES = {
    "study time": "preferred_study_time",
    "preferred study time": "preferred_study_time",
    "study hours": "daily_study_target",
    "daily study target": "daily_study_target",
    "study target": "daily_study_target",
    "language": "preferred_language",
    "preferred language": "preferred_language",
    "explanation language": "preferred_language",
    "career": "career_preference",
    "career preference": "career_preference",
    "preferred career": "career_preference",
}

RECALL_PATTERNS = (
    re.compile(r"\bwhat\b.*\bdid\s+i\s+tell\s+you\b", re.IGNORECASE),
    re.compile(r"\bdo\s+you\s+remember\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+is\s+my\s+(?:preferred\s+)?(?:study\s+time|language|career|daily\s+study\s+target)\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+(?:study\s+time|language|career)\s+do\s+i\s+prefer\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+preferences\s+(?:have\s+i\s+told\s+you|do\s+i\s+have|are\s+saved)\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+did\s+i\s+(?:say|mention|share)\s+about\s+my\b", re.IGNORECASE),
)


@dataclass
class PreferenceMatch:
    memory_key: str
    memory_value: str
    display_label: str
    is_sensitive: bool = False
    is_ambiguous: bool = False
    clarification_question: str = ""


def _normalize_key(raw_attr: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw_attr.strip().lower())
    if cleaned in KEY_ALIASES:
        return KEY_ALIASES[cleaned]
    slug = re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")
    if not slug.startswith("preferred_") and not slug.endswith("_preference"):
        slug = f"preferred_{slug}"
    return slug[:64]


def _humanize_key(key: str) -> str:
    return key.replace("_", " ").strip()


def contains_sensitive_data(text: str) -> bool:
    lower = text.lower()
    if any(term in lower for term in SENSITIVE_TERMS):
        return True
    if re.search(r"\b(?:pin|pan|upi|ifsc)\b", text, re.IGNORECASE):
        return True
    if re.search(r"\b(?:sk-|aiza)[a-z0-9_\-]{8,}\b", text, re.IGNORECASE):
        return True
    return False


def is_memory_recall_query(message: str) -> bool:
    text = message.strip()
    if not text:
        return False
    return any(pat.search(text) for pat in RECALL_PATTERNS)


def parse_preference_statement(message: str) -> Optional[PreferenceMatch]:
    """
    Extract an explicit, unambiguous user preference statement.
    Returns None for casual chat or questions.
    """
    text = message.strip()
    if not text or text.endswith("?"):
        return None
    lower = text.lower()
    if lower.startswith(("what ", "which ", "who ", "where ", "when ", "why ", "how ", "do you ", "did i ", "can you ")):
        return None

    raw_attr = ""
    raw_val = ""

    m1 = re.match(r"^my\s+preferred\s+([a-z][a-z\s]{1,35}?)\s+is\s+(.+?)\.?$", text, re.IGNORECASE)
    m2 = re.match(r"^my\s+([a-z][a-z\s]{1,35}?)\s+preference\s+is\s+(.+?)\.?$", text, re.IGNORECASE)
    m3 = re.match(r"^my\s+(daily\s+study\s+target|study\s+target)\s+is\s+(.+?)\.?$", text, re.IGNORECASE)
    m4 = re.match(r"^i\s+prefer\s+(english|tamil|tanglish)(?:\s+explanations?)?\.?$", text, re.IGNORECASE)

    if m1:
        raw_attr, raw_val = m1.group(1), m1.group(2)
    elif m2:
        raw_attr, raw_val = m2.group(1), m2.group(2)
    elif m3:
        raw_attr, raw_val = m3.group(1), m3.group(2)
    elif m4:
        raw_attr, raw_val = "preferred language", m4.group(1).strip().title()
    else:
        return None

    val_clean = re.sub(r"\s+", " ", raw_val).strip(" .")
    if not val_clean:
        return None

    key = _normalize_key(raw_attr)
    label = _humanize_key(key)

    if contains_sensitive_data(text):
        return PreferenceMatch(
            memory_key=key,
            memory_value="",
            display_label=label,
            is_sensitive=True,
        )

    val_lower = val_clean.lower()
    if any(re.search(rf"\b{re.escape(w)}\b", val_lower) for w in AMBIGUOUS_VALUE_TERMS):
        return PreferenceMatch(
            memory_key=key,
            memory_value=val_clean,
            display_label=label,
            is_ambiguous=True,
            clarification_question=f"Your {label} sounds uncertain (\"{val_clean}\"). Please state the exact {label} you want me to remember.",
        )

    if key == "preferred_study_time" and not re.search(r"\d", val_clean):
        return PreferenceMatch(
            memory_key=key,
            memory_value=val_clean,
            display_label=label,
            is_ambiguous=True,
            clarification_question="Please specify the exact study time window (for example, '6 PM to 10 PM') so I can store it accurately.",
        )

    return PreferenceMatch(
        memory_key=key,
        memory_value=val_clean,
        display_label=label,
    )


def store_explicit_preference(
    db: Session,
    match: PreferenceMatch,
    *,
    channel: str,
) -> AgentMemory:
    """Persist an explicit preference in shared AgentMemory (cross-channel)."""
    return upsert_memory(
        db,
        agent_name="shared",
        memory_key=match.memory_key,
        memory_value=match.memory_value,
        category="preference",
        is_pinned=False,
        source_channel=channel,
        actor=channel,
    )


def answer_memory_recall(db: Session, message: str) -> str:
    """Answer a memory recall question strictly from AgentMemory (and supporting turns), never fabricating."""
    lower = message.lower()
    memories = list_memories(db)
    pref_memories = [m for m in memories if m.category == "preference"] or memories

    # 1. List all preferences
    if re.search(r"\bwhat\s+preferences\b", lower) or "all preferences" in lower:
        if not pref_memories:
            return "You have not recorded any preferences yet."
        lines = [f"- {_humanize_key(m.memory_key).title()}: {m.memory_value}" for m in pref_memories]
        return "Here are your recorded preferences:\n" + "\n".join(lines)

    # 2. Match specific requested preference key
    target_key: Optional[str] = None
    for alias, norm_key in KEY_ALIASES.items():
        if alias in lower:
            target_key = norm_key
            break

    if target_key is not None:
        for m in memories:
            if m.memory_key == target_key:
                return f"You told me your {_humanize_key(m.memory_key)} is: {m.memory_value}."
        # Supporting check only for explicitly accepted preference turns (never ambiguous or casual chat)
        recent = list_conversation_messages(db, limit=10)
        topic_words = [w for w in target_key.split("_") if w not in {"preferred", "preference"}]
        for turn in reversed(recent):
            if turn.role == "user" and turn.intent == "memory_capture":
                parsed = parse_preference_statement(turn.content)
                if parsed is not None and not parsed.is_ambiguous and not parsed.is_sensitive:
                    if all(w in turn.content.lower() for w in topic_words):
                        return f"From your recent confirmed statement ({turn.channel}): {parsed.memory_value}."
        return f"Your {_humanize_key(target_key)} has not been recorded yet."

    # 3. Generic recall query across memory keys
    query_tokens = {w for w in re.findall(r"[a-z0-9]+", lower) if len(w) >= 4} - {
        "what", "which", "remember", "tell", "told", "prefer", "preference", "preferences", "about", "your"
    }
    for m in memories:
        key_tokens = set(m.memory_key.split("_"))
        if query_tokens & key_tokens:
            return f"You told me your {_humanize_key(m.memory_key)} is: {m.memory_value}."

    return "That preference has not been recorded yet."
