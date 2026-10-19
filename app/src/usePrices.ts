import { useCallback, useEffect, useRef, useState } from "react";

import { Bar, fetchLatest } from "./api";

const POLL_MS = 5000;

type State = {
  bars: Bar[];
  error: string | null;
  updatedAt: Date | null;
  loading: boolean;
};

/**
 * Polls the latest bar for every symbol. Day 9 replaces this with a WebSocket;
 * until then a 5-second poll is enough to show the pipeline is live.
 *
 * On failure the last good data stays on screen with an error banner above it —
 * a blank list would wrongly suggest the market went quiet rather than that the
 * laptop's API is unreachable.
 */
export function usePrices() {
  const [state, setState] = useState<State>({
    bars: [],
    error: null,
    updatedAt: null,
    loading: true,
  });
  const inFlight = useRef<AbortController | null>(null);
  const mounted = useRef(true);

  const load = useCallback(async () => {
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    try {
      const bars = await fetchLatest(controller.signal);
      if (!mounted.current || controller.signal.aborted) return;
      setState({ bars, error: null, updatedAt: new Date(), loading: false });
    } catch (err) {
      if (!mounted.current || controller.signal.aborted) return;
      const message = err instanceof Error ? err.message : "Request failed";
      setState((prev) => ({ ...prev, error: message, loading: false }));
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    load();
    const timer = setInterval(load, POLL_MS);
    return () => {
      mounted.current = false;
      clearInterval(timer);
      inFlight.current?.abort();
    };
  }, [load]);

  return { ...state, refresh: load };
}
