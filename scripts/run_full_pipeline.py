#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import selectors
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import RFP_DATA_PATH

OUTPUT_ROOT = Path(RFP_DATA_PATH)
LOG_DIR = ROOT / "logs"
EXTRACTION_LOG = LOG_DIR / "extraction.log"
INCOMPLETE_LOG = LOG_DIR / "incomplete_notices.log"
PROGRESS_MASTER = OUTPUT_ROOT / "progress_master.json"
EXTRACTOR_SCRIPT = ROOT / "scripts" / "phase6_browser_extractor.py"

DASHBOARD_INTERVAL_SECONDS = 10
RESTART_DELAY_SECONDS = 5
NO_GROWTH_RESTART_SECONDS = 300
MAX_EMPTY_PAGE_SIGNALS = 3
STARTUP_GRACE_SECONDS = 900


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _append_line(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(line.rstrip("\n") + "\n")


def _write_progress_master(payload: dict[str, Any]) -> None:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = PROGRESS_MASTER.with_suffix(PROGRESS_MASTER.suffix + ".part")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=True), encoding="utf-8")
    tmp.replace(PROGRESS_MASTER)


def _read_progress_json() -> dict[str, Any]:
    path = OUTPUT_ROOT / "progress.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {}


def _extract_json_from_line(line: str) -> dict[str, Any] | None:
    line = line.strip()
    if not (line.startswith("{") and line.endswith("}")):
        return None
    try:
        payload = json.loads(line)
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def _scan_filesystem() -> dict[str, Any]:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    notice_dirs = [p for p in OUTPUT_ROOT.iterdir() if p.is_dir()]

    total_attachments = 0
    incomplete_notices: list[str] = []
    broken_attachments: list[str] = []

    for notice_dir in notice_dirs:
        metadata_ok = (notice_dir / "metadata.json").exists()
        description_ok = (notice_dir / "description.txt").exists()
        attachments_dir = notice_dir / "attachments"
        attachments_ok = attachments_dir.exists()

        if not (metadata_ok and description_ok and attachments_ok):
            missing = []
            if not metadata_ok:
                missing.append("metadata.json")
            if not description_ok:
                missing.append("description.txt")
            if not attachments_ok:
                missing.append("attachments/")
            incomplete_notices.append(f"{notice_dir.name}: missing {', '.join(missing)}")

        if attachments_ok:
            for f in attachments_dir.rglob("*"):
                if not f.is_file():
                    continue
                total_attachments += 1
                if f.stat().st_size <= 0:
                    broken_attachments.append(str(f))
                    try:
                        f.unlink()
                    except Exception:
                        pass

    usage = shutil.disk_usage(OUTPUT_ROOT)
    used_gb = round((usage.used / (1024**3)), 2)

    return {
        "total_folders": len(notice_dirs),
        "total_attachments": total_attachments,
        "disk_usage_gb": used_gb,
        "incomplete_notices": incomplete_notices,
        "broken_attachments": broken_attachments,
    }


def _build_extractor_command() -> list[str]:
    python_exe = sys.executable
    if python_exe.endswith("python") or python_exe.endswith("python3"):
        return [python_exe, str(EXTRACTOR_SCRIPT)]

    fallback = ROOT.parent / ".venv" / "bin" / "python"
    if fallback.exists():
        return [str(fallback), str(EXTRACTOR_SCRIPT)]
    return ["python", str(EXTRACTOR_SCRIPT)]


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run and supervise full Playwright SAM extraction")
    parser.add_argument("--headless", action="store_true", help="Pass through to extractor")
    parser.add_argument("--page-size", type=int, default=100, help="Pass through to extractor")
    parser.add_argument("--detail-concurrency", type=int, default=5, help="Pass through to extractor")
    parser.add_argument("--profile-dir", type=str, default="", help="Pass through to extractor")
    return parser.parse_args()


