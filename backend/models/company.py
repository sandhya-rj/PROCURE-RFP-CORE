"""
SQLAlchemy ORM models for company intelligence and deterministic extracted contacts.
"""

import uuid
from sqlalchemy import Column, DateTime, Float, ForeignKey, Index, JSON, String, Text, func
from sqlalchemy.dialects.postgresql import UUID

from backend.database.session import Base


class OpportunityContact(Base):
    """Deterministically extracted contact details associated with an opportunity."""

    __tablename__ = "opportunity_contacts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    opportunity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("rfp_opportunities.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    contact_name = Column(String(255), nullable=True)
    organization_name = Column(String(512), nullable=True)
    emails = Column(JSON, nullable=True, default=list)
    phone_numbers = Column(JSON, nullable=True, default=list)
    extraction_confidence = Column(String(20), nullable=True, default="medium")
    source_summary = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_contact_opp", "opportunity_id"),
    )


class CompanyProfile(Base):
    """Structured company understanding plus vector representation."""

    __tablename__ = "company_profiles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    domain = Column(String(255), nullable=False, unique=True, index=True)
    homepage_url = Column(String(1024), nullable=True)

    services = Column(JSON, nullable=True, default=list)
    industries = Column(JSON, nullable=True, default=list)
    capabilities = Column(JSON, nullable=True, default=list)
    certifications = Column(JSON, nullable=True, default=list)
    technical_stack = Column(JSON, nullable=True, default=list)
    industry_focus = Column(JSON, nullable=True, default=list)
    operating_regions = Column(JSON, nullable=True, default=list)
    accepted_contract_types = Column(JSON, nullable=True, default=list)
    security_clearances = Column(JSON, nullable=True, default=list)

    size_tier = Column(String(20), nullable=True, default="medium")
    project_capacity_usd = Column(Float, nullable=True)

    profile_json = Column(JSON, nullable=True)
    embedding_vector = Column(JSON, nullable=True)
    vector_ref = Column(String(255), nullable=True, unique=True, index=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class DecisionFeedback(Base):
    """Stores prediction and realized outcome for future learning and calibration."""

    __tablename__ = "decision_feedback"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    opportunity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("rfp_opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    company_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("company_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    predicted_decision = Column(String(30), nullable=False)
    predicted_confidence = Column(Float, nullable=True)
    predicted_win_probability = Column(Float, nullable=True)
    predicted_match_score = Column(Float, nullable=True)

    actual_outcome = Column(String(20), nullable=True)  # WIN / LOSS / NO_BID / UNKNOWN
    outcome_notes = Column(Text, nullable=True)
    prediction_delta = Column(Float, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_feedback_opp", "opportunity_id"),
        Index("ix_feedback_outcome", "actual_outcome"),
    )
