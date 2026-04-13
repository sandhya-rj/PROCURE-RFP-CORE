"""
Phase 5 product-state models for persistent multi-user workflows.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.orm import relationship

from backend.database.session import Base


class DecisionType(str, enum.Enum):
    BID = "BID"
    REVIEW = "REVIEW"
    SKIP = "SKIP"


class PipelineStage(str, enum.Enum):
    NEW = "NEW"
    REVIEWING = "REVIEWING"
    PURSUING = "PURSUING"
    SUBMITTED = "SUBMITTED"
    WON = "WON"
    LOST = "LOST"


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(320), nullable=False, unique=True, index=True)
    name = Column(String(255), nullable=False)
    hashed_password = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class QueryHistory(Base):
    __tablename__ = "queries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    query_text = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")


class UserOpportunity(Base):
    __tablename__ = "user_opportunities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    opportunity_id = Column(String(255), nullable=False, index=True)
    match_score = Column(Float, nullable=False, default=0.0)
    decision = Column(String(20), nullable=False, default=DecisionType.REVIEW.value)
    saved_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "opportunity_id", name="uq_user_opp"),
        Index("ix_user_opportunities_user_saved", "user_id", "saved_at"),
    )


class DecisionRecord(Base):
    __tablename__ = "decisions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    opportunity_id = Column(String(255), nullable=False, index=True)
    decision = Column(String(20), nullable=False)
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_decisions_user_time", "user_id", "timestamp"),
    )


class PipelineItem(Base):
    __tablename__ = "pipeline_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    opportunity_id = Column(String(255), nullable=False, index=True)
    stage = Column(String(20), nullable=False, default=PipelineStage.NEW.value, index=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "opportunity_id", name="uq_pipeline_user_opp"),
        Index("ix_pipeline_user_stage", "user_id", "stage"),
    )


class ActionRecord(Base):
    __tablename__ = "actions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    opportunity_id = Column(String(255), nullable=False, index=True)
    action_type = Column(String(100), nullable=False)
    completed = Column(Boolean, nullable=False, default=False)
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_actions_user_completed", "user_id", "completed"),
    )


class EmailRecord(Base):
    __tablename__ = "emails"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    opportunity_id = Column(String(255), nullable=False, index=True)
    subject = Column(String(500), nullable=False)
    body = Column(Text, nullable=False)
    sent = Column(Boolean, nullable=False, default=False)
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_emails_user_sent", "user_id", "sent"),
    )


class UserProfileMemory(Base):
    __tablename__ = "user_profile_memory"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    inferred_services = Column(JSON, nullable=False, default=list)
    inferred_capabilities = Column(JSON, nullable=False, default=list)
    inferred_agencies = Column(JSON, nullable=False, default=list)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
