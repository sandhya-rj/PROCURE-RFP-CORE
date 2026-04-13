#!/usr/bin/env python3
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import RFP_DATA_PATH

OUTPUT_ROOT = Path(RFP_DATA_PATH)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def main() -> None:
    if not OUTPUT_ROOT.exists():
        print(json.dumps({"error": f"dataset path missing: {OUTPUT_ROOT}"}, indent=2))
        return

    notice_dirs = [p for p in OUTPUT_ROOT.iterdir() if p.is_dir()]
    total_notices = len(notice_dirs)

    attachment_counts: list[int] = []
    missing_fields = 0
    broken_files = 0

    for notice_dir in notice_dirs:
        metadata_path = notice_dir / "metadata.json"
        description_path = notice_dir / "description.txt"
        attachments_dir = notice_dir / "attachments"

        if not metadata_path.exists() or not description_path.exists() or not attachments_dir.exists():
            missing_fields += 1

        if description_path.exists() and description_path.stat().st_size <= 0:
            broken_files += 1

        if metadata_path.exists():
            payload = _read_json(metadata_path)
            merged = payload.get("merged") if isinstance(payload.get("merged"), dict) else payload
            if not isinstance(merged, dict):
                missing_fields += 1
            else:
                for key in ("noticeId", "title"):
                    if not str(merged.get(key) or "").strip():
                        missing_fields += 1
                        break

        count = 0
        if attachments_dir.exists():
            for file in attachments_dir.rglob("*"):
                if file.is_file():
                    count += 1
                    if file.stat().st_size <= 0:
                        broken_files += 1
        attachment_counts.append(count)

    avg_attachments = round(statistics.mean(attachment_counts), 4) if attachment_counts else 0.0

    report = {
        "total_notices": total_notices,
        "avg_attachments_per_notice": avg_attachments,
        "missing_fields": missing_fields,
        "broken_files": broken_files,
        "dataset_root": str(OUTPUT_ROOT),
    }
    print(json.dumps(report, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
