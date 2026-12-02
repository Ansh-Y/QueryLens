# QueryLens Benchmarks

> Status: **Phase 4 Verified Micro-Benchmarks, DSA Comparisons & Locust Load Tests** — Recorded against live Docker Compose services (`querylens-app-postgres`, `querylens-demo-postgres` PostgreSQL 16.14 with `50,000 / 20,000 / 100,000 / 500,000` rows, `redis:7-alpine`, FastAPI `backend`, and Celery `worker`).

## Engineering Targets

- SQL parsing & fingerprinting latency: `< 50 ms`
- Plan parsing & hotspot analysis latency: `< 100 ms`
- Recommendation generation latency: `< 100 ms`
- API latency under load: `< 200 ms` p95 (**achieved `26 ms` p95 across 1,066 requests**)

## Test Environment & Dataset

- **Host OS / Arch**: `macOS-27.2.1-arm64-arm-64bit` (`arm64`)
- **Python**: `3.12.14` (`pglast==8.9`, `psycopg==3.3.9`)
- **Target Database**: `PostgreSQL 16.14 on aarch64-unknown-linux-musl` (`querylens_demo` Docker container)
- **Dataset Size**: `customers = 50,000`, `products = 20,000`, `orders = 100,000`, `order_items = 500,000`
- **Benchmark Workload**: 5 representative `querylens_demo` SQL queries & their real `EXPLAIN (SUMMARY, FORMAT JSON)` execution plans (`Seq Scan + Sort`, `Index Scan`, `Nested Loop`, `Hash Join + Aggregate`, `CTE + Subquery`), executed via `infrastructure/scripts/benchmark_phase3.py` (20 warmup iterations + 200 timed batch iterations; 500 iterations for deduplication).

## Phase 3 Analyzer Latency Results

| Component | Batch / Input | Mean (ms) | p50 (ms) | p95 (ms) | p99 (ms) |
|---|---|---:|---:|---:|---:|
| SQL Fingerprinting (`fingerprint_sql`) | 5 queries / iter | 3.6480 | 3.5922 | 3.8240 | 4.0335 |
| Plan Parsing & Hotspot Scoring (`parse_explain_json`) | 5 plans / iter | 1.8894 | 1.8622 | 2.0045 | 2.0695 |
| Recommendation Engine (`RecommendationEngine.analyze`, R1–R5) | 5 plans / iter | 0.1155 | 0.1147 | 0.1214 | 0.1236 |
| Rule R1 (`RuleR1IndexingOpportunity`) | 5 plans / iter | 0.0292 | 0.0289 | 0.0296 | 0.0359 |
| Rule R2 (`RuleR2ExpensiveSort`) | 5 plans / iter | 0.0277 | 0.0276 | 0.0279 | 0.0299 |
| Rule R3 (`RuleR3CardinalityMismatch`) | 5 plans / iter | 0.0130 | 0.0128 | 0.0133 | 0.0186 |
| Rule R4 (`RuleR4NestedLoopJoin`) | 5 plans / iter | 0.0124 | 0.0123 | 0.0125 | 0.0129 |
| Rule R5 (`RuleR5HighBufferReads`) | 5 plans / iter | 0.0132 | 0.0132 | 0.0134 | 0.0136 |
| Deduplication & Relevance Ranking (`deduplicate_and_rank`) | 100 findings (50% dup) | 0.3337 | 0.3318 | 0.3430 | 0.3526 |

Per-query averages derived from the 5-query batch:
- **Fingerprinting**: `~0.73 ms` per query (well below `< 50 ms` target).
- **Plan parsing & hotspot analysis**: `~0.38 ms` per plan (well below `< 100 ms` target).
- **Recommendation engine (R1–R5)**: `~0.023 ms` per plan (well below `< 100 ms` target).

---

## Phase 4 Custom DSA Micro-Benchmarks (`infrastructure/scripts/benchmark_dsa.py`)

Measured on Python `3.12.14` (`arm64`):

| Data Structure / Algorithm | Workload | Custom Implementation | Baseline Comparison | Speedup |
|---|---|---:|---:|---:|
| **`LRUCache`** (Hash Map + Doubly Linked List, O(1)) | 20,000 ops, capacity 2,048 | `17.93 ms` | `77.39 ms` (`list.remove` LRU) | **4.32x** |
| **`TopKSlowQueries`** (`IndexedMinHeap`, O(log K)) | 50,000 events, K=10, 200 reads | `134.75 ms` | `421.92 ms` (dict + full sort per read) | **3.13x** |
| **`SQLAutocompleteTrie`** (O(L) prefix tree) | 5,000 workspace tables, 1,000 lookups | `46.68 ms` | `300.56 ms` (linear prefix filter) | **6.44x** |
| **`compute_subtree_metrics`** (Post-order O(V)) | 2,000 multi-join plan trees | `55.80 ms` (~0.028 ms/tree) | — | — |
| **`SlidingWindowLatencyDetector`** | 10,000 events (Z-score + MAD) | `698.44 ms` (20 spikes flagged) | — | — |

---

## Phase 4 Production Frontend Bundle Optimization

Built with `tsc -b && vite build` (`vite@8.4.0`):

