"""
Company understanding engine for RFP OS CORE agent pipeline.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.company import CompanyProfile
from backend.services.company_profile_service import CompanyProfileService


class CompanyService:
    """Build and persist a normalized company profile used by downstream engines."""

    def __init__(self) -> None:
        self._profile_service = CompanyProfileService()

    async def build_company_profile(
        self,
        db: AsyncSession,
        company_domain: Optional[str],
        company_description: Optional[str],
    ) -> Dict[str, Any]:
        normalized_domain = (company_domain or self._infer_domain(company_description) or "undisclosed-company").strip().lower()
        provided_domain = (company_domain or "").strip().lower() not in {"", "unknown", "undisclosed-company", "n/a", "none"}
        explicit_domain = provided_domain and normalized_domain not in {"", "unknown", "undisclosed-company", "n/a", "none"}

        if explicit_domain:
            profile_record = await self._profile_service.build_profile_from_domain(normalized_domain, db)
            await db.flush()
            profile = dict(profile_record.profile_json or {})
        else:
            inferred = self._infer_from_description(company_description or "")
            profile = {
                "domain": normalized_domain,
                "homepage_url": None,
                "services": inferred["services"],
                "capabilities": inferred["capabilities"],
                "industry_focus": inferred["industry_focus"],
                "certifications": inferred["certifications"],
                "delivery_model": inferred["delivery_model"],
                "inferred_strengths": inferred["inferred_strengths"],
                "inferred_experience_level": inferred["inferred_experience_level"],
                "data_gaps": inferred["data_gaps"],
            }
            await self._upsert_profile(db, profile)

        profile.setdefault("services", [])
        profile.setdefault("capabilities", [])
        profile.setdefault("industry_focus", [])
        profile.setdefault("certifications", [])
        profile.setdefault("delivery_model", "unspecified")
        profile.setdefault("inferred_strengths", [])
        profile.setdefault("data_gaps", [])
        profile.setdefault("inferred_experience_level", self._infer_experience_level(profile))
        profile["domain"] = normalized_domain

        return profile

    async def _upsert_profile(self, db: AsyncSession, profile: Dict[str, Any]) -> None:
        stmt = select(CompanyProfile).where(CompanyProfile.domain == profile["domain"])
        result = await db.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing is None:
            db.add(
                CompanyProfile(
                    domain=profile["domain"],
                    homepage_url=profile.get("homepage_url"),
                    services=profile.get("services", []),
                    industries=profile.get("industry_focus", []),
                    capabilities=profile.get("capabilities", []),
                    certifications=profile.get("certifications", []),
                    technical_stack=profile.get("technical_stack", []),
                    industry_focus=profile.get("industry_focus", []),
                    operating_regions=profile.get("operating_regions", ["US"]),
                    accepted_contract_types=profile.get("accepted_contract_types", ["RFP", "RFQ", "RFI"]),
                    security_clearances=profile.get("security_clearances", []),
                    size_tier=profile.get("size_tier", "medium"),
                    project_capacity_usd=float(profile.get("project_capacity_usd", 15000000.0)),
                    profile_json=profile,
                )
            )
        else:
            existing.services = profile.get("services", [])
            existing.capabilities = profile.get("capabilities", [])
            existing.industries = profile.get("industry_focus", [])
            existing.certifications = profile.get("certifications", [])
            existing.industry_focus = profile.get("industry_focus", [])
            existing.profile_json = profile

    def _infer_domain(self, description: Optional[str]) -> Optional[str]:
        if not description:
            return None
        text = description.lower().strip()
        if any(k in text for k in ["saas", "software", "application", "platform"]):
            return "saas-it-services.com"
        if any(k in text for k in ["cyber", "security", "zero trust", "soc", "siem"]):
            return "cyber-it-services.com"
        if "@" in text:
            token = next((w for w in text.split() if "@" in w), "")
            suffix = token.split("@")[-1].strip(".,;:!?()[]{}")
            if "." in suffix:
                return suffix
        return "undisclosed-company"

    def _infer_from_description(self, description: str) -> Dict[str, Any]:
        text = description.lower()

        services: List[str] = []
        capabilities: List[str] = []
        certifications: List[str] = []
        industry_focus: List[str] = []
        inferred_strengths: List[str] = []
        data_gaps: List[str] = []

        delivery_model = "unspecified"
        if any(x in text for x in ["managed service", "managed services", "24/7 support"]):
            delivery_model = "managed-services"
        elif any(x in text for x in ["project-based", "statement of work", "sow"]):
            delivery_model = "project-based"
        elif any(x in text for x in ["remote", "distributed", "global team"]):
            delivery_model = "remote-first"
        elif any(x in text for x in ["onsite", "on-site", "on site"]):
            delivery_model = "onsite"
        elif any(x in text for x in ["hybrid"]):
            delivery_model = "hybrid"

        service_map = {
            "Cloud Migration": ["aws", "azure", "cloud", "migration", "kubernetes"],
            "Cybersecurity": ["cyber", "zero trust", "siem", "soc", "security"],
            "Software Development": ["software", "development", "engineering", "application", "platform", "saas", "solutions"],
            "Data Analytics": ["analytics", "data", "bi", "etl", "dashboard"],
            "AI Solutions": ["ai", "machine learning", "llm", "nlp"],
            "Application Modernization": ["modernization", "microservices", "api", "refactor"],
        }

        cert_map = {
            "FedRAMP": ["fedramp"],
            "CMMC": ["cmmc"],
            "NIST": ["nist"],
            "ISO 27001": ["iso 27001"],
            "SOC 2": ["soc 2"],
        }

        industry_map = {
            "Government": ["government", "federal", "state", "public sector", "agency"],
            "IT Services": ["software", "saas", "technology", "it services", "application"],
            "Defense": ["defense", "dod", "army", "air force", "navy"],
            "Healthcare": ["health", "hospital", "cms", "hhs"],
            "Energy": ["energy", "utility", "grid"],
        }

        for label, tokens in service_map.items():
            if any(token in text for token in tokens):
                services.append(label)
                capabilities.extend(tokens[:3])

        for label, tokens in cert_map.items():
            if any(token in text for token in tokens):
                certifications.append(label)

        for label, tokens in industry_map.items():
            if any(token in text for token in tokens):
                industry_focus.append(label)

        if "past performance" in text or "federal prime" in text:
            inferred_strengths.append("Documented federal delivery history")
        if "clearance" in text or "secret" in text or "top secret" in text:
            inferred_strengths.append("Security-cleared delivery capability")
        if "devsecops" in text:
            inferred_strengths.append("Integrated DevSecOps execution")
        if "rapid" in text or "agile" in text:
            inferred_strengths.append("Rapid iterative delivery")

        if not services:
            if any(k in text for k in ["cyber", "security"]):
                services.append("Cybersecurity")
            elif any(k in text for k in ["software", "saas", "application"]):
                services.append("Software Development")
            else:
                services.append("IT Services")
        if not capabilities:
            capabilities.extend([token for token in ["security", "software", "delivery"] if token in text] or ["delivery"])
        if not industry_focus:
            industry_focus.append("IT Services")
        if not certifications:
            data_gaps.append("certifications")
        if delivery_model == "unspecified":
            data_gaps.append("delivery_model")

        return {
            "services": sorted(set(services)),
            "capabilities": sorted(set(capabilities)),
            "industry_focus": sorted(set(industry_focus)),
            "certifications": sorted(set(certifications)),
            "delivery_model": delivery_model,
            "inferred_strengths": sorted(set(inferred_strengths)),
            "data_gaps": data_gaps,
            "inferred_experience_level": self._infer_experience_level({"services": services, "certifications": certifications}),
        }

    def _infer_experience_level(self, profile: Dict[str, Any]) -> str:
        service_count = len(profile.get("services", []))
        cert_count = len(profile.get("certifications", []))
        score = service_count + cert_count

        if score >= 6:
            return "advanced"
        if score >= 3:
            return "intermediate"
        return "emerging"
