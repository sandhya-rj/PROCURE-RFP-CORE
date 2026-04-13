#!/usr/bin/env python3
"""Runtime dependency health checks for local development setup."""

from __future__ import annotations

import os
import sys
import traceback
from dataclasses import dataclass
import json
import time
from pathlib import Path
import importlib
from typing import Callable, List, Tuple
from urllib.error import URLError
from urllib.request import Request, urlopen

@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str


def _load_environment() -> None:
    root = Path(__file__).resolve().parents[1]
    env_paths = [root / ".env", root / "backend" / ".env"]

    try:
        dotenv = importlib.import_module("dotenv")
        load_dotenv = getattr(dotenv, "load_dotenv")
    except Exception:
        return

    for env_path in env_paths:
        if env_path.exists():
            load_dotenv(env_path, override=False)


def _http_get(url: str, timeout: float = 5.0) -> Tuple[int, str]:
    req = Request(url, method="GET")
    with urlopen(req, timeout=timeout) as resp:  # nosec B310 - local health checks only
        body = resp.read(4096).decode("utf-8", errors="replace")
        return resp.status, body


def check_python_runtime() -> CheckResult:
    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if (sys.version_info.major, sys.version_info.minor) != (3, 11):
        return CheckResult("Python Runtime", False, f"Expected 3.11.x but running {version}")
    return CheckResult("Python Runtime", True, f"Running Python {version}")


def check_core_imports() -> CheckResult:
    required = [
        "fastapi",
        "uvicorn",
        "chromadb",
        "langchain_community",
        "sqlalchemy",
        "asyncpg",
    ]
    missing: List[str] = []
    for module_name in required:
        try:
            importlib.import_module(module_name)
        except Exception:
            missing.append(module_name)

    if missing:
        return CheckResult("Core Python Imports", False, f"Missing/failed imports: {', '.join(missing)}")
    return CheckResult("Core Python Imports", True, "All required backend imports resolved")


def check_postgres() -> CheckResult:
    try:
        psycopg2 = importlib.import_module("psycopg2")
    except Exception as exc:
        return CheckResult("PostgreSQL", False, f"psycopg2 import failed: {exc}")

    host = os.getenv("POSTGRES_HOST", "localhost")
    port = int(os.getenv("POSTGRES_PORT", "5432"))
    db = os.getenv("POSTGRES_DB", "procurement_db")
    user = os.getenv("POSTGRES_USER", "procurement_user")
    password = os.getenv("POSTGRES_PASSWORD", "procurement_pass")

    last_error = "unknown error"
    for attempt in range(1, 6):
        try:
            conn = psycopg2.connect(
                host=host,
                port=port,
                dbname=db,
                user=user,
                password=password,
                connect_timeout=5,
            )
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                    cur.fetchone()
            finally:
                conn.close()
            return CheckResult("PostgreSQL", True, f"Connected to {host}:{port}/{db}")
        except Exception as exc:
            last_error = str(exc)
            if attempt < 5:
                time.sleep(2)

    return CheckResult("PostgreSQL", False, f"Connection failed: {last_error}")


def check_redis() -> CheckResult:
    try:
        redis = importlib.import_module("redis")
    except Exception as exc:
        return CheckResult("Redis", False, f"redis import failed: {exc}")

    host = os.getenv("REDIS_HOST", "localhost")
    port = int(os.getenv("REDIS_PORT", "6379"))
    db = int(os.getenv("REDIS_DB", "0"))

    try:
        client = redis.Redis(host=host, port=port, db=db, socket_connect_timeout=5)
        if client.ping():
            return CheckResult("Redis", True, f"Ping OK at {host}:{port}/{db}")
        return CheckResult("Redis", False, "Ping returned false")
    except Exception as exc:
        return CheckResult("Redis", False, f"Connection failed: {exc}")


def check_elasticsearch() -> CheckResult:
    host = os.getenv("ES_HOST", "localhost")
    port = int(os.getenv("ES_PORT", "9200"))
    url = f"http://{host}:{port}"

    try:
        status, body = _http_get(url)
        if status == 200:
            return CheckResult("Elasticsearch", True, f"HTTP {status} from {url}")
        return CheckResult("Elasticsearch", False, f"Unexpected HTTP {status}: {body[:200]}")
    except URLError as exc:
        return CheckResult("Elasticsearch", False, f"Request failed: {exc}")
    except Exception as exc:
        return CheckResult("Elasticsearch", False, f"Request failed: {exc}")


def check_ollama() -> CheckResult:
    base = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "mistral")

    try:
        status, body = _http_get(f"{base}/api/tags")
        if status != 200:
            return CheckResult("Ollama", False, f"Unexpected HTTP {status} for /api/tags")

        if model not in body:
            return CheckResult(
                "Ollama",
                False,
                f"Model '{model}' not loaded. Run: ollama pull {model}",
            )

        last_error = "generation request failed"
        payload = {}
        gen_status = 0
        for attempt in range(1, 4):
            try:
                gen_req = Request(
                    f"{base}/api/generate",
                    method="POST",
                    data=json.dumps({"model": model, "prompt": "ping", "stream": False}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                # First token can be slow while model loads into memory.
                with urlopen(gen_req, timeout=120) as resp:  # nosec B310 - local health checks only
                    gen_status = resp.status
                    payload = json.loads(resp.read(16384).decode("utf-8", errors="replace"))
                break
            except Exception as exc:
                last_error = str(exc)
                if attempt < 3:
                    time.sleep(3)

        response_text = str(payload.get("response", "")).strip()
        if gen_status != 200 or not response_text:
            return CheckResult("Ollama", False, f"Model loaded but generation failed: {last_error}")

        return CheckResult("Ollama", True, f"Ollama reachable at {base}, model '{model}' loaded, generation OK")
    except URLError as exc:
        return CheckResult("Ollama", False, f"Request failed: {exc}")
    except Exception as exc:
        return CheckResult("Ollama", False, f"Request failed: {exc}")


def run_checks() -> List[CheckResult]:
    checks: List[Callable[[], CheckResult]] = [
        check_python_runtime,
        check_core_imports,
        check_postgres,
        check_redis,
        check_elasticsearch,
        check_ollama,
    ]
    return [check() for check in checks]


def main() -> int:
    _load_environment()
    results = run_checks()

    print("\n=== Runtime Health Check ===")
    for result in results:
        prefix = "PASS" if result.passed else "FAIL"
        print(f"[{prefix}] {result.name}: {result.detail}")

    failed = [r for r in results if not r.passed]
    if failed:
        print("\nOne or more checks failed. Resolve issues above and re-run setup/health checks.")
        return 1

    print("\nAll dependency checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
