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

    def generate_reply(
        self,
        prompt: str,
        system_instruction: str = "",
        fallback_context: dict | None = None,
    ) -> AIResult:
        settings = get_settings()
        if not settings.is_gemini_configured:
            return AIResult(
                text=self._fallback_reply(prompt, fallback_context=fallback_context),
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
                    + self._fallback_reply(prompt, fallback_context=fallback_context)
                ),
                mode="fallback",
                model="local-safe-fallback",
            )

    @staticmethod
    def _fallback_reply(prompt: str, fallback_context: dict | None = None) -> str:
        ctx = fallback_context or {}
        intent = ctx.get("intent", "")
        profile = ctx.get("profile", {})
        primary_exam = profile.get("primary_exam", "TNPSC Technical Services")
        current_status = profile.get(
            "current_status",
            "Final-year B.E. ECE – degree pending (expected 2027)",
        )
        study_hours = profile.get("daily_exam_study_hours", 4)
        pending_tasks = ctx.get("pending_tasks", 0)
        upcoming_reminders = ctx.get("upcoming_reminders", 0)
        pending_approvals = ctx.get("pending_approvals", 0)

        lower = prompt.lower()
        is_eligibility = intent == "exam_eligibility" or any(
            k in lower
            for k in (
                "eligible",
                "eligibility",
                "can i apply",
                "apply for",
                "cutoff",
                "verify before applying",
            )
        )

        if is_eligibility:
            return (
                "[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                f"Your recorded qualification is: {current_status}.\n"
                f"Eligibility for {primary_exam} (or any government post) cannot be assumed "
                "until verified against the specific post's official notification.\n\n"
                "What you must verify before applying:\n"
                "1. Official notification PDF for the exact post and recruitment cycle.\n"
                "2. Educational qualification requirements (exact degree/branch accepted).\n"
                "3. Crucial cutoff date for passing the degree (and whether final-year / "
                "awaiting-result candidates are explicitly permitted).\n"
                "4. Age limit, category relaxations, and fee conditions.\n\n"
                "Strict mode is enabled: VISION will not mark you eligible until those "
                "official requirements are verified."
            )

        if intent == "secretary" or any(k in lower for k in ("task", "todo", "remind", "reminder")):
            return (
                "[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                f"You currently have {pending_tasks} pending task(s) and "
                f"{upcoming_reminders} upcoming reminder(s).\n"
                "You can add, complete, or schedule them in the 'Personal Tasks & Reminders' "
                "tab or via Telegram (/tasks)."
            )

        if intent == "exam_mentor" or any(
            word in lower for word in ("study", "exam", "tnpsc", "gate", "schedule", "syllabus")
        ):
            return (
                "[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                f"Your primary exam is {primary_exam} ({study_hours} hours/day allocation: "
                "90m concepts, 60m PYQs/problems, 30m revision, 45m mock practice, 15m error analysis).\n"
                f"Recorded qualification: {current_status}."
            )

        if intent == "job_intelligence" or any(
            word in lower for word in ("job", "vlsi", "pcb", "embedded", "ece", "resume")
        ):
            return (
                "[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                "Core ECE, hardware, VLSI, PCB, semiconductor, and embedded fresher/final-year "
                "opportunities are tracked in your profile. Full live job scanning arrives in Phase 5."
            )

        if intent == "approval_gate" or any(
            word in lower for word in ("approval", "approve", "send", "email")
        ):
            return (
                "[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                f"You currently have {pending_approvals} pending approval request(s). "
                "Any external action (submitting an application, sending emails/messages, uploading files) "
                "requires your explicit approval in the 'Approvals Gate' tab first."
            )

        return (
            "[Rule-Based Local Fallback Limitation — No Gemini API Key Configured]\n"
            "VISION Core v0.1 does not host a local LLM, so open-ended AI reasoning is unavailable "
            "without GEMINI_API_KEY in .env.\n"
            "Right now I can still answer structured queries about your Profile, Eligibility verification "
            "checklist, Exam Study Plan, Tasks/Reminders, and Approval Gate."
        )
