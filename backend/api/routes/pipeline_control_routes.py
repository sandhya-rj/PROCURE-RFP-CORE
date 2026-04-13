from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import RFP_DATA_PATH

router = APIRouter()

_OUTPUT_ROOT = Path(RFP_DATA_PATH)
_PROGRESS_MASTER = _OUTPUT_ROOT / "progress_master.json"
_PROGRESS = _OUTPUT_ROOT / "progress.json"
_LOG_FILE = ROOT / "logs" / "extraction.log"
_RUN_SCRIPT = ROOT / "scripts" / "run_full_pipeline.py"

_PIPELINE_PROC: subprocess.Popen[str] | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def _is_running() -> bool:
    global _PIPELINE_PROC
    return _PIPELINE_PROC is not None and _PIPELINE_PROC.poll() is None


def _start_pipeline_process() -> dict[str, Any]:
    global _PIPELINE_PROC
    if _is_running():
        return {"status": "already_running", "pid": _PIPELINE_PROC.pid}

    python_exe = sys.executable
    cmd = [python_exe, str(_RUN_SCRIPT), "--page-size", "100", "--detail-concurrency", "5"]

    _PIPELINE_PROC = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        universal_newlines=True,
    )
    return {"status": "started", "pid": _PIPELINE_PROC.pid, "command": " ".join(cmd)}


def _status_payload() -> dict[str, Any]:
    master = _read_json(_PROGRESS_MASTER)
    progress = _read_json(_PROGRESS)

    if not master:
        master = {
            "total_notices": 0,
            "attachments": 0,
            "failures": 0,
            "status": "idle",
            "last_update": _utc_now(),
        }

    return {
        "total_notices": int(master.get("total_notices") or 0),
        "current_page": int(progress.get("current_page") or master.get("current_page") or 0),
        "attachments": int(master.get("attachments") or 0),
        "failures": int(master.get("failures") or 0),
        "status": str(master.get("status") or ("running" if _is_running() else "idle")),
        "last_update": str(master.get("last_update") or _utc_now()),
        "duplicates_skipped": int(master.get("duplicates_skipped") or 0),
        "disk_usage_gb": float(master.get("disk_usage_gb") or 0.0),
        "log_file": str(_LOG_FILE),
    }


@router.post("/run-pipeline")
async def run_pipeline() -> dict[str, Any]:
    return _start_pipeline_process()


@router.get("/status")
async def pipeline_status() -> dict[str, Any]:
    return _status_payload()


@router.get("/search")
async def search_local_rfps(q: str = Query(..., min_length=1), limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    query = q.strip().lower()
    if not query:
        raise HTTPException(status_code=400, detail="Query cannot be empty")

    rows: list[dict[str, Any]] = []
    if _OUTPUT_ROOT.exists():
        for notice_dir in _OUTPUT_ROOT.iterdir():
            if not notice_dir.is_dir():
                continue
            summary_path = notice_dir / "summary.json"
            metadata_path = notice_dir / "metadata.json"
            description_path = notice_dir / "description.txt"

            summary = _read_json(summary_path)
            metadata = _read_json(metadata_path)
            description = ""
            if description_path.exists():
                try:
                    description = description_path.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    description = ""

            title = str(summary.get("title") or metadata.get("title") or "")
            agency = str(summary.get("department") or summary.get("agency") or metadata.get("agency") or "")
            posted = str(summary.get("postedDate") or metadata.get("postedDate") or "")
            deadline = str(summary.get("responseDeadLine") or metadata.get("responseDeadLine") or "")

            haystack = f"{title} {agency} {description}".lower()
            if query not in haystack:
                continue

            rows.append(
                {
                    "notice_id": notice_dir.name,
                    "title": title,
                    "agency": agency,
                    "postedDate": posted,
                    "responseDeadLine": deadline,
                    "description_preview": description[:240],
                }
            )
            if len(rows) >= limit:
                break

    return {"query": q, "count": len(rows), "items": rows}
