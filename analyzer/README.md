# QueryLens SQL Analysis Engine

Standalone Python package providing:
- `analyzer.parser`: PostgreSQL AST parsing, validation, and structural fingerprinting via `pglast`
- `analyzer.execution_plan`: PostgreSQL JSON execution plan normalization, tree construction, and metrics
- `analyzer.algorithms`: Custom-implemented LRU Cache, Top-K Min-Heap, Trie, Dependency Tree, and Sliding Window
- `analyzer.optimizer`: Deterministic rule-based optimization engine (R1–R10) and confidence scoring
