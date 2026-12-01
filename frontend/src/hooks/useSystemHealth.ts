import { useQuery } from "@tanstack/react-query";
import { fetchReadiness } from "../services/healthApi";

export function useSystemHealth() {
  return useQuery({
    queryKey: ["system-readiness"],
    queryFn: fetchReadiness,
    refetchInterval: 15_000,
    retry: 1,
  });
}
