from __future__ import annotations

import asyncio
import json
import re
import shutil
import textwrap
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.product_state import User
from backend.services.discovery_service import DiscoveryService


router = APIRouter()

ROOT = Path(__file__).resolve().parents[3]
PIPELINE_SCRIPT = ROOT / "scripts" / "benchmark_rfp_pipeline.py"
PROOF_ROOT = ROOT / "PRODUCTION_PROOF"
RUNS_ROOT = PROOF_ROOT / "runs"
_PIPELINE_LOCKS: dict[str, asyncio.Lock] = {}
_TRAJECTORY_EVENTS: dict[str, list[dict[str, str]]] = {}
GENERATION_CONTRACT_VERSION = "2026-ship-critical-v2"


class Trajectory2ExecuteRequest(BaseModel):
    query: str = Field(min_length=2, max_length=4000)
    selected_notice_id: str = Field(min_length=3, max_length=128)
    top_10_notice_ids: list[str] = Field(default_factory=list)
    top_2_notice_ids: list[str] = Field(default_factory=list)


class Trajectory2RecommendRequest(BaseModel):
    query: str = Field(min_length=2, max_length=4000)


SOFTWARE_POSITIVE_TERMS = {
    "software",
    "platform",
    "application",
    "web app",
    "mobile app",
    "api",
    "microservice",
    "integration",
    "cloud",
    "saas",
    "analytics",
    "data platform",
    "ai",
    "machine learning",
    "cyber",
    "information system",
    "workflow engine",
    "automation",
    "portal",
    "digital services",
    "it modernization",
}

SOFTWARE_NEGATIVE_TERMS = {
    "construction",
    "roofing",
    "asphalt",
    "concrete",
    "plumbing",
    "hvac",
    "electrical wiring",
    "janitorial",
    "landscaping",
    "furniture",
    "vehicles",
    "trucks",
    "heavy equipment",
    "paving",
    "masonry",
    "roadway",
    "building renovation",
}

CYBER_TERMS = {"cyber", "cybersecurity", "siem", "soc", "zero trust", "fedramp"}

QUERY_INTENT_HINTS: dict[str, set[str]] = {
    "healthcare": {"healthcare", "health", "clinical", "patient", "provider", "hospital", "medical", "hipaa", "ehr"},
    "hr": {"hr", "human resources", "workforce", "talent", "recruit", "payroll", "onboarding", "employee", "hcm"},
    "erp": {"erp", "enterprise resource planning", "finance", "procurement", "inventory", "supply chain", "sap", "oracle"},
    "document": {"document", "records", "workflow", "content management", "ecm", "dms", "archival", "forms", "scanning"},
}

NOTICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{3,128}$")


def _contains_term(text: str, term: str) -> bool:
    pattern = rf"\b{re.escape(term.lower())}\b"
    return re.search(pattern, text.lower()) is not None


def _to_company_profile(query: str) -> dict[str, list[str]]:
    terms = [part.strip() for part in query.replace("|", " ").split() if part.strip()]
    if not terms:
        terms = ["software", "platform"]
    return {
        "services": terms[:8],
        "capabilities": terms[:8],
        "industry_focus": terms[:8],
    }


def _normalize_notice_id(raw_value: str) -> str:
    value = (raw_value or "").strip()
    if not NOTICE_ID_PATTERN.fullmatch(value):
        raise HTTPException(status_code=422, detail="selected_notice_id must be alphanumeric and may include . _ : -")
    return value


def _append_event(notice_id: str, stage: str, label: str, level: str = "info") -> None:
    event = {
        "at": datetime.now(timezone.utc).isoformat(),
        "stage": stage,
        "label": label,
        "level": level,
    }
    events = _TRAJECTORY_EVENTS.setdefault(notice_id, [])
    events.append(event)
    # Keep memory bounded while preserving recent telemetry for the current run.
    if len(events) > 500:
        del events[: len(events) - 500]


def _reset_events(notice_id: str) -> None:
    _TRAJECTORY_EVENTS[notice_id] = []


def _event_slice(notice_id: str, since: int) -> tuple[list[dict[str, str]], int]:
    events = _TRAJECTORY_EVENTS.get(notice_id, [])
    start = max(0, int(since or 0))
    return events[start:], len(events)


