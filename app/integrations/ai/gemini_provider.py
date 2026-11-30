"""Google Gemini API provider using the official google-genai SDK."""

from app.config import get_settings
from app.integrations.ai.base import AIResult, BaseAIProvider
from app.integrations.ai.fallback_provider import LocalFallbackProvider


class GeminiProvider(BaseAIProvider):
    """Calls Gemini API when configured, falling back safely on missing key or error."""

    provider_name = "gemini"

    def __init__(self) -> None:
        self._fallback = LocalFallbackProvider()

    def generate_reply(
        self,
        prompt: str,
        system_instruction: str = "",
        fallback_context: dict | None = None,
    ) -> AIResult:
        settings = get_settings()
        if not settings.is_gemini_configured:
            return self._fallback.generate_reply(
                prompt=prompt,
                system_instruction=system_instruction,
                fallback_context=fallback_context,
            )

        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=settings.gemini_api_key)
            config = (
                types.GenerateContentConfig(system_instruction=system_instruction)
                if system_instruction
                else None
            )
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=config,
            )
            reply_text = (response.text or "").strip()
            if not reply_text:
                reply_text = "I received an empty response from the model. Please try rephrasing."
            return AIResult(
                text=reply_text,
                mode="gemini",
                model=settings.gemini_model,
                provider=self.provider_name,
            )
        except Exception as exc:
            fallback_text = self._fallback.build_reply(prompt, fallback_context=fallback_context)
            return AIResult(
                text=(
                    "Gemini API is configured but currently unavailable "
                    f"({type(exc).__name__}). Running in safe fallback mode.\n\n"
                    + fallback_text
                ),
                mode="fallback",
                model="local-safe-fallback",
                provider="local-fallback",
            )
