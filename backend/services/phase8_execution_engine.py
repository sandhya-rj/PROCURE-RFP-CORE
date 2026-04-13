"""Execution engine for real autonomous actions."""

from __future__ import annotations

import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Dict

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import settings
from backend.models.learning import Notification
from backend.models.product_state import ActionRecord, PipelineItem, User
from backend.services.product_state_service import ProductStateService


class Phase8ExecutionEngine:
    """Executes side-effecting actions with deterministic result payloads."""

    def __init__(self) -> None:
        self.state_service = ProductStateService()

    async def execute(self, db: AsyncSession, task_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        action = str(task_type).lower()
        if action == "send_email":
            return await self._send_email(db, payload)
        if action == "update_pipeline":
            return await self._update_pipeline(db, payload)
        if action == "notify_user":
            return await self._notify_user(db, payload)
        if action == "schedule_followup":
            return await self._schedule_followup(db, payload)
        raise ValueError(f"Unsupported task action type: {task_type}")

    async def _send_email(self, db: AsyncSession, payload: Dict[str, Any]) -> Dict[str, Any]:
        to_addr = str(payload.get("to") or "").strip()
        subject = str(payload.get("subject") or "").strip()
        body = str(payload.get("body") or "").strip()

        smtp_host = getattr(settings, "SMTP_HOST", "")
        smtp_port = int(getattr(settings, "SMTP_PORT", 587) or 587)
        smtp_user = getattr(settings, "SMTP_USER", "")
        smtp_password = getattr(settings, "SMTP_PASSWORD", "")
        smtp_from = getattr(settings, "SMTP_FROM_EMAIL", smtp_user)

        if not smtp_host or not smtp_user or not smtp_password or not smtp_from:
            raise ValueError("SMTP is not configured; cannot send external email")

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = smtp_from
        msg["To"] = to_addr
        msg.set_content(body)

        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)

        user_id = str(payload.get("user_id"))
        opportunity_id = str(payload.get("opportunity_id"))
        user = await self._get_user(db, user_id)
        if user is None:
            raise ValueError("User not found for email logging")

        row = await self.state_service.create_email(
            db=db,
            user=user,
            opportunity_id=opportunity_id,
            subject=subject,
            body=body,
        )
        row.sent = True

        return {
            "success": True,
            "email_id": str(row.id),
            "to": to_addr,
            "opportunity_id": opportunity_id,
        }

    async def _update_pipeline(self, db: AsyncSession, payload: Dict[str, Any]) -> Dict[str, Any]:
        user_id = str(payload.get("user_id"))
        opportunity_id = str(payload.get("opportunity_id"))
        stage = str(payload.get("stage"))

        user = await self._get_user(db, user_id)
        if user is None:
            raise ValueError("User not found for pipeline update")

        row = await self.state_service.update_pipeline_stage(
            db=db,
            user=user,
            opportunity_id=opportunity_id,
            stage=stage,
        )
        return {
            "success": True,
            "pipeline_item_id": str(row.id),
            "stage": row.stage,
            "opportunity_id": opportunity_id,
        }

    async def _notify_user(self, db: AsyncSession, payload: Dict[str, Any]) -> Dict[str, Any]:
        row = Notification(
            user_id=payload.get("user_id"),
            event_type=str(payload.get("event_type") or "agent_notification"),
            message=str(payload.get("message") or "Autonomous agent notification."),
        )
        db.add(row)
        await db.flush()
        await db.refresh(row)
        return {
            "success": True,
            "notification_id": str(row.id),
        }

    async def _schedule_followup(self, db: AsyncSession, payload: Dict[str, Any]) -> Dict[str, Any]:
        user_id = str(payload.get("user_id"))
        opportunity_id = str(payload.get("opportunity_id"))
        user = await self._get_user(db, user_id)
        if user is None:
            raise ValueError("User not found for follow-up scheduling")

        due_days = int(payload.get("due_in_days") or 2)
        due_at = datetime.now(timezone.utc) + timedelta(days=max(1, due_days))

        action = ActionRecord(
            user_id=user.id,
            opportunity_id=opportunity_id,
            action_type=f"followup_due::{due_at.isoformat()}",
            completed=False,
        )
        db.add(action)
        await db.flush()
        await db.refresh(action)

        return {
            "success": True,
            "action_id": str(action.id),
            "due_at": due_at.isoformat(),
        }

    async def _get_user(self, db: AsyncSession, user_id: str) -> User | None:
        return await db.get(User, user_id)
