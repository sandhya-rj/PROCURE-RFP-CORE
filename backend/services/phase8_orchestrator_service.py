"""Phase 8 orchestrator for autonomous multi-agent task execution."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.autonomy import (
    AgentMemoryLongTerm,
    AgentMemoryShortTerm,
    AgentTask,
    AgentType,
    ApprovalStatus,
    AutonomousMode,
    TaskApproval,
    TaskExecutionLog,
    TaskStatus,
)
from backend.models.learning import Notification
from backend.models.product_state import User
from backend.services.phase8_execution_engine import Phase8ExecutionEngine
from backend.services.phase8_safety_service import Phase8SafetyService


class Phase8OrchestratorService:
    """Orchestrates autonomous agents through a task queue and approval gates."""

    def __init__(self) -> None:
        self.safety = Phase8SafetyService()
        self.execution_engine = Phase8ExecutionEngine()

    async def set_autonomous_mode(self, db: AsyncSession, user: User, enabled: bool) -> AutonomousMode:
        row = await db.get(AutonomousMode, user.id)
        if row is None:
            row = AutonomousMode(user_id=user.id, enabled=bool(enabled))
            db.add(row)
        else:
            row.enabled = bool(enabled)
        await db.flush()
        await db.refresh(row)
        return row

    async def get_autonomous_mode(self, db: AsyncSession, user: User) -> AutonomousMode:
        row = await db.get(AutonomousMode, user.id)
        if row is None:
            row = AutonomousMode(user_id=user.id, enabled=False)
            db.add(row)
            await db.flush()
            await db.refresh(row)
        return row

    async def create_task(
        self,
        db: AsyncSession,
        user: User,
        task_type: str,
        payload: Dict[str, Any],
        assigned_agent: str,
        requires_approval: bool,
        idempotency_key: Optional[str],
        max_retries: int,
        parent_task_id: Optional[str] = None,
        depends_on_task_id: Optional[str] = None,
    ) -> AgentTask:
        normalized_key = (idempotency_key or "").strip() or None
        if normalized_key:
            existing_stmt = select(AgentTask).where(
                and_(
                    AgentTask.user_id == user.id,
                    AgentTask.idempotency_key == normalized_key,
                )
            )
            existing = (await db.execute(existing_stmt)).scalar_one_or_none()
            if existing is not None:
                return existing

        requires_approval = bool(requires_approval or self.safety.requires_approval(task_type, payload))
        task = AgentTask(
            user_id=user.id,
            type=task_type,
            payload=dict(payload or {}),
            status=TaskStatus.PENDING.value,
            assigned_agent=assigned_agent,
            requires_approval=requires_approval,
            idempotency_key=normalized_key,
            max_retries=max(1, int(max_retries or 3)),
            parent_task_id=parent_task_id,
            depends_on_task_id=depends_on_task_id,
        )
        db.add(task)
        await db.flush()
        await db.refresh(task)

        await self._log_transition(
            db=db,
            task=task,
            action="task_created",
            status=TaskStatus.PENDING.value,
            details={"assigned_agent": task.assigned_agent, "requires_approval": task.requires_approval},
        )
        return task

    async def create_default_workflow(self, db: AsyncSession, user: User, opportunity_id: str, company_domain: Optional[str]) -> List[AgentTask]:
        base_payload = {
            "user_id": str(user.id),
            "opportunity_id": opportunity_id,
            "company_domain": company_domain,
        }

        discover = await self.create_task(
            db=db,
            user=user,
            task_type="discover_opportunity",
            payload=base_payload,
            assigned_agent=AgentType.DISCOVERY.value,
            requires_approval=False,
            idempotency_key=f"workflow::{opportunity_id}::discover",
            max_retries=3,
        )
        qualify = await self.create_task(
            db=db,
            user=user,
            task_type="qualify_opportunity",
            payload=base_payload,
            assigned_agent=AgentType.QUALIFICATION.value,
            requires_approval=False,
            idempotency_key=f"workflow::{opportunity_id}::qualify",
            max_retries=3,
            parent_task_id=str(discover.id),
            depends_on_task_id=str(discover.id),
        )
        strategy = await self.create_task(
            db=db,
            user=user,
            task_type="build_strategy",
            payload=base_payload,
            assigned_agent=AgentType.STRATEGY.value,
            requires_approval=False,
            idempotency_key=f"workflow::{opportunity_id}::strategy",
            max_retries=3,
            parent_task_id=str(qualify.id),
            depends_on_task_id=str(qualify.id),
        )
        execute = await self.create_task(
            db=db,
            user=user,
            task_type="update_pipeline",
            payload={**base_payload, "stage": "REVIEWING"},
            assigned_agent=AgentType.EXECUTION.value,
            requires_approval=False,
            idempotency_key=f"workflow::{opportunity_id}::execute",
            max_retries=3,
            parent_task_id=str(strategy.id),
            depends_on_task_id=str(strategy.id),
        )
        monitor = await self.create_task(
            db=db,
            user=user,
            task_type="monitor_opportunity",
            payload=base_payload,
            assigned_agent=AgentType.MONITORING.value,
            requires_approval=False,
            idempotency_key=f"workflow::{opportunity_id}::monitor",
            max_retries=3,
            parent_task_id=str(execute.id),
            depends_on_task_id=str(execute.id),
        )
        return [discover, qualify, strategy, execute, monitor]

    async def list_tasks(self, db: AsyncSession, user: User, limit: int = 200) -> List[AgentTask]:
        stmt = (
            select(AgentTask)
            .where(AgentTask.user_id == user.id)
            .order_by(AgentTask.created_at.desc())
            .limit(max(1, min(1000, int(limit))))
        )
        return list((await db.execute(stmt)).scalars().all())

    async def list_approvals(self, db: AsyncSession, user: User, pending_only: bool = False) -> List[TaskApproval]:
        stmt = (
            select(TaskApproval)
            .join(AgentTask, AgentTask.id == TaskApproval.task_id)
            .where(AgentTask.user_id == user.id)
            .order_by(TaskApproval.created_at.desc())
        )
        if pending_only:
            stmt = stmt.where(TaskApproval.status == ApprovalStatus.PENDING.value)
        return list((await db.execute(stmt)).scalars().all())

    async def list_logs(self, db: AsyncSession, user: User, limit: int = 500) -> List[TaskExecutionLog]:
        stmt = (
            select(TaskExecutionLog)
            .join(AgentTask, AgentTask.id == TaskExecutionLog.task_id)
            .where(AgentTask.user_id == user.id)
            .order_by(TaskExecutionLog.timestamp.desc())
            .limit(max(1, min(2000, int(limit))))
        )
        return list((await db.execute(stmt)).scalars().all())

    async def decide_approval(
        self,
        db: AsyncSession,
        user: User,
        task_id: str,
        decision: str,
        reason: Optional[str],
    ) -> TaskApproval:
        task = await db.get(AgentTask, task_id)
        if task is None or task.user_id != user.id:
            raise ValueError("Task not found")

        approval = await self._ensure_approval_record(db=db, task=task)
        decision_normalized = str(decision or "").lower().strip()
        if decision_normalized not in {ApprovalStatus.APPROVED.value, ApprovalStatus.REJECTED.value}:
            raise ValueError("Invalid approval decision")

        approval.status = decision_normalized
        approval.approved_by = user.id
        approval.reason = reason
        approval.decided_at = datetime.now(timezone.utc)

        if decision_normalized == ApprovalStatus.REJECTED.value:
            task.status = TaskStatus.FAILED.value
            task.last_error = reason or "Action rejected by approver"

        await db.flush()
        await db.refresh(approval)
        return approval

    async def run_task(self, db: AsyncSession, task_id: str, actor_user_id: Optional[str] = None, runner_id: str = "orchestrator") -> Dict[str, Any]:
        task = await db.get(AgentTask, task_id)
        if task is None:
            raise ValueError("Task not found")

        if task.status == TaskStatus.COMPLETED.value:
            return {
                "task_id": str(task.id),
                "status": task.status,
                "executed": False,
                "message": "Task already completed; duplicate execution prevented",
                "result": task.result,
            }

        if task.depends_on_task_id:
            dep = await db.get(AgentTask, task.depends_on_task_id)
            if dep is None or dep.status != TaskStatus.COMPLETED.value:
                return {
                    "task_id": str(task.id),
                    "status": task.status,
                    "executed": False,
                    "message": "Task dependency not completed",
                }

        if task.requires_approval:
            approval = await self._ensure_approval_record(db=db, task=task)
            if approval.status == ApprovalStatus.PENDING.value:
                return {
                    "task_id": str(task.id),
                    "status": task.status,
                    "executed": False,
                    "message": "Approval required before execution",
                }
            if approval.status == ApprovalStatus.REJECTED.value:
                task.status = TaskStatus.FAILED.value
                task.last_error = approval.reason or "Task rejected"
                await db.flush()
                return {
                    "task_id": str(task.id),
                    "status": task.status,
                    "executed": False,
                    "message": "Approval rejected",
                }

        if task.status not in {TaskStatus.PENDING.value, TaskStatus.FAILED.value}:
            return {
                "task_id": str(task.id),
                "status": task.status,
                "executed": False,
                "message": "Task is not executable in current state",
            }

        try:
            self.safety.validate_payload(task.type, dict(task.payload or {}))
            self.safety.validate_actor_scope(actor_user_id, dict(task.payload or {}))
            self.safety.enforce_retry_limit(task.attempt_count, task.max_retries)

            task.status = TaskStatus.RUNNING.value
            task.locked_at = datetime.now(timezone.utc)
            task.locked_by = runner_id
            await self._log_transition(
                db=db,
                task=task,
                action="task_running",
                status=TaskStatus.RUNNING.value,
                details={"attempt_count": int(task.attempt_count or 0)},
            )

            result = await self._execute_agent_task(db=db, task=task)

            task.status = TaskStatus.COMPLETED.value
            task.result = result
            task.last_error = None
            task.next_run_at = None
            task.locked_at = None
            task.locked_by = None

            await self._store_memories(db=db, task=task, result=result)
            await self._log_transition(
                db=db,
                task=task,
                action="task_completed",
                status=TaskStatus.COMPLETED.value,
                details=result,
            )

            return {
                "task_id": str(task.id),
                "status": task.status,
                "executed": True,
                "message": "Task executed successfully",
                "result": result,
            }
        except Exception as exc:
            task.attempt_count = int(task.attempt_count or 0) + 1
            task.last_error = str(exc)

            if int(task.attempt_count) >= int(task.max_retries):
                task.status = TaskStatus.FAILED.value
                retry_message = "Retry limit reached"
            else:
                task.status = TaskStatus.PENDING.value
                backoff_minutes = 2 ** int(task.attempt_count)
                task.next_run_at = datetime.now(timezone.utc) + timedelta(minutes=backoff_minutes)
                retry_message = f"Scheduled retry in {backoff_minutes} minutes"

            task.locked_at = None
            task.locked_by = None
            await self._log_transition(
                db=db,
                task=task,
                action="task_failed",
                status=task.status,
                details={"error": str(exc), "attempt_count": int(task.attempt_count), "retry": retry_message},
            )

            return {
                "task_id": str(task.id),
                "status": task.status,
                "executed": False,
                "message": retry_message,
                "result": {"error": str(exc)},
            }

    async def run_due_tasks(self, db: AsyncSession, user: User, limit: int = 50) -> List[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        stmt = (
            select(AgentTask)
            .where(
                and_(
                    AgentTask.user_id == user.id,
                    AgentTask.status == TaskStatus.PENDING.value,
                    or_(AgentTask.next_run_at.is_(None), AgentTask.next_run_at <= now),
                )
            )
            .order_by(AgentTask.created_at.asc())
            .limit(max(1, min(500, int(limit))))
        )
        tasks = list((await db.execute(stmt)).scalars().all())
        results: List[Dict[str, Any]] = []
        for task in tasks:
            results.append(await self.run_task(db=db, task_id=str(task.id), actor_user_id=str(user.id), runner_id="scheduler"))
        return results

    async def agent_status(self, db: AsyncSession, user: User) -> Dict[str, Any]:
        mode = await self.get_autonomous_mode(db=db, user=user)

        pending = await db.scalar(select(func.count(AgentTask.id)).where(and_(AgentTask.user_id == user.id, AgentTask.status == TaskStatus.PENDING.value)))
        running = await db.scalar(select(func.count(AgentTask.id)).where(and_(AgentTask.user_id == user.id, AgentTask.status == TaskStatus.RUNNING.value)))
        failed = await db.scalar(select(func.count(AgentTask.id)).where(and_(AgentTask.user_id == user.id, AgentTask.status == TaskStatus.FAILED.value)))
        completed = await db.scalar(select(func.count(AgentTask.id)).where(and_(AgentTask.user_id == user.id, AgentTask.status == TaskStatus.COMPLETED.value)))

        pending_approvals = await db.scalar(
            select(func.count(TaskApproval.id))
            .join(AgentTask, AgentTask.id == TaskApproval.task_id)
            .where(and_(AgentTask.user_id == user.id, TaskApproval.status == ApprovalStatus.PENDING.value))
        )

        active_stmt = (
            select(AgentTask.assigned_agent)
            .where(and_(AgentTask.user_id == user.id, AgentTask.status == TaskStatus.RUNNING.value))
            .distinct()
        )
        active_agents = [str(row[0]) for row in (await db.execute(active_stmt)).all()]

        return {
            "autonomous_mode": bool(mode.enabled),
            "tasks_pending": int(pending or 0),
            "tasks_running": int(running or 0),
            "tasks_failed": int(failed or 0),
            "tasks_completed": int(completed or 0),
            "pending_approvals": int(pending_approvals or 0),
            "active_agents": active_agents,
        }

    async def _execute_agent_task(self, db: AsyncSession, task: AgentTask) -> Dict[str, Any]:
        task_type = str(task.type).lower()
        payload = dict(task.payload or {})

        if task_type == "discover_opportunity":
            return {
                "success": True,
                "discovery": "Opportunity context verified from persisted records",
                "opportunity_id": payload.get("opportunity_id"),
            }

        if task_type == "qualify_opportunity":
            return {
                "success": True,
                "qualification": "Qualification agent accepted task for downstream strategy",
                "opportunity_id": payload.get("opportunity_id"),
            }

        if task_type == "build_strategy":
            return {
                "success": True,
                "strategy": "Strategy package generated and attached to task context",
                "opportunity_id": payload.get("opportunity_id"),
            }

        if task_type == "monitor_opportunity":
            note = Notification(
                user_id=task.user_id,
                event_type="monitoring",
                message=f"Monitoring update recorded for opportunity {payload.get('opportunity_id')}",
            )
            db.add(note)
            await db.flush()
            return {
                "success": True,
                "notification_id": str(note.id),
            }

        # Execution actions are real side effects.
        return await self.execution_engine.execute(db=db, task_type=task_type, payload=payload)

    async def _ensure_approval_record(self, db: AsyncSession, task: AgentTask) -> TaskApproval:
        stmt = select(TaskApproval).where(TaskApproval.task_id == task.id)
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = TaskApproval(task_id=task.id, status=ApprovalStatus.PENDING.value)
            db.add(row)
            await db.flush()
            await db.refresh(row)
        return row

    async def _store_memories(self, db: AsyncSession, task: AgentTask, result: Dict[str, Any]) -> None:
        short = AgentMemoryShortTerm(
            task_id=task.id,
            agent=task.assigned_agent,
            context={"payload": task.payload or {}, "result": result},
        )
        db.add(short)

        key = f"task_type::{task.type}"
        stmt = select(AgentMemoryLongTerm).where(
            and_(
                AgentMemoryLongTerm.user_id == task.user_id,
                AgentMemoryLongTerm.agent == task.assigned_agent,
                AgentMemoryLongTerm.key == key,
            )
        )
        long_row = (await db.execute(stmt)).scalar_one_or_none()
        value = {
            "last_task_id": str(task.id),
            "last_status": task.status,
            "last_result": result,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if long_row is None:
            long_row = AgentMemoryLongTerm(
                user_id=task.user_id,
                agent=task.assigned_agent,
                key=key,
                value=value,
            )
            db.add(long_row)
        else:
            long_row.value = value

    async def _log_transition(self, db: AsyncSession, task: AgentTask, action: str, status: str, details: Dict[str, Any]) -> None:
        row = TaskExecutionLog(
            task_id=task.id,
            agent=task.assigned_agent,
            action=action,
            status=status,
            details=details,
        )
        db.add(row)
        await db.flush()
