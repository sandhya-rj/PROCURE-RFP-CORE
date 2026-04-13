"""
Backend models package — imports all ORM models for registration.
"""
from backend.models.rfp import RFPOpportunity, RFPDocument, CrawlLog
from backend.models.analysis import RFPAnalysis, AnalysisChunk
from backend.models.proposal import ProposalDraft
from backend.models.company import CompanyProfile, OpportunityContact, DecisionFeedback
from backend.models.product_state import (
    ActionRecord,
    DecisionRecord,
    EmailRecord,
    PipelineItem,
    QueryHistory,
    User,
    UserOpportunity,
    UserProfileMemory,
)
from backend.models.learning import (
    ActivityLog,
    Assignment,
    ModelRegistry,
    Notification,
    OpportunityFeature,
    Organization,
    OrganizationUser,
    OutcomeRecord,
    SharedPipeline,
)
from backend.models.autonomy import (
    AgentMemoryLongTerm,
    AgentMemoryShortTerm,
    AgentTask,
    AutonomousMode,
    TaskApproval,
    TaskExecutionLog,
)
from backend.models.phase9 import (
    ComplianceMatrixItem,
    EvaluationSimulationRun,
    ExtractedRequirement,
    KnowledgeAsset,
    ProposalExecution,
    SubmissionWorkflowEvent,
    TemplateLearningPattern,
)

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
    "User",
    "QueryHistory",
    "UserOpportunity",
    "DecisionRecord",
    "PipelineItem",
    "ActionRecord",
    "EmailRecord",
    "UserProfileMemory",
    "Organization",
    "OrganizationUser",
    "SharedPipeline",
    "Assignment",
    "ActivityLog",
    "Notification",
    "OutcomeRecord",
    "OpportunityFeature",
    "ModelRegistry",
    "AutonomousMode",
    "AgentTask",
    "TaskApproval",
    "TaskExecutionLog",
    "AgentMemoryShortTerm",
    "AgentMemoryLongTerm",
    "ProposalExecution",
    "ExtractedRequirement",
    "ComplianceMatrixItem",
    "SubmissionWorkflowEvent",
    "KnowledgeAsset",
    "TemplateLearningPattern",
    "EvaluationSimulationRun",
]
