import { useCallback, useEffect, useRef, useState } from "react";

export const POLL_MS = 5000;

export type Polled<T> = {
  data: T;
  error: string | null;
  updatedAt: Date | null;
  loading: boolean;
  refresh: () => void;
};

/**
 * Poll one endpoint. Generalised from the Day 4 price hook, because alerts, news and the
 * per-symbol series all want the same behaviour.
 *
 * On failure the last good data stays in place behind an error banner. A blank list would
 * wrongly suggest the market went quiet, rather than that the laptop's API is unreachable.
 *
 * `fetcher` is held in a ref, so callers may pass an inline closure without restarting the
 * timer on every render. Anything the closure reads that should trigger an immediate
 * refetch — a selected symbol, say — goes in `deps`.
 */
export function usePolling<T>(
  fetcher: (signal?: AbortSignal) => Promise<T>,
  initial: T,
  deps: unknown[] = [],
  pollMs: number = POLL_MS,
): Polled<T> {
  const [state, setState] = useState<{
    data: T; error: string | null; updatedAt: Date | null; loading: boolean;
  }>({ data: initial, error: null, updatedAt: null, loading: true });

  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const inFlight = useRef<AbortController | null>(null);
  const mounted = useRef(true);

  const load = useCallback(async () => {
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    try {
      const data = await fetcherRef.current(controller.signal);
      if (!mounted.current || controller.signal.aborted) return;
      setState({ data, error: null, updatedAt: new Date(), loading: false });
    } catch (err) {
      if (!mounted.current || controller.signal.aborted) return;
      const message = err instanceof Error ? err.message : "Request failed";
      setState((prev) => ({ ...prev, error: message, loading: false }));
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    load();
    const timer = setInterval(load, pollMs);
    return () => {
      mounted.current = false;
      clearInterval(timer);
      inFlight.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, pollMs, ...deps]);

  return { ...state, refresh: load };
}
