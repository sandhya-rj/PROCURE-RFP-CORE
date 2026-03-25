"""
Initial database schema migration.

Revision ID: 0001_initial_schema
Revises: —
Create Date: 2024-01-01 00:00:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# ── Revision identifiers ──────────────────────────────────────────────────
revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── rfp_opportunities ─────────────────────────────────────────────────
    op.create_table(
        "rfp_opportunities",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("opportunity_id", sa.String(255), nullable=False, unique=True, index=True),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("agency", sa.String(500), nullable=False),
        sa.Column("sub_agency", sa.String(500)),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("procurement_type", sa.String(50), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("domain", sa.String(100)),
        sa.Column("description", sa.Text),
        sa.Column("opportunity_url", sa.Text),
        sa.Column("document_urls", postgresql.JSONB),
        sa.Column("published_date", sa.DateTime(timezone=True)),
        sa.Column("submission_deadline", sa.DateTime(timezone=True)),
        sa.Column("award_date", sa.DateTime(timezone=True)),
        sa.Column("estimated_value", sa.Float),
        sa.Column("contract_ceiling", sa.Float),
        sa.Column("place_of_performance", sa.String(500)),
        sa.Column("state", sa.String(50)),
        sa.Column("naics_code", sa.String(20)),
        sa.Column("psc_code", sa.String(20)),
        sa.Column("set_aside_code", sa.String(100)),
        sa.Column("primary_contact_name", sa.String(200)),
        sa.Column("primary_contact_email", sa.String(200)),
        sa.Column("primary_contact_phone", sa.String(50)),
        sa.Column("documents_downloaded", sa.Boolean, server_default="false"),
        sa.Column("document_processed", sa.Boolean, server_default="false"),
        sa.Column("ai_analyzed", sa.Boolean, server_default="false"),
        sa.Column("indexed_in_es", sa.Boolean, server_default="false"),
        sa.Column("indexed_in_chroma", sa.Boolean, server_default="false"),
        sa.Column("relevance_score", sa.Float),
        sa.Column("recommendation", sa.String(20)),
        sa.Column("last_crawled_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )

    op.create_index("idx_rfp_status", "rfp_opportunities", ["status"])
    op.create_index("idx_rfp_domain", "rfp_opportunities", ["domain"])
    op.create_index("idx_rfp_source", "rfp_opportunities", ["source"])
    op.create_index("idx_rfp_deadline", "rfp_opportunities", ["submission_deadline"])
    op.create_index("idx_rfp_score", "rfp_opportunities", ["relevance_score"])
    op.create_index(
        "idx_rfp_status_domain",
        "rfp_opportunities",
        ["status", "domain"],
    )
    op.create_index(
        "idx_rfp_analyzed",
        "rfp_opportunities",
        ["ai_analyzed", "status"],
    )

    # ── rfp_documents ─────────────────────────────────────────────────────
    op.create_table(
        "rfp_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "opportunity_id",
            sa.String(36),
            sa.ForeignKey("rfp_opportunities.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("original_url", sa.Text),
        sa.Column("local_path", sa.Text),
        sa.Column("file_size_bytes", sa.BigInteger),
        sa.Column("mime_type", sa.String(100)),
        sa.Column("page_count", sa.Integer),
        sa.Column("downloaded", sa.Boolean, server_default="false"),
        sa.Column("text_extracted", sa.Boolean, server_default="false"),
        sa.Column("chunked", sa.Boolean, server_default="false"),
        sa.Column("raw_text", sa.Text),
        sa.Column("sections", postgresql.JSONB),
        sa.Column("chunk_count", sa.Integer),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )

    op.create_index(
        "idx_doc_downloaded",
        "rfp_documents",
        ["downloaded", "text_extracted"],
    )

    # ── rfp_analysis ──────────────────────────────────────────────────────
    op.create_table(
        "rfp_analysis",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "opportunity_id",
            sa.String(36),
            sa.ForeignKey("rfp_opportunities.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
            index=True,
        ),
        sa.Column("model_name", sa.String(100)),
        sa.Column("analysis_duration_seconds", sa.Float),
        sa.Column("contract_summary", sa.Text),
        sa.Column("technical_requirements", postgresql.JSONB),
        sa.Column("compliance_standards", postgresql.JSONB),
        sa.Column("evaluation_criteria", postgresql.JSONB),
        sa.Column("deliverables", postgresql.JSONB),
        sa.Column("key_dates", postgresql.JSONB),
        sa.Column("contract_domain", sa.String(100)),
        sa.Column("domain_confidence", sa.Float),
        sa.Column("service_alignment_score", sa.Float),
        sa.Column("compliance_score", sa.Float),
        sa.Column("value_score", sa.Float),
        sa.Column("deadline_score", sa.Float),
        sa.Column("overall_relevance_score", sa.Float),
        sa.Column("recommendation", sa.String(20)),
        sa.Column("scoring_rationale", sa.Text),
        sa.Column("key_strengths", postgresql.JSONB),
        sa.Column("key_risks", postgresql.JSONB),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )

    # ── proposal_drafts ───────────────────────────────────────────────────
    op.create_table(
        "proposal_drafts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "opportunity_id",
            sa.String(36),
            sa.ForeignKey("rfp_opportunities.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="DRAFT"),
        sa.Column("model_name", sa.String(100)),
        sa.Column("generation_duration_seconds", sa.Float),
        sa.Column("word_count", sa.String(20)),
        sa.Column("executive_summary", sa.Text),
        sa.Column("technical_approach", sa.Text),
        sa.Column("compliance_statement", sa.Text),
        sa.Column("risk_mitigation", sa.Text),
        sa.Column("implementation_timeline", postgresql.JSONB),
        sa.Column("cost_structure_template", postgresql.JSONB),
        sa.Column("reviewer_notes", sa.Text),
        sa.Column("approved_by", sa.String(200)),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )

    # ── crawl_logs ────────────────────────────────────────────────────────
    op.create_table(
        "crawl_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), server_default="RUNNING"),
        sa.Column("new_opportunities", sa.Integer, server_default="0"),
        sa.Column("updated_opportunities", sa.Integer, server_default="0"),
        sa.Column("documents_downloaded", sa.Integer, server_default="0"),
        sa.Column("errors", sa.Integer, server_default="0"),
        sa.Column("error_details", postgresql.JSONB),
        sa.Column("duration_seconds", sa.Float),
    )


def downgrade() -> None:
    op.drop_table("crawl_logs")
    op.drop_table("proposal_drafts")
    op.drop_table("rfp_analysis")
    op.drop_table("rfp_documents")
    op.drop_table("rfp_opportunities")
