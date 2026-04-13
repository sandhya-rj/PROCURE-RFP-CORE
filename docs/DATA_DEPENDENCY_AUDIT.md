# Data Dependency Audit

Generated: 2026-04-13
Scope: complete storage and data dependency audit for runtime, ingestion, retrieval, and portability.

## 1) Active Runtime Data Dependency Map

### A. Primary runtime data sources

1. Postgres opportunities table (semantic retrieval source)
- Evidence: backend/services/discovery_service.py builds retrieval vectors from RFPOpportunity rows (source=sam.gov) and keeps an in-memory vector cache.
- Criticality: Critical
- Regenerable: Yes (from re-ingestion), but not instant
- Transfer priority: P0

2. Chroma persistent collection (semantic chunk store)
- Evidence: backend/agents/vector_store.py initializes chromadb HttpClient using CHROMA_HOST/CHROMA_PORT and uses collection rfp_chunks.
- Criticality: High for chunk-level semantic search paths
- Regenerable: Yes (re-embed/re-index)
- Transfer priority: P1

3. Download directory for crawler/documents
- Evidence: backend/core/config.py DOWNLOAD_DIR default /app/data/rfp_documents; backend/services/crawler_service.py and backend/services/document_service.py use settings.DOWNLOAD_DIR.
- Criticality: Medium to High (crawler/doc processing flows)
- Regenerable: Usually yes (re-download), dependent on upstream availability
- Transfer priority: P1

4. Local pipeline output root from RFP_DATA_PATH
- Evidence: config.py sets RFP_DATA_PATH to absolute host path; backend/api/routes/pipeline_control_routes.py uses it for status/search over locally extracted notices.
- Criticality: Medium (local pipeline endpoints/scripts)
- Regenerable: Yes
- Transfer priority: P1 when local pipeline endpoints are required

5. Local FAISS artifacts (scripted ranking/retrieval pipelines)
- Evidence: scripts/phase12_embedding_pipeline.py writes vector_db/index.faiss and vector_db/metadata.json; scripts/phase13_ranking_engine.py reads both.
- Criticality: High for script-based ranking flows
- Regenerable: Yes (phase12 rebuild)
- Transfer priority: P1 (or P2 if these scripts are not used in production)

### B. Folder-by-folder classification

| Folder | Size | Referenced by code | Runtime criticality | Regenerable | Transfer priority |
|---|---:|---|---|---|---|
| data/rfp_raw | 1.6G | backend ingestion and phase13 date metadata fallback | Medium-High | Yes | P1 |
| data/rfp_parsed | 134M | phase12 embedding pipeline input | High for local embedding pipeline | Yes | P1 |
| data/rfp_api | 113M | local ingestion artifacts, attachment zips | Medium | Yes | P2 |
| data/rfp_documents | 28K | DOWNLOAD_DIR target in app/docker env | Medium | Yes | P1 |
| data/rfp_memory | 412K | weak direct runtime references found | Low | Yes | P3 |
| data/rfp_solutions | 104K | minimal direct runtime dependency | Low | Yes | P3 |
| data/rfp_browser | 3.7M | browser automation by ingestion/worker scripts | Medium (automation workflows only) | Yes | P2 |
| vector_db | 19M | phase12/13 and local retrieval scripts | High for local vector scripts | Yes | P1 |
| browser_data | 500M | playwright persistent profile paths in workers/scripts | Medium (browser-state dependent flows) | Yes | P2 |
| logs | 5.7M | operational logs | Low | Yes | P3 |
| EXECUTION_PROOF | 59M | proof artifacts, no runtime dependency | None (for app runtime) | Yes | P3 |
| PRODUCTION_PROOF | 58M | proof artifacts, no runtime dependency | None (for app runtime) | Yes | P3 |
| PRODUCTION_PROOF_FINAL | 26M | proof artifacts, no runtime dependency | None (for app runtime) | Yes | P3 |
| GAP_AUDIT_PROOF | 1.0M | proof artifacts, no runtime dependency | None (for app runtime) | Yes | P3 |

## 2) Active Knowledge Base Root and Mandatory Search Files

### Active knowledge bases in this repository

1. Database-backed opportunity corpus
- Used directly by backend retrieval in discovery_service.

2. ChromaDB persistent chunk collection
- Used via backend/agents/vector_store.py.

3. Local FAISS-based vector artifacts (script stack)
- Primary files for phase12/phase13 stack:
  - vector_db/index.faiss
  - vector_db/metadata.json

4. Legacy/alternate local vector path from config.py
- config.py currently sets VECTOR_DB_PATH = data/vector_store.
- backend/agents/rag_retriever.py expects index.faiss + metadata.pkl under ROOT/VECTOR_DB_PATH.
- scripts/phase12/phase13 currently use vector_db with metadata.json.
- This is a portability and consistency risk, but both are regenerable.

## 3) Dead/Low-Value Data Candidates

Safe to delete or exclude from migration by default (unless you need historical audit evidence):

1. Proof trees
- EXECUTION_PROOF, PRODUCTION_PROOF, PRODUCTION_PROOF_FINAL, GAP_AUDIT_PROOF
- Rationale: no application runtime dependency; reproducible evidence output.

2. Browser caches and session debris
- browser_data sub-caches (for example Code Cache, shader/cache artifacts)
- Rationale: runtime can recreate browser profile/state.

3. Logs and pid files
- logs/*, backend.pid, frontend.pid, worker.pid
- Rationale: operational byproducts only.

4. Build/dependency caches (environment-specific)
- frontend/.next, frontend/node_modules, .venv
- Rationale: reinstall/rebuild on destination system.

## 4) Minimum Portable Dataset To Run

### Strict minimum (backend + retrieval service viable)

1. Application source and config files
2. Database dump/restore (Postgres) OR re-ingestion plan
3. Chroma persistent volume OR re-embedding/re-index pipeline
4. data/rfp_documents if document-serving/download continuity is required

### Minimum for local script-based ranking stack

1. vector_db/index.faiss
2. vector_db/metadata.json
3. data/rfp_raw (if phase13 recency/date metadata paths are expected)
4. data/rfp_parsed (if phase12 rebuild must run without re-parsing)

## 5) Optional Large Artifacts

- data/rfp_raw (largest dataset, 1.6G)
- browser_data (500M)
- proof folders (about 144M combined)

## 6) Safe Exclude List for Transfer Packages

- .venv/
- frontend/node_modules/
- frontend/.next/
- logs/
- EXECUTION_PROOF/
- PRODUCTION_PROOF/
- PRODUCTION_PROOF_FINAL/
- GAP_AUDIT_PROOF/
- browser_data/ (if you do not require preserved browser sessions)
