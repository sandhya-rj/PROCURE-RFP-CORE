#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.rfp_memory_service import MemoryConfig, append_phase15_run, retrieve_similar_solutions


DEFAULT_PHASE15_INPUT = ROOT / "data" / "rfp_solutions" / "phase15_multi_agent_run.json"


def _safe_json_load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore"))


def ingest_memory(phase15_input: Path, threshold: float) -> dict[str, Any]:
    if not phase15_input.exists():
        raise FileNotFoundError(f"Phase 15 input not found: {phase15_input}")
    data = _safe_json_load(phase15_input)
    stats = append_phase15_run(data, config=MemoryConfig(confidence_threshold=threshold, top_k=3))
    return {"action": "ingest", "phase15_input": str(phase15_input), "stats": stats}


def preview_retrieval(problem: str, requirements: list[str], top_k: int) -> dict[str, Any]:
    matches = retrieve_similar_solutions(problem=problem, requirements=requirements, architecture={}, top_k=top_k)
    return {
        "action": "retrieve",
        "query_problem": problem,
        "query_requirements_count": len(requirements),
        "top_k": top_k,
        "matches": matches,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 16: Self-Improving RFP Intelligence Memory Loop")
    parser.add_argument("--phase15-input", default=str(DEFAULT_PHASE15_INPUT), help="Path to Phase 15 output JSON")
    parser.add_argument("--confidence-threshold", type=float, default=0.85, help="Good/bad example threshold")
    parser.add_argument("--problem", default="", help="Optional retrieval query problem")
    parser.add_argument("--requirement", action="append", default=[], help="Optional retrieval requirement; repeat flag")
    parser.add_argument("--top-k", type=int, default=3, help="Retrieval top-k")
    args = parser.parse_args()

    report: dict[str, Any] = {}
    report["ingest"] = ingest_memory(Path(args.phase15_input), threshold=float(args.confidence_threshold))

    if args.problem.strip() or args.requirement:
        report["retrieval_preview"] = preview_retrieval(
            problem=args.problem.strip(),
            requirements=[str(x) for x in args.requirement],
            top_k=max(1, int(args.top_k)),
        )

    print(json.dumps(report, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
