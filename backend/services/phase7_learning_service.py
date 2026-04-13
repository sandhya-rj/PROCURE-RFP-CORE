"""Phase 7 learning loop service with explainable logistic regression."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.learning import (
    ActivityLog,
    Assignment,
    ModelRegistry,
    Notification,
    OpportunityFeature,
    OrgRole,
    Organization,
    OrganizationUser,
    OutcomeRecord,
    OutcomeStatus,
    SharedPipeline,
)
from backend.models.product_state import PipelineItem, PipelineStage, User

FEATURE_NAMES = [
    "capability_fit",
    "compliance_score",
    "timeline_score",
    "agency_score",
]


@dataclass
class TrainingMetrics:
    accuracy: float
    precision: float
    recall: float


@dataclass
class TrainingPayload:
    weights: List[float]
    bias: float
    means: List[float]
    stds: List[float]


def _sigmoid(value: float) -> float:
    bounded = max(-60.0, min(60.0, value))
    return 1.0 / (1.0 + math.exp(-bounded))


class Phase7LearningService:
    """Data-driven outcome learning with explainability and model versioning."""

    async def upsert_feature_row(
        self,
        db: AsyncSession,
        user_id: Any,
        opportunity_id: str,
        capability_fit: float,
        compliance_score: float,
        timeline_score: float,
        agency_score: float,
        match_score: float,
        deterministic_score: float,
        decision: str,
    ) -> OpportunityFeature:
        user_uuid = self._coerce_uuid(user_id)
        stmt = select(OpportunityFeature).where(
            and_(
                OpportunityFeature.user_id == user_uuid,
                OpportunityFeature.opportunity_id == opportunity_id,
            )
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = OpportunityFeature(
                user_id=user_uuid,
                opportunity_id=opportunity_id,
            )
            db.add(row)

        row.capability_fit = float(capability_fit)
        row.compliance_score = float(compliance_score)
        row.timeline_score = float(timeline_score)
        row.agency_score = float(agency_score)
        row.match_score = float(match_score)
        row.deterministic_score = float(deterministic_score)
        row.decision = str(decision or "REVIEW").upper()

        await db.flush()
        await db.refresh(row)
        return row

    async def upsert_outcome(
        self,
        db: AsyncSession,
        user_id: Any,
        opportunity_id: str,
        final_status: str,
        submitted: bool,
    ) -> OutcomeRecord:
        user_uuid = self._coerce_uuid(user_id)
        status = str(final_status or "NO_BID").upper()
        if status not in {OutcomeStatus.WON.value, OutcomeStatus.LOST.value, OutcomeStatus.NO_BID.value}:
            raise ValueError("Invalid final status")

        stmt = select(OutcomeRecord).where(
            and_(OutcomeRecord.user_id == user_uuid, OutcomeRecord.opportunity_id == opportunity_id)
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = OutcomeRecord(
                user_id=user_uuid,
                opportunity_id=opportunity_id,
            )
            db.add(row)

        row.final_status = status
        row.submitted = bool(submitted)

        await db.flush()
        await db.refresh(row)

        await self.log_activity(
            db=db,
            user_id=user_uuid,
            action=f"outcome_{status.lower()}",
            entity_type="opportunity",
            entity_id=opportunity_id,
        )
        return row

    async def train_model(self, db: AsyncSession, user: User) -> Dict[str, Any]:
        org_id = await self._get_org_id_for_user(db, user.id)
        rows = await self._fetch_training_rows(db=db, user_id=user.id, org_id=org_id)

        if len(rows) < 8:
            return {
                "trained": False,
                "reason": "Not enough labeled outcome rows. Need at least 8.",
                "training_rows": len(rows),
            }

        # Stable split for reproducibility.
        split_idx = max(1, int(len(rows) * 0.8))
        train_rows = rows[:split_idx]
        test_rows = rows[split_idx:] or rows[-2:]

        payload = self._fit_logistic_regression(train_rows)

        train_metrics = self._evaluate_dataset(train_rows, payload)
        test_metrics = self._evaluate_dataset(test_rows, payload)

        version = await self._next_model_version(db=db, org_id=org_id)
        model = ModelRegistry(
            org_id=org_id,
            created_by=user.id,
            version=version,
            accuracy=test_metrics.accuracy,
            precision=test_metrics.precision,
            recall=test_metrics.recall,
            training_rows=len(rows),
            feature_names=FEATURE_NAMES,
            parameters={
                "weights": payload.weights,
                "bias": payload.bias,
                "means": payload.means,
                "stds": payload.stds,
                "train_metrics": {
                    "accuracy": train_metrics.accuracy,
                    "precision": train_metrics.precision,
                    "recall": train_metrics.recall,
                },
            },
        )
        db.add(model)
        await db.flush()
        await db.refresh(model)

        await self.log_activity(
            db=db,
            user_id=user.id,
            action="model_trained",
            entity_type="model",
            entity_id=str(model.id),
        )

        return {
            "trained": True,
            "model_id": str(model.id),
            "version": int(model.version),
            "accuracy": round(float(model.accuracy), 4),
            "precision": round(float(model.precision), 4),
            "recall": round(float(model.recall), 4),
            "training_rows": int(model.training_rows),
            "features": list(FEATURE_NAMES),
            "weights": {name: round(payload.weights[idx], 6) for idx, name in enumerate(FEATURE_NAMES)},
            "reasoning": "Deterministic logistic regression trained on real outcomes + stored features.",
        }

    async def predict_probability(
        self,
        db: AsyncSession,
        user: User,
        feature_values: Dict[str, float],
        deterministic_score: Optional[float] = None,
    ) -> Dict[str, Any]:
        org_id = await self._get_org_id_for_user(db, user.id)
        model = await self._latest_model(db=db, org_id=org_id)
        if model is None:
            return {
                "model_available": False,
                "ml_win_probability": None,
                "hybrid_win_probability": round(float(deterministic_score or 0.0), 4),
                "model_version": None,
                "feature_contributions": {},
                "reasoning": ["No trained model yet. Using deterministic score only."],
            }

        params = dict(model.parameters or {})
        payload = TrainingPayload(
            weights=[float(x) for x in params.get("weights", [0.0, 0.0, 0.0, 0.0])],
            bias=float(params.get("bias", 0.0)),
            means=[float(x) for x in params.get("means", [0.0, 0.0, 0.0, 0.0])],
            stds=[float(x) for x in params.get("stds", [1.0, 1.0, 1.0, 1.0])],
        )

        raw_features = [float(feature_values.get(name, 0.0)) for name in FEATURE_NAMES]
        prob, contributions = self._predict_with_contributions(raw_features, payload)
        hybrid = self.hybrid_score(prob, float(deterministic_score or 0.0))

        top = sorted(contributions.items(), key=lambda item: abs(item[1]), reverse=True)[:3]
        reasoning = [
            f"{name} contribution={value:+.4f}" for name, value in top
        ]

        return {
            "model_available": True,
            "ml_win_probability": round(prob, 4),
            "hybrid_win_probability": round(hybrid, 4),
            "model_version": int(model.version),
            "feature_contributions": {k: round(v, 6) for k, v in contributions.items()},
            "feature_weights": {
                FEATURE_NAMES[idx]: round(payload.weights[idx], 6) for idx in range(min(len(FEATURE_NAMES), len(payload.weights)))
            },
            "reasoning": reasoning,
        }

    def hybrid_score(self, ml_probability: float, deterministic_score: float) -> float:
        return max(0.0, min(1.0, 0.6 * float(ml_probability) + 0.4 * float(deterministic_score)))

    async def learning_performance(self, db: AsyncSession, user: User) -> Dict[str, Any]:
        outcomes_stmt = select(OutcomeRecord).where(OutcomeRecord.user_id == user.id)
        outcomes = list((await db.execute(outcomes_stmt)).scalars().all())

        total = len(outcomes)
        won = len([x for x in outcomes if x.final_status == OutcomeStatus.WON.value])
        submitted = len([x for x in outcomes if bool(x.submitted)])

        win_rate = (won / submitted) if submitted else 0.0
        conversion = (submitted / total) if total else 0.0

        org_id = await self._get_org_id_for_user(db, user.id)
        latest_model = await self._latest_model(db, org_id)

        return {
            "total_outcomes": total,
            "submitted": submitted,
            "won": won,
            "win_rate": round(win_rate, 4),
            "conversion": round(conversion, 4),
            "latest_model": {
                "version": int(latest_model.version) if latest_model else None,
                "accuracy": round(float(latest_model.accuracy), 4) if latest_model else None,
                "precision": round(float(latest_model.precision), 4) if latest_model else None,
                "recall": round(float(latest_model.recall), 4) if latest_model else None,
                "training_rows": int(latest_model.training_rows) if latest_model else 0,
            },
        }

    async def create_organization(self, db: AsyncSession, owner: User, name: str) -> Organization:
        org = Organization(name=name.strip())
        db.add(org)
        await db.flush()

        member = OrganizationUser(user_id=owner.id, org_id=org.id, role=OrgRole.ADMIN.value)
        db.add(member)
        await db.flush()

        await self.log_activity(
            db=db,
            user_id=owner.id,
            action="organization_created",
            entity_type="organization",
            entity_id=str(org.id),
        )
        return org

    async def add_organization_user(
        self,
        db: AsyncSession,
        actor: User,
        org_id: str,
        target_user_id: str,
        role: str,
    ) -> OrganizationUser:
        org_uuid = self._coerce_uuid(org_id)
        target_uuid = self._coerce_uuid(target_user_id)
        if str(role).lower() not in {OrgRole.ADMIN.value, OrgRole.MEMBER.value}:
            raise ValueError("Invalid organization role")

        await self._assert_admin(db=db, org_id=org_uuid, user_id=actor.id)

        stmt = select(OrganizationUser).where(
            and_(OrganizationUser.org_id == org_uuid, OrganizationUser.user_id == target_uuid)
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = OrganizationUser(
                org_id=org_uuid,
                user_id=target_uuid,
                role=str(role).lower(),
            )
            db.add(row)
        else:
            row.role = str(role).lower()

        await db.flush()
        await db.refresh(row)

        await self.create_notification(
            db=db,
            user_id=target_uuid,
            event_type="team_added",
            message=f"You were added to organization {org_id} as {row.role}.",
        )
        return row

    async def share_pipeline_item(
        self,
        db: AsyncSession,
        actor: User,
        org_id: str,
        opportunity_id: str,
        assigned_to: Optional[str] = None,
    ) -> SharedPipeline:
        org_uuid = self._coerce_uuid(org_id)
        await self._assert_member(db=db, org_id=org_uuid, user_id=actor.id)

        assigned_uuid = self._coerce_uuid(assigned_to) if assigned_to else None

        stmt = select(SharedPipeline).where(
            and_(SharedPipeline.org_id == org_uuid, SharedPipeline.opportunity_id == opportunity_id)
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = SharedPipeline(
                org_id=org_uuid,
                opportunity_id=opportunity_id,
                created_by=actor.id,
            )
            db.add(row)

        row.assigned_to = assigned_uuid

        await db.flush()
        await db.refresh(row)

        await self.log_activity(
            db=db,
            user_id=actor.id,
            action="shared_pipeline_upsert",
            entity_type="opportunity",
            entity_id=opportunity_id,
        )
        return row

    async def assign_opportunity(
        self,
        db: AsyncSession,
        actor: User,
        opportunity_id: str,
        assigned_user_id: str,
    ) -> Assignment:
        assigned_uuid = self._coerce_uuid(assigned_user_id)

        row = Assignment(
            opportunity_id=opportunity_id,
            assigned_user_id=assigned_uuid,
            assigned_by=actor.id,
        )
        db.add(row)
        await db.flush()
        await db.refresh(row)

        await self.create_notification(
            db=db,
            user_id=assigned_uuid,
            event_type="assignment",
            message=f"Opportunity {opportunity_id} assigned to you.",
        )
        await self.log_activity(
            db=db,
            user_id=actor.id,
            action="assignment_created",
            entity_type="assignment",
            entity_id=str(row.id),
        )

        return row

    async def list_assignments(self, db: AsyncSession, user: User) -> List[Assignment]:
        stmt = select(Assignment).where(Assignment.assigned_user_id == user.id).order_by(desc(Assignment.created_at)).limit(200)
        return list((await db.execute(stmt)).scalars().all())

    async def list_shared_pipeline(self, db: AsyncSession, user: User) -> List[SharedPipeline]:
        org_ids_stmt = select(OrganizationUser.org_id).where(OrganizationUser.user_id == user.id)
        org_ids = [row[0] for row in (await db.execute(org_ids_stmt)).all()]
        if not org_ids:
            return []
        stmt = select(SharedPipeline).where(SharedPipeline.org_id.in_(org_ids)).order_by(desc(SharedPipeline.created_at)).limit(500)
        return list((await db.execute(stmt)).scalars().all())

    async def list_activity_logs(self, db: AsyncSession, user: User) -> List[ActivityLog]:
        stmt = select(ActivityLog).where(ActivityLog.user_id == user.id).order_by(desc(ActivityLog.timestamp)).limit(300)
        return list((await db.execute(stmt)).scalars().all())

    async def list_notifications(self, db: AsyncSession, user: User) -> List[Notification]:
        stmt = select(Notification).where(Notification.user_id == user.id).order_by(desc(Notification.created_at)).limit(300)
        return list((await db.execute(stmt)).scalars().all())

    async def log_activity(
        self,
        db: AsyncSession,
        user_id: Any,
        action: str,
        entity_type: str,
        entity_id: str,
    ) -> ActivityLog:
        row = ActivityLog(
            user_id=self._coerce_uuid(user_id),
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        db.add(row)
        await db.flush()
        return row

    async def create_notification(
        self,
        db: AsyncSession,
        user_id: Any,
        event_type: str,
        message: str,
    ) -> Notification:
        row = Notification(
            user_id=self._coerce_uuid(user_id),
            event_type=event_type,
            message=message,
        )
        db.add(row)
        await db.flush()
        return row

    async def push_opportunity_alert_if_needed(
        self,
        db: AsyncSession,
        user: User,
        opportunity_id: str,
        win_probability: float,
        threshold: float = 0.78,
    ) -> Optional[Notification]:
        if float(win_probability) < float(threshold):
            return None
        return await self.create_notification(
            db=db,
            user_id=user.id,
            event_type="high_value_opportunity",
            message=f"High-value opportunity {opportunity_id} detected with score {win_probability:.2f}.",
        )

    async def schedule_daily_scrape_marker(self, db: AsyncSession, user: User) -> None:
        await self.log_activity(
            db=db,
            user_id=user.id,
            action="scheduler_daily_scrape_requested",
            entity_type="system",
            entity_id="daily_scrape",
        )

    async def _fetch_training_rows(
        self,
        db: AsyncSession,
        user_id: Any,
        org_id: Optional[uuid.UUID],
    ) -> List[Tuple[List[float], int]]:
        if org_id is not None:
            members_stmt = select(OrganizationUser.user_id).where(OrganizationUser.org_id == org_id)
            member_ids = [row[0] for row in (await db.execute(members_stmt)).all()]
        else:
            member_ids = [self._coerce_uuid(user_id)]

        stmt = (
            select(OpportunityFeature, OutcomeRecord)
            .join(
                OutcomeRecord,
                and_(
                    OutcomeRecord.user_id == OpportunityFeature.user_id,
                    OutcomeRecord.opportunity_id == OpportunityFeature.opportunity_id,
                ),
            )
            .where(
                and_(
                    OpportunityFeature.user_id.in_(member_ids),
                    OutcomeRecord.final_status.in_([
                        OutcomeStatus.WON.value,
                        OutcomeStatus.LOST.value,
                        OutcomeStatus.NO_BID.value,
                    ]),
                )
            )
            .order_by(OutcomeRecord.timestamp.asc())
        )

        rows = []
        for feature, outcome in (await db.execute(stmt)).all():
            x = [
                float(feature.capability_fit or 0.0),
                float(feature.compliance_score or 0.0),
                float(feature.timeline_score or 0.0),
                float(feature.agency_score or 0.0),
            ]
            y = 1 if outcome.final_status == OutcomeStatus.WON.value else 0
            rows.append((x, y))
        return rows

    def _fit_logistic_regression(self, rows: Sequence[Tuple[List[float], int]]) -> TrainingPayload:
        x_rows = [list(x) for x, _ in rows]
        y_rows = [int(y) for _, y in rows]

        means = [sum(row[idx] for row in x_rows) / len(x_rows) for idx in range(len(FEATURE_NAMES))]
        stds = []
        for idx in range(len(FEATURE_NAMES)):
            variance = sum((row[idx] - means[idx]) ** 2 for row in x_rows) / len(x_rows)
            stds.append(max(1e-6, math.sqrt(variance)))

        norm_x = [
            [
                (row[idx] - means[idx]) / stds[idx]
                for idx in range(len(FEATURE_NAMES))
            ]
            for row in x_rows
        ]

        weights = [0.0 for _ in FEATURE_NAMES]
        bias = 0.0
        lr = 0.15
        l2 = 0.001
        epochs = 500

        for _ in range(epochs):
            grad_w = [0.0 for _ in FEATURE_NAMES]
            grad_b = 0.0

            for row, y in zip(norm_x, y_rows):
                z = bias + sum(weights[idx] * row[idx] for idx in range(len(FEATURE_NAMES)))
                pred = _sigmoid(z)
                err = pred - y
                for idx in range(len(FEATURE_NAMES)):
                    grad_w[idx] += err * row[idx]
                grad_b += err

            n = float(len(norm_x))
            for idx in range(len(FEATURE_NAMES)):
                grad = (grad_w[idx] / n) + l2 * weights[idx]
                weights[idx] -= lr * grad
            bias -= lr * (grad_b / n)

        return TrainingPayload(weights=weights, bias=bias, means=means, stds=stds)

    def _predict_with_contributions(
        self,
        raw_features: Sequence[float],
        payload: TrainingPayload,
    ) -> Tuple[float, Dict[str, float]]:
        norm = []
        for idx in range(len(FEATURE_NAMES)):
            std = payload.stds[idx] if idx < len(payload.stds) else 1.0
            mean = payload.means[idx] if idx < len(payload.means) else 0.0
            norm.append((float(raw_features[idx]) - mean) / max(std, 1e-6))

        contributions = {
            FEATURE_NAMES[idx]: float(payload.weights[idx]) * float(norm[idx])
            for idx in range(len(FEATURE_NAMES))
        }
        z = float(payload.bias) + sum(contributions.values())
        return _sigmoid(z), contributions

    def _evaluate_dataset(self, rows: Sequence[Tuple[List[float], int]], payload: TrainingPayload) -> TrainingMetrics:
        if not rows:
            return TrainingMetrics(accuracy=0.0, precision=0.0, recall=0.0)

        tp = fp = tn = fn = 0
        for x, y in rows:
            prob, _ = self._predict_with_contributions(x, payload)
            pred = 1 if prob >= 0.5 else 0
            if pred == 1 and y == 1:
                tp += 1
            elif pred == 1 and y == 0:
                fp += 1
            elif pred == 0 and y == 0:
                tn += 1
            else:
                fn += 1

        total = tp + fp + tn + fn
        accuracy = (tp + tn) / total if total else 0.0
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        return TrainingMetrics(accuracy=accuracy, precision=precision, recall=recall)

    async def _latest_model(self, db: AsyncSession, org_id: Optional[uuid.UUID]) -> Optional[ModelRegistry]:
        stmt = (
            select(ModelRegistry)
            .where(ModelRegistry.org_id == org_id)
            .order_by(desc(ModelRegistry.created_at), desc(ModelRegistry.version))
            .limit(1)
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    async def _next_model_version(self, db: AsyncSession, org_id: Optional[uuid.UUID]) -> int:
        stmt = select(func.max(ModelRegistry.version)).where(ModelRegistry.org_id == org_id)
        current = await db.scalar(stmt)
        return int(current or 0) + 1

    async def _get_org_id_for_user(self, db: AsyncSession, user_id: Any) -> Optional[uuid.UUID]:
        stmt = (
            select(OrganizationUser.org_id)
            .where(OrganizationUser.user_id == self._coerce_uuid(user_id))
            .order_by(OrganizationUser.created_at.asc())
            .limit(1)
        )
        row = (await db.execute(stmt)).first()
        return row[0] if row else None

    async def _assert_member(self, db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> None:
        stmt = select(OrganizationUser.id).where(
            and_(OrganizationUser.org_id == org_id, OrganizationUser.user_id == user_id)
        )
        exists = (await db.execute(stmt)).first() is not None
        if not exists:
            raise ValueError("User is not a member of this organization")

    async def _assert_admin(self, db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> None:
        stmt = select(OrganizationUser.id).where(
            and_(
                OrganizationUser.org_id == org_id,
                OrganizationUser.user_id == user_id,
                OrganizationUser.role == OrgRole.ADMIN.value,
            )
        )
        exists = (await db.execute(stmt)).first() is not None
        if not exists:
            raise ValueError("Admin role required")

    def _coerce_uuid(self, value: Any) -> uuid.UUID:
        if isinstance(value, uuid.UUID):
            return value
        if not value:
            raise ValueError("UUID value is required")
        return uuid.UUID(str(value))
