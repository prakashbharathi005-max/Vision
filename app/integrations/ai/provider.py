"""Configurable AI model-provider facade."""

from app.config import get_settings
from app.integrations.ai.base import AIResult, BaseAIProvider
from app.integrations.ai.fallback_provider import LocalFallbackProvider
from app.integrations.ai.gemini_provider import GeminiProvider


def get_ai_provider() -> BaseAIProvider:
    settings = get_settings()
    if settings.ai_provider.lower() == "gemini" and settings.is_gemini_configured:
        return GeminiProvider()
    return LocalFallbackProvider()


class AIProvider(BaseAIProvider):
    """Backward-compatible facade delegating to the configured AI provider."""

    provider_name = "auto"

    def generate_reply(
        self,
        prompt: str,
        system_instruction: str = "",
        fallback_context: dict | None = None,
    ) -> AIResult:
        provider = get_ai_provider()
        return provider.generate_reply(
            prompt=prompt,
            system_instruction=system_instruction,
            fallback_context=fallback_context,
        )

    @staticmethod
    def _fallback_reply(prompt: str, fallback_context: dict | None = None) -> str:
        return LocalFallbackProvider.build_reply(prompt, fallback_context=fallback_context)


__all__ = ["AIProvider", "AIResult", "BaseAIProvider", "get_ai_provider"]
