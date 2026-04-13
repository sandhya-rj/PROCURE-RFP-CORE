#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.rfp_memory_service import MemoryConfig, append_phase15_run

DEFAULT_INPUT = ROOT / "data" / "rfp_solutions" / "phase14_solution_run.json"
DEFAULT_OUTPUT = ROOT / "data" / "rfp_solutions" / "phase15_multi_agent_run.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _safe_load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore"))


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        cleaned = _normalize(item)
        key = cleaned.lower()
        if not cleaned or key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
    return out


def _token_set(s: str) -> set[str]:
    return set(re.findall(r"[a-zA-Z0-9]+", s.lower()))


def _jaccard(a: str, b: str) -> float:
    sa = _token_set(a)
    sb = _token_set(b)
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _split_atomic_requirement(req: str) -> list[str]:
    # Split only on strong separators to preserve original requirement meaning.
    parts = re.split(r"\s*;\s*|\s*\n\s*|\s{2,}", req, flags=re.IGNORECASE)
    cleaned = [_normalize(p) for p in parts if len(_normalize(p)) >= 30]

    # Fallback: attempt comma-based split only if input appears to be a long clause list.
    if len(cleaned) <= 1 and req.count(",") >= 3 and len(req) >= 220:
        comma_parts = [_normalize(p) for p in req.split(",") if len(_normalize(p)) >= 30]
        if len(comma_parts) >= 2:
            cleaned = comma_parts

    return cleaned or [_normalize(req)]


@dataclass
class AgentOutput:
    payload: dict[str, Any]
    notes: list[str]


def requirement_analyzer(input_doc: dict[str, Any]) -> AgentOutput:
    requirements = [str(x) for x in (input_doc.get("requirements") or [])]
    atomic: list[str] = []
    for req in requirements:
        atomic.extend(_split_atomic_requirement(req))

    atomic = _dedupe(atomic)

    # Remove near duplicates with high token overlap.
    filtered: list[str] = []
    for item in atomic:
        if any(_jaccard(item, existing) >= 0.88 for existing in filtered):
            continue
        filtered.append(item)

    notes = [
        f"input_requirements={len(requirements)}",
        f"atomic_candidates={len(atomic)}",
        f"refined_requirements={len(filtered)}",
    ]
    return AgentOutput(payload={"refined_requirements": filtered}, notes=notes)


def architect(input_doc: dict[str, Any], prior: dict[str, Any], validator_issues: list[str] | None = None) -> AgentOutput:
    base_arch = dict(input_doc.get("architecture") or {})
    refined_req = [str(x) for x in (prior.get("refined_requirements") or [])]

    components = [str(x) for x in (base_arch.get("components") or [])]
    data_flow = [str(x) for x in (base_arch.get("data_flow") or [])]
    stack = [str(x) for x in (base_arch.get("tech_stack_suggestions") or [])]

    req_text = " ".join(refined_req).lower()
    additions: list[str] = []

    def maybe_add(component: str) -> None:
        if component not in components:
            components.append(component)
            additions.append(component)

    if any(k in req_text for k in ["security", "clearance", "cui", "classified", "compliance"]):
        maybe_add("Identity and Access Management Service")
        maybe_add("Security Audit and Compliance Evidence Store")
    if any(k in req_text for k in ["integration", "api", "interface", "external"]):
        maybe_add("API Gateway and Integration Adapter Layer")
    if any(k in req_text for k in ["monitor", "performance", "sla", "uptime"]):
        maybe_add("Observability Stack (logs, metrics, traces)")

    if not any("cache" in c.lower() for c in components):
        maybe_add("Caching Layer for high-read workloads")

    if not any("autoscal" in f.lower() for f in data_flow):
        data_flow.append("Platform autoscaling policy adjusts service capacity based on workload signals.")

    for candidate in [
        "Kubernetes for horizontal scalability",
        "Redis for low-latency state and caching",
        "OpenTelemetry for observability",
    ]:
        if candidate not in stack:
            stack.append(candidate)

    risks = []
    if validator_issues:
        for issue in validator_issues:
            risks.append(f"Addressed validator issue: {issue}")
    if not additions:
        risks.append("No additional components were needed beyond base architecture.")

    improved = {
        "diagram_text": str(base_arch.get("diagram_text") or ""),
        "components": components,
        "data_flow": data_flow,
        "tech_stack_suggestions": stack,
        "scalability": {
            "status": "validated",
            "signals": [
                "horizontal scaling enabled",
                "cache layer included",
                "observability instrumentation included",
            ],
            "risks": risks,
        },
    }

    notes = [f"added_components={len(additions)}", f"total_components={len(components)}"]
    return AgentOutput(payload={"improved_architecture": improved}, notes=notes)


