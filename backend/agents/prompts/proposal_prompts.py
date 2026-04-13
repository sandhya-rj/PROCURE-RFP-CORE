"""
LangChain prompt templates for proposal section generation.
"""

from langchain.prompts import PromptTemplate

# ─── Executive Summary Prompt ─────────────────────────────────────────────────

EXECUTIVE_SUMMARY_PROMPT = PromptTemplate(
    input_variables=[
        "rfp_title",
        "agency",
        "contract_domain",
        "contract_summary",
        "technical_requirements",
        "evaluation_criteria",
        "company_name",
        "company_services",
        "company_clearances",
        "company_strengths",
    ],
    template="""Write a compelling executive summary for a government contract proposal.

RFP: {rfp_title}
AGENCY: {agency}
DOMAIN: {contract_domain}
REQUIREMENT SUMMARY: {contract_summary}
TECHNICAL REQUIREMENTS: {technical_requirements}
EVALUATION CRITERIA: {evaluation_criteria}

PROPOSING COMPANY: {company_name}
OUR SERVICES: {company_services}
OUR CERTIFICATIONS: {company_clearances}
OUR KEY STRENGTHS: {company_strengths}

Write a professional 3-4 paragraph executive summary that:
1. Opens with a clear statement of understanding the agency's mission and need
2. Introduces the company and relevant experience
3. Highlights key technical differentiators and compliance readiness
4. Closes with a commitment statement and value proposition

Write in professional government proposal style. Do not use bullet points. Do not include section headers.""",
)


# ─── Technical Approach Prompt ────────────────────────────────────────────────

TECHNICAL_APPROACH_PROMPT = PromptTemplate(
    input_variables=[
        "technical_requirements",
        "compliance_standards",
        "company_services",
        "company_clearances",
    ],
    template="""Write the Technical Approach section for a government proposal.

TECHNICAL REQUIREMENTS FROM RFP: {technical_requirements}
COMPLIANCE STANDARDS REQUIRED: {compliance_standards}
OUR TECHNICAL CAPABILITIES: {company_services}
OUR CERTIFICATIONS: {company_clearances}

Write a detailed Technical Approach section (4-6 paragraphs) that:
1. Describes the proposed technical solution methodology
2. Addresses each key technical requirement specifically
3. Explains the technology stack, tools, and frameworks to be used
4. Describes the systems integration approach
5. Outlines the quality assurance and testing strategy
6. Addresses security and compliance requirements

Use professional proposal language with clear subsections. Be specific about technical approaches, not generic.""",
)


# ─── Compliance Statement Prompt ─────────────────────────────────────────────

COMPLIANCE_STATEMENT_PROMPT = PromptTemplate(
    input_variables=["compliance_standards", "company_clearances"],
    template="""Write a Compliance and Security Statement for a government proposal.

REQUIRED COMPLIANCE STANDARDS: {compliance_standards}
OUR CURRENT CERTIFICATIONS: {company_clearances}

Write a 2-3 paragraph compliance statement that:
1. Acknowledges and addresses each required compliance standard
2. Describes our existing certifications and compliance posture
3. Outlines our plan to achieve any additional required certifications
4. References specific frameworks that are explicitly required by the RFP with specificity

Be factual, specific, and professional. Do not claim certifications not listed above.""",
)


# ─── Implementation Timeline Prompt ──────────────────────────────────────────

IMPLEMENTATION_TIMELINE_PROMPT = PromptTemplate(
    input_variables=["rfp_title", "deliverables", "period_of_performance"],
    template="""Create a detailed project implementation timeline for this government contract.

PROJECT: {rfp_title}
KEY DELIVERABLES: {deliverables}
PERIOD OF PERFORMANCE: {period_of_performance}

Return a JSON array of project phases ONLY (no other text):
[
  {{
    "phase": "Phase 1: Project Initiation & Planning",
    "duration": "Months 1-2",
    "deliverables": ["Project Management Plan", "Kickoff Meeting", "Requirements Baseline"],
    "milestones": ["PWS Kickoff", "Government Approval of PMP"]
  }},
  ...
]

Include 4-6 phases that cover the full period of performance. Each phase should have meaningful deliverables from the RFP.""",
)


# ─── Risk Mitigation Prompt ───────────────────────────────────────────────────

RISK_MITIGATION_PROMPT = PromptTemplate(
    input_variables=["rfp_title", "agency", "key_risks", "technical_requirements"],
    template="""Write a Risk Management section for a government proposal.

PROJECT: {rfp_title}
AGENCY: {agency}
IDENTIFIED RISKS: {key_risks}
TECHNICAL REQUIREMENTS: {technical_requirements}

Write a comprehensive Risk Management section (3-4 paragraphs) that:
1. Describes the risk management methodology (probability/impact matrix)
2. Identifies 3-5 key risks with specific mitigation strategies
3. Describes continuous monitoring approach
4. Addresses schedule, technical, and compliance risks

Be specific to this contract. Use professional proposal language.""",
)


# ─── Cost Structure Prompt ────────────────────────────────────────────────────

COST_STRUCTURE_PROMPT = PromptTemplate(
    input_variables=["rfp_title", "contract_domain", "period_of_performance"],
    template="""Create a cost structure template for a government contract proposal.

PROJECT: {rfp_title}
DOMAIN: {contract_domain}
PERIOD OF PERFORMANCE: {period_of_performance}

Return a JSON object ONLY with the cost structure:
{{
  "pricing_approach": "e.g. Firm Fixed Price (FFP) with Time & Materials (T&M) CLIN for optional services",
  "categories": [
    {{
      "category": "Direct Labor",
      "description": "Program Manager, Senior Engineers, Junior Staff",
      "unit": "Labor Hours",
      "estimated_range": "$XXX,XXX - $XXX,XXX"
    }},
    {{
      "category": "Subcontractors",
      "description": "Specialized subcontractor support",
      "unit": "Lump Sum",
      "estimated_range": "TBD based on scope"
    }},
    {{
      "category": "Other Direct Costs (ODC)",
      "description": "Travel, equipment, licenses, materials",
      "unit": "Actual",
      "estimated_range": "$XX,XXX - $XX,XXX"
    }},
    {{
      "category": "Overhead (OH)",
      "description": "Fringe benefits, facilities, indirect labor",
      "unit": "Rate applied to Direct Labor",
      "estimated_range": "XX%"
    }},
    {{
      "category": "G&A",
      "description": "General and Administrative costs",
      "unit": "Rate applied to total costs",
      "estimated_range": "XX%"
    }},
    {{
      "category": "Fee/Profit",
      "description": "Contract fee",
      "unit": "Rate",
      "estimated_range": "X-XX%"
    }}
  ],
  "total_estimated_range": "$X,XXX,XXX - $X,XXX,XXX",
  "notes": "Detailed cost breakdown to be provided upon request. All rates are fully burdened.",
  "contract_vehicles": ["Primary IDIQ Vehicle", "Agency BPA", "Open Competition"]
}}""",
)
