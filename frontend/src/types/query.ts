export interface ConnectionSummary {
  id: string;
  workspace_id: string;
  name: string;
  engine: string;
  host: string;
  port: number;
  database_name: string;
  is_demo: boolean;
  allow_explain_analyze: boolean;
  is_active: boolean;
}

export interface SQLValidationError {
  code: string;
  message: string;
  location: number | null;
}

export interface SQLMetadata {
  statement_type: string;
  tables: string[];
  cte_names: string[];
  columns: string[];
  joins: string[];
  where_conditions_count: number;
  has_joins: boolean;
  has_subquery: boolean;
  has_order_by: boolean;
  has_group_by: boolean;
  has_aggregation: boolean;
  has_distinct: boolean;
  has_limit: boolean;
}

export interface QueryValidateResponse {
  is_valid: boolean;
  normalized_sql: string | null;
  sql_fingerprint: string | null;
  normalized_template: string | null;
  metadata: SQLMetadata | null;
  errors: SQLValidationError[];
}

export interface QueryAnalyzeResponse {
  job_id: string;
  query_run_id: string;
  connection_id: string;
  status: string;
  sql_fingerprint: string | null;
  celery_task_id: string | null;
  metadata: SQLMetadata | null;
}

export interface QueryJobStatusResponse {
  job_id: string;
  query_run_id: string;
  connection_id: string;
  status: "pending" | "queued" | "running" | "completed" | "failed" | "timed_out" | string;
  sql_fingerprint: string | null;
  celery_task_id: string | null;
  explain_mode: string;
  planning_time_ms: number | null;
  total_cost: number | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  has_plan: boolean;
}

export interface ExecutionPlanNodeData {
  node_id: string;
  parent_id: string | null;
  depth: number;
  node_type: string;
  startup_cost: number;
  total_cost: number;
  exclusive_cost: number;
  cost_share_pct?: number;
  hotspot_score?: number;
  plan_rows: number;
  plan_width: number | null;
  actual_rows: number | null;
  actual_startup_time_ms: number | null;
  actual_total_time_ms: number | null;
  actual_loops: number | null;
  rows_removed_by_filter?: number | null;
  rows_removed_by_join_filter?: number | null;
  shared_hit_blocks: number | null;
  shared_read_blocks: number | null;
  relation_name: string | null;
  alias: string | null;
  schema_name: string | null;
  index_name: string | null;
  join_type: string | null;
  sort_key: string[];
  sort_method: string | null;
  sort_space_used_kb?: number | null;
  sort_space_type?: string | null;
  filter_condition: string | null;
  join_filter?: string | null;
  index_cond: string | null;
  hash_cond: string | null;
  merge_cond: string | null;
  group_key: string[];
  strategy: string | null;
  parent_relationship: string | null;
  subplan_name: string | null;
  parallel_aware: boolean;
  is_expensive?: boolean;
  [key: string]: unknown;
}

export interface PlanGraphNode {
  id: string;
  type: string;
  position: { x: number; y: number };
  data: ExecutionPlanNodeData;
}

export interface PlanGraphEdge {
  id: string;
  source: string;
  target: string;
  label?: string;
}

export interface NodeCostDistributionEntry {
  node_id: string;
  node_type: string;
  relation_name: string | null;
  exclusive_cost: number;
  total_cost: number;
  cost_share_pct: number;
  plan_rows: number;
  actual_rows: number | null;
  exclusive_time_ms: number | null;
  hotspot_score: number;
  is_hotspot: boolean;
}

export interface PlanSummaryMetrics {
  node_count: number;
  max_depth: number;
  total_cost: number;
  root_plan_rows: number;
  planning_time_ms: number | null;
  execution_time_ms: number | null;
  actual_rows: number | null;
  shared_hit_blocks: number | null;
  shared_read_blocks: number | null;
  has_seq_scan: boolean;
  has_index_scan: boolean;
  has_nested_loop: boolean;
  has_hash_join: boolean;
  has_merge_join: boolean;
  has_sort: boolean;
  has_aggregate: boolean;
  expensive_node_ids: string[];
  cost_distribution?: NodeCostDistributionEntry[];
  scoring_basis?: string;
}

export interface QueryPlanResponse {
  query_run_id: string;
  connection_id: string;
  status: string;
  raw_sql: string;
  normalized_sql: string | null;
  sql_fingerprint: string | null;
  planning_time_ms: number | null;
  total_cost: number | null;
  node_count: number;
  max_depth: number;
  has_seq_scan: boolean;
  has_index_scan: boolean;
  has_nested_loop: boolean;
  has_sort: boolean;
  raw_plan_json: unknown;
  normalized_tree_json: {
    root: ExecutionPlanNodeData & { children: unknown[] };
    nodes: PlanGraphNode[];
    edges: PlanGraphEdge[];
    summary: PlanSummaryMetrics;
    rule_diagnostics?: Record<string, RuleDiagnostic>;
  };
}

export interface RecommendationItem {
  id: string;
  query_run_id: string;
  rule_id: string;
  category: string;
  severity: "critical" | "high" | "medium" | "low" | "info" | string;
  title: string;
  explanation: string;
  evidence: Record<string, unknown>;
  suggested_action: string;
  trade_offs: string;
  confidence_score: number;
  created_at: string;
}

export interface RuleDiagnostic {
  rule_id: string;
  status: "triggered" | "passed" | "insufficient_evidence" | string;
  reason: string | null;
  findings_count: number;
}

export interface QueryRecommendationsResponse {
  query_run_id: string;
  workspace_id: string;
  status: string;
  sql_fingerprint: string | null;
  recommendations: RecommendationItem[];
  diagnostics: Record<string, RuleDiagnostic>;
  total_count: number;
}