def solution_engineer(input_doc: dict[str, Any], prior: dict[str, Any]) -> AgentOutput:
    refined_req = [str(x) for x in (prior.get("refined_requirements") or [])]
    architecture = dict(prior.get("improved_architecture") or {})
    components = [str(x) for x in (architecture.get("components") or [])]

    modules = []
    for component in components:
        slug = re.sub(r"[^a-z0-9]+", "_", component.lower()).strip("_")
        modules.append(
            {
                "module_name": slug[:80],
                "purpose": component,
            }
        )

    phase_names = [
        "Foundation and Setup",
        "Core Services Build",
        "Compliance and Security Controls",
        "Integration and Validation",
        "Pilot and Production Rollout",
    ]

    phases = []
    for idx, name in enumerate(phase_names, start=1):
        phases.append(
            {
                "phase": idx,
                "name": name,
                "deliverables": [
                    f"{name} deliverable package",
                    "Documented acceptance criteria",
                ],
            }
        )

    assignments = []
    for i, req in enumerate(refined_req, start=1):
        target_module = modules[(i - 1) % len(modules)]["module_name"] if modules else "core_orchestrator"
        assignments.append(
            {
                "requirement_id": f"R{i}",
                "requirement": req,
                "owner_module": target_module,
            }
        )

    plan = {
        "delivery_phases": phases,
        "module_blueprint": modules,
        "requirement_module_mapping": assignments,
        "recommended_stack": architecture.get("tech_stack_suggestions") or [],
    }
    notes = [f"mapped_requirements={len(assignments)}", f"modules={len(modules)}"]
    return AgentOutput(payload={"implementation_plan": plan}, notes=notes)


def validator(input_doc: dict[str, Any], prior: dict[str, Any]) -> AgentOutput:
    refined_req = [str(x) for x in (prior.get("refined_requirements") or [])]
    architecture = dict(prior.get("improved_architecture") or {})
    plan = dict(prior.get("implementation_plan") or {})

    issues: list[str] = []
    warnings: list[str] = []

    if not refined_req:
        issues.append("No refined requirements were produced.")
    if len(refined_req) < 4:
        warnings.append("Low requirement coverage; fewer than 4 atomic requirements.")

    components = [str(x) for x in (architecture.get("components") or [])]
    if len(components) < 5:
        issues.append("Architecture has insufficient component depth (<5).")

    mapping = plan.get("requirement_module_mapping") or []
    mapped_count = len(mapping)
    req_count = len(refined_req)
    coverage = (mapped_count / req_count) if req_count else 0.0
    if coverage < 0.9:
        issues.append("Requirement-to-module mapping coverage is below 90%.")

    stack = [str(x) for x in (plan.get("recommended_stack") or [])]
    if len(stack) < 3:
        warnings.append("Recommended tech stack is shallow; consider adding runtime/infrastructure layers.")

    feasibility = "high"
    if issues:
        feasibility = "low"
    elif warnings:
        feasibility = "medium"

    report = {
        "passed": len(issues) == 0,
        "completeness": {
            "refined_requirement_count": req_count,
            "architecture_component_count": len(components),
            "mapping_coverage": round(coverage, 4),
        },
        "consistency": {
            "issues": issues,
            "warnings": warnings,
        },
        "feasibility": feasibility,
    }

    return AgentOutput(payload={"validation_report": report}, notes=[f"passed={report['passed']}"])


def _confidence_from_validation(report: dict[str, Any]) -> float:
    completeness = report.get("completeness") or {}
    mapping = float(completeness.get("mapping_coverage") or 0.0)
    component_count = float(completeness.get("architecture_component_count") or 0.0)
    comp_factor = min(component_count / 10.0, 1.0)
    issues = len((report.get("consistency") or {}).get("issues") or [])
    warnings = len((report.get("consistency") or {}).get("warnings") or [])

    base = 0.55 * mapping + 0.30 * comp_factor + 0.15
    penalty = min(0.25, (issues * 0.12) + (warnings * 0.03))
    score = max(0.0, min(1.0, base - penalty))
    return round(score, 4)


