#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from backend.agents.llm_provider import check_ollama_health, get_llm
except Exception:
    check_ollama_health = None
    get_llm = None

try:
    from backend.services.rfp_memory_service import retrieve_similar_solutions
except Exception:
    retrieve_similar_solutions = None

PHASE13_OUTPUT_PATH = Path("/tmp/phase13_ranking_run.json")
VECTOR_METADATA_PATH = ROOT / "vector_db" / "metadata.json"
RAW_ROOT = ROOT / "data" / "rfp_raw"

EMBED_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
TOP_CONTEXT_CHUNKS = 12
TOP_RFPS_TO_VALIDATE = 3


@dataclass
class ContextBundle:
    requirements: list[str]
    scope: list[str]
    constraints: list[str]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_json_load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore"))


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _split_sentences(text: str) -> list[str]:
    cleaned = _normalize_text(text)
    if not cleaned:
        return []
    chunks = re.split(r"(?<=[.!?])\s+", cleaned)
    return [c.strip() for c in chunks if len(c.strip()) >= 40]


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.lower().strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _extract_top_notices_from_phase13(phase13_output: dict[str, Any], top_n: int) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for query, ranked_rows in (phase13_output.get("queries") or {}).items():
        for row in ranked_rows:
            entries.append(
                {
                    "query": query,
                    "notice_id": str(row.get("notice_id") or "").strip(),
                    "score": float(row.get("score") or 0.0),
                    "top_chunks": [str(t) for t in (row.get("top_chunks") or [])],
                    "reason": str(row.get("reason") or "").strip(),
                }
            )
    entries = [row for row in entries if row["notice_id"]]
    entries.sort(key=lambda row: row["score"], reverse=True)

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in entries:
        if row["notice_id"] in seen:
            continue
        seen.add(row["notice_id"])
        selected.append(row)
        if len(selected) >= top_n:
            break
    return selected


