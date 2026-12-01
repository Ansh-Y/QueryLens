"""Confidence, severity ranking, relevance scoring, and deduplication for recommendations."""

from dataclasses import replace

from analyzer.optimizer.models import OptimizationRecommendation, SeverityLevel

SEVERITY_RANK: dict[SeverityLevel, int] = {
    "critical": 5,
    "high": 4,
    "medium": 3,
    "low": 2,
    "info": 1,
}

_SEVERITY_STR_RANK: dict[str, int] = {str(k): v for k, v in SEVERITY_RANK.items()}


def get_severity_rank(severity: str) -> int:
    """Return numeric sorting rank for any severity string."""
    return _SEVERITY_STR_RANK.get(severity.lower(), 0)


def clamp_confidence(score: float) -> float:
    """Clamp confidence score cleanly into [0.0, 1.0]."""
    return round(max(0.0, min(1.0, score)), 3)


def compute_relevance_score(
    severity: SeverityLevel,
    confidence_score: float,
    hotspot_weight: float = 0.0,
) -> float:
    """Compute deterministic sorting relevance score combining severity, confidence, and impact."""
    sev_norm = SEVERITY_RANK[severity] / 5.0
    conf = clamp_confidence(confidence_score)
    impact = max(0.0, min(1.0, hotspot_weight))
    return round(0.55 * sev_norm + 0.30 * conf + 0.15 * impact, 4)


def deduplicate_and_rank(
    recommendations: list[OptimizationRecommendation],
) -> tuple[list[OptimizationRecommendation], int]:
    """Deduplicate findings by (rule_id, dedupe_key) and sort by relevance descending."""
    by_key: dict[tuple[str, str], OptimizationRecommendation] = {}
    duplicates_removed = 0

    for rec in recommendations:
        key_suffix = rec.dedupe_key or rec.title
        key = (rec.rule_id, key_suffix)
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = rec
            continue

        duplicates_removed += 1
        existing_rank = (
            SEVERITY_RANK[existing.severity],
            existing.confidence_score,
            existing.relevance_score,
        )
        candidate_rank = (
            SEVERITY_RANK[rec.severity],
            rec.confidence_score,
            rec.relevance_score,
        )

        primary = rec if candidate_rank > existing_rank else existing
        secondary = existing if primary is rec else rec

        merged_evidence = dict(primary.evidence)
        primary_nodes = list(primary.evidence.get("node_ids", []))
        secondary_nodes = list(secondary.evidence.get("node_ids", []))
        if secondary_nodes:
            for nid in secondary_nodes:
                if nid not in primary_nodes:
                    primary_nodes.append(nid)
            merged_evidence["node_ids"] = primary_nodes

        by_key[key] = replace(primary, evidence=merged_evidence)

    ranked = sorted(
        by_key.values(),
        key=lambda r: (
            SEVERITY_RANK[r.severity],
            r.relevance_score,
            r.confidence_score,
            r.rule_id,
        ),
        reverse=True,
    )
    return ranked, duplicates_removed
