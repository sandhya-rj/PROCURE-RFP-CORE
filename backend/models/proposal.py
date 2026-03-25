"""
SQLAlchemy ORM models for proposal drafts.
"""

import uuid
import enum
from datetime import datetime
from sqlalchemy import (
    Column,
    DateTime,
    Enum as SAEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    JSON,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from backend.database.session import Base


class ProposalStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    SUBMITTED = "SUBMITTED"
    WON = "WON"
    LOST = "LOST"
    WITHDRAWN = "WITHDRAWN"


class ProposalDraft(Base):
    """AI-generated proposal draft for a procurement opportunity."""
    __tablename__ = "proposal_drafts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    opportunity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("rfp_opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Versioning
    version = Column(String(20), nullable=False, default="1.0")
    status = Column(SAEnum(ProposalStatus), nullable=False, default=ProposalStatus.DRAFT)

    # Generation metadata
    model_name = Column(String(100), nullable=True)
    generation_duration_seconds = Column(Float, nullable=True)
    word_count = Column(String(20), nullable=True)

    # Proposal sections
    executive_summary = Column(Text, nullable=True)
    technical_approach = Column(Text, nullable=True)
    compliance_statement = Column(Text, nullable=True)
    risk_mitigation = Column(Text, nullable=True)

    # Structured data sections
    implementation_timeline = Column(JSON, nullable=True)   # List of phase dicts
    cost_structure_template = Column(JSON, nullable=True)   # Cost breakdown dict

    # Full serialized proposal (for export)
    full_proposal_json = Column(JSON, nullable=True)

    # Review notes
    reviewer_notes = Column(Text, nullable=True)
    approved_by = Column(String(255), nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    opportunity = relationship("RFPOpportunity", back_populates="proposals")

    __table_args__ = (
        Index("ix_proposal_opportunity_status", "opportunity_id", "status"),
    )

    def __repr__(self) -> str:
        return (
            f"<ProposalDraft id={self.id} opportunity_id={self.opportunity_id} "
            f"version={self.version} status={self.status}>"
        )
