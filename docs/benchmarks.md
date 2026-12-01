# QueryLens Benchmarks

> Status: **Phase 1 Foundation** — Target schema and benchmarking methodology are defined; full-scale benchmark execution against the `100k / 50k / 500k / 20k` dataset is scheduled for Phase 4.

## Engineering Targets

- SQL parsing latency: `< 50 ms`
- Plan parsing latency: `< 100 ms`
- Recommendation generation latency: `< 100 ms`
- API overhead (excluding target DB execution): `< 200 ms` p95

## Dataset Specification (Phase 4)

- `customers`: `50,000` rows
- `products`: `20,000` rows
- `orders`: `100,000` rows
- `order_items`: `500,000` rows

## Recorded Measurements

*No full-scale benchmark runs recorded yet. All published measurements will include hardware specifications, PostgreSQL version, dataset row counts, warm vs. cold buffer state, and raw tool outputs.*
