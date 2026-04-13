"""Mandatory Phase 8 tests for autonomous execution, approvals, retries, and dedupe."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from backend.database.session import AsyncSessionFactory, _configure_session_factory, init_db
from backend.models.autonomy import ApprovalStatus, TaskStatus
from backend.models.product_state import PipelineItem, User
from backend.services.auth_service import AuthService
from backend.services.phase8_orchestrator_service import Phase8OrchestratorService


async def _ensure_user() -> User:
    auth = AuthService()
    unique = uuid.uuid4().hex[:8]
    email = f"phase8_{unique}@example.com"
    password = "Phase8SecurePass!"

    async with AsyncSessionFactory() as db:
        user = await auth.create_user(db, email=email, name="Phase8 User", password=password)
        await db.commit()
        return user


async def main() -> None:
    await init_db()
    _configure_session_factory()

    service = Phase8OrchestratorService()
    user = await _ensure_user()
    now = datetime.now(timezone.utc)

    async with AsyncSessionFactory() as db:
        mode = await service.set_autonomous_mode(db=db, user=user, enabled=True)

        # TEST 1 - real action execution through update_pipeline
        task_exec = await service.create_task(
            db=db,
            user=user,
            task_type="update_pipeline",
            payload={
                "user_id": str(user.id),
                "opportunity_id": "PHASE8-EXEC-001",
                "stage": "REVIEWING",
            },
            assigned_agent="execution",
            requires_approval=False,
            idempotency_key=f"phase8-exec-{uuid.uuid4().hex}",
            max_retries=3,
        )
        run_exec = await service.run_task(db=db, task_id=str(task_exec.id), actor_user_id=str(user.id), runner_id="test")
        pipeline_row = await db.get(PipelineItem, task_exec.result.get("pipeline_item_id") if task_exec.result else None)
        test1 = {
            "id": 1,
            "name": "EXECUTION",
            "pass": bool(run_exec.get("executed")) and task_exec.status == TaskStatus.COMPLETED.value and pipeline_row is not None,
            "task_status": task_exec.status,
            "result": run_exec,
        }

        # TEST 2 - approval gate blocks critical action until approved
        task_approval = await service.create_task(
            db=db,
            user=user,
            task_type="send_email",
            payload={
                "user_id": str(user.id),
                "opportunity_id": "PHASE8-APPROVAL-001",
                "to": "review@example.com",
                "subject": "Approval Gate Check",
                "body": "This action should require approval.",
            },
            assigned_agent="execution",
            requires_approval=False,
            idempotency_key=f"phase8-approval-{uuid.uuid4().hex}",
            max_retries=2,
        )
        blocked = await service.run_task(db=db, task_id=str(task_approval.id), actor_user_id=str(user.id), runner_id="test")
        approval = await service.decide_approval(
            db=db,
            user=user,
            task_id=str(task_approval.id),
            decision=ApprovalStatus.REJECTED.value,
            reason="Manual rejection during test",
        )
        test2 = {
            "id": 2,
            "name": "APPROVAL",
            "pass": (
                blocked.get("executed") is False
                and "Approval required" in str(blocked.get("message") or "")
                and approval.status == ApprovalStatus.REJECTED.value
            ),
            "blocked": blocked,
            "approval_status": approval.status,
        }

        # TEST 3 - retry and backoff handling
        task_retry = await service.create_task(
            db=db,
            user=user,
            task_type="notify_user",
            payload={
                "user_id": str(user.id),
                # Missing message to trigger payload validation failure.
            },
            assigned_agent="monitoring",
            requires_approval=False,
            idempotency_key=f"phase8-retry-{uuid.uuid4().hex}",
            max_retries=3,
        )
        first_retry = await service.run_task(db=db, task_id=str(task_retry.id), actor_user_id=str(user.id), runner_id="test")
        test3 = {
            "id": 3,
            "name": "RETRY",
            "pass": (
                first_retry.get("executed") is False
                and task_retry.status == TaskStatus.PENDING.value
                and int(task_retry.attempt_count) == 1
                and task_retry.next_run_at is not None
                and task_retry.next_run_at > now
            ),
            "result": first_retry,
            "attempt_count": int(task_retry.attempt_count),
            "next_run_at": task_retry.next_run_at,
        }

        # TEST 4 - dedupe/idempotency prevents duplicate task creation
        key = f"phase8-dedupe-{uuid.uuid4().hex}"
        dedupe_a = await service.create_task(
            db=db,
            user=user,
            task_type="monitor_opportunity",
            payload={"user_id": str(user.id), "opportunity_id": "PHASE8-DEDUPE-001"},
            assigned_agent="monitoring",
            requires_approval=False,
            idempotency_key=key,
            max_retries=3,
        )
        dedupe_b = await service.create_task(
            db=db,
            user=user,
            task_type="monitor_opportunity",
            payload={"user_id": str(user.id), "opportunity_id": "PHASE8-DEDUPE-001"},
            assigned_agent="monitoring",
            requires_approval=False,
            idempotency_key=key,
            max_retries=3,
        )
        test4 = {
            "id": 4,
            "name": "NO_DUPLICATES",
            "pass": str(dedupe_a.id) == str(dedupe_b.id),
            "task_a": str(dedupe_a.id),
            "task_b": str(dedupe_b.id),
        }

        await db.commit()

        output: Dict[str, Any] = {
            "tests": [test1, test2, test3, test4],
            "all_passed": all(t["pass"] for t in [test1, test2, test3, test4]),
            "summary": {
                "autonomous_mode": bool(mode.enabled),
                "execution_status": run_exec.get("status"),
                "approval_blocked": blocked.get("executed") is False,
                "retry_attempt_count": int(task_retry.attempt_count),
            },
        }

        print(json.dumps(output, indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(main())