def _group_vector_rows_by_notice(metadata_rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in metadata_rows:
        nested = row.get("metadata") or {}
        notice_id = str(nested.get("notice_id") or row.get("notice_id") or "").strip()
        if not notice_id:
            continue
        grouped[notice_id].append(
            {
                "notice_id": notice_id,
                "chunk_id": str(nested.get("chunk_id") or row.get("chunk_id") or "").strip(),
                "file_name": str(nested.get("file_name") or "").strip(),
                "token_count": int(nested.get("token_count") or 0),
                "text": str(row.get("text") or ""),
                "embedding": row.get("embedding") or [],
            }
        )
    return grouped


def _rank_notice_chunks_by_seed(
    model: SentenceTransformer,
    notice_rows: list[dict[str, Any]],
    phase13_top_chunk_snippets: list[str],
    top_k: int,
) -> list[dict[str, Any]]:
    if not notice_rows:
        return []

    seed_text = "\n".join(_normalize_text(s) for s in phase13_top_chunk_snippets if s)
    if not seed_text:
        seed_text = "\n".join(_normalize_text(r.get("text") or "")[:300] for r in notice_rows[:3])

    seed_embedding = model.encode([seed_text], convert_to_numpy=True, normalize_embeddings=True)[0].astype("float32")
    scored_rows: list[tuple[float, dict[str, Any]]] = []
    for row in notice_rows:
        emb = row.get("embedding") or []
        if not emb:
            continue
        chunk_embedding = np.asarray(emb, dtype="float32")
        if chunk_embedding.ndim != 1:
            continue
        sim = float(np.dot(seed_embedding, chunk_embedding))
        scored_rows.append((sim, row))

    scored_rows.sort(key=lambda item: item[0], reverse=True)
    out = []
    for sim, row in scored_rows[:top_k]:
        x = dict(row)
        x["similarity_to_seed"] = sim
        out.append(x)
    return out


def _build_context_bundle(chunks: list[dict[str, Any]]) -> ContextBundle:
    requirement_markers = [
        "shall",
        "must",
        "required",
        "provide",
        "deliver",
        "performance work statement",
        "statement of work",
        "contractor",
    ]
    scope_markers = [
        "scope",
        "objective",
        "description",
        "general information",
        "place of performance",
        "work includes",
    ]
    constraint_markers = [
        "deadline",
        "due",
        "security",
        "clearance",
        "compliance",
        "cmmc",
        "fedramp",
        "budget",
        "not exceed",
        "period of performance",
    ]

    req: list[str] = []
    scope: list[str] = []
    constraints: list[str] = []

    for chunk in chunks:
        for sentence in _split_sentences(chunk.get("text") or ""):
            low = sentence.lower()
            if any(k in low for k in requirement_markers):
                req.append(sentence)
            if any(k in low for k in scope_markers):
                scope.append(sentence)
            if any(k in low for k in constraint_markers):
                constraints.append(sentence)

    req = _dedupe_preserve_order(req)[:10]
    scope = _dedupe_preserve_order(scope)[:8]
    constraints = _dedupe_preserve_order(constraints)[:8]

    # If keyword extraction is sparse, fall back to top chunk sentences.
    if not req:
        req = _dedupe_preserve_order(
            [s for chunk in chunks for s in _split_sentences(chunk.get("text") or "")]
        )[:8]
    if not scope:
        scope = req[:4]
    if not constraints:
        constraints = req[4:8] if len(req) > 4 else req[:3]

    return ContextBundle(requirements=req, scope=scope, constraints=constraints)


def _load_notice_metadata(notice_id: str) -> dict[str, Any]:
    candidates = [
        RAW_ROOT / notice_id / "metadata_v1.json",
        RAW_ROOT / notice_id / "metadata.json",
    ]
    for p in candidates:
        if p.exists():
            try:
                return _safe_json_load(p)
            except Exception:
                continue
    return {}


def _llm_extract_analysis(notice_id: str, meta: dict[str, Any], context: ContextBundle) -> dict[str, Any] | None:
    if not check_ollama_health or not get_llm:
        return None

    try:
        health = check_ollama_health()
    except Exception:
        return None

    if health.get("status") != "healthy" or not health.get("llm_model_ready"):
        return None

    llm = get_llm(temperature=0.0, timeout=30, max_tokens=900)
    prompt = {
        "task": "Extract grounded procurement analysis. Only use provided evidence. If unknown, return 'unknown'.",
        "output_schema": {
            "problem_statement": "string",
            "objectives": ["string"],
            "stakeholders": ["string"],
            "constraints": ["string"],
        },
        "notice_id": notice_id,
        "notice_title": str(meta.get("title") or ""),
        "agency": str(meta.get("agency") or ""),
        "requirements_evidence": context.requirements,
        "scope_evidence": context.scope,
        "constraints_evidence": context.constraints,
    }

    full_prompt = "Return valid JSON only.\n" + json.dumps(prompt, ensure_ascii=True)
    try:
        response = llm.invoke(full_prompt)
        if not isinstance(response, str):
            response = str(response)
        match = re.search(r"\{[\s\S]*\}", response)
        if not match:
            return None
        parsed = json.loads(match.group(0))
        return {
            "problem_statement": str(parsed.get("problem_statement") or "unknown"),
            "objectives": [str(x) for x in (parsed.get("objectives") or [])][:6],
            "stakeholders": [str(x) for x in (parsed.get("stakeholders") or [])][:6],
            "constraints": [str(x) for x in (parsed.get("constraints") or [])][:8],
        }
    except Exception:
        return None


def _fallback_analysis(meta: dict[str, Any], context: ContextBundle) -> dict[str, Any]:
    title = _normalize_text(str(meta.get("title") or ""))
    agency = _normalize_text(str(meta.get("agency") or ""))
    desc = _normalize_text(str(meta.get("description") or ""))

    problem = " ".join(x for x in [title, desc] if x).strip()
    if not problem:
        problem = "RFP seeks contractor execution aligned to listed requirements and constraints."

    objectives = context.scope[:3] if context.scope else context.requirements[:3]
    stakeholders = [x for x in [agency, "Contracting Office", "Awarded Contractor"] if x]

    return {
        "problem_statement": problem,
        "objectives": objectives,
        "stakeholders": stakeholders[:5],
        "constraints": context.constraints[:6],
    }


def _make_architecture(notice_id: str, context: ContextBundle) -> dict[str, Any]:
    components = [
        "Intake API (submission and document ingestion)",
        "Requirements Mapper (maps RFP clauses to implementation tasks)",
        "Workflow Orchestrator (task scheduling, approvals, and handoffs)",
        "Compliance and Audit Service (controls, evidence, and reporting)",
        "Analytics and Reporting Layer (KPIs, status, and performance outputs)",
    ]

    diagram_text = (
        "[Data Sources] -> [Intake API] -> [Requirements Mapper] -> "
        "[Workflow Orchestrator] -> [Delivery Services]\n"
        "                         -> [Compliance and Audit Service]\n"
        "[Delivery Services] + [Audit Service] -> [Analytics and Reporting Layer]"
    )

    data_flow = [
        "RFP documents and requirements are ingested into the Intake API.",
        "Requirements Mapper converts clauses into structured work items.",
        "Workflow Orchestrator assigns execution tasks and tracks status.",
        "Compliance service validates constraints and stores traceable evidence.",
        "Analytics layer publishes delivery and compliance metrics.",
    ]

    stack = [
        "Python + FastAPI for orchestration services",
        "PostgreSQL for transactional state",
        "Object storage for document artifacts",
        "Message queue for asynchronous workflows",
        "FAISS + sentence-transformers for retrieval and traceability",
    ]

    return {
        "diagram_text": diagram_text,
        "components": components,
        "data_flow": data_flow,
        "tech_stack_suggestions": stack,
        "grounded_constraints": context.constraints[:5],
        "notice_id": notice_id,
    }


def _build_prd(
    notice_id: str,
    meta: dict[str, Any],
    analysis: dict[str, Any],
    context: ContextBundle,
    chunks: list[dict[str, Any]],
    similar_memories: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    title = _normalize_text(str(meta.get("title") or f"Solution for {notice_id}"))
    agency = _normalize_text(str(meta.get("agency") or "unknown"))

    functional_specs = _dedupe_preserve_order(context.requirements)[:8]
    non_functional_specs = _dedupe_preserve_order(context.constraints)[:6]

    key_components = [
        "Ingestion + normalization pipeline",
        "Requirements-to-task mapping engine",
        "Execution workflow manager",
        "Compliance evidence tracker",
        "Operational reporting dashboard",
    ]

    evidence = [
        {
            "chunk_id": c.get("chunk_id"),
            "file_name": c.get("file_name"),
            "excerpt": _normalize_text(c.get("text") or "")[:260],
        }
        for c in chunks[:8]
    ]

    summary = (
        f"Proposed solution for '{title}' centers on {len(functional_specs)} grounded functional requirements "
        f"with compliance controls for {len(non_functional_specs)} constraint signals."
    )

    return {
        "notice_id": notice_id,
        "problem": analysis.get("problem_statement") or "unknown",
        "requirements": functional_specs,
        "architecture": _make_architecture(notice_id, context),
        "solution_summary": summary,
        "prd": {
            "overview": {
                "title": title,
                "agency": agency,
                "stakeholders": analysis.get("stakeholders") or [],
                "objectives": analysis.get("objectives") or [],
            },
            "requirements": functional_specs,
            "functional_specs": functional_specs,
            "non_functional_specs": non_functional_specs,
            "key_components": key_components,
            "scope": context.scope,
            "constraints": analysis.get("constraints") or non_functional_specs,
            "evidence": evidence,
        },
        "memory_augmentation": {
            "similar_solutions_used": len(similar_memories or []),
            "similar_notice_ids": [str(m.get("notice_id") or "") for m in (similar_memories or [])],
        },
    }


def run_phase14(
    phase13_output_path: Path = PHASE13_OUTPUT_PATH,
    vector_metadata_path: Path = VECTOR_METADATA_PATH,
    top_context_chunks: int = TOP_CONTEXT_CHUNKS,
    validate_top_n: int = TOP_RFPS_TO_VALIDATE,
    selected_notice_ids: list[str] | None = None,
) -> dict[str, Any]:
    if not phase13_output_path.exists():
        raise FileNotFoundError(f"Phase 13 output not found: {phase13_output_path}")
    if not vector_metadata_path.exists():
        raise FileNotFoundError(f"Vector metadata not found: {vector_metadata_path}")

    phase13_output = _safe_json_load(phase13_output_path)
    metadata_rows = _safe_json_load(vector_metadata_path)

    selected_ranked = _extract_top_notices_from_phase13(phase13_output, top_n=max(validate_top_n, 20))
    if selected_notice_ids:
        selected_set = {n.strip() for n in selected_notice_ids if n.strip()}
        selected = [row for row in selected_ranked if row["notice_id"] in selected_set]
    else:
        selected = selected_ranked[:validate_top_n]
    grouped_rows = _group_vector_rows_by_notice(metadata_rows)
    model = SentenceTransformer(EMBED_MODEL_NAME)

    outputs: list[dict[str, Any]] = []
    for picked in selected:
        notice_id = picked["notice_id"]
        notice_rows = grouped_rows.get(notice_id, [])
        top_chunks = _rank_notice_chunks_by_seed(
            model=model,
            notice_rows=notice_rows,
            phase13_top_chunk_snippets=picked.get("top_chunks") or [],
            top_k=top_context_chunks,
        )
        context = _build_context_bundle(top_chunks)
        meta = _load_notice_metadata(notice_id)

        similar_memories: list[dict[str, Any]] = []
        if retrieve_similar_solutions:
            similar_memories = retrieve_similar_solutions(
                problem=str(meta.get("description") or meta.get("title") or ""),
                requirements=context.requirements,
                architecture={},
                top_k=3,
            )

        # Augment with successful historical patterns while keeping current RFP as source of truth.
        good_memory_requirements: list[str] = []
        good_memory_constraints: list[str] = []
        for mem in similar_memories:
            if str(mem.get("quality_label") or "") != "good":
                continue
            good_memory_requirements.extend([str(x) for x in (mem.get("requirements") or [])[:4]])
            arch = mem.get("architecture") or {}
            good_memory_constraints.extend([str(x) for x in (arch.get("grounded_constraints") or [])[:2]])

        if good_memory_requirements:
            context.requirements = _dedupe_preserve_order(context.requirements + good_memory_requirements)[:12]
        if good_memory_constraints:
            context.constraints = _dedupe_preserve_order(context.constraints + good_memory_constraints)[:10]

        llm_analysis = _llm_extract_analysis(notice_id, meta, context)
        analysis = llm_analysis or _fallback_analysis(meta, context)

        doc = _build_prd(
            notice_id=notice_id,
            meta=meta,
            analysis=analysis,
            context=context,
            chunks=top_chunks,
            similar_memories=similar_memories,
        )
        doc["grounding"] = {
            "query_from_phase13": picked.get("query"),
            "phase13_score": picked.get("score"),
            "phase13_reason": picked.get("reason"),
            "top_context_chunks_used": len(top_chunks),
            "llm_analysis_used": llm_analysis is not None,
            "memory_retrieval_used": len(similar_memories) > 0,
            "memory_matches": [
                {
                    "notice_id": m.get("notice_id"),
                    "quality_label": m.get("quality_label"),
                    "similarity": m.get("similarity"),
                }
                for m in similar_memories
            ],
        }
        outputs.append(doc)

    return {
        "mode": "RFP_TO_SOLUTION_GENERATOR",
        "generated_at": _utc_now(),
        "validated_on_top_ranked_rfqs": len(selected) if selected_notice_ids else validate_top_n,
        "selected_notice_ids": selected_notice_ids or [],
        "top_context_chunks_per_notice": top_context_chunks,
        "results": outputs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 14: RFP -> Solution Generator")
    parser.add_argument(
        "--phase13-output",
        default=str(PHASE13_OUTPUT_PATH),
        help="Path to phase13 ranking JSON output",
    )
    parser.add_argument(
        "--vector-metadata",
        default=str(VECTOR_METADATA_PATH),
        help="Path to vector metadata JSON",
    )
    parser.add_argument(
        "--top-context-chunks",
        type=int,
        default=TOP_CONTEXT_CHUNKS,
        help="Number of chunks used to build grounded context",
    )
    parser.add_argument(
        "--validate-top-n",
        type=int,
        default=TOP_RFPS_TO_VALIDATE,
        help="When no notice_id is provided, run on top N ranked notices",
    )
    parser.add_argument(
        "--notice-id",
        action="append",
        default=[],
        help="Selected notice_id; can be passed multiple times",
    )
    args = parser.parse_args()

    output = run_phase14(
        phase13_output_path=Path(args.phase13_output),
        vector_metadata_path=Path(args.vector_metadata),
        top_context_chunks=args.top_context_chunks,
        validate_top_n=args.validate_top_n,
        selected_notice_ids=args.notice_id,
    )
    print(json.dumps(output, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
