export interface ClientErrorEvent {
  message: string;
  componentStack?: string;
  route: string;
  timestamp: string;
}

/**
 * Safely capture frontend errors without including JWTs, query SQL, or sensitive storage.
 * Set VITE_ERROR_TRACKING_ENDPOINT to forward anonymized crash telemetry to an ingest webhook.
 */
export function captureClientError(error: Error, componentStack?: string): void {
  const payload: ClientErrorEvent = {
    message: error.message.slice(0, 300),
    componentStack: componentStack?.slice(0, 800),
    route: typeof window !== "undefined" ? window.location.pathname : "/",
    timestamp: new Date().toISOString(),
  };

  if (import.meta.env.DEV) {
    console.error("[QueryLens Client Error]", payload);
  }

  const endpoint = import.meta.env.VITE_ERROR_TRACKING_ENDPOINT as string | undefined;
  if (!endpoint) {
    return;
  }

  try {
    const body = JSON.stringify(payload);
    if (typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
      navigator.sendBeacon(endpoint, new Blob([body], { type: "application/json" }));
      return;
    }
    void fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      keepalive: true,
    });
  } catch {
    // Telemetry failures must never interrupt error recovery UI.
  }
}