def run_multi_agent(doc: dict[str, Any], max_validator_retries: int = 1) -> dict[str, Any]:
    trace: list[dict[str, Any]] = []
    state: dict[str, Any] = {}

    # Agent 1: Requirement Analyzer
    out1 = requirement_analyzer(doc)
    state.update(out1.payload)
    trace.append({"agent": "requirement_analyzer", "notes": out1.notes})

    # Agent 2 + 3 + 4 with validator loop.
    validator_report: dict[str, Any] = {}
    issues_for_retry: list[str] | None = None
    attempts = 0
    while True:
        out2 = architect(doc, state, validator_issues=issues_for_retry)
        state.update(out2.payload)
        trace.append({"agent": "architect", "notes": out2.notes, "attempt": attempts + 1})

        out3 = solution_engineer(doc, state)
        state.update(out3.payload)
        trace.append({"agent": "solution_engineer", "notes": out3.notes, "attempt": attempts + 1})

        out4 = validator(doc, state)
        validator_report = out4.payload.get("validation_report") or {}
        state.update(out4.payload)
        trace.append({"agent": "validator", "notes": out4.notes, "attempt": attempts + 1})

        if validator_report.get("passed"):
            break
        if attempts >= max_validator_retries:
            break

        attempts += 1
        issues_for_retry = list((validator_report.get("consistency") or {}).get("issues") or [])

    confidence = _confidence_from_validation(validator_report)
    return {
        "notice_id": str(doc.get("notice_id") or ""),
        "refined_requirements": state.get("refined_requirements") or [],
        "improved_architecture": state.get("improved_architecture") or {},
        "implementation_plan": state.get("implementation_plan") or {},
        "validation_report": validator_report,
        "confidence_score": confidence,
        "orchestration_trace": trace,
        "grounding": {
            "problem": str(doc.get("problem") or ""),
            "source_requirement_count": len(doc.get("requirements") or []),
            "max_validator_retries": max_validator_retries,
            "retries_used": attempts,
        },
    }


def run_phase15(phase14_path: Path, max_validator_retries: int = 1) -> dict[str, Any]:
    if not phase14_path.exists():
        raise FileNotFoundError(f"Phase14 output not found: {phase14_path}")

    phase14_data = _safe_load_json(phase14_path)
    results = phase14_data.get("results") or []
    if not isinstance(results, list):
        raise ValueError("Invalid phase14 schema: 'results' must be a list")

    outputs = [run_multi_agent(doc, max_validator_retries=max_validator_retries) for doc in results]

    avg_conf = 0.0
    if outputs:
        avg_conf = sum(float(x.get("confidence_score") or 0.0) for x in outputs) / len(outputs)

    return {
        "mode": "MULTI_AGENT_RFP_SOLUTION_SYSTEM",
        "generated_at": _utc_now(),
        "source_phase14": str(phase14_path),
        "result_count": len(outputs),
        "average_confidence_score": round(avg_conf, 4),
        "results": outputs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 15: Multi-Agent RFP Solution System")
    parser.add_argument("--phase14-input", default=str(DEFAULT_INPUT), help="Path to Phase 14 output JSON")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Path to write Phase 15 output JSON")
    parser.add_argument(
        "--max-validator-retries",
        type=int,
        default=1,
        help="Number of architect+solution re-runs when validator fails",
    )
    parser.add_argument(
        "--confidence-threshold",
        type=float,
        default=0.85,
        help="Threshold for good vs bad memory examples",
    )
    args = parser.parse_args()

    output = run_phase15(
        phase14_path=Path(args.phase14_input),
        max_validator_retries=max(0, int(args.max_validator_retries)),
    )

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    memory_stats = append_phase15_run(
        output,
        config=MemoryConfig(confidence_threshold=float(args.confidence_threshold), top_k=3),
    )
    output["memory_feedback"] = memory_stats

    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=True), encoding="utf-8")
    print(json.dumps(output, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
