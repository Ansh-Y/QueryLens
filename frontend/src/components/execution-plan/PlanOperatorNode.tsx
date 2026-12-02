import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import type { ExecutionPlanNodeData } from "../../types/query";
import { cn } from "../../utils/cn";

export type PlanOperatorFlowNode = Node<ExecutionPlanNodeData, "planNode">;

function getNodeAccent(nodeType: string, isExpensive?: boolean): string {
  if (isExpensive || nodeType === "Seq Scan") {
    return "border-amber-500/60 bg-amber-500/10 text-amber-300";
  }
  if (nodeType.includes("Index")) {
    return "border-emerald-500/60 bg-emerald-500/10 text-emerald-300";
  }
  if (nodeType.includes("Join") || nodeType === "Nested Loop") {
    return "border-sky-500/60 bg-sky-500/10 text-sky-300";
  }
  if (nodeType === "Sort" || nodeType.includes("Aggregate")) {
    return "border-violet-500/60 bg-violet-500/10 text-violet-300";
  }
  return "border-slate-500/50 bg-slate-500/10 text-slate-300";
}

export function PlanOperatorNode({ data, selected }: NodeProps<PlanOperatorFlowNode>) {
  const accent = getNodeAccent(data.node_type, data.is_expensive);

  return (
    <div
      className={cn(
        "w-64 rounded-lg border bg-[var(--ql-surface)] p-3 shadow-sm transition-all",
        selected
          ? "border-sky-400 ring-2 ring-sky-400/30"
          : "border-[var(--ql-border)] hover:border-sky-500/50",
      )}
    >
      <Handle type="target" position={Position.Top} className="!bg-sky-400" />

      <div className="flex items-start justify-between gap-2">
        <span className={cn("rounded border px-2 py-0.5 text-[11px] font-semibold", accent)}>
          {data.node_type}
        </span>
        <div className="flex items-center gap-1">
          {data.is_expensive_branch && !data.is_expensive && (
            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] font-medium text-amber-400">
              Branch
            </span>
          )}
          {data.is_expensive && (
            <span className="rounded bg-rose-500/15 px-1.5 py-0.5 font-mono text-[10px] font-medium text-rose-400">
              Hotspot
            </span>
          )}
        </div>
      </div>

      <div className="mt-2 space-y-1 text-xs">
        {data.relation_name && (
          <div className="truncate font-mono text-[11px] text-[var(--ql-text)]">
            Relation: <span className="text-sky-400">{data.relation_name}</span>
          </div>
        )}
        {data.index_name && (
          <div className="truncate font-mono text-[11px] text-[var(--ql-text)]">
            Index: <span className="text-emerald-400">{data.index_name}</span>
          </div>
        )}
        {data.join_type && (
          <div className="font-mono text-[11px] text-[var(--ql-text-muted)]">
            Join: {data.join_type}
          </div>
        )}
      </div>

      <div className="mt-2.5 grid grid-cols-2 gap-2 border-t border-[var(--ql-border)] pt-2 font-mono text-[11px]">
        <div>
          <div className="text-[10px] text-[var(--ql-text-muted)]">Est. Cost</div>
          <div className="text-[var(--ql-text)]">{data.total_cost.toFixed(2)}</div>
        </div>
        <div>
          <div className="text-[10px] text-[var(--ql-text-muted)]">Est. Rows</div>
          <div className="text-[var(--ql-text)]">{data.plan_rows.toLocaleString()}</div>
        </div>
      </div>

      <Handle type="source" position={Position.Bottom} className="!bg-sky-400" />
    </div>
  );
}
