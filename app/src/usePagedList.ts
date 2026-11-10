import { useCallback, useEffect, useRef, useState } from "react";

import { Cursor, Page } from "./api";

export type Paged<T> = {
  items: T[];
  total: number;
  loading: boolean;
  loadingMore: boolean;
  hasMore: boolean;
  error: string | null;
  refresh: () => void;
  loadMore: () => void;
};

/**
 * A list fetched a page at a time, with the cursor carried between pages.
 *
 * Deliberately does not poll. Polling replaces the data, which would discard every page
 * the reader had loaded and jump them back to the top — the two behaviours cannot share
 * one list. Pull-to-refresh goes back to page one, which is the explicit version of the
 * same thing. (The notification watcher keeps its own small poll, since it only needs to
 * see the newest row.)
 */
export function usePagedList<T>(
  fetchPage: (cursor: Cursor | null, signal?: AbortSignal) => Promise<Page<T>>,
  deps: unknown[] = [],
): Paged<T> {
  const [items, setItems] = useState<T[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const next = useRef<Cursor | null>(null);
  const done = useRef(false);
  const inFlight = useRef<AbortController | null>(null);
  const fetcher = useRef(fetchPage);
  fetcher.current = fetchPage;

  const load = useCallback(async (cursor: Cursor | null) => {
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    cursor ? setLoadingMore(true) : setLoading(true);
    try {
      const page = await fetcher.current(cursor, controller.signal);
      if (controller.signal.aborted) return;
      // Append for a cursor, replace for a refresh.
      setItems((prev) => (cursor ? [...prev, ...page.items] : page.items));
      setTotal(page.total);
      next.current = page.next;
      done.current = page.next === null;
      setError(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      if (!controller.signal.aborted) {
        setLoading(false);
        setLoadingMore(false);
      }
    }
  }, []);

  const refresh = useCallback(() => {
    next.current = null;
    done.current = false;
    load(null);
  }, [load]);

  const loadMore = useCallback(() => {
    // Guarded: onEndReached fires repeatedly while the list settles, and without this
    // every one of those would start another request for the same page.
    if (done.current || loadingMore || loading || !next.current) return;
    load(next.current);
  }, [load, loading, loadingMore]);

  useEffect(() => {
    refresh();
    return () => inFlight.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return {
    items, total, loading, loadingMore,
    hasMore: !done.current, error, refresh, loadMore,
  };
}
