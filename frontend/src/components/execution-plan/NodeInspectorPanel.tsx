import type { ExecutionPlanNodeData } from "../../types/query";

interface NodeInspectorPanelProps {
  node: ExecutionPlanNodeData | null;
}

function MetricRow({ label, value }: { label: string; value: string | number | null | undefined }) {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  return (
    <div className="flex items-start justify-between gap-3 border-b border-[var(--ql-border)] py-1.5 text-xs">
      <span className="shrink-0 text-[var(--ql-text-muted)]">{label}</span>
      <span className="break-all text-right font-mono text-[var(--ql-text)]">{String(value)}</span>
    </div>
  );
}

export function NodeInspectorPanel({ node }: NodeInspectorPanelProps) {
  if (!node) {
    return (
      <div className="flex h-full items-center justify-center rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4 text-center text-xs text-[var(--ql-text-muted)]">
        Select an operator node in the execution plan tree to inspect cost, cardinality, and
        predicates.
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col overflow-y-auto rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4">
      <div className="border-b border-[var(--ql-border)] pb-3">
        <div className="font-mono text-[11px] text-[var(--ql-text-muted)]">
          Node {node.node_id} · Depth {node.depth}
        </div>
        <h3 className="mt-0.5 text-sm font-semibold text-[var(--ql-text)]">{node.node_type}</h3>
      </div>

      <div className="mt-2 space-y-0.5">
        <MetricRow label="Startup Cost" value={node.startup_cost.toFixed(2)} />
        <MetricRow label="Total Cost" value={node.total_cost.toFixed(2)} />
        <MetricRow label="Exclusive Cost" value={node.exclusive_cost.toFixed(2)} />
        <MetricRow
          label="Cost Share"
          value={node.cost_share_pct !== undefined ? `${node.cost_share_pct.toFixed(1)}%` : null}
        />
        <MetricRow
          label="Subtree Cost Share"
          value={
            node.subtree_cost_share_pct !== undefined
              ? `${node.subtree_cost_share_pct.toFixed(1)}% (${node.subtree_node_count ?? 1} nodes)`
              : null
          }
        />
        <MetricRow
          label="Hotspot Score"
          value={node.hotspot_score !== undefined ? node.hotspot_score.toFixed(3) : null}
        />
        <MetricRow label="Estimated Rows" value={node.plan_rows.toLocaleString()} />
        <MetricRow label="Plan Width (bytes)" value={node.plan_width} />
        <MetricRow label="Relation" value={node.relation_name} />
        <MetricRow label="Alias" value={node.alias} />
        <MetricRow label="Index Name" value={node.index_name} />
        <MetricRow label="Join Type" value={node.join_type} />
        <MetricRow label="Parent Relationship" value={node.parent_relationship} />
        <MetricRow label="Strategy" value={node.strategy} />
        <MetricRow
          label="Sort Key"
          value={node.sort_key.length > 0 ? node.sort_key.join(", ") : null}
        />
        <MetricRow label="Sort Method" value={node.sort_method} />
        <MetricRow label="Sort Space Type" value={node.sort_space_type} />
        <MetricRow
          label="Sort Space (kB)"
          value={node.sort_space_used_kb !== undefined ? node.sort_space_used_kb : null}
        />
        <MetricRow
          label="Group Key"
          value={node.group_key.length > 0 ? node.group_key.join(", ") : null}
        />
        <MetricRow label="Filter" value={node.filter_condition} />
        <MetricRow label="Join Filter" value={node.join_filter} />
        <MetricRow label="Index Cond" value={node.index_cond} />
        <MetricRow label="Hash Cond" value={node.hash_cond} />
        <MetricRow label="Merge Cond" value={node.merge_cond} />
        <MetricRow label="Actual Rows" value={node.actual_rows} />
        <MetricRow label="Actual Total Time (ms)" value={node.actual_total_time_ms} />
        <MetricRow label="Shared Hit Blocks" value={node.shared_hit_blocks} />
        <MetricRow label="Shared Read Blocks" value={node.shared_read_blocks} />
        <MetricRow label="Parallel Aware" value={node.parallel_aware ? "Yes" : "No"} />
      </div>
    </div>
  );
}
