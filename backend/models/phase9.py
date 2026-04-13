"""Phase 9 models for autonomous deal-closing execution."""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSON, UUID

from backend.database.session import Base


class RequirementType(str, enum.Enum):
    TECHNICAL = "technical"
    SUBMISSION = "submission"
    EVALUATION = "evaluation"


class ComplianceStatus(str, enum.Enum):
    COMPLIANT = "compliant"
    PARTIAL = "partial"
    MISSING = "missing"


class ProposalWorkflowState(str, enum.Enum):
    DRAFT = "draft"
    REVIEW = "review"
    APPROVED = "approved"
    SUBMITTED = "submitted"


class OutcomeStatus(str, enum.Enum):
    WON = "won"
    LOST = "lost"
    UNKNOWN = "unknown"


class ProposalExecution(Base):
    __tablename__ = "proposal_executions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    opportunity_id = Column(String(255), nullable=False, index=True)
    title = Column(String(1024), nullable=False)
    agency = Column(String(512), nullable=False)

    workflow_state = Column(String(20), nullable=False, default=ProposalWorkflowState.DRAFT.value, index=True)
    outcome_status = Column(String(20), nullable=False, default=OutcomeStatus.UNKNOWN.value, index=True)

    proposal_document = Column(JSON, nullable=False, default=dict)
    traceability = Column(JSON, nullable=False, default=dict)
    pricing_strategy = Column(JSON, nullable=False, default=dict)
    negotiation_intelligence = Column(JSON, nullable=False, default=dict)
    contact_intelligence = Column(JSON, nullable=False, default=dict)

    assembled_docx_path = Column(Text, nullable=True)
    assembled_pdf_path = Column(Text, nullable=True)

    predicted_evaluation_score = Column(Integer, nullable=True)
    missing_compliance_count = Column(Integer, nullable=False, default=0)
    generation_duration_ms = Column(Integer, nullable=True)

    requires_human_override = Column(Boolean, nullable=False, default=True)
    reviewed_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_proposal_exec_user_state", "user_id", "workflow_state"),
        Index("ix_proposal_exec_opp", "opportunity_id"),
    )


class ExtractedRequirement(Base):
    __tablename__ = "extracted_requirements"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    proposal_execution_id = Column(
        UUID(as_uuid=True),
        ForeignKey("proposal_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requirement_type = Column(String(20), nullable=False, index=True)
    requirement_text = Column(Text, nullable=False)
    source_excerpt = Column(Text, nullable=False)
    source_offset = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ComplianceMatrixItem(Base):
    __tablename__ = "compliance_matrix_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    proposal_execution_id = Column(
        UUID(as_uuid=True),
        ForeignKey("proposal_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requirement_id = Column(
        UUID(as_uuid=True),
        ForeignKey("extracted_requirements.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    response_text = Column(Text, nullable=False)
    status = Column(String(20), nullable=False, index=True)
    red_flag = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SubmissionWorkflowEvent(Base):
    __tablename__ = "submission_workflow_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    proposal_execution_id = Column(
        UUID(as_uuid=True),
        ForeignKey("proposal_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_state = Column(String(20), nullable=False)
    to_state = Column(String(20), nullable=False)
    actor_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class KnowledgeAsset(Base):
    __tablename__ = "knowledge_assets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    proposal_execution_id = Column(
        UUID(as_uuid=True),
        ForeignKey("proposal_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    outcome_status = Column(String(20), nullable=False, default=OutcomeStatus.UNKNOWN.value, index=True)
    proposal_snapshot = Column(JSON, nullable=False, default=dict)
    evaluation_snapshot = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TemplateLearningPattern(Base):
    __tablename__ = "template_learning_patterns"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    pattern_key = Column(String(255), nullable=False)
    win_count = Column(Integer, nullable=False, default=0)
    loss_count = Column(Integer, nullable=False, default=0)
    weight = Column(Integer, nullable=False, default=0)
    pattern_metadata = Column(JSON, nullable=False, default=dict)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "pattern_key", name="uq_template_learning_user_pattern"),
    )


class EvaluationSimulationRun(Base):
    __tablename__ = "evaluation_simulation_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    proposal_execution_id = Column(
        UUID(as_uuid=True),
        ForeignKey("proposal_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    predicted_score = Column(Integer, nullable=False)
    weaknesses = Column(JSON, nullable=False, default=list)
    reasoning = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
