"""
Backend models package — imports all ORM models for registration.
"""
from backend.models.rfp import RFPOpportunity, RFPDocument, CrawlLog
from backend.models.analysis import RFPAnalysis, AnalysisChunk
from backend.models.proposal import ProposalDraft
from backend.models.company import CompanyProfile, OpportunityContact, DecisionFeedback

__all__ = [
    "RFPOpportunity",
    "RFPDocument",
    "CrawlLog",
    "RFPAnalysis",
    "AnalysisChunk",
    "ProposalDraft",
    "CompanyProfile",
    "OpportunityContact",
    "DecisionFeedback",
]
