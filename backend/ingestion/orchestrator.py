from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from backend.ingestion.models.rfp_raw import RfpRaw
from backend.ingestion.query_strategy import (
    QueryPassConfig,
    build_cursor_query,
    build_date_partitions,
    build_query_params,
    cursor_seed_iso,
    min_cursor_moves_for_partition,
)
from backend.ingestion.queue.worker import IngestionWorker, WorkerMetrics
from backend.ingestion.sources.sam_gov_scraper import SamGovScraper
from backend.ingestion.storage.file_store import FileStore
from backend.ingestion.storage.postgres_store import PostgresStore
from backend.ingestion.utils.http_client import HttpClient
from backend.ingestion.utils.parser import parse_sgs_page

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PassReport:
    tag: str
    posted_from: str = ""
    posted_to: str = ""
    fetched: int = 0
    unique_fetched: int = 0
    queued: int = 0
    stored: int = 0
    new_records_inserted: int = 0
    pre_queue_duplicates: int = 0
    pre_db_existing_skips: int = 0
    db_duplicates: int = 0
    cursor_movements: int = 0
    cursor_days_moved: float = 0.0
    stagnation_breaks: int = 0
    no_new_breaks: int = 0
    iterations_processed: int = 0
    depth_reached: int = 0
    min_cursor_moves: int = 0
    checkpoint_writes: int = 0
    partition_elapsed_seconds: float = 0.0
    duplicate_rate_pre_queue: float = 0.0
    duplicate_rate_db: float = 0.0
    stop_reason: str = ""
    pages_fetched: int = 0
    records_with_document_links: int = 0
    deadline_null_count: int = 0


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _load_checkpoint(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _save_checkpoint(path: Path, state: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def _parse_cursor_dt(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _to_zulu(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).date().isoformat()


def _cursor_from_rows(rows: List[RfpRaw]) -> datetime | None:
    if not rows:
        return None
    for row in reversed(rows):
        if row.posted_date is not None:
            return row.posted_date.astimezone(timezone.utc)
    return None


def _partition_bounds(config: QueryPassConfig) -> tuple[datetime | None, datetime | None]:
    lower = _parse_cursor_dt(config.posted_from or "") if config.posted_from else None
    upper = _parse_cursor_dt(config.posted_to or "") if config.posted_to else None
    return lower, upper


def _clamp_cursor_to_partition(
    cursor_dt: datetime,
    *,
    lower_bound: datetime | None,
    upper_bound: datetime | None,
) -> datetime:
    clamped = cursor_dt
    if upper_bound is not None and clamped.date() > upper_bound.date():
        clamped = upper_bound
    if lower_bound is not None and clamped.date() < lower_bound.date():
        clamped = lower_bound
    return clamped


async def _fetch_partition(
    *,
    scraper: SamGovScraper,
    config: QueryPassConfig,
    page_size: int,
    postgres_store: PostgresStore,
    seen_ids: set[str],
    seen_ids_lock: asyncio.Lock,
    checkpoint_path: Path,
    checkpoint_lock: asyncio.Lock,
    resume: bool,
    checkpoint_every_records: int,
    semaphore: asyncio.Semaphore,
) -> Tuple[PassReport, List[RfpRaw]]:
    params = build_query_params(config, page_size)
    min_cursor_moves = min_cursor_moves_for_partition(config.tag)

    report = PassReport(
        tag=config.tag,
        posted_from=config.posted_from or "",
        posted_to=config.posted_to or "",
        min_cursor_moves=min_cursor_moves,
    )

    checkpoint_state: Dict[str, Any] = {}
    if resume:
        async with checkpoint_lock:
            checkpoint_state = _load_checkpoint(checkpoint_path)

    partition_checkpoint = checkpoint_state.get(config.tag, {}) if isinstance(checkpoint_state.get(config.tag), dict) else {}
    cursor_iso = str(partition_checkpoint.get("cursor_date") or "").strip() if resume else ""
    if not cursor_iso:
        cursor_iso = cursor_seed_iso(config)
    stagnant_iterations = int(partition_checkpoint.get("stagnant_iterations", 0)) if resume else 0
    no_new_iterations = int(partition_checkpoint.get("no_new_iterations", 0)) if resume else 0
    checkpoint_last_queued = int(partition_checkpoint.get("queued", 0)) if resume else 0
    if stagnant_iterations < 0:
        stagnant_iterations = 0
    if no_new_iterations < 0:
        no_new_iterations = 0
    if checkpoint_last_queued < 0:
        checkpoint_last_queued = 0

    cursor_dt = _parse_cursor_dt(cursor_iso)
    if cursor_dt is None:
        cursor_dt = datetime.now(timezone.utc)

    lower_bound_dt, upper_bound_dt = _partition_bounds(config)
    original_cursor_dt = cursor_dt
    cursor_dt = _clamp_cursor_to_partition(
        cursor_dt,
        lower_bound=lower_bound_dt,
        upper_bound=upper_bound_dt,
    )
    cursor_iso = _to_zulu(cursor_dt)

    if original_cursor_dt.date() != cursor_dt.date():
        logger.info(
            "ingestion.cursor_clamped partition=%s original=%s clamped=%s posted_from=%s posted_to=%s",
            config.tag,
            _to_zulu(original_cursor_dt),
            cursor_iso,
            config.posted_from,
            config.posted_to,
        )

    logger.info(
        "ingestion.partition_start partition=%s posted_from=%s posted_to=%s start_cursor=%s resume=%s",
        config.tag,
        config.posted_from,
        config.posted_to,
        cursor_iso,
        resume,
    )

    partition_rows: List[RfpRaw] = []
    partition_started = time.perf_counter()
    consecutive_empty_windows = 0

    async with semaphore:
        while True:
            iteration_start_pages = report.pages_fetched
            params["q"] = build_cursor_query(config, cursor_iso)

            offset = 0
            window_rows: List[RfpRaw] = []
            window_queued = 0
            previous_page_signature: tuple[str, str, int] | None = None

            while True:
                payload = await scraper.api_client.fetch_page_async(
                    query=params["q"],
                    offset=offset,
                    size=page_size,
                    query_params=params,
                )
                rows = parse_sgs_page(payload)
                report.pages_fetched += 1

                if not rows:
                    break

                report.fetched += len(rows)
                report.records_with_document_links += sum(1 for row in rows if row.document_links)
                report.deadline_null_count += sum(1 for row in rows if row.response_deadline is None)
                window_rows.extend(rows)

                for row in rows:
                    row.query_tag = config.tag

                unique_rows: List[RfpRaw] = []
                duplicate_skips = 0
                async with seen_ids_lock:
                    for row in rows:
                        if row.opportunity_id in seen_ids:
                            duplicate_skips += 1
                            continue
                        seen_ids.add(row.opportunity_id)
                        unique_rows.append(row)

                report.unique_fetched += len(unique_rows)

                db_existing_ids = await postgres_store.existing_opportunity_ids([row.opportunity_id for row in unique_rows])
                queue_ready_rows: List[RfpRaw] = []
                db_skipped = 0
                for row in unique_rows:
                    if row.opportunity_id in db_existing_ids and not row.document_links:
                        db_skipped += 1
                        continue
                    queue_ready_rows.append(row)

                report.queued += len(queue_ready_rows)
                window_queued += len(queue_ready_rows)
                report.pre_queue_duplicates += duplicate_skips
                report.pre_db_existing_skips += db_skipped
                partition_rows.extend(queue_ready_rows)

                page_signature = (
                    rows[0].opportunity_id,
                    rows[-1].opportunity_id,
                    len(rows),
                )
                if previous_page_signature is not None and page_signature == previous_page_signature:
                    logger.warning(
                        "ingestion.pagination_stagnation partition=%s cursor=%s offset=%s",
                        config.tag,
                        cursor_iso,
                        offset,
                    )
                    break
                previous_page_signature = page_signature

                if len(rows) < page_size:
                    break

                offset += page_size

            report.iterations_processed += 1
            iteration_pages = report.pages_fetched - iteration_start_pages

            logger.info(
                "ingestion.iteration_stats partition=%s iteration=%s cursor=%s records=%s queued=%s pages=%s",
                config.tag,
                report.iterations_processed,
                cursor_iso,
                len(window_rows),
                window_queued,
                iteration_pages,
            )

            if not window_rows:
                consecutive_empty_windows += 1
                if lower_bound_dt is not None and cursor_dt.date() <= lower_bound_dt.date():
                    report.stop_reason = "empty_batch"
                    break
                if consecutive_empty_windows < 3:
                    previous_cursor_iso = cursor_iso
                    next_cursor_dt = cursor_dt - timedelta(days=1)
                    next_cursor_dt = _clamp_cursor_to_partition(
                        next_cursor_dt,
                        lower_bound=lower_bound_dt,
                        upper_bound=upper_bound_dt,
                    )
                    moved_days = max(0.0, (cursor_dt - next_cursor_dt).total_seconds() / 86400.0)
                    cursor_dt = next_cursor_dt
                    cursor_iso = _to_zulu(cursor_dt)
                    report.cursor_movements += 1
                    report.cursor_days_moved += moved_days
                    logger.info(
                        "ingestion.cursor_move partition=%s reason=empty_batch_probe from=%s to=%s moved_days=%.2f",
                        config.tag,
                        previous_cursor_iso,
                        cursor_iso,
                        moved_days,
                    )
                    continue
                report.stop_reason = "empty_batch"
                break

            consecutive_empty_windows = 0

            if window_queued > 0:
                no_new_iterations = 0
            else:
                no_new_iterations += 1

            next_cursor_dt = _cursor_from_rows(window_rows)
            if next_cursor_dt is None:
                stagnant_iterations += 1
            else:
                candidate_cursor = next_cursor_dt
                if (cursor_dt - candidate_cursor).total_seconds() < 86400:
                    candidate_cursor = cursor_dt - timedelta(days=1)

                if candidate_cursor.date() >= cursor_dt.date():
                    stagnant_iterations += 1
                else:
                    previous_cursor_iso = cursor_iso
                    moved_days = max(0.0, (cursor_dt - candidate_cursor).total_seconds() / 86400.0)
                    cursor_dt = candidate_cursor
                    cursor_dt = _clamp_cursor_to_partition(
                        cursor_dt,
                        lower_bound=lower_bound_dt,
                        upper_bound=upper_bound_dt,
                    )
                    cursor_iso = _to_zulu(cursor_dt)
                    report.cursor_movements += 1
                    report.cursor_days_moved += moved_days
                    stagnant_iterations = 0
                    logger.info(
                        "ingestion.cursor_move partition=%s reason=row_cursor from=%s to=%s moved_days=%.2f",
                        config.tag,
                        previous_cursor_iso,
                        cursor_iso,
                        moved_days,
                    )

            stagnation_triggered = stagnant_iterations >= 3
            no_new_triggered = no_new_iterations >= 3
            depth_reached = report.cursor_movements >= report.min_cursor_moves

            if (stagnation_triggered or no_new_triggered) and depth_reached:
                if stagnation_triggered:
                    report.stagnation_breaks += 1
                    report.stop_reason = "cursor_stagnation"
                else:
                    report.no_new_breaks += 1
                    report.stop_reason = "no_new_records_streak"

            if (stagnation_triggered or no_new_triggered) and not depth_reached and not report.stop_reason:
                previous_cursor_iso = cursor_iso
                forced_cursor = cursor_dt - timedelta(days=1)
                forced_cursor = _clamp_cursor_to_partition(
                    forced_cursor,
                    lower_bound=lower_bound_dt,
                    upper_bound=upper_bound_dt,
                )
                moved_days = max(0.0, (cursor_dt - forced_cursor).total_seconds() / 86400.0)
                cursor_dt = forced_cursor
                cursor_iso = _to_zulu(cursor_dt)
                report.cursor_movements += 1
                report.cursor_days_moved += moved_days
                stagnant_iterations = 0
                no_new_iterations = 0
                logger.info(
                    "ingestion.cursor_move partition=%s reason=stagnation_recovery from=%s to=%s moved_days=%.2f",
                    config.tag,
                    previous_cursor_iso,
                    cursor_iso,
                    moved_days,
                )

            report.depth_reached = report.cursor_movements

            should_checkpoint = (
                resume
                and report.queued > 0
                and (report.queued - checkpoint_last_queued) >= max(1, checkpoint_every_records)
            )

            if should_checkpoint:
                async with checkpoint_lock:
                    fresh = _load_checkpoint(checkpoint_path)
                    fresh[config.tag] = {
                        "cursor_date": cursor_iso,
                        "stagnant_iterations": stagnant_iterations,
                        "no_new_iterations": no_new_iterations,
                        "completed": False,
                        "fetched": report.fetched,
                        "unique_fetched": report.unique_fetched,
                        "queued": report.queued,
                        "pre_queue_duplicates": report.pre_queue_duplicates,
                        "pre_db_existing_skips": report.pre_db_existing_skips,
                        "cursor_movements": report.cursor_movements,
                        "cursor_days_moved": report.cursor_days_moved,
                        "stagnation_breaks": report.stagnation_breaks,
                        "no_new_breaks": report.no_new_breaks,
                        "iterations_processed": report.iterations_processed,
                        "depth_reached": report.depth_reached,
                        "min_cursor_moves": report.min_cursor_moves,
                        "checkpoint_writes": report.checkpoint_writes + 1,
                    }
                    _save_checkpoint(checkpoint_path, fresh)
                checkpoint_last_queued = report.queued
                report.checkpoint_writes += 1

            if report.stop_reason:
                break

    report.partition_elapsed_seconds = max(0.001, time.perf_counter() - partition_started)
    if not report.stop_reason:
        report.stop_reason = "completed"

    if report.fetched > 0:
        report.duplicate_rate_pre_queue = (report.pre_queue_duplicates / report.fetched) * 100

    if resume:
        async with checkpoint_lock:
            final_state = _load_checkpoint(checkpoint_path)
            final_state[config.tag] = {
                "cursor_date": cursor_iso,
                "stagnant_iterations": stagnant_iterations,
                "no_new_iterations": no_new_iterations,
                "completed": True,
                "stop_reason": report.stop_reason,
                "fetched": report.fetched,
                "unique_fetched": report.unique_fetched,
                "queued": report.queued,
                "pre_queue_duplicates": report.pre_queue_duplicates,
                "pre_db_existing_skips": report.pre_db_existing_skips,
                "cursor_movements": report.cursor_movements,
                "cursor_days_moved": report.cursor_days_moved,
                "stagnation_breaks": report.stagnation_breaks,
                "no_new_breaks": report.no_new_breaks,
                "iterations_processed": report.iterations_processed,
                "depth_reached": report.depth_reached,
                "min_cursor_moves": report.min_cursor_moves,
                "checkpoint_writes": report.checkpoint_writes,
                "partition_elapsed_seconds": report.partition_elapsed_seconds,
            }
            _save_checkpoint(checkpoint_path, final_state)

    return report, partition_rows


async def run_ingestion(
    *,
    workers: int,
    start_page: int,
    max_pages: int,
    page_size: int,
    query: str,
    validate_thresholds: bool,
    run_full_scale: bool,
    parallel_partitions: int,
    resume: bool,
    auto_resume: bool,
    backfill: bool,
    checkpoint_every_records: int,
    checkpoint_file: str,
) -> Dict[str, Any]:
    started_at = time.perf_counter()

    file_store = FileStore(base_dir="data/rfp_raw")
    postgres_store = PostgresStore()
    await postgres_store.ensure_table()

    queue: asyncio.Queue[RfpRaw] = asyncio.Queue()
    metrics = WorkerMetrics()

    async with HttpClient(timeout_seconds=30.0) as http_client:
        scraper = SamGovScraper(http_client)

        pass_configs: List[QueryPassConfig]
        if run_full_scale:
            pass_configs = build_date_partitions(active_only=False, notice_type=None)
            if backfill:
                pass_configs = list(reversed(pass_configs))
        else:
            pass_configs = [QueryPassConfig(tag="single_query", query=query)]

        seen_ids: set[str] = set()
        seen_ids_lock = asyncio.Lock()
        checkpoint_lock = asyncio.Lock()
        semaphore = asyncio.Semaphore(max(1, parallel_partitions))
        checkpoint_path = Path(checkpoint_file)
        validation_mode = not validate_thresholds
        resume_enabled = (resume or auto_resume) and not validation_mode
        if validation_mode:
            logger.info(
                "ingestion.validation_mode checkpoint_ignored=true checkpoint_file=%s",
                str(checkpoint_path),
            )

        fetch_tasks = [
            asyncio.create_task(
                _fetch_partition(
                    scraper=scraper,
                    config=config,
                    page_size=page_size,
                    postgres_store=postgres_store,
                    seen_ids=seen_ids,
                    seen_ids_lock=seen_ids_lock,
                    checkpoint_path=checkpoint_path,
                    checkpoint_lock=checkpoint_lock,
                    resume=resume_enabled,
                    checkpoint_every_records=checkpoint_every_records,
                    semaphore=semaphore,
                )
            )
            for config in pass_configs
        ]
        partition_results = await asyncio.gather(*fetch_tasks)

        pass_reports: List[PassReport] = []
        for report, rows in partition_results:
            pass_reports.append(report)
            for row in rows:
                await queue.put(row)

        for _ in range(workers):
            await queue.put(
                RfpRaw(
                    opportunity_id="__STOP__",
                    title="STOP",
                    agency="STOP",
                    posted_date=None,
                    response_deadline=None,
                    source_url="stop://local",
                )
            )

        worker_tasks = []
        for idx in range(workers):
            worker = IngestionWorker(
                name=f"worker-{idx + 1}",
                file_store=file_store,
                postgres_store=postgres_store,
                http_client=http_client,
            )
            worker_tasks.append(asyncio.create_task(worker.run(queue, metrics)))

        await queue.join()
        await asyncio.gather(*worker_tasks)

    elapsed_seconds = max(0.001, time.perf_counter() - started_at)
    total_fetched = sum(p.fetched for p in pass_reports)
    total_unique_fetched = sum(p.unique_fetched for p in pass_reports)
    total_pre_db_existing_skips = sum(p.pre_db_existing_skips for p in pass_reports)
    total_cursor_movements = sum(p.cursor_movements for p in pass_reports)
    total_cursor_days_moved = sum(p.cursor_days_moved for p in pass_reports)
    total_stagnation_breaks = sum(p.stagnation_breaks for p in pass_reports)
    total_no_new_breaks = sum(p.no_new_breaks for p in pass_reports)
    total_pages_fetched = sum(p.pages_fetched for p in pass_reports)
    fetched_level_document_links = sum(p.records_with_document_links for p in pass_reports)
    total_records_with_document_links = max(fetched_level_document_links, metrics.records_with_document_links)
    total_deadline_null = sum(p.deadline_null_count for p in pass_reports)
    total_pre_queue_duplicates = sum(p.pre_queue_duplicates for p in pass_reports)
    total_db_duplicates = metrics.duplicates
    total_stored = metrics.stored
    total_failures = metrics.failures
    total_records_with_attachments = metrics.records_with_attachments
    total_attachments_attempted = metrics.attachments_attempted
    total_attachments_downloaded = metrics.attachments_downloaded
    attachment_download_rate = (
        (total_attachments_downloaded / total_attachments_attempted) * 100 if total_attachments_attempted > 0 else 0.0
    )
    deadline_null_rate = (total_deadline_null / total_fetched) * 100 if total_fetched > 0 else 0.0
    avg_records_per_page = total_fetched / total_pages_fetched if total_pages_fetched > 0 else 0.0
    document_link_extraction_rate = (
        (total_records_with_document_links / total_fetched) * 100 if total_fetched > 0 else 0.0
    )
    duplicate_rate_pre_queue = (total_pre_queue_duplicates / total_fetched) * 100 if total_fetched > 0 else 0.0
    duplicate_rate_db = (total_db_duplicates / total_fetched) * 100 if total_fetched > 0 else 0.0
    records_per_minute = total_stored / (elapsed_seconds / 60.0)
    records_per_second = total_stored / elapsed_seconds
    insert_rate = (total_stored / total_unique_fetched) * 100 if total_unique_fetched > 0 else 0.0
    cursor_speed_days_per_second = total_cursor_days_moved / elapsed_seconds

    report: Dict[str, Any] = {
        "total_fetched": total_fetched,
        "unique_fetched": total_unique_fetched,
        "total_stored": total_stored,
        "new_records_inserted": total_stored,
        "pre_queue_duplicates": total_pre_queue_duplicates,
        "pre_db_existing_skips": total_pre_db_existing_skips,
        "db_duplicates": total_db_duplicates,
        "failures": total_failures,
        "cursor_movements": total_cursor_movements,
        "cursor_days_moved": total_cursor_days_moved,
        "pages_fetched": total_pages_fetched,
        "avg_records_per_page": avg_records_per_page,
        "records_with_document_links": total_records_with_document_links,
        "document_link_extraction_rate": document_link_extraction_rate,
        "records_with_attachments": total_records_with_attachments,
        "attachments_attempted": total_attachments_attempted,
        "attachments_downloaded": total_attachments_downloaded,
        "attachment_download_rate": attachment_download_rate,
        "deadline_null_count": total_deadline_null,
        "deadline_null_rate": deadline_null_rate,
        "stagnation_breaks": total_stagnation_breaks,
        "no_new_breaks": total_no_new_breaks,
        "duplicate_rate_pre_queue": duplicate_rate_pre_queue,
        "duplicate_rate_db": duplicate_rate_db,
        "records_per_minute": records_per_minute,
        "records_per_second": records_per_second,
        "insert_rate": insert_rate,
        "cursor_speed_days_per_second": cursor_speed_days_per_second,
        "time_taken_seconds": elapsed_seconds,
        "partitions": [],
    }

    for pass_report in pass_reports:
        pass_worker_metrics = metrics.per_pass.get(pass_report.tag, {})
        pass_report.stored = pass_worker_metrics.get("stored", 0)
        pass_report.new_records_inserted = pass_report.stored
        pass_report.db_duplicates = pass_worker_metrics.get("duplicates", 0)
        if pass_report.fetched > 0:
            pass_report.duplicate_rate_pre_queue = (pass_report.pre_queue_duplicates / pass_report.fetched) * 100
            pass_report.duplicate_rate_db = (pass_report.db_duplicates / pass_report.fetched) * 100

        partition_payload = {
            "tag": pass_report.tag,
            "posted_from": pass_report.posted_from,
            "posted_to": pass_report.posted_to,
            "fetched": pass_report.fetched,
            "unique_fetched": pass_report.unique_fetched,
            "queued": pass_report.queued,
            "stored": pass_report.stored,
            "new_records_inserted": pass_report.new_records_inserted,
            "pre_queue_duplicates": pass_report.pre_queue_duplicates,
            "pre_db_existing_skips": pass_report.pre_db_existing_skips,
            "db_duplicates": pass_report.db_duplicates,
            "pages_fetched": pass_report.pages_fetched,
            "records_with_document_links": max(
                pass_report.records_with_document_links,
                pass_worker_metrics.get("records_with_document_links", 0),
            ),
            "deadline_null_count": pass_report.deadline_null_count,
            "cursor_movements": pass_report.cursor_movements,
            "cursor_days_moved": pass_report.cursor_days_moved,
            "cursor_speed_days_per_second": pass_report.cursor_days_moved / pass_report.partition_elapsed_seconds,
            "stagnation_breaks": pass_report.stagnation_breaks,
            "no_new_breaks": pass_report.no_new_breaks,
            "duplicate_rate_pre_queue": pass_report.duplicate_rate_pre_queue,
            "duplicate_rate_db": pass_report.duplicate_rate_db,
            "iterations_processed": pass_report.iterations_processed,
            "depth_reached": pass_report.depth_reached,
            "min_cursor_moves": pass_report.min_cursor_moves,
            "checkpoint_writes": pass_report.checkpoint_writes,
            "partition_elapsed_seconds": pass_report.partition_elapsed_seconds,
            "stop_reason": pass_report.stop_reason,
        }
        report["partitions"].append(partition_payload)
        logger.info("ingestion.pass_report %s", json.dumps(partition_payload, sort_keys=True))

    logger.info("ingestion.final_report %s", json.dumps(report, sort_keys=True))
    logger.info(
        "ingestion.deadline_null_rate percent=%.2f null_count=%s total_fetched=%s",
        deadline_null_rate,
        total_deadline_null,
        total_fetched,
    )

    if validate_thresholds:
        if total_fetched == 0:
            raise RuntimeError("Validation failed: total_fetched is 0")
        if duplicate_rate_pre_queue >= 3:
            raise RuntimeError(
                f"Validation failed: pre-queue duplicates percentage too high ({duplicate_rate_pre_queue:.2f}%)"
            )
        failure_rate = (total_failures / total_fetched) * 100
        if failure_rate >= 2:
            raise RuntimeError(f"Validation failed: failures percentage too high ({failure_rate:.2f}%)")
        if run_full_scale and total_stored < 5000:
            raise RuntimeError("Validation failed: total_stored must be >= 5000 for full-scale run")
        if not run_full_scale and total_stored <= 1000:
            raise RuntimeError("Validation failed: total_stored must be > 1000 for initial run")

    return report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Phase 1 ingestion orchestrator")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--start-page", type=int, default=1)
    parser.add_argument("--max-pages", type=int, default=20)
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--query", type=str, default="*")
    parser.add_argument("--full-scale", action="store_true")
    parser.add_argument("--parallel-partitions", type=int, default=8)
    parser.add_argument("--backfill", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--auto-resume", action="store_true")
    parser.add_argument("--checkpoint-every-records", type=int, default=1000)
    parser.add_argument("--checkpoint-file", type=str, default="data/rfp_raw/checkpoints/ingestion_checkpoint.json")
    parser.add_argument("--skip-threshold-validation", action="store_true")
    return parser


async def _main_async() -> None:
    _configure_logging()
    args = _build_parser().parse_args()
    report = await run_ingestion(
        workers=args.workers,
        start_page=args.start_page,
        max_pages=args.max_pages,
        page_size=args.page_size,
        query=args.query,
        validate_thresholds=not args.skip_threshold_validation,
        run_full_scale=args.full_scale,
        parallel_partitions=args.parallel_partitions,
        resume=args.resume,
        auto_resume=args.auto_resume,
        backfill=args.backfill,
        checkpoint_every_records=args.checkpoint_every_records,
        checkpoint_file=args.checkpoint_file,
    )
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(_main_async())
