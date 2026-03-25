"""
SQLAlchemy ORM models for AI analysis results and document chunks.
"""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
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


class RFPAnalysis(Base):
    """AI-generated analysis results for an RFP opportunity."""
    __tablename__ = "rfp_analyses"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    opportunity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("rfp_opportunities.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    # LLM metadata
    model_name = Column(String(100), nullable=True)
    analysis_duration_seconds = Column(Float, nullable=True)

    # AI-extracted content
    contract_summary = Column(Text, nullable=True)
    technical_requirements = Column(JSON, nullable=True, default=list)
    compliance_standards = Column(JSON, nullable=True, default=list)
    evaluation_criteria = Column(JSON, nullable=True, default=list)
    deliverables = Column(JSON, nullable=True, default=list)
    key_dates = Column(JSON, nullable=True, default=dict)
    estimated_value = Column(Float, nullable=True)
    set_aside = Column(String(100), nullable=True)

    # Classification
    contract_domain = Column(String(100), nullable=True)
    domain_confidence = Column(Float, nullable=True)
    sub_domains = Column(JSON, nullable=True, default=list)

    # Scoring (0-10 scale)
    service_alignment_score = Column(Float, nullable=True)
    compliance_score = Column(Float, nullable=True)
    value_score = Column(Float, nullable=True)
    deadline_score = Column(Float, nullable=True)
    overall_relevance_score = Column(Float, nullable=True)

    # Recommendation
    recommendation = Column(String(20), nullable=True)  # BID, REVIEW, NO_BID
    scoring_rationale = Column(Text, nullable=True)
    key_strengths = Column(JSON, nullable=True, default=list)
    key_risks = Column(JSON, nullable=True, default=list)

    # Raw LLM output for debugging
    raw_analysis_json = Column(JSON, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    opportunity = relationship("RFPOpportunity", back_populates="analysis")

    __table_args__ = (
        Index("ix_analysis_score", "overall_relevance_score"),
        Index("ix_analysis_recommendation", "recommendation"),
    )

    def __repr__(self) -> str:
        return (
            f"<RFPAnalysis opportunity_id={self.opportunity_id} "
            f"score={self.overall_relevance_score} rec={self.recommendation}>"
        )


class AnalysisChunk(Base):
    """Semantic text chunks extracted from RFP documents for vector search."""
    __tablename__ = "analysis_chunks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    opportunity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("rfp_opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("rfp_documents.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # Chunk content
    content = Column(Text, nullable=False)
    section_type = Column(String(100), nullable=True)  # overview, requirements, etc.
    chunk_index = Column(Integer, nullable=False, default=0)
    char_count = Column(Integer, nullable=True)
    token_estimate = Column(Integer, nullable=True)

    # Vector store reference
    chroma_id = Column(String(255), nullable=True, unique=True, index=True)
    embedding_model = Column(String(100), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_chunk_opportunity_section", "opportunity_id", "section_type"),
    )
