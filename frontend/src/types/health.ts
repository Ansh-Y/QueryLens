export type DependencyState = "up" | "down" | "disabled";

export interface DependencyCheck {
  status: DependencyState;
  latency_ms: number;
  detail: string | null;
}

export interface ReadinessResponse {
  status: "ready" | "degraded";
  service: string;
  version: string;
  checks: {
    app_db: DependencyCheck;
    demo_db: DependencyCheck;
    redis: DependencyCheck;
  };
}

export interface LivenessResponse {
  status: "ok";
  service: string;
  version: string;
  environment: string;
}
