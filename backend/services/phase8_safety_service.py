"""Safety checks for autonomous task execution."""

from __future__ import annotations

from typing import Any, Dict


class Phase8SafetyService:
    """Centralized guardrails: permissions, data validity, and execution limits."""

    CRITICAL_ACTIONS = {"send_email", "bid_submission", "external_communication"}

    def requires_approval(self, task_type: str, payload: Dict[str, Any]) -> bool:
        return str(task_type).lower() in self.CRITICAL_ACTIONS or bool(payload.get("requires_approval"))

    def validate_payload(self, task_type: str, payload: Dict[str, Any]) -> None:
        t = str(task_type).lower()
        if t == "send_email":
            for field in ["to", "subject", "body", "user_id", "opportunity_id"]:
                if not str(payload.get(field) or "").strip():
                    raise ValueError(f"Missing required payload field: {field}")
        elif t == "update_pipeline":
            for field in ["user_id", "opportunity_id", "stage"]:
                if not str(payload.get(field) or "").strip():
                    raise ValueError(f"Missing required payload field: {field}")
        elif t == "notify_user":
            for field in ["user_id", "message"]:
                if not str(payload.get(field) or "").strip():
                    raise ValueError(f"Missing required payload field: {field}")
        elif t == "schedule_followup":
            for field in ["user_id", "opportunity_id"]:
                if not str(payload.get(field) or "").strip():
                    raise ValueError(f"Missing required payload field: {field}")

    def validate_actor_scope(self, actor_user_id: str | None, payload: Dict[str, Any]) -> None:
        if not actor_user_id:
            return
        target = str(payload.get("user_id") or "").strip()
        if target and target != str(actor_user_id):
            raise ValueError("Permission denied: actor cannot execute task for another user")

    def enforce_retry_limit(self, attempt_count: int, max_retries: int) -> None:
        if int(attempt_count) >= int(max_retries):
            raise ValueError("Retry limit exceeded")
