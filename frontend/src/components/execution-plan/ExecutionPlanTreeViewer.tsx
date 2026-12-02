import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  type Edge,
  type NodeTypes,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMemo } from "react";
import type { ExecutionPlanNodeData, QueryPlanResponse } from "../../types/query";
import { NodeInspectorPanel } from "./NodeInspectorPanel";
import { PlanOperatorNode, type PlanOperatorFlowNode } from "./PlanOperatorNode";

const NODE_TYPES: NodeTypes = {
  planNode: PlanOperatorNode,
};

interface ExecutionPlanTreeViewerProps {
  plan: QueryPlanResponse;
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string | null) => void;
}

export function ExecutionPlanTreeViewer({
  plan,
  selectedNodeId,
  onSelectNode,
}: ExecutionPlanTreeViewerProps) {
  const flowNodes: PlanOperatorFlowNode[] = useMemo(
    () =>
      plan.normalized_tree_json.nodes.map((n) => ({
        id: n.id,
        type: "planNode",
        position: n.position,
        data: n.data,
        selected: n.id === (selectedNodeId ?? plan.normalized_tree_json.nodes[0]?.id),
      })),
    [plan.normalized_tree_json.nodes, selectedNodeId],
  );

  const flowEdges: Edge[] = useMemo(
    () =>
      plan.normalized_tree_json.edges.map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        label: e.label,
        animated: Boolean(e.is_expensive_branch),
        style: {
          stroke: e.is_expensive_branch ? "#f59e0b" : "#38bdf8",
          strokeWidth: e.is_expensive_branch ? 2.25 : 1.5,
        },
        labelStyle: { fill: "#94a3b8", fontSize: 10 },
      })),
    [plan.normalized_tree_json.edges],
  );

  const selectedNodeData: ExecutionPlanNodeData | null = useMemo(() => {
    const targetId = selectedNodeId ?? plan.normalized_tree_json.nodes[0]?.id ?? null;
    if (!targetId) {
      return null;
    }
    return plan.normalized_tree_json.nodes.find((n) => n.id === targetId)?.data ?? null;
  }, [plan.normalized_tree_json.nodes, selectedNodeId]);

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
      <div className="h-[520px] w-full overflow-hidden rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)]">
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={NODE_TYPES}
          fitView
          fitViewOptions={{ padding: 0.25 }}
          onNodeClick={(_event, node) => onSelectNode(node.id)}
          proOptions={{ hideAttribution: true }}
        >
          <Background gap={18} size={1} />
          <Controls />
          <MiniMap pannable zoomable />
        </ReactFlow>
      </div>
      <div className="h-[520px]">
        <NodeInspectorPanel node={selectedNodeData} />
      </div>
    </div>
  );
}
