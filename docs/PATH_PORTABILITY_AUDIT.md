# Path Portability Audit

Generated: 2026-04-13
Goal: identify machine-specific and environment-sensitive path dependencies that can break migration.

## 1) Machine-Specific Path Findings

### Critical hardcoded absolute path

1. config.py
- RFP_DATA_PATH = /Users/sandhyarj777/Desktop/RFP_DATA
- Risk: hard fail on any machine that does not have the same username/path layout.
- Severity: Critical

### Build artifact absolute path leakage (generated files)

1. frontend/.next and frontend/tsconfig.tsbuildinfo embed local absolute source paths.
- Risk: low runtime impact; high noise for reproducibility and clean packaging.
- Severity: Low
- Action: treat as generated artifacts; exclude from transfers.

## 2) Environment-Driven Portable Paths (Good Pattern)

1. DOWNLOAD_DIR is environment-driven
- backend/core/config.py default /app/data/rfp_documents and env overrides via .env/docker-compose.
- docker-compose mounts rfp_documents volume to /app/data/rfp_documents.

2. Chroma host/port is environment-driven
- CHROMA_HOST and CHROMA_PORT defined in config/env/compose and consumed by backend/agents/vector_store.py.

## 3) Mixed Path Strategy Risks

1. Vector store root mismatch
- config.py uses VECTOR_DB_PATH = data/vector_store.
- phase12/phase13 scripts use vector_db/index.faiss and vector_db/metadata.json.
- rag_retriever expects metadata.pkl under ROOT/VECTOR_DB_PATH.
- Risk: deployment confusion, missing-file failures, inconsistent portability bundle contents.
- Severity: High

2. Browser profile state path dependence
- Workers/scripts use ./browser_data and ./browser_data/proof_runner/sam_session.
- Risk: brittle if expected state/profile is absent.
- Severity: Medium

## 4) Required Refactors Before Cross-Machine Portability

1. Replace absolute RFP_DATA_PATH with environment variable
- Introduce RFP_DATA_PATH env var in .env/.env.template/.env.example.
- Default to relative repository path (for example ./data/rfp_raw or ./data/rfp_pipeline depending on intent).

2. Unify vector artifact root
- Pick one canonical root (recommended: vector_db).
- Align config.py, rag_retriever, phase12/phase13, validation scripts to one metadata format.

3. Make browser_data optional/configurable
- Add BROWSER_DATA_DIR env var with safe default.
- Do not require persisted profile for standard ingestion unless explicitly enabled.

4. Keep generated folders out of portability contracts
- Exclude .next, tsbuildinfo, virtual environments, node_modules, logs, and proof artifacts.

## 5) Portability Readiness Verdict

Current status: Partially portable.

Blocking portability issue:
- hardcoded absolute RFP_DATA_PATH in config.py.

Non-blocking but high-impact cleanup:
- vector path/metadata convention mismatch across scripts vs retriever.

## 6) Migration Bundle Guidance

### Must include

1. Source code and environment files
2. Database export or reproducible ingestion path
3. Chroma persistent data or re-index workflow
4. Chosen canonical vector artifacts (if script stack is required)

### Should include (workflow-dependent)

1. data/rfp_raw
2. data/rfp_parsed
3. data/rfp_documents

### Safe to exclude

1. .venv
2. frontend/node_modules
3. frontend/.next
4. logs
5. proof folders
6. browser_data (unless preserving browser session state is a hard requirement)