def _top_summary(opportunities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for idx, item in enumerate(opportunities, start=1):
        rationale = str(item.get("relevance_reason") or "")
        summary.append(
            {
                "rank": idx,
                "opportunity_id": str(item.get("opportunity_id") or item.get("id") or ""),
                "title": str(item.get("title") or ""),
                "agency": str(item.get("agency") or ""),
                "relevance_score": float(item.get("relevance_score") or 0.0),
                "confidence_score": float(item.get("confidence_score") or 0.0),
                "semantic_score": float(item.get("semantic_score") or 0.0),
                "token_overlap": float(item.get("token_overlap") or 0.0),
                "domain_match": float(item.get("domain_match") or 0.0),
                "software_relevance_score": float(item.get("software_relevance_score") or 0.0),
                "ranking_rationale": rationale,
                "software_positive_hits": list(item.get("software_positive_hits") or []),
                "software_negative_hits": list(item.get("software_negative_hits") or []),
                "software_is_relevant": bool(item.get("software_is_relevant")),
                "source_url": str(item.get("source_url") or ""),
            }
        )
    return summary


def _software_signal_score(item: dict[str, Any]) -> tuple[float, list[str], list[str], bool]:
    text = " ".join(
        [
            str(item.get("title") or ""),
            str(item.get("agency") or ""),
            str(item.get("description") or ""),
            str(item.get("notice_type") or ""),
            str(item.get("source_url") or ""),
        ]
    ).lower()
    positive_hits = sorted(term for term in SOFTWARE_POSITIVE_TERMS if _contains_term(text, term))
    negative_hits = sorted(term for term in SOFTWARE_NEGATIVE_TERMS if _contains_term(text, term))

    has_structural_signal = any(
        _contains_term(text, term) for term in {"api", "platform", "software", "information system", "integration"}
    )
    score = (len(positive_hits) * 0.11) - (len(negative_hits) * 0.28)
    if has_structural_signal:
        score += 0.12
    if _contains_term(text, "it services") or _contains_term(text, "digital"):
        score += 0.06

    bounded = max(0.0, min(1.0, score + 0.3))
    is_relevant = bounded >= 0.55 and len(positive_hits) >= 2 and len(negative_hits) <= max(1, len(positive_hits) // 2)
    if has_structural_signal and bounded >= 0.48 and len(negative_hits) == 0:
        is_relevant = True
    return bounded, positive_hits, negative_hits, is_relevant


def _enrich_with_software_relevance(item: dict[str, Any]) -> dict[str, Any]:
    score, positive_hits, negative_hits, is_relevant = _software_signal_score(item)
    relevance_reason = str(item.get("relevance_reason") or "").strip()
    suffix = (
        f"software_score={score:.3f}; "
        f"positive_terms={','.join(positive_hits[:8]) or 'none'}; "
        f"negative_terms={','.join(negative_hits[:8]) or 'none'}"
    )
    if relevance_reason:
        relevance_reason = f"{relevance_reason}; {suffix}"
    else:
        relevance_reason = suffix

    return {
        **item,
        "software_relevance_score": score,
        "software_positive_hits": positive_hits,
        "software_negative_hits": negative_hits,
        "software_is_relevant": is_relevant,
        "relevance_reason": relevance_reason,
    }


def _apply_query_intent(item: dict[str, Any], query: str) -> dict[str, Any]:
    query_l = query.lower()
    text = " ".join(
        [
            str(item.get("title") or ""),
            str(item.get("agency") or ""),
            str(item.get("description") or ""),
            str(item.get("relevance_reason") or ""),
        ]
    ).lower()

    hint_terms: set[str] = set()
    query_domains: list[str] = []
    for hint, terms in QUERY_INTENT_HINTS.items():
        if hint in query_l:
            hint_terms.update(terms)
            query_domains.append(hint)

    if not hint_terms:
        hint_terms = {token for token in re.findall(r"[a-z0-9]{3,}", query_l) if token not in {"for", "with", "the", "and"}}

    hits = sorted(term for term in hint_terms if _contains_term(text, term))
    intent_score = (len(hits) / max(1, len(hint_terms))) if hint_terms else 0.0

    domain_hits: dict[str, int] = {
        domain: sum(1 for term in terms if _contains_term(text, term))
        for domain, terms in QUERY_INTENT_HINTS.items()
    }
    dominant_item_domain = max(domain_hits, key=domain_hits.get) if domain_hits else ""
    query_domain = query_domains[0] if query_domains else ""

    query_is_cyber = any(_contains_term(query_l, term) for term in CYBER_TERMS)
    item_is_cyber = any(_contains_term(text, term) for term in CYBER_TERMS)
    mismatch_penalty = 0.0
    if (not query_is_cyber) and item_is_cyber:
        # Strongly down-rank cyber-heavy notices when user intent is not cyber.
        if intent_score < 0.35:
            mismatch_penalty = 0.75
        elif intent_score < 0.55:
            mismatch_penalty = 0.35

    if query_domain and dominant_item_domain and (query_domain != dominant_item_domain):
        if domain_hits.get(query_domain, 0) == 0 and domain_hits.get(dominant_item_domain, 0) >= 2:
            mismatch_penalty += 0.45

    adjusted_relevant = bool(item.get("software_is_relevant"))
    if (not query_is_cyber) and item_is_cyber and intent_score < 0.35:
        adjusted_relevant = False
    if query_domain and dominant_item_domain and (query_domain != dominant_item_domain):
        if domain_hits.get(query_domain, 0) == 0 and domain_hits.get(dominant_item_domain, 0) >= 2:
            adjusted_relevant = False

    mismatch_penalty = min(0.95, mismatch_penalty)

    return {
        **item,
        "query_intent_score": round(intent_score, 4),
        "query_intent_hits": hits,
        "query_intent_penalty": mismatch_penalty,
        "query_is_cyber": query_is_cyber,
        "item_is_cyber": item_is_cyber,
        "query_domain": query_domain,
        "item_domain": dominant_item_domain,
        "item_domain_hits": domain_hits,
        "software_is_relevant": adjusted_relevant,
    }


def _ensure_ranked_top_10(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ranked = []
    seen_ids: set[str] = set()
    sorted_results = sorted(
        results,
        key=lambda item: (
            float(item.get("query_intent_score") or 0.0) - float(item.get("query_intent_penalty") or 0.0),
            float(item.get("software_relevance_score") or 0.0),
            float(item.get("confidence_score") or 0.0),
            float(item.get("relevance_score") or 0.0),
        ),
        reverse=True,
    )
    for item in sorted_results:
        key = str(item.get("opportunity_id") or item.get("id") or "").strip()
        if not key or key in seen_ids:
            continue
        seen_ids.add(key)
        ranked.append(item)
        if len(ranked) == 10:
            break
    return ranked


def _rank_top_2(top_10: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    query_is_cyber = any(_contains_term(query.lower(), term) for term in CYBER_TERMS)
    preferred_pool = top_10
    if not query_is_cyber:
        non_cyber_pool = [item for item in top_10 if not bool(item.get("item_is_cyber"))]
        if len(non_cyber_pool) >= 2:
            preferred_pool = non_cyber_pool

    ranked_top_2 = sorted(
        preferred_pool,
        key=lambda item: (
            float(item.get("query_intent_score") or 0.0) - float(item.get("query_intent_penalty") or 0.0),
            float(item.get("software_relevance_score") or 0.0),
            float(item.get("confidence_score") or 0.0),
            float(item.get("relevance_score") or 0.0),
            float(item.get("token_overlap") or 0.0),
        ),
        reverse=True,
    )[:2]
    for idx, item in enumerate(ranked_top_2, start=1):
        item["recommendation_reason"] = (
            f"Top-{idx} due to software_score={float(item.get('software_relevance_score') or 0.0):.3f}, "
            f"confidence={float(item.get('confidence_score') or 0.0):.3f}, "
            f"relevance={float(item.get('relevance_score') or 0.0):.3f}."
        )
    return ranked_top_2


async def _backfill_software_opportunities(
    db: AsyncSession,
    discovery: DiscoveryService,
    exclude_ids: set[str],
    limit: int,
) -> list[dict[str, Any]]:
    if limit <= 0:
        return []

    fallback_query = "software platform workflow data integration cloud compliance"
    backfill = await discovery.search_opportunities(
        db=db,
        query=fallback_query,
        company_profile=_to_company_profile(fallback_query),
        top_k=max(20, limit * 3),
        candidate_limit=320,
    )

    cleaned: list[dict[str, Any]] = []
    for item in backfill:
        oid = str(item.get("opportunity_id") or item.get("id") or "").strip()
        if not oid or oid in exclude_ids:
            continue
        enriched = _enrich_with_software_relevance(item)
        if not bool(enriched.get("software_is_relevant")):
            continue
        exclude_ids.add(oid)
        cleaned.append(enriched)
        if len(cleaned) >= limit:
            return cleaned

    rows = await db.execute(
        text(
            """
            SELECT opportunity_id, title, agency, opportunity_url, description
            FROM rfp_opportunities
            WHERE opportunity_id IS NOT NULL
            ORDER BY updated_at DESC NULLS LAST
            LIMIT 200
            """
        )
    )
    for row in rows.fetchall():
        oid = str(row.opportunity_id or "").strip()
        if not oid or oid in exclude_ids:
            continue
        enriched = _enrich_with_software_relevance(
            {
                "opportunity_id": oid,
                "title": str(row.title or ""),
                "agency": str(row.agency or ""),
                "description": str(row.description or ""),
                "source_url": str(row.opportunity_url or ""),
                "relevance_score": 0.1,
                "confidence_score": 0.1,
                "semantic_score": 0.1,
                "token_overlap": 0.1,
                "domain_match": 0.1,
                "relevance_reason": "software_backfill=database_recent_notices",
            }
        )
        if not bool(enriched.get("software_is_relevant")):
            continue
        cleaned.append(enriched)
        exclude_ids.add(oid)
        if len(cleaned) >= limit:
            break
    return cleaned


async def _recommend_software_opportunities(
    db: AsyncSession,
    query: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    discovery = DiscoveryService()
    try:
        semantic_results = await discovery.search_opportunities(
            db=db,
            query=query,
            company_profile=_to_company_profile(query),
            top_k=40,
            candidate_limit=320,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Semantic retrieval failed: {exc}") from exc

    if not semantic_results:
        raise HTTPException(status_code=404, detail="No opportunities retrieved for the provided query")

    enriched_results = [_apply_query_intent(_enrich_with_software_relevance(item), query) for item in semantic_results]
    software_results = [item for item in enriched_results if bool(item.get("software_is_relevant"))]
    filtered_out_count = max(0, len(semantic_results) - len(software_results))

    if len(software_results) < 10:
        existing_ids = {
            str(item.get("opportunity_id") or item.get("id") or "").strip()
            for item in software_results
            if str(item.get("opportunity_id") or item.get("id") or "").strip()
        }
        needed = 10 - len(software_results)
        if needed > 0:
            backfill = await _backfill_software_opportunities(
                db=db,
                discovery=discovery,
                exclude_ids=existing_ids,
                limit=needed,
            )
            software_results.extend([_apply_query_intent(item, query) for item in backfill])

    software_results = [item for item in software_results if bool(item.get("software_is_relevant"))]

    top_10 = _ensure_ranked_top_10(software_results)
    if not top_10:
        raise HTTPException(
            status_code=404,
            detail=(
                "No software-relevant opportunities found for the query. "
                "Please refine the domain intent with software/platform terms."
            ),
        )

    top_2 = _rank_top_2(top_10, query)
    return top_10, top_2, filtered_out_count


def _run_pipeline_for_notice(notice_id: str, query: str) -> tuple[Path, bool]:
    RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    run_base_dir = RUNS_ROOT / notice_id

    # Purge prior run artifacts to prevent any cross-run/domain contamination.
    if run_base_dir.exists():
        for child in run_base_dir.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                try:
                    child.unlink()
                except FileNotFoundError:
                    pass
    run_base_dir.mkdir(parents=True, exist_ok=True)

    command = [
        sys.executable,
        str(PIPELINE_SCRIPT),
        "--notice-id",
        notice_id,
        "--base-dir",
        str(run_base_dir),
    ]
    _append_event(notice_id, "pipeline", "Launching benchmark pipeline subprocess (fresh run, cache bypassed)")
    _append_event(notice_id, "pipeline", f"Execution query context: {query[:220]}")
    proc = subprocess.Popen(
        command,
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    stdout_tail: list[str] = []
    stderr_tail: list[str] = []
    assert proc.stdout is not None
    assert proc.stderr is not None
    for line in proc.stdout:
        line_clean = line.strip()
        if not line_clean:
            continue
        stdout_tail.append(line_clean)
        if len(stdout_tail) > 40:
            stdout_tail = stdout_tail[-40:]
        # Emit sparse, meaningful milestones from pipeline output.
        low = line_clean.lower()
        if any(token in low for token in ["agent 1", "agent1", "requirements"]):
            _append_event(notice_id, "agent_1", line_clean)
        elif any(token in low for token in ["agent 2", "agent2", "architecture"]):
            _append_event(notice_id, "agent_2", line_clean)
        elif any(token in low for token in ["agent 3", "agent3", "solution", "validation"]):
            _append_event(notice_id, "agent_3", line_clean)
        elif any(token in low for token in ["traceability", "final package", "zip", "export"]):
            _append_event(notice_id, "packaging", line_clean)
    for line in proc.stderr:
        line_clean = line.strip()
        if not line_clean:
            continue
        stderr_tail.append(line_clean)
        if len(stderr_tail) > 40:
            stderr_tail = stderr_tail[-40:]

    return_code = proc.wait()
    if return_code != 0:
        stderr = "\n".join(stderr_tail).strip()
        stdout = "\n".join(stdout_tail).strip()
        message = stderr[-1200:] if stderr else (stdout[-1200:] if stdout else f"exit={return_code}")
        _append_event(notice_id, "pipeline", f"Pipeline failed: {message[:240]}", level="error")
        raise RuntimeError(message)
    # benchmark_rfp_pipeline writes either directly into base-dir or into base-dir/notice_id
    # depending on runtime flags/version. Support both layouts deterministically.
    run_dir = run_base_dir
    nested_dir = run_base_dir / notice_id
    if (nested_dir / "agent_outputs").exists():
        run_dir = nested_dir
    _append_event(notice_id, "pipeline", "Pipeline execution completed")
    return run_dir, False


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True), encoding="utf-8")


def _context_text(agent1: dict[str, Any], agent2: dict[str, Any]) -> str:
    return "\n".join(
        [
            str(agent1.get("business_problem") or ""),
            " ".join(str(item) for item in (agent1.get("functional_requirements") or [])),
            " ".join(str(item) for item in (agent1.get("non_functional_requirements") or [])),
            " ".join(str(item) for item in (agent1.get("technical_constraints") or [])),
            " ".join(str(item) for item in (agent1.get("compliance_requirements") or [])),
            str((agent2.get("PRD") or {}).get("problem") or ""),
            " ".join(str(item) for item in ((agent2.get("PRD") or {}).get("key_requirements") or [])),
        ]
    ).lower()


def _build_context_trace(
    query: str,
    top_10: list[dict[str, Any]],
    selected_notice_id: str,
    structured_rfp: dict[str, Any],
    agent1: dict[str, Any],
    agent2: dict[str, Any],
) -> dict[str, Any]:
    selected = next(
        (
            {
                "opportunity_id": str(item.get("opportunity_id") or ""),
                "title": str(item.get("title") or ""),
                "agency": str(item.get("agency") or ""),
                "source_url": str(item.get("source_url") or ""),
            }
            for item in top_10
            if str(item.get("opportunity_id") or "") == selected_notice_id
        ),
        {},
    )

    source_text = "\n".join(
        [
            str(structured_rfp.get("executive_summary") or ""),
            str(structured_rfp.get("scope_of_work") or ""),
            " ".join(str(item.get("text") or "") for item in (structured_rfp.get("all_requirements") or [])),
            " ".join(str(item) for item in (agent1.get("functional_requirements") or [])),
            " ".join(str(item) for item in (agent1.get("non_functional_requirements") or [])),
            " ".join(str(item) for item in (agent1.get("technical_constraints") or [])),
            " ".join(str(item) for item in (agent1.get("compliance_requirements") or [])),
        ]
    ).lower()
    generated_text = _context_text(agent1, agent2)
    contamination_terms = ["cybersecurity", "zero trust", "siem", "fedramp", "soc2", "cloud security"]
    contamination = {
        term: {
            "in_source_rfp": term in source_text,
            "in_generated_context": term in generated_text,
            "unexpected": (term in generated_text) and (term not in source_text),
        }
        for term in contamination_terms
    }

    return {
        "stage_1_user_query": query,
        "stage_2_retrieved_rfps": [
            {
                "opportunity_id": str(item.get("opportunity_id") or ""),
                "title": str(item.get("title") or ""),
                "agency": str(item.get("agency") or ""),
                "software_relevance_score": float(item.get("software_relevance_score") or 0.0),
                "ranking_rationale": str(item.get("relevance_reason") or ""),
            }
            for item in top_10
        ],
        "stage_3_selected_rfp": selected,
        "stage_4_prompt_prd_generator": {
            "instruction": "Generate PRD from requirement analysis payload.",
            "input": {
                "business_problem": str(agent1.get("business_problem") or ""),
                "functional_requirements": agent1.get("functional_requirements") or [],
                "non_functional_requirements": agent1.get("non_functional_requirements") or [],
                "technical_constraints": agent1.get("technical_constraints") or [],
                "compliance_requirements": agent1.get("compliance_requirements") or [],
                "assumptions": agent1.get("assumptions") or [],
            },
        },
        "stage_5_prompt_sad_generator": {
            "instruction": "Generate SAD from the same requirement analysis payload.",
            "input": {
                "business_problem": str(agent1.get("business_problem") or ""),
                "functional_requirements": agent1.get("functional_requirements") or [],
                "technical_constraints": agent1.get("technical_constraints") or [],
                "compliance_requirements": agent1.get("compliance_requirements") or [],
                "ambiguities": agent1.get("ambiguities") or [],
            },
        },
        "stage_6_prompt_solution_generator": {
            "instruction": "Generate implementation solution from requirement analysis + PRD/SAD output.",
            "input": {
                "requirements": {
                    "functional_requirements": agent1.get("functional_requirements") or [],
                    "non_functional_requirements": agent1.get("non_functional_requirements") or [],
                },
                "prd": agent2.get("PRD") or {},
                "architecture": {
                    "overview": agent2.get("architecture_overview") or "",
                    "components": agent2.get("components") or [],
                    "api_design": agent2.get("api_design") or [],
                },
            },
        },
        "contamination_check": contamination,
    }


def _ensure_extended_artifacts(
    run_dir: Path,
    notice_id: str,
    query: str,
    agent1: dict[str, Any],
    agent2: dict[str, Any],
    agent3: dict[str, Any],
    traceability: dict[str, Any],
) -> list[str]:
    final_dir = run_dir / "final_solution"
    validation_dir = run_dir / "validation"
    code_dir = final_dir / "generated_code"
    final_dir.mkdir(parents=True, exist_ok=True)
    validation_dir.mkdir(parents=True, exist_ok=True)
    code_dir.mkdir(parents=True, exist_ok=True)

    req_rows: list[dict[str, str]] = []
    req_counter = 1
    for section, items in [
        ("functional", agent1.get("functional_requirements") or []),
        ("non_functional", agent1.get("non_functional_requirements") or []),
        ("technical", agent1.get("technical_constraints") or []),
        ("compliance", agent1.get("compliance_requirements") or []),
    ]:
        for item in items:
            text = str(item).strip()
            if not text:
                continue
            req_rows.append({"id": f"REQ-{req_counter:03d}", "category": section, "requirement": text})
            req_counter += 1

    requirements_matrix = {
        "notice_id": notice_id,
        "query": query,
        "count": len(req_rows),
        "rows": req_rows,
    }
    _write_json(final_dir / "requirements_matrix.json", requirements_matrix)

    req_md_lines = [
        "# Requirements Matrix",
        "",
        f"Notice ID: {notice_id}",
        f"Query: {query}",
        "",
        "| ID | Category | Requirement |",
        "|---|---|---|",
    ]
    for row in req_rows:
        req_md_lines.append(f"| {row['id']} | {row['category']} | {row['requirement'].replace('|', ' / ')} |")
    _write_text(final_dir / "requirements_matrix.md", "\n".join(req_md_lines) + "\n")

    prd_obj = agent2.get("PRD") or {}
    user_stories = prd_obj.get("user_stories") or []
    acceptance = prd_obj.get("acceptance_criteria") or []
    prd_lines = [
        "# Product Requirements Document (PRD)",
        "",
        f"Notice ID: {notice_id}",
        f"Query: {query}",
        "",
        "## Problem",
        str(prd_obj.get("problem") or ""),
        "",
        "## Goals",
    ]
    for goal in prd_obj.get("goals") or []:
        prd_lines.append(f"- {goal}")
    prd_lines.append("")
    prd_lines.append("## Key Requirements")
    for item in prd_obj.get("key_requirements") or []:
        prd_lines.append(f"- {item}")
    prd_lines.append("")
    prd_lines.append("## MVP Features")
    for item in prd_obj.get("mvp_features") or []:
        prd_lines.append(f"- {item}")
    prd_lines.append("")
    prd_lines.append("## Nice to Have")
    for item in prd_obj.get("nice_to_have_features") or []:
        prd_lines.append(f"- {item}")
    prd_lines.append("")
    prd_lines.append("## User Stories")
    for story in user_stories:
        prd_lines.append(f"- {story.get('id')}: {story.get('story')}")
    prd_lines.append("")
    prd_lines.append("## Acceptance Criteria")
    for criteria in acceptance:
        prd_lines.append(f"- {criteria.get('id')}: {criteria.get('criteria')}")
    _write_text(final_dir / "prd.md", "\n".join(prd_lines) + "\n")

    sad_lines = [
        "# System Architecture Design (SAD)",
        "",
        f"Notice ID: {notice_id}",
        "",
        "## Overview",
        str(agent2.get("architecture_overview") or ""),
        "",
        "## Components",
    ]
    for comp in agent2.get("components") or []:
        name = str(comp.get("name") or "component")
        maps_to = [str(v) for v in (comp.get("maps_to") or []) if str(v).strip()]
        sad_lines.append(f"- {name}")
        for ref in maps_to[:6]:
            sad_lines.append(f"  - maps_to: {ref}")
    sad_lines.append("")
    sad_lines.append("## Security Architecture")
    for item in agent2.get("security_architecture") or []:
        sad_lines.append(f"- {item}")
    sad_lines.append("")
    sad_lines.append("## Deployment Strategy")
    for item in agent2.get("deployment_strategy") or []:
        sad_lines.append(f"- {item}")
    sad_lines.append("")
    sad_lines.append("## Tradeoff Analysis")
    for tradeoff in agent2.get("tradeoff_analysis") or []:
        sad_lines.append(f"- Decision: {tradeoff.get('decision')}")
        for pro in tradeoff.get("pros") or []:
            sad_lines.append(f"  - pro: {pro}")
        for con in tradeoff.get("cons") or []:
            sad_lines.append(f"  - con: {con}")
    sad_lines.append("")
    sad_lines.append("## Failure Mode Analysis")
    for fm in agent2.get("failure_mode_analysis") or []:
        sad_lines.append(f"- Failure: {fm.get('failure_mode')}")
        sad_lines.append(f"  - detection: {fm.get('detection')}")
        sad_lines.append(f"  - mitigation: {fm.get('mitigation')}")
    _write_text(final_dir / "system_architecture_design.md", "\n".join(sad_lines) + "\n")

    diagram_lines = [
        "flowchart TD",
        "  User[User] --> UI[Intelligence Console]",
        "  UI --> API[Trajectory2 API]",
        "  API --> RET[Semantic Retrieval]",
        "  RET --> SEL[Top 10 + Top 2 Selection]",
        "  SEL --> PARSE[RFP Parse]",
        "  PARSE --> A1[Agent 1 Requirements]",
        "  A1 --> A2[Agent 2 Architecture]",
        "  A2 --> A3[Agent 3 Solution + Validation]",
        "  A3 --> TRACE[Traceability Matrix]",
        "  TRACE --> PKG[Export Package + ZIP]",
    ]
    _write_text(final_dir / "architecture_diagram.mmd", "\n".join(diagram_lines) + "\n")

    tech_stack_lines = [
        "# Tech Stack Recommendation",
        "",
        "## Recommended Stack",
    ]
    for item in agent2.get("infrastructure_stack") or []:
        tech_stack_lines.append(f"- {item}")
    _write_text(final_dir / "tech_stack_recommendation.md", "\n".join(tech_stack_lines) + "\n")

    data_models = agent2.get("data_models") or []
    sql_lines = ["-- Database Schema Recommendation"]
    for model in data_models:
        table = str(model.get("name") or "entity").strip().lower().replace(" ", "_")
        fields = [str(f).strip().lower().replace(" ", "_") for f in (model.get("fields") or []) if str(f).strip()]
        if not table:
            continue
        sql_lines.append(f"CREATE TABLE IF NOT EXISTS {table} (")
        if fields:
            typed_fields = [f"  {field} TEXT" for field in fields]
            sql_lines.append(",\n".join(typed_fields))
        else:
            sql_lines.append("  id TEXT")
        sql_lines.append(");")
        sql_lines.append("")
    _write_text(final_dir / "database_schema.sql", "\n".join(sql_lines) + "\n")

    api_lines = [
        "# API Design",
        "",
        "| Endpoint | Purpose |",
        "|---|---|",
    ]
    for api in agent2.get("api_design") or []:
        endpoint = str(api.get("endpoint") or "")
        purpose = str(api.get("purpose") or "")
        api_lines.append(f"| {endpoint} | {purpose.replace('|', ' / ')} |")
    _write_text(final_dir / "api_design.md", "\n".join(api_lines) + "\n")

    solution_doc = agent3.get("technical_solution_document") or {}
    solution_lines = [
        "# Solution Design Document",
        "",
        str(solution_doc.get("summary") or ""),
        "",
        "## Build Tasks",
    ]
    for task in solution_doc.get("build_tasks") or []:
        solution_lines.append(f"- {task}")
    solution_lines.append("")
    solution_lines.append("## Milestones")
    for milestone in agent3.get("milestones") or []:
        name = str(milestone.get("name") or "")
        duration = str(milestone.get("duration_weeks") or "")
        solution_lines.append(f"- {name} ({duration} weeks)")
    _write_text(final_dir / "solution_design_document.md", "\n".join(solution_lines) + "\n")

    req_comments = "\n".join(
        [f"# {row['id']}: {row['requirement'][:120]}" for row in req_rows[:25]]
    )

    files: dict[str, str] = {
        "README.md": textwrap.dedent(
            f"""
            # Generated Enterprise Scaffold

            Notice ID: {notice_id}
            Query: {query}

            This codebase is generated from PRD/SAD requirements and includes layered architecture:
            - api layer (routing/schemas)
            - domain layer (services)
            - infrastructure layer (repositories/db)
            - core layer (config/security/telemetry)

            Requirement mapping excerpt:
            {req_comments}
            """
        ).strip()
        + "\n",
        "pyproject.toml": textwrap.dedent(
            """
            [project]
            name = "trajectory2-generated-service"
            version = "0.1.0"
            requires-python = ">=3.11"
            dependencies = [
              "fastapi>=0.111.0",
              "uvicorn>=0.30.0",
              "pydantic>=2.7.0",
            ]
            """
        ).strip()
        + "\n",
        "app/core/config.py": textwrap.dedent(
            """
            from pydantic import BaseModel

            class Settings(BaseModel):
                app_name: str = "Trajectory2 Generated Service"
                api_prefix: str = "/api/v1"
                max_batch_size: int = 100
                request_timeout_seconds: int = 30

            settings = Settings()
            """
        ).strip()
        + "\n",
        "app/core/security.py": textwrap.dedent(
            """
            from typing import Optional

            def extract_bearer_token(auth_header: Optional[str]) -> str:
                if not auth_header:
                    return ""
                prefix = "Bearer "
                if auth_header.startswith(prefix):
                    return auth_header[len(prefix):].strip()
                return ""

            def has_valid_token(auth_header: Optional[str]) -> bool:
                token = extract_bearer_token(auth_header)
                return len(token) > 10
            """
        ).strip()
        + "\n",
        "app/core/telemetry.py": textwrap.dedent(
            """
            from datetime import datetime, timezone

            def now_iso() -> str:
                return datetime.now(timezone.utc).isoformat()

            def timing_payload(stage: str, duration_ms: int) -> dict[str, str | int]:
                return {"stage": stage, "duration_ms": duration_ms, "at": now_iso()}
            """
        ).strip()
        + "\n",
        "app/api/schemas.py": textwrap.dedent(
            """
            from pydantic import BaseModel, Field

            class ExecuteRequest(BaseModel):
                notice_id: str | None = None
                query: str = Field(min_length=2, max_length=4000)

            class RankedOpportunity(BaseModel):
                rank: int
                opportunity_id: str
                title: str
                agency: str
                relevance_score: float
                confidence_score: float
                ranking_rationale: str

            class ExecuteResponse(BaseModel):
                selected_notice_id: str
                top_10: list[RankedOpportunity]
                top_2_recommended: list[RankedOpportunity]
                export_zip_path: str
            """
        ).strip()
        + "\n",
        "app/domain/services/ranking_service.py": textwrap.dedent(
            f"""
            from __future__ import annotations

            from typing import Any

            REQUIREMENT_MAP = [
            {', '.join([repr(row['id']) for row in req_rows[:20]])}
            ]

            def software_signal_score(item: dict[str, Any]) -> float:
                text = " ".join([
                    str(item.get("title") or ""),
                    str(item.get("agency") or ""),
                    str(item.get("description") or ""),
                ]).lower()
                positives = ["software", "platform", "api", "digital", "cloud", "automation", "analytics", "system"]
                negatives = ["construction", "roofing", "hvac", "plumbing", "janitorial", "furniture"]
                score = sum(0.12 for p in positives if p in text) - sum(0.25 for n in negatives if n in text)
                return max(0.0, min(1.0, score + 0.35))

            def rank_top_10(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
                enriched = []
                for item in items:
                    srs = software_signal_score(item)
                    enriched.append(
                        {{
                            **item,
                            "software_relevance_score": srs,
                            "ranking_rationale": (
                                f"semantic={{float(item.get('semantic_score') or 0.0):.3f}}; "
                                f"keyword={{float(item.get('token_overlap') or 0.0):.3f}}; "
                                f"confidence={{float(item.get('confidence_score') or 0.0):.3f}}; "
                                f"software={{srs:.3f}}"
                            ),
                        }}
                    )
                enriched.sort(
                    key=lambda it: (
                        float(it.get("software_relevance_score") or 0.0),
                        float(it.get("confidence_score") or 0.0),
                        float(it.get("relevance_score") or 0.0),
                    ),
                    reverse=True,
                )
                top_10 = []
                seen = set()
                for item in enriched:
                    oid = str(item.get("opportunity_id") or item.get("id") or "")
                    if not oid or oid in seen:
                        continue
                    seen.add(oid)
                    top_10.append(item)
                    if len(top_10) == 10:
                        break
                return top_10
            """
        ).strip()
        + "\n",
        "app/domain/services/workflow_service.py": textwrap.dedent(
            """
            from __future__ import annotations

            from typing import Any

            class WorkflowService:
                def select_recommendations(self, top_10: list[dict[str, Any]]) -> list[dict[str, Any]]:
                    ranked = sorted(
                        top_10,
                        key=lambda item: (
                            float(item.get("confidence_score") or 0.0),
                            float(item.get("relevance_score") or 0.0),
                        ),
                        reverse=True,
                    )
                    return ranked[:2]

                def build_execution_summary(self, notice_id: str, top_10_count: int, top_2_count: int) -> dict[str, Any]:
                    return {
                        "selected_notice_id": notice_id,
                        "top_10_count": top_10_count,
                        "top_2_count": top_2_count,
                        "status": "ready_for_generation",
                    }
            """
        ).strip()
        + "\n",
        "app/infrastructure/repositories/opportunity_repository.py": textwrap.dedent(
            """
            from __future__ import annotations

            from typing import Any

            class OpportunityRepository:
                def __init__(self) -> None:
                    self._rows: list[dict[str, Any]] = []

                def load(self, rows: list[dict[str, Any]]) -> None:
                    self._rows = list(rows)

                def list(self) -> list[dict[str, Any]]:
                    return list(self._rows)

                def by_notice_id(self, notice_id: str) -> dict[str, Any] | None:
                    for row in self._rows:
                        oid = str(row.get("opportunity_id") or row.get("id") or "")
                        if oid == notice_id:
                            return row
                    return None
            """
        ).strip()
        + "\n",
        "app/infrastructure/db/session.py": textwrap.dedent(
            """
            from contextlib import contextmanager
            from typing import Iterator

            @contextmanager
            def db_session() -> Iterator[dict[str, str]]:
                # Generated placeholder for dependency injection; replace with SQLAlchemy session factory.
                yield {"session": "stub"}
            """
        ).strip()
        + "\n",
        "app/api/routes.py": textwrap.dedent(
            """
            from __future__ import annotations

            from fastapi import APIRouter, Header, HTTPException

            from app.api.schemas import ExecuteRequest
            from app.core.security import has_valid_token
            from app.domain.services.ranking_service import rank_top_10
            from app.domain.services.workflow_service import WorkflowService
            from app.infrastructure.repositories.opportunity_repository import OpportunityRepository

            router = APIRouter()
            workflow_service = WorkflowService()

            @router.post("/execute")
            def execute(req: ExecuteRequest, authorization: str | None = Header(default=None)) -> dict:
                if not has_valid_token(authorization):
                    raise HTTPException(status_code=401, detail="Missing or invalid bearer token")

                # In generated scaffold, retrieval rows are expected to be injected by orchestration.
                repo = OpportunityRepository()
                repo.load([])
                top_10 = rank_top_10(repo.list())
                top_2 = workflow_service.select_recommendations(top_10)
                selected_notice = req.notice_id or (str(top_2[0].get("opportunity_id") or "") if top_2 else "")

                return {
                    "selected_notice_id": selected_notice,
                    "top_10": top_10,
                    "top_2_recommended": top_2,
                }
            """
        ).strip()
        + "\n",
        "app/main.py": textwrap.dedent(
            """
            from fastapi import FastAPI

            from app.api.routes import router
            from app.core.config import settings

            app = FastAPI(title=settings.app_name)
            app.include_router(router, prefix=settings.api_prefix)

            @app.get("/health")
            def health() -> dict[str, str]:
                return {"status": "healthy"}
            """
        ).strip()
        + "\n",
        "tests/test_ranking.py": textwrap.dedent(
            """
            from app.domain.services.ranking_service import rank_top_10

            def test_rank_top_10_limits_to_ten() -> None:
                rows = []
                for idx in range(20):
                    rows.append(
                        {
                            "opportunity_id": f"opp-{idx}",
                            "title": "software integration platform",
                            "agency": "Gov Agency",
                            "relevance_score": 0.5,
                            "confidence_score": 0.5,
                            "semantic_score": 0.5,
                            "token_overlap": 0.5,
                        }
                    )
                ranked = rank_top_10(rows)
                assert len(ranked) == 10
            """
        ).strip()
        + "\n",
        "app/domain/models.py": textwrap.dedent(
            """
            from __future__ import annotations

            from dataclasses import dataclass, field
            from datetime import datetime, timezone
            from enum import Enum


            class WorkflowStatus(str, Enum):
                pending = "pending"
                running = "running"
                completed = "completed"
                failed = "failed"


            @dataclass(slots=True)
            class Requirement:
                requirement_id: str
                category: str
                text: str

                def normalized(self) -> "Requirement":
                    return Requirement(
                        requirement_id=self.requirement_id.strip(),
                        category=self.category.strip().lower(),
                        text=" ".join(self.text.split()),
                    )


            @dataclass(slots=True)
            class OpportunityCandidate:
                opportunity_id: str
                title: str
                agency: str
                relevance_score: float
                confidence_score: float
                software_relevance_score: float = 0.0
                ranking_rationale: str = ""

                def composite_score(self) -> float:
                    return (
                        0.45 * float(self.software_relevance_score)
                        + 0.30 * float(self.confidence_score)
                        + 0.25 * float(self.relevance_score)
                    )


            @dataclass(slots=True)
            class ValidationFinding:
                requirement_id: str
                check_name: str
                status: str
                detail: str


            @dataclass(slots=True)
            class WorkflowExecution:
                workflow_id: str
                notice_id: str
                query: str
                status: WorkflowStatus = WorkflowStatus.pending
                created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
                updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
                findings: list[ValidationFinding] = field(default_factory=list)

                def mark_running(self) -> None:
                    self.status = WorkflowStatus.running
                    self.updated_at = datetime.now(timezone.utc).isoformat()

                def mark_completed(self) -> None:
                    self.status = WorkflowStatus.completed
                    self.updated_at = datetime.now(timezone.utc).isoformat()

                def mark_failed(self, detail: str) -> None:
                    self.status = WorkflowStatus.failed
                    self.updated_at = datetime.now(timezone.utc).isoformat()
                    self.findings.append(
                        ValidationFinding(
                            requirement_id="SYSTEM",
                            check_name="workflow_failure",
                            status="FAIL",
                            detail=detail,
                        )
                    )

                def add_finding(self, finding: ValidationFinding) -> None:
                    self.findings.append(finding)
                    self.updated_at = datetime.now(timezone.utc).isoformat()
            """
        ).strip()
        + "\n",
        "app/domain/services/traceability_service.py": textwrap.dedent(
            """
            from __future__ import annotations

            from typing import Any

            from app.domain.models import Requirement, ValidationFinding


            class TraceabilityService:
                def __init__(self, requirements: list[Requirement]) -> None:
                    self._requirements = [r.normalized() for r in requirements]

                def requirement_ids(self) -> list[str]:
                    return [r.requirement_id for r in self._requirements]

                def to_matrix_rows(self) -> list[dict[str, str]]:
                    rows: list[dict[str, str]] = []
                    for req in self._requirements:
                        rows.append(
                            {
                                "requirement_id": req.requirement_id,
                                "category": req.category,
                                "text": req.text,
                                "mapped_component": self._map_component(req),
                                "mapped_validation": self._map_validation(req),
                            }
                        )
                    return rows

                def validate_coverage(self, findings: list[ValidationFinding]) -> dict[str, Any]:
                    expected = set(self.requirement_ids())
                    seen = {f.requirement_id for f in findings if f.requirement_id in expected}
                    missing = sorted(expected - seen)
                    passed = sorted(expected & seen)
                    return {
                        "expected_count": len(expected),
                        "validated_count": len(seen),
                        "missing_requirement_ids": missing,
                        "validated_requirement_ids": passed,
                        "coverage_ratio": (len(seen) / len(expected)) if expected else 1.0,
                    }

                def findings_for_candidate(self, candidate: dict[str, Any]) -> list[ValidationFinding]:
                    findings: list[ValidationFinding] = []
                    text = " ".join(
                        [
                            str(candidate.get("title") or ""),
                            str(candidate.get("description") or ""),
                            str(candidate.get("agency") or ""),
                        ]
                    ).lower()
                    for req in self._requirements:
                        token_hits = sum(1 for token in req.text.lower().split()[:8] if token in text)
                        status = "PASS" if token_hits >= 2 else "WARN"
                        findings.append(
                            ValidationFinding(
                                requirement_id=req.requirement_id,
                                check_name="candidate_requirement_alignment",
                                status=status,
                                detail=f"token_hits={token_hits}; component={self._map_component(req)}",
                            )
                        )
                    return findings

                def _map_component(self, requirement: Requirement) -> str:
                    text = requirement.text.lower()
                    if any(token in text for token in ["security", "access", "audit", "compliance"]):
                        return "Compliance and Evidence Service"
                    if any(token in text for token in ["upload", "document", "export", "deliverable"]):
                        return "Document and Content Service"
                    if any(token in text for token in ["latency", "performance", "uptime", "reliability"]):
                        return "Monitoring and Notification Service"
                    return "Procurement Workflow API"

                def _map_validation(self, requirement: Requirement) -> str:
                    text = requirement.text.lower()
                    if "shall" in text or "must" in text:
                        return "contract_gate_assertion"
                    if "security" in text or "compliance" in text:
                        return "control_evidence_assertion"
                    return "integration_smoke_assertion"
            """
        ).strip()
        + "\n",
        "app/infrastructure/repositories/traceability_repository.py": textwrap.dedent(
            """
            from __future__ import annotations

            from collections import defaultdict
            from typing import Any


            class TraceabilityRepository:
                def __init__(self) -> None:
                    self._rows: list[dict[str, Any]] = []
                    self._findings_by_workflow: dict[str, list[dict[str, Any]]] = defaultdict(list)

                def save_matrix(self, rows: list[dict[str, Any]]) -> int:
                    normalized: list[dict[str, Any]] = []
                    for row in rows:
                        rid = str(row.get("requirement_id") or "").strip()
                        if not rid:
                            continue
                        normalized.append(
                            {
                                "requirement_id": rid,
                                "category": str(row.get("category") or ""),
                                "text": str(row.get("text") or ""),
                                "mapped_component": str(row.get("mapped_component") or ""),
                                "mapped_validation": str(row.get("mapped_validation") or ""),
                            }
                        )
                    self._rows = normalized
                    return len(self._rows)

                def list_matrix(self) -> list[dict[str, Any]]:
                    return list(self._rows)

                def save_findings(self, workflow_id: str, findings: list[dict[str, Any]]) -> int:
                    workflow_key = str(workflow_id or "").strip()
                    if not workflow_key:
                        return 0
                    normalized = []
                    for finding in findings:
                        normalized.append(
                            {
                                "requirement_id": str(finding.get("requirement_id") or ""),
                                "check_name": str(finding.get("check_name") or ""),
                                "status": str(finding.get("status") or ""),
                                "detail": str(finding.get("detail") or ""),
                            }
                        )
                    self._findings_by_workflow[workflow_key] = normalized
                    return len(normalized)

                def list_findings(self, workflow_id: str) -> list[dict[str, Any]]:
                    return list(self._findings_by_workflow.get(workflow_id, []))

                def coverage_summary(self, workflow_id: str) -> dict[str, Any]:
                    findings = self.list_findings(workflow_id)
                    total_requirements = len({row.get("requirement_id") for row in self._rows if row.get("requirement_id")})
                    covered = len({f.get("requirement_id") for f in findings if f.get("requirement_id")})
                    failed = [f for f in findings if str(f.get("status") or "").upper() == "FAIL"]
                    return {
                        "total_requirements": total_requirements,
                        "covered_requirements": covered,
                        "coverage_ratio": (covered / total_requirements) if total_requirements else 1.0,
                        "failed_checks": len(failed),
                    }
            """
        ).strip()
        + "\n",
        "app/api/dependencies.py": textwrap.dedent(
            """
            from __future__ import annotations

            from dataclasses import dataclass

            from app.domain.models import Requirement
            from app.domain.services.traceability_service import TraceabilityService
            from app.infrastructure.repositories.traceability_repository import TraceabilityRepository


            @dataclass(slots=True)
            class Services:
                traceability: TraceabilityService
                repository: TraceabilityRepository


            def build_services(requirement_rows: list[dict[str, str]]) -> Services:
                requirements = []
                for row in requirement_rows:
                    requirements.append(
                        Requirement(
                            requirement_id=str(row.get("id") or ""),
                            category=str(row.get("category") or "functional"),
                            text=str(row.get("requirement") or ""),
                        )
                    )
                traceability = TraceabilityService(requirements=requirements)
                repository = TraceabilityRepository()
                repository.save_matrix(traceability.to_matrix_rows())
                return Services(traceability=traceability, repository=repository)
            """
        ).strip()
        + "\n",
        "tests/test_traceability.py": textwrap.dedent(
            """
            from app.domain.models import Requirement, ValidationFinding
            from app.domain.services.traceability_service import TraceabilityService


            def test_traceability_matrix_rows_include_mappings() -> None:
                reqs = [
                    Requirement(requirement_id="REQ-001", category="functional", text="System shall provide secure document upload"),
                    Requirement(requirement_id="REQ-002", category="non_functional", text="Solution must meet response-time requirements"),
                ]
                service = TraceabilityService(requirements=reqs)
                rows = service.to_matrix_rows()
                assert len(rows) == 2
                assert rows[0]["mapped_component"]
                assert rows[0]["mapped_validation"]


            def test_validate_coverage_reports_missing() -> None:
                reqs = [
                    Requirement(requirement_id="REQ-001", category="functional", text="System shall enforce access control"),
                    Requirement(requirement_id="REQ-002", category="functional", text="System shall export deliverables"),
                ]
                service = TraceabilityService(requirements=reqs)
                findings = [
                    ValidationFinding(
                        requirement_id="REQ-001",
                        check_name="candidate_requirement_alignment",
                        status="PASS",
                        detail="ok",
                    )
                ]
                summary = service.validate_coverage(findings=findings)
                assert summary["expected_count"] == 2
                assert summary["validated_count"] == 1
                assert "REQ-002" in summary["missing_requirement_ids"]


            def test_findings_for_candidate_returns_entry_per_requirement() -> None:
                reqs = [
                    Requirement(requirement_id="REQ-001", category="functional", text="System shall provide workflow API"),
                    Requirement(requirement_id="REQ-002", category="functional", text="System must include compliance evidence"),
                    Requirement(requirement_id="REQ-003", category="functional", text="System should support export package generation"),
                ]
                service = TraceabilityService(requirements=reqs)
                candidate = {
                    "title": "Compliance workflow API for municipal agencies",
                    "description": "Provides API and export package workflow with evidence tracking",
                    "agency": "City Procurement Department",
                }
                findings = service.findings_for_candidate(candidate)
                assert len(findings) == 3
                assert {f.requirement_id for f in findings} == {"REQ-001", "REQ-002", "REQ-003"}
            """
        ).strip()
        + "\n",
        "tests/test_workflow.py": textwrap.dedent(
            """
            from app.domain.services.workflow_service import WorkflowService


            def test_select_recommendations_returns_top_two() -> None:
                svc = WorkflowService()
                rows = [
                    {"opportunity_id": "a", "confidence_score": 0.6, "relevance_score": 0.6},
                    {"opportunity_id": "b", "confidence_score": 0.9, "relevance_score": 0.3},
                    {"opportunity_id": "c", "confidence_score": 0.5, "relevance_score": 0.9},
                ]
                top2 = svc.select_recommendations(rows)
                assert len(top2) == 2
                assert top2[0]["opportunity_id"] == "b"


            def test_execution_summary_shape() -> None:
                svc = WorkflowService()
                summary = svc.build_execution_summary("notice-1", 10, 2)
                assert summary["selected_notice_id"] == "notice-1"
                assert summary["top_10_count"] == 10
                assert summary["top_2_count"] == 2
                assert summary["status"] == "ready_for_generation"
            """
        ).strip()
        + "\n",
    }

    for rel_path, content in files.items():
        _write_text(code_dir / rel_path, content)

    skill_lines = [
        "# SKILL",
        "",
        "## Agent Orchestration Contract",
        "- Agent 1: Requirements and analysis extraction",
        "- Agent 2: Architecture and system design",
        "- Agent 3: Solution planning, validation, and traceability",
        "",
        "## Validation Inputs",
        f"- Requirements rows: {len(req_rows)}",
        f"- Traceability keys: {len(list(traceability.keys())) if isinstance(traceability, dict) else 0}",
    ]
    _write_text(final_dir / "SKILL.md", "\n".join(skill_lines) + "\n")

    zip_path = final_dir / f"trajectory2_package_{notice_id}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for item in sorted(final_dir.glob("*")):
            if item.is_file() and item.name != zip_path.name:
                archive.write(item, arcname=item.name)
            if item.is_dir() and item.name == "generated_code":
                for nested in sorted(item.rglob("*")):
                    if nested.is_file():
                        archive.write(nested, arcname=f"generated_code/{nested.relative_to(item)}")
        trace_file = validation_dir / "traceability_matrix.json"
        if trace_file.exists():
            archive.write(trace_file, arcname=f"validation/{trace_file.name}")

    exported = [str(path) for path in sorted(final_dir.glob("*")) if path.is_file()]
    exported.extend(str(path) for path in sorted(code_dir.rglob("*")) if path.is_file())
    return exported


def _selection_audit_payload(
    user: User,
    query: str,
    selected_notice_id: str,
    top_10: list[dict[str, Any]],
    top_2: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "selected_at": datetime.now(timezone.utc).isoformat(),
        "user_id": str(user.id),
        "user_email": str(user.email),
        "query": query,
        "selected_notice_id": selected_notice_id,
        "top_10_notice_ids": [str(item.get("opportunity_id") or item.get("id") or "") for item in top_10],
        "top_2_notice_ids": [str(item.get("opportunity_id") or item.get("id") or "") for item in top_2],
        "selection_reason": "user_selected_from_top_2_recommendations",
    }


def _hardening_report(
    notice_id: str,
    query: str,
    top_10: list[dict[str, Any]],
    top_2: list[dict[str, Any]],
    agent1: dict[str, Any],
    agent2: dict[str, Any],
    agent3: dict[str, Any],
    traceability: dict[str, Any],
    final_package: dict[str, Any],
) -> dict[str, Any]:
    functional = [str(x).strip() for x in (agent1.get("functional_requirements") or []) if str(x).strip()]
    non_functional = [str(x).strip() for x in (agent1.get("non_functional_requirements") or []) if str(x).strip()]
    compliance = [str(x).strip() for x in (agent1.get("compliance_requirements") or []) if str(x).strip()]

    required_checks = {
        "agent1_requirements_present": bool(functional),
        "agent2_prd_present": isinstance(agent2.get("PRD"), dict) and bool(agent2.get("PRD")),
        "agent2_components_present": bool(agent2.get("components") or []),
        "agent3_solution_present": isinstance(agent3.get("technical_solution_document"), dict) and bool(agent3.get("technical_solution_document")),
        "traceability_present": isinstance(traceability, dict) and bool(traceability),
        "quality_scores_present": isinstance(final_package.get("quality_scores"), dict) and bool(final_package.get("quality_scores")),
    }

    failed_checks = [name for name, passed in required_checks.items() if not passed]

    top10_ids = [str(item.get("opportunity_id") or item.get("id") or "") for item in top_10]
    top2_ids = [str(item.get("opportunity_id") or item.get("id") or "") for item in top_2]

    grounding_signals = {
        "query_terms": [token for token in query.lower().split()[:20] if token],
        "requirements_counts": {
            "functional": len(functional),
            "non_functional": len(non_functional),
            "compliance": len(compliance),
        },
        "selection_context": {
            "selected_notice_id": notice_id,
            "top_10_ids": top10_ids,
            "top_2_ids": top2_ids,
        },
    }

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generation_contract_version": GENERATION_CONTRACT_VERSION,
        "validation_gate_passed": len(failed_checks) == 0,
        "failed_checks": failed_checks,
        "required_checks": required_checks,
        "grounding_signals": grounding_signals,
    }


@router.post("/recommend")
async def recommend_trajectory2(
    payload: Trajectory2RecommendRequest,
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    requested_query = payload.query.strip()
    if len(requested_query) > 4000:
        raise HTTPException(status_code=422, detail="query exceeds maximum supported length")

    top_10, top_2, filtered_out_count = await _recommend_software_opportunities(
        db=db,
        query=requested_query,
    )
    return {
        "query": requested_query,
        "top_10": _top_summary(top_10),
        "top_2_recommended": _top_summary(top_2),
        "selection_required": True,
        "selection_rule": "selected_notice_id must be one of top_2_recommended.opportunity_id",
        "retrieval_diagnostics": {
            "semantic_results_considered": len(top_10) + filtered_out_count,
            "software_filtered_out": filtered_out_count,
        },
    }


@router.post("/execute")
async def execute_trajectory2(
    payload: Trajectory2ExecuteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    requested_query = payload.query.strip()
    if len(requested_query) > 4000:
        raise HTTPException(status_code=422, detail="query exceeds maximum supported length")

    selected_notice_id = _normalize_notice_id(payload.selected_notice_id)
    _reset_events(selected_notice_id)
    _append_event(selected_notice_id, "execute", "Execution request accepted")
    _append_event(selected_notice_id, "retrieve", "Running semantic retrieval for top-10 candidates")
    top_10, top_2, filtered_out_count = await _recommend_software_opportunities(
        db=db,
        query=requested_query,
    )
    _append_event(selected_notice_id, "retrieve", f"Top-10 retrieval complete: {len(top_10)} candidates")
    _append_event(selected_notice_id, "select", f"Top-2 recommendation generated: {len(top_2)} candidates")

    if payload.top_10_notice_ids:
        provided_top_10 = {str(item).strip() for item in payload.top_10_notice_ids if str(item).strip()}
        if selected_notice_id not in provided_top_10:
            raise HTTPException(
                status_code=422,
                detail="selected_notice_id must be present in client top_10_notice_ids payload",
            )

    if payload.top_2_notice_ids:
        provided_top_2 = {str(item).strip() for item in payload.top_2_notice_ids if str(item).strip()}
        if selected_notice_id not in provided_top_2:
            raise HTTPException(
                status_code=422,
                detail="selected_notice_id must be present in client top_2_notice_ids payload",
            )

    top_2_ids = {str(item.get("opportunity_id") or item.get("id") or "").strip() for item in top_2}
    if selected_notice_id not in top_2_ids:
        _append_event(selected_notice_id, "select", "Selected notice is not in backend top-2 recommendation set", level="error")
        raise HTTPException(
            status_code=422,
            detail="selected_notice_id must be chosen from top_2_recommended returned by /api/trajectory2/recommend",
        )
    _append_event(selected_notice_id, "select", "Selection validated against backend top-2 set")

    lock = _PIPELINE_LOCKS.setdefault(selected_notice_id, asyncio.Lock())
    _append_event(selected_notice_id, "pipeline", "Acquiring pipeline execution lock")
    async with lock:
        try:
            run_dir, _ = _run_pipeline_for_notice(selected_notice_id, requested_query)
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=f"Trajectory2 pipeline failed: {str(exc)[:1800]}") from exc

    _append_event(selected_notice_id, "artifacts", "Loading agent outputs and validation artifacts")
    agent1 = _load_json(run_dir / "agent_outputs" / "agent1_requirements.json")
    agent2 = _load_json(run_dir / "agent_outputs" / "agent2_architecture.json")
    agent3 = _load_json(run_dir / "agent_outputs" / "agent3_solution.json")
    final_package = _load_json(run_dir / "final_solution" / "final_package.json")
    traceability = _load_json(run_dir / "validation" / "traceability_matrix.json")
    structured_rfp = _load_json(run_dir / "processed" / "structured_rfp.json")

    selection_audit = _selection_audit_payload(
        user=current_user,
        query=requested_query,
        selected_notice_id=selected_notice_id,
        top_10=top_10,
        top_2=top_2,
    )
    _write_json(run_dir / "validation" / "selection_audit.json", selection_audit)
    _append_event(selected_notice_id, "artifacts", "Selection audit persisted")

    generated_files = _ensure_extended_artifacts(
        run_dir=run_dir,
        notice_id=selected_notice_id,
        query=requested_query,
        agent1=agent1,
        agent2=agent2,
        agent3=agent3,
        traceability=traceability,
    )
    _append_event(selected_notice_id, "packaging", "Extended deliverables and ZIP package generated")

    hardening = _hardening_report(
        notice_id=selected_notice_id,
        query=requested_query,
        top_10=top_10,
        top_2=top_2,
        agent1=agent1,
        agent2=agent2,
        agent3=agent3,
        traceability=traceability,
        final_package=final_package,
    )
    _write_json(run_dir / "validation" / "ship_hardening_validation.json", hardening)

    context_trace = _build_context_trace(
        query=requested_query,
        top_10=top_10,
        selected_notice_id=selected_notice_id,
        structured_rfp=structured_rfp,
        agent1=agent1,
        agent2=agent2,
    )
    _write_json(run_dir / "validation" / "context_flow_trace.json", context_trace)
    _append_event(selected_notice_id, "validation", "Context flow trace captured for contamination audit")
    _append_event(
        selected_notice_id,
        "validation",
        "Ship hardening validation report generated"
        if bool(hardening.get("validation_gate_passed"))
        else "Ship hardening validation identified missing required checks",
        level="info" if bool(hardening.get("validation_gate_passed")) else "error",
    )

    export_files = [
        str(run_dir / "final_solution" / "final_package.json"),
        str(run_dir / "final_solution" / "final_package.md"),
        str(run_dir / "validation" / "traceability_matrix.json"),
        str(run_dir / "validation" / "selection_audit.json"),
        str(run_dir / "validation" / "ship_hardening_validation.json"),
        str(run_dir / "validation" / "context_flow_trace.json"),
        str(run_dir / "final_solution" / "benchmark_run_report.md"),
    ] + generated_files

    _append_event(selected_notice_id, "complete", "Trajectory2 execution completed successfully")

    return {
        "notice_id": selected_notice_id,
        "query": requested_query,
        "selected_notice_id": selected_notice_id,
        "used_fallback": False,
        "selection_required": True,
        "selection_audit": selection_audit,
        "top_10": _top_summary(top_10),
        "top_2_recommended": _top_summary(top_2),
        "retrieval_diagnostics": {
            "semantic_results_considered": len(top_10) + filtered_out_count,
            "software_filtered_out": filtered_out_count,
        },
        "requirements": agent1,
        "prd": agent2.get("PRD") or {},
        "architecture": {
            "overview": agent2.get("architecture_overview"),
            "components": agent2.get("components") or [],
            "api_design": agent2.get("api_design") or [],
            "data_models": agent2.get("data_models") or [],
            "security_architecture": agent2.get("security_architecture") or [],
            "deployment_strategy": agent2.get("deployment_strategy") or [],
            "scalability_plan": agent2.get("scalability_plan") or [],
        },
        "agents": {
            "agent_1": {"role": "Requirement Analysis", "output_keys": list(agent1.keys())},
            "agent_2": {"role": "Architecture Design", "output_keys": list(agent2.keys())},
            "agent_3": {"role": "Solution Generation", "output_keys": list(agent3.keys())},
        },
        "solution": agent3,
        "validation": {
            "agent_validations": final_package.get("agent_validations") or [],
            "quality_scores": final_package.get("quality_scores") or {},
            "coverage": final_package.get("coverage") or {},
            "scaling_readiness": final_package.get("scaling_readiness"),
        },
        "hardening": hardening,
        "context_trace": context_trace,
        "traceability": traceability,
        "export_files": export_files,
    }


@router.get("/events/{notice_id}")
async def get_trajectory2_events(
    notice_id: str,
    since: int = 0,
    _current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    safe_notice_id = _normalize_notice_id(notice_id)
    events, next_cursor = _event_slice(safe_notice_id, since)
    return {
        "notice_id": safe_notice_id,
        "events": events,
        "next_cursor": next_cursor,
    }


@router.get("/export/{notice_id}")
async def export_trajectory2_package(
    notice_id: str,
    _current_user: User = Depends(get_current_user),
) -> FileResponse:
    safe_notice_id = _normalize_notice_id(notice_id)

    run_dir = RUNS_ROOT / safe_notice_id
    final_dir = run_dir / "final_solution"
    zip_path = final_dir / f"trajectory2_package_{safe_notice_id}.zip"
    if not zip_path.exists():
        raise HTTPException(status_code=404, detail="trajectory export package not found")

    return FileResponse(path=zip_path, filename=zip_path.name, media_type="application/zip")
