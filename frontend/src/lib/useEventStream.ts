import { useEffect, useRef, useState } from "react";
import { fetchEventSource } from "@microsoft/fetch-event-source";
import { getAccessToken, refreshSession } from "./api";

export interface StreamMessage {
  event: string;
  data: any;
}

class RetriableError extends Error {}

/**
 * Subscribes to the tenant-scoped SSE feed. Auth header is sent via fetch (no token in the URL),
 * reconnects with backoff and refreshes the token on 401.
 */
export function useEventStream(onMessage: (m: StreamMessage) => void, executionId?: string, enabled = true) {
  const handler = useRef(onMessage);
  handler.current = onMessage;
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!enabled) return;
    const ctrl = new AbortController();
    let attempt = 0;
    const url = `/api/v1/events/stream${executionId ? `?execution_id=${executionId}` : ""}`;
    fetchEventSource(url, {
      signal: ctrl.signal,
      openWhenHidden: true,
      headers: { Authorization: `Bearer ${getAccessToken() ?? ""}` },
      async onopen(res) {
        if (res.ok) {
          attempt = 0;
          setConnected(true);
          return;
        }
        if (res.status === 401) await refreshSession();
        throw new RetriableError(`stream ${res.status}`);
      },
      onmessage(msg) {
        if (msg.event === "ping" || !msg.data) return;
        try {
          handler.current({ event: msg.event, data: JSON.parse(msg.data) });
        } catch {
          /* ignore malformed */
        }
      },
      onclose() {
        setConnected(false);
        throw new RetriableError("closed");
      },
      onerror() {
        setConnected(false);
        attempt += 1;
        return Math.min(15000, 500 * 2 ** attempt);
      },
    }).catch(() => setConnected(false));
    return () => ctrl.abort();
  }, [executionId, enabled]);

  return connected;
}
