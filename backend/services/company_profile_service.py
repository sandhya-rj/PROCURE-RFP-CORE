"""
Company understanding engine for deterministic homepage profiling + embeddings.
"""

import hashlib
import logging
import re
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.llm_provider import get_embeddings
from backend.agents.vector_store import VectorStoreService
from backend.models.company import CompanyProfile

logger = logging.getLogger(__name__)


SERVICE_KEYWORDS = {
    "AI": ["ai", "artificial intelligence", "machine learning", "nlp", "computer vision"],
    "Cloud": ["cloud", "aws", "azure", "gcp", "devops", "kubernetes"],
    "Cybersecurity": ["cybersecurity", "zero trust", "soc", "siem", "incident response"],
    "Data Analytics": ["analytics", "data engineering", "data platform", "dashboard", "bi"],
    "Digital Transformation": ["modernization", "digital transformation", "workflow automation"],
}

TECH_STACK_KEYWORDS = {
    "Python": ["python", "fastapi", "django", "flask"],
    "TypeScript": ["typescript", "node", "nestjs", "next.js", "react"],
    "Java": ["java", "spring", "kotlin"],
    "Cloud-AWS": ["aws", "govcloud", "lambda", "eks"],
    "Cloud-Azure": ["azure", "aks", "azure government"],
    "DevSecOps": ["kubernetes", "terraform", "ci/cd", "devsecops"],
}

INDUSTRY_KEYWORDS = {
    "Government": ["federal", "state", "government", "public sector"],
    "Healthcare": ["healthcare", "hospital", "hipaa", "cms"],
    "Defense": ["defense", "dod", "cmmc", "mission-critical"],
    "Energy": ["energy", "utility", "grid"],
    "Financial Services": ["banking", "finance", "fintech"],
}

CERT_KEYWORDS = ["fedramp", "cmmc", "nist", "iso 27001", "soc 2", "hipaa"]
SECURITY_CLEARANCE_KEYWORDS = ["secret", "top secret", "ts/sci", "public trust"]
CONTRACT_TYPE_KEYWORDS = ["rfp", "rfq", "rfi", "idiq", "bpa", "grant"]


