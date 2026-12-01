"""Rule-based local fallback provider (zero cost, no external API calls)."""

from app.integrations.ai.base import AIResult, BaseAIProvider


class LocalFallbackProvider(BaseAIProvider):
    """Safe, honest local fallback when no AI API key is configured."""

    provider_name = "local-fallback"

    def generate_reply(
        self,
        prompt: str,
        system_instruction: str = "",
        fallback_context: dict | None = None,
    ) -> AIResult:
        return AIResult(
            text=self.build_reply(prompt, fallback_context=fallback_context),
            mode="fallback",
            model="local-safe-fallback",
            provider=self.provider_name,
        )

    @staticmethod
    def build_reply(prompt: str, fallback_context: dict | None = None) -> str:
        ctx = fallback_context or {}
        intent = ctx.get("intent", "")
        lang = ctx.get("language", "en")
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
        memory_count = ctx.get("memory_count", 0)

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

        lang_prefix = ""
        if lang == "tanglish":
            lang_prefix = "(Tanglish mode) "
        elif lang == "ta":
            lang_prefix = "(தமிழ் mode) "

        if is_eligibility:
            return (
                f"[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                f"{lang_prefix}Your recorded qualification is: {current_status}.\n"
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
                f"[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                f"{lang_prefix}You currently have {pending_tasks} pending task(s) and "
                f"{upcoming_reminders} upcoming reminder(s).\n"
                "You can add, complete, or schedule them in the 'Personal Tasks & Reminders' "
                "tab or via Telegram (/tasks)."
            )

        if intent == "exam_mentor" or any(
            word in lower for word in ("study", "exam", "tnpsc", "gate", "schedule", "syllabus")
        ):
            memories = ctx.get("memories") or []
            study_pref = next(
                (m["value"] for m in memories if m.get("key") == "preferred_study_time"),
                None,
            )
            pref_note = f"\nSaved preferred study time: {study_pref}." if study_pref else ""
            return (
                f"[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                f"{lang_prefix}Your primary exam is {primary_exam} ({study_hours} hours/day allocation: "
                "90m concepts, 60m PYQs/problems, 30m revision, 45m mock practice, 15m error analysis).\n"
                f"Recorded qualification: {current_status}.{pref_note}"
            )

        if intent == "job_intelligence" or any(
            word in lower for word in ("job", "vlsi", "pcb", "embedded", "ece", "resume")
        ):
            return (
                f"[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                f"{lang_prefix}Core ECE, hardware, VLSI, PCB, semiconductor, and embedded fresher/final-year "
                "opportunities are tracked in your profile. Full live job scanning arrives in Phase 5."
            )

        if intent == "approval_gate" or any(
            word in lower for word in ("approval", "approve", "send", "email")
        ):
            return (
                f"[Rule-Based Local Fallback — No Gemini API Key Configured]\n"
                f"{lang_prefix}You currently have {pending_approvals} pending approval request(s). "
                "Any external action (submitting an application, sending emails/messages, uploading files) "
                "requires your explicit approval in the 'Approvals Gate' tab first."
            )

        return (
            f"[Rule-Based Local Fallback Limitation — No Gemini API Key Configured]\n"
            f"{lang_prefix}VISION Core does not host a local LLM, so open-ended AI reasoning is "
            "unavailable without GEMINI_API_KEY in .env.\n"
            f"Active long-term memory facts: {memory_count}. "
            "Right now I can still answer structured queries about your Profile, Eligibility verification "
            "checklist, Exam Study Plan, Tasks/Reminders, and Approval Gate."
        )
