import { create } from "zustand";

const DEFAULT_SAMPLE_SQL = `SELECT id, customer_id, total_cents, ordered_at
FROM orders
WHERE status = 'paid'
ORDER BY ordered_at DESC
LIMIT 25;`;

interface WorkspaceState {
  sql: string;
  selectedConnectionId: string | null;
  activeJobId: string | null;
  selectedPlanNodeId: string | null;
  setSql: (sql: string) => void;
  setSelectedConnectionId: (connectionId: string | null) => void;
  setActiveJobId: (jobId: string | null) => void;
  setSelectedPlanNodeId: (nodeId: string | null) => void;
}

export const useWorkspaceStore = create<WorkspaceState>((set) => ({
  sql: DEFAULT_SAMPLE_SQL,
  selectedConnectionId: null,
  activeJobId: null,
  selectedPlanNodeId: null,
  setSql: (sql) => set({ sql }),
  setSelectedConnectionId: (selectedConnectionId) => set({ selectedConnectionId }),
  setActiveJobId: (activeJobId) => set({ activeJobId, selectedPlanNodeId: null }),
  setSelectedPlanNodeId: (selectedPlanNodeId) => set({ selectedPlanNodeId }),
}));
