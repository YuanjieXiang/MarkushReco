# CHANGELOG

This document tracks **engineering changes shared across development environments (Windows dev / Linux server)**: runtime dependencies, runtime behaviors, security fixes, and known issues. Algorithmic and scientific changes are tracked via git commit history.

---

## 2026-10-15 — Linux Runtime Fixes / ONNX GPU Acceleration / Annotator Auth Hardening

Branch: `linux/env-onnx-gpu-src` (based on `a3f83d6`). Commit topics:

| Topic | Description |
|---|---|
| `chore(env)` | Pin Linux runtime dependencies and include torchtext compatibility shim |
| `feat(onnx)` | Enable ONNX Runtime CUDA GPU acceleration |
| `fix(annotator)` | Fix operator auth bypass via forged `X-Forwarded-For` |
| `docs` | Add root-level CHANGELOG |
| `refactor(env)` | Automatic on-demand injection of torchtext shim |

> **Cross-Platform Principle**: Windows development machine passes 100% of tests. All changes require zero manual environment setup on Windows (no re-installation needed).

### 1. Security Fixes

`tools/pipeline_annotator/backend/auth.py::extract_client_ip()` previously unconditionally trusted `X-Forwarded-For`. When deployed with `--host 0.0.0.0`, clients could forge headers:
- Forging `X-Forwarded-For: 127.0.0.1` granted unauthenticated operator write permissions;
- Forged headers bypassed `ANNOTATOR_ALLOWED_SUBNETS` IP whitelisting.

Fix: Defaults strictly to TCP peer address (`request.client.host`). Trusted reverse-proxy forwarding is only enabled when `ANNOTATOR_TRUST_PROXY=1` is explicitly set.

### 2. ONNX Runtime CUDA Acceleration

Added `markushreco/core/utils/onnx_gpu.py` before ORT session instantiation:
1. Preloads CUDA/cuDNN libraries from `site-packages/nvidia/*/lib` with `RTLD_GLOBAL`;
2. Injects CUDA-prioritized `ort_providers` into MinerU and sets `MINERU_TABLE_DEVICE=cuda`.

Benchmark (RTX 3090 / Driver 560 / CUDA 12.6):

| Model | CPU | CUDA | Speedup |
|---|---|---|---|
| PP-DocLayoutV2 Layout (800x800) | 431.8 ms | 18.3 ms | 23.6x |
| PP-FormulaNet_plus-M Formula (384x384) | 23,084 ms | 1,848 ms | 12.5x |
| PP-OCRv6-tiny Text Det (640x640) | 31.5 ms | 2.6 ms | 12.1x |
| PP-OCRv6-small Text Rec (48x640) | 9.1 ms | 2.0 ms | 4.3x |
| MinerU Single-Page End-to-End | 5.19 s/page | **1.91 s/page** | 2.7x |

### 3. Dependencies and Runtime (Linux)

- `rdkit==2024.3.5`: Frozen to match regression benchmark formatting;
- `OpenNMT-py==2.2.0`: Fixed to prevent 3.x breaking changes;
- `onnxruntime-gpu>=1.20.1`: Provides `CUDAExecutionProvider`;
- Torchtext shim: `external/onmt_torchtext_shim/` injected on-demand when torchtext is missing.

### 4. Workbench Guest Indication & Operator Lease

- Added guest banner notifying unauthenticated users of read-only mode with login trigger;
- Single-operator lease enforcement: Active operator leases cannot be superseded until idle timeout (480s / 8 min);
- User activity tracking (`frontend/js/modules/auth_lease.js`): Real user input required to renew active leases.
