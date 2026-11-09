import { Bar, fetchLatest } from "./api";
import { usePolling } from "./usePolling";

/** The latest bar for every symbol. Day 9 replaces the poll with a WebSocket. */
export function usePrices() {
  const { data, ...rest } = usePolling<Bar[]>(fetchLatest, []);
  return { bars: data, ...rest };
}