class CompanyProfileService:
    """Build and persist a structured company profile with vector representation."""

    async def build_profile_from_domain(self, domain: str, db: AsyncSession) -> CompanyProfile:
        normalized_domain = self._normalize_domain(domain)
        homepage_url = f"https://{normalized_domain}"

        homepage_text = await self._fetch_homepage_text(homepage_url)
        if not homepage_text:
            fallback_url = f"http://{normalized_domain}"
            homepage_text = await self._fetch_homepage_text(fallback_url)
            homepage_url = fallback_url if homepage_text else homepage_url

        extracted = self._extract_profile_fields(homepage_text)
        profile_json = {
            "domain": normalized_domain,
            "homepage_url": homepage_url,
            **extracted,
        }

        embedding_vector = self._embed_profile(profile_json)
        vector_ref = f"company-{hashlib.sha1(normalized_domain.encode('utf-8')).hexdigest()[:16]}"

        existing_stmt = select(CompanyProfile).where(CompanyProfile.domain == normalized_domain)
        existing_result = await db.execute(existing_stmt)
        company = existing_result.scalar_one_or_none()

        if company is None:
            company = CompanyProfile(
                domain=normalized_domain,
                homepage_url=homepage_url,
                services=extracted["services"],
                industries=extracted["industries"],
                capabilities=extracted["capabilities"],
                certifications=extracted["certifications"],
                technical_stack=extracted["technical_stack"],
                industry_focus=extracted["industry_focus"],
                operating_regions=extracted["operating_regions"],
                accepted_contract_types=extracted["accepted_contract_types"],
                security_clearances=extracted["security_clearances"],
                size_tier=extracted["size_tier"],
                project_capacity_usd=extracted["project_capacity_usd"],
                profile_json=profile_json,
                embedding_vector=embedding_vector,
                vector_ref=vector_ref,
            )
            db.add(company)
        else:
            company.homepage_url = homepage_url
            company.services = extracted["services"]
            company.industries = extracted["industries"]
            company.capabilities = extracted["capabilities"]
            company.certifications = extracted["certifications"]
            company.technical_stack = extracted["technical_stack"]
            company.industry_focus = extracted["industry_focus"]
            company.operating_regions = extracted["operating_regions"]
            company.accepted_contract_types = extracted["accepted_contract_types"]
            company.security_clearances = extracted["security_clearances"]
            company.size_tier = extracted["size_tier"]
            company.project_capacity_usd = extracted["project_capacity_usd"]
            company.profile_json = profile_json
            company.embedding_vector = embedding_vector
            company.vector_ref = vector_ref

        self._store_profile_vector(vector_ref=vector_ref, profile_json=profile_json)
        return company

    def build_fallback_profile(self, domain: str, services: List[str], clearances: List[str]) -> Dict[str, Any]:
        return {
            "domain": self._normalize_domain(domain),
            "homepage_url": None,
            "services": services,
            "industries": ["Government"],
            "capabilities": services,
            "certifications": clearances,
            "technical_stack": [],
            "industry_focus": ["Government"],
            "operating_regions": ["US"],
            "accepted_contract_types": ["RFP", "RFQ", "RFI"],
            "security_clearances": [],
            "size_tier": "medium",
            "project_capacity_usd": 15000000.0,
        }

    async def _fetch_homepage_text(self, url: str) -> str:
        try:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                resp = await client.get(url)
                if resp.status_code >= 400:
                    return ""
                return self._html_to_text(resp.text)
        except Exception as exc:
            logger.warning("Company homepage fetch failed for %s: %s", url, exc)
            return ""

    def _extract_profile_fields(self, text: str) -> Dict[str, Any]:
        lowered = text.lower()

        services = [name for name, kws in SERVICE_KEYWORDS.items() if any(k in lowered for k in kws)]
        industries = [name for name, kws in INDUSTRY_KEYWORDS.items() if any(k in lowered for k in kws)]

        capabilities: List[str] = []
        for _, kws in SERVICE_KEYWORDS.items():
            for kw in kws:
                if kw in lowered:
                    capabilities.append(kw)
        capabilities = sorted(set(capabilities))[:25]

        certifications = [cert for cert in CERT_KEYWORDS if cert in lowered]

        technical_stack = [name for name, kws in TECH_STACK_KEYWORDS.items() if any(k in lowered for k in kws)]
        security_clearances = [clr for clr in SECURITY_CLEARANCE_KEYWORDS if clr in lowered]
        accepted_contract_types = [ctype.upper() for ctype in CONTRACT_TYPE_KEYWORDS if ctype in lowered]

        operating_regions = ["US"]
        if "state of" in lowered or "county" in lowered or "local government" in lowered:
            operating_regions = ["US"]
        if "nationwide" in lowered or "national" in lowered:
            operating_regions = ["NATIONAL"]

        size_tier, project_capacity_usd = self._infer_size_and_capacity(lowered)

        return {
            "services": services or ["General IT Services"],
            "industries": industries or ["Government"],
            "capabilities": capabilities or ["software development"],
            "certifications": certifications,
            "technical_stack": technical_stack,
            "industry_focus": industries or ["Government"],
            "operating_regions": operating_regions,
            "accepted_contract_types": accepted_contract_types or ["RFP", "RFQ", "RFI"],
            "security_clearances": security_clearances,
            "size_tier": size_tier,
            "project_capacity_usd": project_capacity_usd,
        }

    def _embed_profile(self, profile_json: Dict[str, Any]) -> List[float]:
        try:
            embedder = get_embeddings()
            profile_text = (
                f"domain={profile_json.get('domain')} "
                f"services={','.join(profile_json.get('services', []))} "
                f"industries={','.join(profile_json.get('industries', []))} "
                f"capabilities={','.join(profile_json.get('capabilities', []))} "
                f"certifications={','.join(profile_json.get('certifications', []))} "
                f"stack={','.join(profile_json.get('technical_stack', []))} "
                f"size={profile_json.get('size_tier')} "
                f"capacity={profile_json.get('project_capacity_usd')}"
            )
            return embedder.embed_query(profile_text)
        except Exception as exc:
            logger.warning("Company embedding generation failed: %s", exc)
            return []

    def _store_profile_vector(self, vector_ref: str, profile_json: Dict[str, Any]) -> None:
        try:
            vs = VectorStoreService()
            collection = vs.client.get_or_create_collection(
                name="company_profiles",
                metadata={"hnsw:space": "cosine", "description": "Company profile vectors"},
            )
            profile_text = (
                f"services: {', '.join(profile_json.get('services', []))}; "
                f"industries: {', '.join(profile_json.get('industries', []))}; "
                f"capabilities: {', '.join(profile_json.get('capabilities', []))}; "
                f"certifications: {', '.join(profile_json.get('certifications', []))}; "
                f"technical_stack: {', '.join(profile_json.get('technical_stack', []))}; "
                f"size_tier: {profile_json.get('size_tier')}; "
                f"project_capacity_usd: {profile_json.get('project_capacity_usd')}"
            )
            collection.upsert(
                ids=[vector_ref],
                documents=[profile_text],
                metadatas=[{"domain": profile_json.get("domain", "")}],
            )
        except Exception as exc:
            logger.warning("Company vector store upsert failed: %s", exc)

    @staticmethod
    def _normalize_domain(domain: str) -> str:
        value = domain.strip().lower()
        value = re.sub(r"^https?://", "", value)
        return value.split("/")[0]

    @staticmethod
    def _html_to_text(html: str) -> str:
        no_script = re.sub(r"<script[\s\S]*?</script>", " ", html, flags=re.IGNORECASE)
        no_style = re.sub(r"<style[\s\S]*?</style>", " ", no_script, flags=re.IGNORECASE)
        no_tags = re.sub(r"<[^>]+>", " ", no_style)
        normalized = re.sub(r"\s+", " ", no_tags).strip()
        return normalized[:20000]

    @staticmethod
    def _infer_size_and_capacity(lowered_text: str) -> tuple[str, float]:
        """Heuristic inference for company size tier and project capacity."""
        if any(x in lowered_text for x in ["fortune 500", "global", "10,000 employees", "enterprise-scale"]):
            return "large", 100_000_000.0
        if any(x in lowered_text for x in ["small business", "sba", "under 100 employees", "boutique"]):
            return "small", 3_000_000.0
        if any(x in lowered_text for x in ["mid-market", "500 employees", "regional integrator"]):
            return "medium", 15_000_000.0
        return "medium", 15_000_000.0
