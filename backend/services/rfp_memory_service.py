from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer


ROOT = Path(__file__).resolve().parents[2]
MEMORY_DIR = ROOT / "data" / "rfp_memory"
MEMORY_LOG_PATH = MEMORY_DIR / "memory_log.jsonl"
MEMORY_INDEX_PATH = MEMORY_DIR / "memory_index.faiss"
MEMORY_METADATA_PATH = MEMORY_DIR / "memory_index_metadata.json"
GOOD_PATTERNS_PATH = MEMORY_DIR / "good_patterns.jsonl"
BAD_PATTERNS_PATH = MEMORY_DIR / "bad_patterns.jsonl"
WEAK_PATTERNS_PATH = MEMORY_DIR / "weak_patterns.jsonl"

EMBED_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


@dataclass
class MemoryConfig:
    confidence_threshold: float = 0.85
    top_k: int = 3
    decay_half_life_days: int = 90
    bad_confidence_threshold: float = 0.75


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _safe_json_load(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return default


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=True) + "\n")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if isinstance(row, dict):
                out.append(row)
    return out


def _parse_iso_datetime(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return None


def _pattern_key(requirements: list[str], architecture: dict[str, Any]) -> str:
    req_anchor = "|".join(_normalize(x)[:120] for x in (requirements or [])[:3])
    comps = architecture.get("components") or []
    comp_anchor = "|".join(_normalize(str(x)).lower() for x in comps[:8])
    raw = f"{req_anchor}::{comp_anchor}"
    return hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _decay_factor(stored_at: str, half_life_days: int) -> float:
    dt = _parse_iso_datetime(stored_at)
    if not dt:
        return 1.0
    age_days = max(0.0, (_parse_iso_datetime(_utc_now()) - dt).total_seconds() / 86400.0)
    hl = max(1.0, float(half_life_days))
    # Exponential time decay with configurable half-life.
    return float(math.exp(-math.log(2.0) * (age_days / hl)))


def _recompute_pattern_fields(metadata: list[dict[str, Any]], cfg: MemoryConfig) -> list[dict[str, Any]]:
    good_rows = _read_jsonl(GOOD_PATTERNS_PATH)
    bad_rows = _read_jsonl(BAD_PATTERNS_PATH)
    weak_rows = _read_jsonl(WEAK_PATTERNS_PATH)
    good_counts = Counter(str(x.get("pattern_key") or "") for x in good_rows if x.get("pattern_key"))
    bad_counts = Counter(str(x.get("pattern_key") or "") for x in bad_rows if x.get("pattern_key"))
    weak_counts = Counter(str(x.get("pattern_key") or "") for x in weak_rows if x.get("pattern_key"))

    pattern_counts = Counter(str(x.get("pattern_key") or "") for x in metadata if x.get("pattern_key"))

    updated: list[dict[str, Any]] = []
    for row in metadata:
        x = dict(row)
        pkey = str(x.get("pattern_key") or "")
        usage_count = int(pattern_counts.get(pkey, 1)) if pkey else 1
        good_count = int(good_counts.get(pkey, 0)) if pkey else 0
        bad_count = int(bad_counts.get(pkey, 0)) if pkey else 0
        weak_count = int(weak_counts.get(pkey, 0)) if pkey else 0

        base_weight = float(x.get("confidence_score") or 0.0)
        usage_factor = 1.0 + math.log1p(max(0, usage_count))
        good_boost = 1.0 + (0.12 * good_count)

        # Strongly discourage patterns with repeated bad outcomes.
        bad_penalty = 1.0 / (1.0 + (0.35 * bad_count))
        weak_penalty = 1.0 / (1.0 + (0.12 * weak_count))
        avoid_reuse = bad_count >= 2 and good_count == 0
        if avoid_reuse:
            bad_penalty *= 0.35

        time_decay = _decay_factor(str(x.get("stored_at") or ""), cfg.decay_half_life_days)
        pattern_weight = max(0.01, base_weight * usage_factor * good_boost * bad_penalty * weak_penalty * time_decay)

        x["usage_count"] = usage_count
        x["good_pattern_count"] = good_count
        x["bad_pattern_count"] = bad_count
        x["weak_pattern_count"] = weak_count
        x["avoid_reuse"] = avoid_reuse
        x["pattern_weight"] = round(pattern_weight, 6)
        updated.append(x)
    return updated


def _build_memory_text(record: dict[str, Any]) -> str:
    req = "\n".join(str(x) for x in (record.get("refined_requirements") or [])[:12])
    arch = record.get("improved_architecture") or {}
    comps = "\n".join(str(x) for x in (arch.get("components") or [])[:12])
    plan = record.get("implementation_plan") or {}
    mods = "\n".join(str(x.get("purpose") or "") for x in (plan.get("module_blueprint") or [])[:12])
    problem = str((record.get("grounding") or {}).get("problem") or "")
    return _normalize(f"{problem}\nRequirements:\n{req}\nArchitecture:\n{comps}\nModules:\n{mods}")


def _build_query_text(problem: str, requirements: list[str], architecture: dict[str, Any]) -> str:
    comps = "\n".join(str(x) for x in (architecture.get("components") or [])[:8])
    req = "\n".join(str(x) for x in (requirements or [])[:10])
    return _normalize(f"{problem}\nRequirements:\n{req}\nArchitecture:\n{comps}")


def _extract_failure_signature(
    validation_report: dict[str, Any],
    refined_requirements: list[str],
    architecture: dict[str, Any],
) -> dict[str, list[str]]:
    consistency = validation_report.get("consistency") or {}
    issues = [str(x) for x in (consistency.get("issues") or [])]
    warnings = [str(x) for x in (consistency.get("warnings") or [])]
    completeness = validation_report.get("completeness") or {}

    missing_requirements: list[str] = []
    architecture_gaps: list[str] = []
    risk_flags: list[str] = []

    req_count = int(completeness.get("refined_requirement_count") or len(refined_requirements or []))
    component_count = int(completeness.get("architecture_component_count") or len((architecture.get("components") or [])))
    mapping_coverage = float(completeness.get("mapping_coverage") or 0.0)

    if req_count < 4:
        missing_requirements.append("incomplete_requirement_coverage")
    if mapping_coverage < 0.9:
        missing_requirements.append("low_requirement_to_module_mapping")
    if component_count < 5:
        architecture_gaps.append("missing_core_architecture_components")

    for msg in issues + warnings:
        low = msg.lower()
        if "requirement" in low or "coverage" in low or "mapping" in low:
            missing_requirements.append(msg)
        if "architecture" in low or "component" in low or "scal" in low:
            architecture_gaps.append(msg)
        if "inconsisten" in low or "risk" in low or "warning" in low or "feasib" in low:
            risk_flags.append(msg)

    def dedupe(xs: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for x in xs:
            k = _normalize(x).lower()
            if not k or k in seen:
                continue
            seen.add(k)
            out.append(_normalize(x))
        return out[:10]

    return {
        "missing_requirements": dedupe(missing_requirements),
        "architecture_gaps": dedupe(architecture_gaps),
        "risk_flags": dedupe(risk_flags),
    }


def _is_failed(validation_report: dict[str, Any], confidence_score: float, bad_conf_threshold: float) -> bool:
    explicit_failed = bool(validation_report.get("failed") is True)
    implied_failed = bool(validation_report.get("passed") is False)
    low_confidence = confidence_score < bad_conf_threshold
    return explicit_failed or implied_failed or low_confidence


def _is_weak(validation_report: dict[str, Any]) -> bool:
    completeness = validation_report.get("completeness") or {}
    consistency = validation_report.get("consistency") or {}

    req_count = int(completeness.get("refined_requirement_count") or 0)
    component_count = int(completeness.get("architecture_component_count") or 0)
    mapping_coverage = float(completeness.get("mapping_coverage") or 0.0)
    warning_count = len(consistency.get("warnings") or [])

    return (
        req_count < 5
        or component_count < 6
        or mapping_coverage < 0.95
        or warning_count > 0
    )


def _signature_overlap_score(query_text: str, signature: dict[str, Any]) -> float:
    query_tokens = set(re.findall(r"[a-zA-Z0-9]+", query_text.lower()))
    if not query_tokens:
        return 0.0

    sig_terms: list[str] = []
    for key in ["missing_requirements", "architecture_gaps", "risk_flags"]:
        sig_terms.extend([str(x) for x in (signature.get(key) or [])])

    if not sig_terms:
        return 0.0

    sig_tokens = set(re.findall(r"[a-zA-Z0-9]+", " ".join(sig_terms).lower()))
    if not sig_tokens:
        return 0.0

    overlap = len(query_tokens & sig_tokens)
    union = len(query_tokens | sig_tokens)
    return (overlap / union) if union else 0.0


def append_phase15_run(phase15_output: dict[str, Any], config: MemoryConfig | None = None) -> dict[str, Any]:
    cfg = config or MemoryConfig()
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    GOOD_PATTERNS_PATH.touch(exist_ok=True)
    BAD_PATTERNS_PATH.touch(exist_ok=True)
    WEAK_PATTERNS_PATH.touch(exist_ok=True)

    results = phase15_output.get("results") or []
    if not isinstance(results, list):
        return {"stored": 0, "good_examples": 0, "bad_examples": 0}

    stored = 0
    good_examples = 0
    bad_examples = 0
    weak_examples = 0

    existing_metadata = _safe_json_load(MEMORY_METADATA_PATH, default=[])
    if not isinstance(existing_metadata, list):
        existing_metadata = []

    for row in results:
        architecture = row.get("improved_architecture") or {}
        refined_requirements = row.get("refined_requirements") or []
        pattern_key = _pattern_key(refined_requirements, architecture)
        validation_report = row.get("validation_report") or {}
        confidence_score = float(row.get("confidence_score") or 0.0)
        failure_signature = _extract_failure_signature(
            validation_report=validation_report,
            refined_requirements=refined_requirements,
            architecture=architecture,
        )

        is_bad = _is_failed(validation_report, confidence_score, cfg.bad_confidence_threshold)
        is_weak = (not is_bad) and _is_weak(validation_report)
        quality_label = "bad" if is_bad else ("weak" if is_weak else "good")

        memory_row = {
            "stored_at": _utc_now(),
            "notice_id": str(row.get("notice_id") or ""),
            "refined_requirements": refined_requirements,
            "architecture": architecture,
            "implementation_plan": row.get("implementation_plan") or {},
            "validation_report": validation_report,
            "confidence_score": confidence_score,
            "quality_label": quality_label,
            "pattern_failure_signature": failure_signature,
            "source_run_generated_at": phase15_output.get("generated_at"),
            "pattern_key": pattern_key,
        }

        _append_jsonl(MEMORY_LOG_PATH, memory_row)
        stored += 1

        # Feedback loop buckets for pattern reuse / avoidance.
        pattern_row = {
            "stored_at": memory_row["stored_at"],
            "notice_id": memory_row["notice_id"],
            "confidence_score": memory_row["confidence_score"],
            "key_components": (memory_row["architecture"].get("components") or [])[:8],
            "validation_issues": ((memory_row["validation_report"].get("consistency") or {}).get("issues") or []),
            "pattern_key": pattern_key,
            "pattern_failure_signature": failure_signature,
        }
        if memory_row["quality_label"] == "good":
            _append_jsonl(GOOD_PATTERNS_PATH, pattern_row)
            good_examples += 1
        elif memory_row["quality_label"] == "weak":
            _append_jsonl(WEAK_PATTERNS_PATH, pattern_row)
            weak_examples += 1
        else:
            _append_jsonl(BAD_PATTERNS_PATH, pattern_row)
            bad_examples += 1

        text = _build_memory_text(row)
        existing_metadata.append(
            {
                "stored_at": memory_row["stored_at"],
                "notice_id": memory_row["notice_id"],
                "confidence_score": memory_row["confidence_score"],
                "quality_label": memory_row["quality_label"],
                "pattern_key": pattern_key,
                "pattern_failure_signature": failure_signature,
                "text": text,
                "requirements": memory_row["refined_requirements"],
                "architecture": memory_row["architecture"],
            }
        )

    existing_metadata = _recompute_pattern_fields(existing_metadata, cfg)

    # Rebuild index from append-only metadata to keep index and metadata aligned.
    MEMORY_METADATA_PATH.write_text(json.dumps(existing_metadata, indent=2, ensure_ascii=True), encoding="utf-8")

    if existing_metadata:
        model = SentenceTransformer(EMBED_MODEL_NAME)
        corpus = [str(x.get("text") or "") for x in existing_metadata]
        embeddings = model.encode(corpus, convert_to_numpy=True, normalize_embeddings=True).astype("float32")
        index = faiss.IndexFlatIP(embeddings.shape[1])
        index.add(embeddings)
        faiss.write_index(index, str(MEMORY_INDEX_PATH))

    return {
        "stored": stored,
        "good_examples": good_examples,
        "bad_examples": bad_examples,
        "weak_examples": weak_examples,
        "memory_dir": str(MEMORY_DIR),
    }


def retrieve_similar_solutions(
    problem: str,
    requirements: list[str],
    architecture: dict[str, Any],
    top_k: int = 3,
) -> list[dict[str, Any]]:
    if not MEMORY_INDEX_PATH.exists() or not MEMORY_METADATA_PATH.exists():
        return []

    metadata = _safe_json_load(MEMORY_METADATA_PATH, default=[])
    if not isinstance(metadata, list) or not metadata:
        return []

    index = faiss.read_index(str(MEMORY_INDEX_PATH))
    model = SentenceTransformer(EMBED_MODEL_NAME)

    query_text = _build_query_text(problem, requirements, architecture)
    query_embedding = model.encode([query_text], convert_to_numpy=True, normalize_embeddings=True).astype("float32")
    fetch_k = min(max(top_k * 6, top_k), len(metadata))
    scores, indices = index.search(query_embedding, fetch_k)

    candidates: list[dict[str, Any]] = []
    for score, idx in zip(scores[0].tolist(), indices[0].tolist()):
        if idx < 0 or idx >= len(metadata):
            continue
        row = metadata[idx]
        similarity = float(score)
        pattern_weight = float(row.get("pattern_weight") or float(row.get("confidence_score") or 0.0) or 0.01)
        signature = row.get("pattern_failure_signature") or {}
        signature_match = _signature_overlap_score(query_text, signature)

        # Strong penalty when incoming query resembles known failure signatures.
        signature_penalty = 1.0
        if signature_match >= 0.20:
            signature_penalty = 0.45
        elif signature_match >= 0.10:
            signature_penalty = 0.70

        final_score = similarity * pattern_weight * signature_penalty
        candidates.append(
            {
                "notice_id": row.get("notice_id"),
                "pattern_key": row.get("pattern_key"),
                "confidence_score": row.get("confidence_score"),
                "quality_label": row.get("quality_label"),
                "similarity": round(similarity, 6),
                "pattern_weight": round(pattern_weight, 6),
                "signature_match_score": round(float(signature_match), 6),
                "signature_penalty": signature_penalty,
                "final_score": round(final_score, 6),
                "usage_count": int(row.get("usage_count") or 1),
                "good_pattern_count": int(row.get("good_pattern_count") or 0),
                "bad_pattern_count": int(row.get("bad_pattern_count") or 0),
                "weak_pattern_count": int(row.get("weak_pattern_count") or 0),
                "avoid_reuse": bool(row.get("avoid_reuse") or False),
                "pattern_failure_signature": signature,
                "requirements": row.get("requirements") or [],
                "architecture": row.get("architecture") or {},
            }
        )

    # Re-rank using final_score = similarity * pattern_weight.
    candidates.sort(key=lambda x: float(x.get("final_score") or 0.0), reverse=True)

    filtered = [x for x in candidates if not x.get("avoid_reuse")]
    if len(filtered) < top_k:
        filtered = candidates

    deduped: list[dict[str, Any]] = []
    seen_notice: set[str] = set()
    seen_pattern: set[str] = set()
    for row in filtered:
        notice_id = str(row.get("notice_id") or "")
        pattern_key = str(row.get("pattern_key") or "")
        notice_key = notice_id.strip().lower()
        if notice_key and notice_key in seen_notice:
            continue
        if pattern_key and pattern_key in seen_pattern:
            continue
        if notice_key:
            seen_notice.add(notice_key)
        if pattern_key:
            seen_pattern.add(pattern_key)
        deduped.append(row)
        if len(deduped) >= max(1, top_k):
            break

    if len(deduped) < max(1, top_k):
        for row in filtered:
            if row in deduped:
                continue
            deduped.append(row)
            if len(deduped) >= max(1, top_k):
                break

    return deduped[: max(1, top_k)]
