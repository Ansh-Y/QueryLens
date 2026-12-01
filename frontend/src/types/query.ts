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
  metadata: SQLMetadata | null;
  errors: SQLValidationError[];
}

export interface QueryAnalyzeResponse {
  job_id: string;
  query_run_id: string;
  connection_id: string;
  status: string;
  celery_task_id: string | null;
  metadata: SQLMetadata | null;
}

export interface QueryJobStatusResponse {
  job_id: string;
  query_run_id: string;
  connection_id: string;
  status: "pending" | "queued" | "running" | "completed" | "failed" | "timed_out" | string;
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
  plan_rows: number;
  plan_width: number | null;
  actual_rows: number | null;
  actual_startup_time_ms: number | null;
  actual_total_time_ms: number | null;
  actual_loops: number | null;
  shared_hit_blocks: number | null;
  shared_read_blocks: number | null;
  relation_name: string | null;
  alias: string | null;
  schema_name: string | null;
  index_name: string | null;
  join_type: string | null;
  sort_key: string[];
  sort_method: string | null;
  filter_condition: string | null;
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
}

export interface QueryPlanResponse {
  query_run_id: string;
  connection_id: string;
  status: string;
  raw_sql: string;
  normalized_sql: string | null;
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
  };
}
