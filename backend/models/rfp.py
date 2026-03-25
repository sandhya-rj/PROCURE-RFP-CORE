"""
SQLAlchemy ORM models for RFP opportunities and documents.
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
    Enum as SAEnum,
    func,
)
from sqlalchemy.dialects.postgresql import UUID, ARRAY
from sqlalchemy.orm import relationship
import enum

from backend.database.session import Base


class ProcurementType(str, enum.Enum):
    RFP = "RFP"
    RFQ = "RFQ"
    RFI = "RFI"
    IDIQ = "IDIQ"
    BPA = "BPA"
    GRANT = "GRANT"
    OTHER = "OTHER"


class OpportunityStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    AWARDED = "AWARDED"
    CANCELLED = "CANCELLED"
    PENDING = "PENDING"


class ContractDomain(str, enum.Enum):
    AI = "AI"
    CLOUD_COMPUTING = "Cloud Computing"
    CYBERSECURITY = "Cybersecurity"
    DATA_ANALYTICS = "Data Analytics"
    GOVTECH = "GovTech"
    DIGITAL_TRANSFORMATION = "Digital Transformation"
    IT_SERVICES = "IT Services"
    PROFESSIONAL_SERVICES = "Professional Services"
    INFRASTRUCTURE = "Infrastructure"
    OTHER = "Other"


class CrawlSource(str, enum.Enum):
    SAM_GOV = "sam.gov"
    NASPO = "naspo"
    SOURCEWELL = "sourcewell"
    BIDNET = "bidnet"
    DEMANDSTAR = "demandstar"
    MANUAL = "manual"


class RFPOpportunity(Base):
    """Core RFP/RFQ/RFI opportunity record."""
    __tablename__ = "rfp_opportunities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    opportunity_id = Column(String(255), unique=True, nullable=False, index=True)
    title = Column(String(1024), nullable=False)
    agency = Column(String(512), nullable=False, index=True)
    sub_agency = Column(String(512), nullable=True)
    source = Column(SAEnum(CrawlSource), nullable=False, index=True)
    procurement_type = Column(
        SAEnum(ProcurementType),
        nullable=False,
        default=ProcurementType.RFP,
        index=True,
    )
    status = Column(
        SAEnum(OpportunityStatus),
        nullable=False,
        default=OpportunityStatus.ACTIVE,
        index=True,
    )
    domain = Column(
        SAEnum(ContractDomain),
        nullable=True,
        index=True,
    )

    # Dates
    published_date = Column(DateTime(timezone=True), nullable=True, index=True)
    submission_deadline = Column(DateTime(timezone=True), nullable=True, index=True)
    award_date = Column(DateTime(timezone=True), nullable=True)

    # Financial
    estimated_value = Column(Float, nullable=True)
    contract_ceiling = Column(Float, nullable=True)
    set_aside_code = Column(String(50), nullable=True)

    # Location
    place_of_performance = Column(String(512), nullable=True)
    state = Column(String(50), nullable=True)

    # Content
    description = Column(Text, nullable=True)
    naics_code = Column(String(20), nullable=True, index=True)
    psc_code = Column(String(20), nullable=True)

    # URLs
    opportunity_url = Column(Text, nullable=True)
    document_urls = Column(JSON, nullable=True, default=list)

    # Contact
    primary_contact_name = Column(String(255), nullable=True)
    primary_contact_email = Column(String(255), nullable=True)
    primary_contact_phone = Column(String(50), nullable=True)

    # Processing flags
    documents_downloaded = Column(Boolean, default=False)
    document_processed = Column(Boolean, default=False, index=True)
    ai_analyzed = Column(Boolean, default=False, index=True)
    indexed_in_es = Column(Boolean, default=False)
    indexed_in_chroma = Column(Boolean, default=False)

    # Scoring
    relevance_score = Column(Float, nullable=True, index=True)
    recommendation = Column(String(20), nullable=True)  # BID, NO_BID, REVIEW

    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    last_crawled_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    documents = relationship("RFPDocument", back_populates="opportunity", cascade="all, delete-orphan")
    analysis = relationship("RFPAnalysis", back_populates="opportunity", uselist=False, cascade="all, delete-orphan")
    proposals = relationship("ProposalDraft", back_populates="opportunity", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_rfp_status_domain", "status", "domain"),
        Index("ix_rfp_agency_status", "agency", "status"),
        Index("ix_rfp_deadline_status", "submission_deadline", "status"),
        Index("ix_rfp_score", "relevance_score"),
    )

    def __repr__(self) -> str:
        return f"<RFPOpportunity id={self.opportunity_id} title={self.title[:50]}>"


class RFPDocument(Base):
    """Attached documents (PDFs, DOCs, etc.) for an RFP opportunity."""
    __tablename__ = "rfp_documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    opportunity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("rfp_opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    filename = Column(String(512), nullable=False)
    original_url = Column(Text, nullable=True)
    local_path = Column(Text, nullable=True)
    file_size_bytes = Column(Integer, nullable=True)
    mime_type = Column(String(100), nullable=True)
    page_count = Column(Integer, nullable=True)

    # Processing state
    downloaded = Column(Boolean, default=False)
    text_extracted = Column(Boolean, default=False)
    chunked = Column(Boolean, default=False)

    # Extracted content
    raw_text = Column(Text, nullable=True)
    extracted_sections = Column(JSON, nullable=True)
    chunk_count = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relationships
    opportunity = relationship("RFPOpportunity", back_populates="documents")

    __table_args__ = (
        Index("ix_doc_opportunity_downloaded", "opportunity_id", "downloaded"),
    )


class CrawlLog(Base):
    """Audit log for crawler runs."""
    __tablename__ = "crawl_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source = Column(SAEnum(CrawlSource), nullable=False, index=True)
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(50), default="running")  # running, success, failed
    new_opportunities_found = Column(Integer, default=0)
    updated_opportunities = Column(Integer, default=0)
    documents_downloaded = Column(Integer, default=0)
    errors_count = Column(Integer, default=0)
    error_details = Column(JSON, nullable=True)
    duration_seconds = Column(Float, nullable=True)
