import { Bar } from "./api";

export type PriceSort = "symbol" | "gainers" | "losers" | "active";

export const PRICE_SORTS: { value: PriceSort; label: string }[] = [
  { value: "symbol", label: "A–Z" },
  { value: "gainers", label: "Gainers" },
  { value: "losers", label: "Losers" },
  { value: "active", label: "Most active" },
];

/**
 * Sorting happens on the client, unlike the alert and news filters which go to the API.
 *
 * The price list is the whole watchlist — fifteen rows, already in memory and refreshed
 * every five seconds. Re-querying to reorder them would add a round trip and a visible
 * delay to something a comparator does instantly. The filters differ: those narrow a set
 * the client has only part of, so the server has to do them or the counts would lie.
 */
export function sortBars(bars: Bar[], sort: PriceSort): Bar[] {
  const out = [...bars];
  switch (sort) {
    case "gainers":
      // Nulls last in both directions: a symbol with no previous bar has no change to
      // rank, and letting null sort as 0 would plant it in the middle of real movers.
      return out.sort((a, b) => cmpNullable(b.change_pct, a.change_pct));
    case "losers":
      return out.sort((a, b) => cmpNullable(a.change_pct, b.change_pct));
    case "active":
      return out.sort((a, b) => (b.volume ?? 0) - (a.volume ?? 0));
    default:
      return out.sort((a, b) => a.symbol.localeCompare(b.symbol));
  }
}

function cmpNullable(a: number | null, b: number | null): number {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  return a - b;
}
