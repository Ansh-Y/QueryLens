# QueryLens Benchmarks

> Status: **Phase 3 Verified Micro-Benchmarks** — Recorded against real PostgreSQL 16.14 plans generated from the `50,000 / 20,000 / 100,000 / 500,000` `querylens_demo` dataset. Full end-to-end API load testing (k6 / Locust) and before/after index benchmarks remain scheduled for Phase 4.

## Engineering Targets

- SQL parsing & fingerprinting latency: `< 50 ms`
- Plan parsing & hotspot analysis latency: `< 100 ms`
- Recommendation generation latency: `< 100 ms`
- API overhead (excluding target DB execution): `< 200 ms` p95 *(measured in Phase 4)*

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