def _parse_runtime_counters(line: str, runtime: dict[str, int]) -> None:
    low = line.lower()
    if "duplicates=" in low:
        try:
            runtime["duplicates"] = int(low.split("duplicates=")[1].split()[0].strip())
        except Exception:
            pass
    if "failures=" in low:
        try:
            runtime["failures"] = int(low.split("failures=")[1].split()[0].strip())
        except Exception:
            pass


def _terminate_process(proc: subprocess.Popen[str] | None) -> None:
    if proc is None:
        return
    if proc.poll() is not None:
        return

    try:
        proc.terminate()
        proc.wait(timeout=15)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def main() -> None:
    args = _parse_args()

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

    stop_requested = False

    def _on_signal(_sig: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    command = _build_extractor_command()
    if args.headless:
        command.append("--headless")
    command.extend(["--page-size", str(max(1, int(args.page_size)))])
    command.extend(["--detail-concurrency", str(max(1, int(args.detail_concurrency)))])
    if args.profile_dir.strip():
        command.extend(["--profile-dir", args.profile_dir.strip()])

    _append_line(EXTRACTION_LOG, f"[{_utc_now()}] supervisor started command={' '.join(command)}")

    empty_page_signals = 0
    last_total_folders = 0
    startup_phase = True
    dashboard_prev_total = 0
    last_growth_ts = time.time()
    dashboard_prev_ts = time.time()
    last_dashboard_ts = 0.0
    runtime = {"failures": 0, "duplicates": 0}

    baseline_folder_count = _scan_filesystem()["total_folders"]

    child: subprocess.Popen[str] | None = None
    restart_count = 0
    selector = selectors.DefaultSelector()
    child_started_ts = 0.0

    while not stop_requested:
        if child is None:
            restart_count += 1
            child = subprocess.Popen(
                command,
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                universal_newlines=True,
            )
            _append_line(EXTRACTION_LOG, f"[{_utc_now()}] extractor started pid={child.pid} restart_count={restart_count}")
            child_started_ts = time.time()
            if child.stdout is not None:
                try:
                    selector.register(child.stdout, selectors.EVENT_READ)
                except KeyError:
                    pass

        line = ""
        events = selector.select(timeout=1.0)
        for key, _ in events:
            stream = key.fileobj
            try:
                line = stream.readline()
            except Exception:
                line = ""
            if line:
                break

        if line:
            now = _utc_now()
            _append_line(EXTRACTION_LOG, f"[{now}] {line.rstrip()}")
            _parse_runtime_counters(line, runtime)

            low = line.lower()
            if "empty result set" in low or "totalrecords exhausted" in low:
                empty_page_signals += 1

            parsed = _extract_json_from_line(line)
            progress = _read_progress_json()
            fs = _scan_filesystem()
            if fs["total_folders"] > last_total_folders:
                last_total_folders = fs["total_folders"]
                last_growth_ts = time.time()
            if startup_phase and fs["total_folders"] > baseline_folder_count:
                startup_phase = False
                _append_line(EXTRACTION_LOG, f"[{now}] startup phase complete first_data_write_detected=1")

            if fs["incomplete_notices"]:
                for row in fs["incomplete_notices"]:
                    _append_line(INCOMPLETE_LOG, f"[{now}] {row}")

            if fs["broken_attachments"]:
                for row in fs["broken_attachments"]:
                    _append_line(INCOMPLETE_LOG, f"[{now}] broken_attachment_removed: {row}")

            total_collected = int(progress.get("total_collected") or fs["total_folders"])
            current_page = int(progress.get("current_page") or 0)

            payload = {
                "total_notices": total_collected,
                "attachments": int(fs["total_attachments"]),
                "last_update": now,
                "status": "running",
                "current_page": current_page,
                "duplicates_skipped": int(parsed.get("skipped_duplicates") if parsed else runtime["duplicates"]),
                "failures": int(parsed.get("failures") if parsed else runtime["failures"]),
                "disk_usage_gb": float(fs["disk_usage_gb"]),
            }
            _write_progress_master(payload)

        now_ts = time.time()
        if now_ts - last_dashboard_ts >= DASHBOARD_INTERVAL_SECONDS:
            progress = _read_progress_json()
            fs = _scan_filesystem()

            if startup_phase and fs["total_folders"] > baseline_folder_count:
                startup_phase = False
                last_growth_ts = now_ts
                _append_line(EXTRACTION_LOG, f"[{_utc_now()}] startup phase complete first_data_write_detected=1")

            total_collected = int(progress.get("total_collected") or fs["total_folders"])
            current_page = int(progress.get("current_page") or 0)

            now_iso = _utc_now()
            if fs["incomplete_notices"]:
                for row in fs["incomplete_notices"]:
                    _append_line(INCOMPLETE_LOG, f"[{now_iso}] {row}")
            if fs["broken_attachments"]:
                for row in fs["broken_attachments"]:
                    _append_line(INCOMPLETE_LOG, f"[{now_iso}] broken_attachment_removed: {row}")

            _write_progress_master(
                {
                    "total_notices": total_collected,
                    "attachments": int(fs["total_attachments"]),
                    "last_update": now_iso,
                    "status": "running",
                    "current_page": current_page,
                    "duplicates_skipped": runtime["duplicates"],
                    "failures": runtime["failures"],
                    "disk_usage_gb": float(fs["disk_usage_gb"]),
                }
            )

            elapsed = max(1.0, now_ts - dashboard_prev_ts)
            speed = round(max(0, fs["total_folders"] - dashboard_prev_total) / elapsed, 4)
            dashboard_prev_total = fs["total_folders"]
            dashboard_prev_ts = now_ts

            print(
                " | ".join(
                    [
                        f"notices={total_collected}",
                        f"page={current_page}",
                        f"attachments={fs['total_attachments']}",
                        f"failures={runtime['failures']}",
                        f"duplicates_skipped={runtime['duplicates']}",
                        f"speed={speed} notices/sec",
                        f"disk={fs['disk_usage_gb']}GB",
                    ]
                ),
                flush=True,
            )
            last_dashboard_ts = now_ts

        if child.poll() is not None:
            exit_code = child.returncode
            _append_line(EXTRACTION_LOG, f"[{_utc_now()}] extractor exited code={exit_code}")
            if child.stdout is not None:
                try:
                    selector.unregister(child.stdout)
                except Exception:
                    pass

            if empty_page_signals >= 1 and exit_code == 0:
                final_fs = _scan_filesystem()
                _write_progress_master(
                    {
                        "total_notices": final_fs["total_folders"],
                        "attachments": final_fs["total_attachments"],
                        "last_update": _utc_now(),
                        "status": "complete",
                    }
                )
                print("DATASET COMPLETE", flush=True)
                break

            if empty_page_signals >= MAX_EMPTY_PAGE_SIGNALS and exit_code != 0:
                _append_line(EXTRACTION_LOG, f"[{_utc_now()}] repeated empty-page signals detected; forcing session refresh")
                empty_page_signals = 0

            child = None
            if stop_requested:
                break
            time.sleep(RESTART_DELAY_SECONDS)
            continue

        # No new data for 5 minutes -> restart child session.
        if (
            not startup_phase
            and time.time() - last_growth_ts >= NO_GROWTH_RESTART_SECONDS
            and (time.time() - child_started_ts) >= STARTUP_GRACE_SECONDS
        ):
            _append_line(EXTRACTION_LOG, f"[{_utc_now()}] no data growth for 5 minutes, restarting extractor")
            _terminate_process(child)
            child = None
            last_growth_ts = time.time()
            time.sleep(RESTART_DELAY_SECONDS)

    _terminate_process(child)
    if child and child.stdout is not None:
        try:
            selector.unregister(child.stdout)
        except Exception:
            pass
    selector.close()
    _append_line(EXTRACTION_LOG, f"[{_utc_now()}] supervisor stopped")


if __name__ == "__main__":
    main()
