"""
LangChain prompt templates for RFP analysis, domain classification,
and relevance scoring.
"""

from langchain.prompts import PromptTemplate

# ─── Full RFP Analysis Prompt ─────────────────────────────────────────────────

RFP_ANALYSIS_PROMPT = PromptTemplate(
    input_variables=[
        "document_content",
        "company_name",
        "company_services",
        "company_clearances",
    ],
    template="""You are an expert government procurement analyst. Analyze the following RFP/RFQ/RFI document and extract structured information.

COMPANY PROFILE:
- Name: {company_name}
- Services: {company_services}
- Certifications/Clearances: {company_clearances}

DOCUMENT CONTENT:
{document_content}

Extract the following information and return a JSON object ONLY (no markdown, no explanation):

{{
  "contract_summary": "2-3 sentence summary of what the contract requires",
  "agency": "full government agency name",
  "sub_agency": "sub-agency or office if mentioned",
  "estimated_value": "numeric dollar amount or null",
  "period_of_performance": "e.g. 12 months, 3 years",
  "set_aside": "e.g. 8(a), SDVOSB, Small Business, or None",
  "naics_code": "NAICS code if mentioned or null",
  "technical_requirements": [
    "specific technical requirement 1",
    "specific technical requirement 2"
  ],
  "compliance_standards": [
    "e.g. FedRAMP Moderate",
    "NIST SP 800-53",
    "CMMC Level 2"
  ],
  "evaluation_criteria": [
    "Technical Approach",
    "Past Performance",
    "Price"
  ],
  "deliverables": [
    "deliverable 1",
    "deliverable 2"
  ],
  "key_dates": {{
    "questions_due": "date or null",
    "proposals_due": "date or null",
    "award_date": "date or null",
    "period_of_performance": "duration string"
  }},
  "contract_domain": "one of: AI, Cloud Computing, Cybersecurity, Data Analytics, GovTech, Digital Transformation, IT Services, Professional Services, Infrastructure, Other",
  "domain_confidence": 0.0-1.0,
  "key_risks": ["risk 1", "risk 2"],
  "key_strengths": ["alignment strength 1", "alignment strength 2"]
}}""",
)


# ─── Domain Classification Prompt ────────────────────────────────────────────

DOMAIN_CLASSIFICATION_PROMPT = PromptTemplate(
    input_variables=["title", "agency", "description"],
    template="""Classify this government contract opportunity into the most appropriate domain.

TITLE: {title}
AGENCY: {agency}
DESCRIPTION: {description}

Return a JSON object ONLY:
{{
  "domain": "one of: AI, Cloud Computing, Cybersecurity, Data Analytics, GovTech, Digital Transformation, IT Services, Professional Services, Infrastructure, Other",
  "confidence": 0.0-1.0,
  "reasoning": "one sentence explanation"
}}""",
)


# ─── Relevance Scoring Prompt ─────────────────────────────────────────────────

SCORING_PROMPT = PromptTemplate(
    input_variables=[
        "company_services",
        "company_clearances",
        "title",
        "agency",
        "contract_domain",
        "technical_requirements",
        "compliance_standards",
        "estimated_value",
        "submission_deadline",
        "set_aside",
        "today_date",
    ],
    template="""You are a government contracting strategy expert. Score this procurement opportunity for bid/no-bid recommendation.

COMPANY CAPABILITIES: {company_services}
COMPANY CERTIFICATIONS: {company_clearances}

OPPORTUNITY:
- Title: {title}
- Agency: {agency}
- Domain: {contract_domain}
- Technical Requirements: {technical_requirements}
- Compliance Standards: {compliance_standards}
- Estimated Value: {estimated_value}
- Submission Deadline: {submission_deadline}
- Set-Aside: {set_aside}
- Today's Date: {today_date}

Score each dimension 0-10 and return JSON ONLY:
{{
  "service_alignment_score": 0-10,
  "compliance_score": 0-10,
  "value_score": 0-10,
  "deadline_score": 0-10,
  "overall_relevance_score": 0-10,
  "recommendation": "BID, REVIEW, or NO_BID",
  "scoring_rationale": "2-3 sentence explanation of the recommendation"
}}

Scoring guidance:
- service_alignment: How well do company services match technical requirements?
- compliance_score: Can the company meet stated compliance standards?
- value_score: Is the contract value attractive (>$1M=high, <$100K=low)?
- deadline_score: Is there adequate time to prepare (>30 days=high, <7 days=low)?
- overall_relevance: Weighted composite score
- BID if overall >= 7.5, REVIEW if 5-7.5, NO_BID if < 5""",
)