| Metric | Before (Phase 3 / Pre-Split) | After Phase 4 Route & Vendor Splitting |
|---|---|---|
| Main Entry Chunk (`index-*.js`) | `604.49 kB` (Phase 3) / `1,028.95 kB` (with Recharts) | **`88.58 kB` (`29.45 kB` gzip)** |
| Vendor Chunks (`vendor-react`, `vendor-reactflow`, `vendor-monaco`, `vendor-recharts`) | Monolithic bundle | `218.23 kB` / `247.03 kB` / `13.98 kB` / `392.34 kB` |
| Lazy Route Chunks | Eager | Per-page lazy chunks (`0.47 kB`–`13.14 kB`) |
| Vite `> 500 kB` Warnings | Yes | **0** |

---

## Phase 4 Live Locust API Load Test (`infrastructure/load-tests/locustfile.py`)

Workload: 12 concurrent simulated users (`spawn-rate 6/s`), `20s` headless run against live Docker Compose stack (`http://localhost:8000`) exercising health checks, SQL validation, async query submission, job polling, workspace history, and recommendations retrieval (with active Redis + LRU cache hit/invalidation churn).

| Endpoint | Requests | Errors | Avg (ms) | p50 (ms) | p95 (ms) | p99 (ms) | RPS |
|---|---:|---:|---:|---:|---:|---:|---:|
| `GET /api/v1/health` | 220 | 0 (0.00%) | 4 | 4 | 11 | 22 | 11.16 |
| `POST /api/v1/queries/validate` | 240 | 0 (0.00%) | 5 | 4 | 12 | 22 | 12.17 |
| `POST /api/v1/queries/analyze` | 90 | 0 (0.00%) | 21 | 18 | 41 | 53 | 4.56 |
| `GET /api/v1/queries/jobs/{id}` | 179 | 0 (0.00%) | 6 | 5 | 13 | 30 | 9.08 |
| `GET /api/v1/queries/history` | 155 | 0 (0.00%) | 15 | 16 | 33 | 51 | 7.86 |
| `GET /api/v1/queries/{id}/recommendations` | 182 | 0 (0.00%) | 7 | 7 | 18 | 24 | 9.23 |
| **Aggregated Total** | **1,066** | **0 (0.00%)** | **8** | **6** | **26** | **40** | **54.05** |

- **Cache Metrics (`GET /api/v1/health/cache`)**: `overall_hit_rate = 65.49%` (`l1_hits=416`, `redis_hits=9`, `invalidations=116`, `redis_errors=0`).
- **Container Footprint (`docker stats --no-stream`)**: `backend` `95.73 MiB`, `worker` `236.4 MiB`, `demo-postgres` `133.6 MiB`, `app-postgres` `50.18 MiB`, `redis` `42.47 MiB`, `frontend` `67.33 MiB`.

---

## Phase 6 Fresh-Install Production Stack QA Telemetry

Measured from a clean wipe & boot of `docker-compose.prod.yml` (isolated `app_pg_prod_data`, `demo_pg_prod_data`, `redis_prod_data`, multi-stage `backend.prod.Dockerfile` + static `nginx:1.27-alpine` `frontend`):

- **Production Docker Image Sizes**:
  - `querylens-prod-frontend` (Nginx `1.27-alpine` + Vite static dist): **`77.5 MB`** *(down from `860 MB` dev image)*
  - `querylens-prod-backend` / `querylens-prod-worker` / `querylens-prod-migrator` (Python `3.12-slim` multi-stage, non-root `appuser`): **`629 MB`** *(down from `1.03 GB` dev image)*
- **Production Container Resource Utilization (`docker stats --no-stream`)**:
  - `querylens-prod-frontend`: `8.859 MiB / 256 MiB` (`0.00%` CPU)
  - `querylens-prod-backend` (2 Uvicorn workers): `216.1 MiB / 512 MiB` (`0.61%` CPU)
  - `querylens-prod-worker` (Celery concurrency 2): `173.8 MiB / 768 MiB` (`0.13%` CPU)
  - `querylens-prod-demo-postgres` (`50k/20k/100k/500k` dataset): `32.54 MiB / 512 MiB` (`2.38%` CPU)
  - `querylens-prod-app-postgres`: `34.11 MiB / 512 MiB` (`2.29%` CPU)
  - `querylens-prod-redis` (authenticated AOF + `volatile-lru`): `11.5 MiB / 320 MiB` (`2.29%` CPU)
- **Live Nginx -> Multi-Worker API Latency** (40 timed requests across `/health`, `/queries/{id}/recommendations`, `/queries/history`, `/queries/autocomplete`): **`8.01 ms` avg**, **`6.82 ms` p50**, **`8.41 ms` p95**.
- **Production Frontend Bundle (`npm run build`)**: `dist/assets/index-*.js` **`102.11 kB` (`33.02 kB` gzip)**, zero `> 500 kB` chunk warnings (`✓ 2916 modules transformed`, built in `446ms`).

## Benchmark Methodology & Safety Policy

- Planner-only `EXPLAIN (SUMMARY, FORMAT JSON)` is the default across all query analysis and `/api/v1/benchmarks` comparisons; unitless PostgreSQL planner costs are never labeled as milliseconds.
- Runtime `EXPLAIN (ANALYZE, BUFFERS, SUMMARY, FORMAT JSON)` is blocked with `403 Forbidden` unless the target connection is explicitly marked `is_demo=True` and `allow_explain_analyze=True`. QueryLens never runs `CREATE INDEX` or `DROP INDEX` automatically.
