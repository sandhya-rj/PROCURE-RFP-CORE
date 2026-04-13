# Large File Audit

Generated: 2026-04-13
Thresholds requested: files >100MB and >1GB.

## 1) Largest Files (Top Findings)

| Size | File |
|---:|---|
| 216.5 MB | .venv/lib/python3.11/site-packages/torch/lib/libtorch_cpu.dylib |
| 114.9 MB | frontend/node_modules/@next/swc-darwin-arm64/next-swc.darwin-arm64.node |
| 94.4 MB | .venv/lib/python3.11/site-packages/playwright/driver/node |
| 37.6 MB | .venv/lib/python3.11/site-packages/grpc/_cython/cygrpc.cpython-311-darwin.so |
| 34.6 MB | .venv/lib/python3.11/site-packages/onnxruntime/capi/onnxruntime_pybind11_state.so |
| 33.7 MB | .venv/lib/python3.11/site-packages/cv2/cv2.abi3.so |
| 29.2 MB | .venv/lib/python3.11/site-packages/torch/lib/libtorch_python.dylib |
| 27.7 MB | .venv/lib/python3.11/site-packages/onnxruntime/capi/libonnxruntime.1.24.4.dylib |
| 27.2 MB | data/rfp_api/593e3ebca6f24d60a57498daef809067/attachment.zip |
| 26.2 MB | data/rfp_parsed/593e3ebca6f24d60a57498daef809067/raw_files/W912QR-60158703_NRP01-0000.pdf |
| 23.2 MB | data/rfp_api/c5ff1bc6c09c49959f1975e70896bba3/attachment.zip |
| 17.9 MB | vector_db/metadata.json |

Notes:
- The two largest files are dependency binaries, not business data.
- Largest project data files are attachment zips/PDFs and vector metadata.

## 2) Threshold Report

### Files >100MB

1. .venv/lib/python3.11/site-packages/torch/lib/libtorch_cpu.dylib (216.5 MB)
2. frontend/node_modules/@next/swc-darwin-arm64/next-swc.darwin-arm64.node (114.9 MB)

### Files >1GB

- None found.

## 3) Largest Folders

| Size | Folder |
|---:|---|
| 1.9G | .venv |
| 1.8G | data |
| 1.6G | data/rfp_raw |
| 500M | browser_data |
| 367M | frontend/node_modules |
| 134M | data/rfp_parsed |
| 113M | data/rfp_api |
| 59M | EXECUTION_PROOF |
| 58M | PRODUCTION_PROOF |
| 26M | PRODUCTION_PROOF_FINAL |
| 19M | vector_db |
| 9.8M | frontend/.next |
| 5.7M | logs |
| 1.0M | GAP_AUDIT_PROOF |

## 4) Storage Risk Interpretation

1. Dominant footprint is environment/dependency and regenerated data
- .venv + node_modules together exceed business artifacts.

2. Dominant business data footprint
- data/rfp_raw is the primary long-term storage driver.

3. Browser and proof artifacts are substantial but optional
- browser_data and proof folders are non-critical for baseline runtime.

## 5) Immediate Space Reduction Opportunities

1. Exclude and rebuild .venv and frontend/node_modules on destination.
2. Exclude frontend/.next build cache.
3. Archive or exclude proof folders when portability is the target.
4. Prune browser_data cache/state if browser session continuity is not required.
