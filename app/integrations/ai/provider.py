"""Configurable AI model-provider layer with safe fallback/demo mode."""

from dataclasses import dataclass

from app.config import get_settings


@dataclass
class AIResult:
    text: str
    mode: str  # "gemini" or "fallback"
    model: str


class AIProvider:
    """Wraps Gemini API SDK and falls back safely when no API key is configured."""

    def generate_reply(self, prompt: str, system_instruction: str = "") -> AIResult:
        settings = get_settings()
        if not settings.is_gemini_configured:
            return AIResult(
                text=self._fallback_reply(prompt),
                mode="fallback",
                model="local-safe-fallback",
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
            )
        except Exception as exc:
            return AIResult(
                text=(
                    "Gemini API is configured but currently unavailable "
                    f"({type(exc).__name__}). Running in safe fallback mode.\n\n"
                    + self._fallback_reply(prompt)
                ),
                mode="fallback",
                model="local-safe-fallback",
            )

    @staticmethod
    def _fallback_reply(prompt: str) -> str:
        lower = prompt.lower()
        if any(word in lower for word in ("study", "exam", "tnpsc", "gate", "schedule")):
            return (
                "[Safe Fallback Mode — No Gemini API Key Configured]\n"
                "Your primary exam is set to TNPSC Technical Services (4 hours/day allocation: "
                "90m concepts, 60m PYQs/problems, 30m revision, 45m mock practice, 15m error analysis). "
                "Note: Your qualification is Final-year B.E. ECE – degree pending (expected 2027), "
                "so eligibility for any post is only marked after verifying the official notification cutoff."
            )
        if any(word in lower for word in ("job", "vlsi", "pcb", "embedded", "ece", "resume")):
            return (
                "[Safe Fallback Mode — No Gemini API Key Configured]\n"
                "Core ECE, hardware, VLSI, PCB, semiconductor, and embedded fresher/final-year "
                "opportunities are tracked in your profile. Full live job scanning arrives in Phase 5."
            )
        if any(word in lower for word in ("approval", "apply", "send", "email")):
            return (
                "[Safe Fallback Mode — No Gemini API Key Configured]\n"
                "Any external action (submitting an application, sending emails/messages, uploading files) "
                "requires your explicit approval in the Approvals tab first."
            )
        return (
            "[Safe Fallback Mode — No Gemini API Key Configured]\n"
            "VISION Core v0.1 is running locally. You can manage your Profile, Tasks, Reminders, "
            "and Approval Gate requests right now. Add GEMINI_API_KEY in .env to enable live AI responses."
        )
