"""Abstract base classes for configurable AI providers."""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class AIResult:
    text: str
    mode: str  # "gemini" or "fallback"
    model: str
    provider: str = "local-fallback"


class BaseAIProvider(ABC):
    """Provider-neutral interface for AI text generation."""

    provider_name: str = "base"

    @abstractmethod
    def generate_reply(
        self,
        prompt: str,
        system_instruction: str = "",
        fallback_context: dict | None = None,
    ) -> AIResult:
        """Generate a response for the given prompt and context."""
