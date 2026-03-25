#!/usr/bin/env python3
"""
Seed script: populate the database with sample RFP opportunities
for development and testing purposes.

Run from the project root:
    python scripts/seed_data.py
"""

import asyncio
import sys
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

# Ensure project root is on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.session import init_db, AsyncSessionFactory, _configure_session_factory
from backend.models.rfp import RFPOpportunity


SAMPLE_RFPS = [
    {
        "opportunity_id": "SAM-2024-AI-001",
        "title": "AI-Powered Cybersecurity Threat Intelligence Platform",
        "agency": "Department of Homeland Security",
        "sub_agency": "Cybersecurity and Infrastructure Security Agency (CISA)",
        "source": "sam.gov",
        "procurement_type": "RFP",
        "status": "ACTIVE",
        "domain": "AI",
        "description": (
            "DHS seeks a contractor to develop and deploy an AI-powered threat "
            "intelligence platform leveraging machine learning for real-time threat "
            "detection, automated incident response, and predictive analytics across "
            "federal networks. The system must comply with FedRAMP High requirements "
            "and integrate with existing SIEM tools."
        ),
        "published_date": datetime.now(timezone.utc) - timedelta(days=10),
        "submission_deadline": datetime.now(timezone.utc) + timedelta(days=45),
        "estimated_value": 12_500_000.0,
        "naics_code": "541519",
        "set_aside_code": "8(a)",
        "place_of_performance": "Washington, DC",
        "state": "DC",
        "opportunity_url": "https://sam.gov/opp/example-001",
    },
    {
        "opportunity_id": "SAM-2024-CLOUD-002",
        "title": "Cloud Migration Services — Department of Energy Data Centers",
        "agency": "Department of Energy",
        "sub_agency": "Office of the Chief Information Officer",
        "source": "sam.gov",
        "procurement_type": "RFP",
        "status": "ACTIVE",
        "domain": "Cloud Computing",
        "description": (
            "DOE requires comprehensive cloud migration services for transitioning "
            "legacy on-premises data center workloads to AWS GovCloud and Azure "
            "Government. Includes assessment, planning, migration execution, and "
            "post-migration optimization. Must achieve FedRAMP authorization."
        ),
        "published_date": datetime.now(timezone.utc) - timedelta(days=5),
        "submission_deadline": datetime.now(timezone.utc) + timedelta(days=30),
        "estimated_value": 8_200_000.0,
        "naics_code": "541512",
        "place_of_performance": "Various",
        "state": "VA",
        "opportunity_url": "https://sam.gov/opp/example-002",
    },
    {
        "opportunity_id": "SAM-2024-DATA-003",
        "title": "Advanced Data Analytics Platform for Health Policy Research",
        "agency": "Department of Health and Human Services",
        "sub_agency": "Office of the Assistant Secretary for Planning and Evaluation",
        "source": "sam.gov",
        "procurement_type": "RFP",
        "status": "ACTIVE",
        "domain": "Data Analytics",
        "description": (
            "HHS ASPE seeks a data analytics platform to support evidence-based health "
            "policy research. The platform should include big data processing, statistical "
            "modeling, visualization dashboards, and natural language processing for "
            "unstructured health data. HIPAA compliance required."
        ),
        "published_date": datetime.now(timezone.utc) - timedelta(days=15),
        "submission_deadline": datetime.now(timezone.utc) + timedelta(days=20),
        "estimated_value": 5_750_000.0,
        "naics_code": "541511",
        "set_aside_code": "WOSB",
        "place_of_performance": "Washington, DC",
        "state": "DC",
        "opportunity_url": "https://sam.gov/opp/example-003",
    },
    {
        "opportunity_id": "NASPO-2024-CYBER-004",
        "title": "Statewide Cybersecurity Assessment and Managed Security Services",
        "agency": "State of Virginia",
        "sub_agency": "Virginia Information Technologies Agency (VITA)",
        "source": "naspo",
        "procurement_type": "RFQ",
        "status": "ACTIVE",
        "domain": "Cybersecurity",
        "description": (
            "Virginia VITA issues an RFQ for comprehensive cybersecurity assessment "
            "services including penetration testing, vulnerability scanning, security "
            "architecture review, and ongoing managed security operations center (SOC) "
            "services for state agency IT systems. CMMC Level 2 certification preferred."
        ),
        "published_date": datetime.now(timezone.utc) - timedelta(days=8),
        "submission_deadline": datetime.now(timezone.utc) + timedelta(days=60),
        "estimated_value": 3_100_000.0,
        "naics_code": "541519",
        "place_of_performance": "Richmond, VA",
        "state": "VA",
    },
    {
        "opportunity_id": "SAM-2024-DIGITAL-005",
        "title": "Digital Transformation of Veteran Benefits Processing System",
        "agency": "Department of Veterans Affairs",
        "sub_agency": "Veterans Benefits Administration",
        "source": "sam.gov",
        "procurement_type": "IDIQ",
        "status": "ACTIVE",
        "domain": "Digital Transformation",
        "description": (
            "VA VBA seeks to modernize its legacy benefits processing infrastructure "
            "through digital transformation, including migration to cloud-native "
            "microservices, implementation of AI-assisted claims processing, and "
            "development of an improved veteran-facing digital portal. "
            "Section 508 compliance and ADA accessibility required."
        ),
        "published_date": datetime.now(timezone.utc) - timedelta(days=20),
        "submission_deadline": datetime.now(timezone.utc) + timedelta(days=35),
        "estimated_value": 25_000_000.0,
        "contract_ceiling": 50_000_000.0,
        "naics_code": "541512",
        "set_aside_code": "SDVOSB",
        "place_of_performance": "Washington, DC",
        "state": "DC",
        "opportunity_url": "https://sam.gov/opp/example-005",
    },
    {
        "opportunity_id": "SAM-2024-GOVTECH-006",
        "title": "Smart City Infrastructure and IoT Platform — City of Atlanta",
        "agency": "City of Atlanta",
        "sub_agency": "Department of Innovation and Technology",
        "source": "bidnet",
        "procurement_type": "RFP",
        "status": "ACTIVE",
        "domain": "GovTech",
        "description": (
            "Atlanta seeks an integrated smart city platform enabling real-time "
            "monitoring and management of city infrastructure including traffic systems, "
            "public safety sensors, utility networks, and citizen service portals. "
            "The platform must support open APIs, GIS integration, and 5G connectivity."
        ),
        "published_date": datetime.now(timezone.utc) - timedelta(days=3),
        "submission_deadline": datetime.now(timezone.utc) + timedelta(days=55),
        "estimated_value": 7_400_000.0,
        "naics_code": "541330",
        "place_of_performance": "Atlanta, GA",
        "state": "GA",
    },
]


async def seed() -> None:
    print("Initializing database...")
    await init_db()
    _configure_session_factory()

    async with AsyncSessionFactory() as session:
        existing = await session.execute(
            __import__("sqlalchemy", fromlist=["select"]).select(RFPOpportunity).limit(1)
        )
        if existing.scalar_one_or_none():
            print("Database already has data. Skipping seed.")
            return

        print(f"Inserting {len(SAMPLE_RFPS)} sample RFP opportunities...")
        for rfp_data in SAMPLE_RFPS:
            rfp = RFPOpportunity(id=str(uuid4()), **rfp_data)
            session.add(rfp)

        await session.commit()
        print(f"✓ Seeded {len(SAMPLE_RFPS)} opportunities successfully.")


if __name__ == "__main__":
    asyncio.run(seed())
