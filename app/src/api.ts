import Constants from "expo-constants";

export type Bar = {
  symbol: string;
  ts: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  sma_5: number | null;
  sma_20: number | null;
  vol_zscore: number | null;
  change_pct: number | null;
};

/**
 * The API runs on the development machine, and Expo already knows that machine's
 * address because it is the host serving this bundle. Deriving it from `hostUri`
 * means the same build works on the simulator and on a physical phone, and keeps
 * working when the laptop moves to a different network.
 */
function resolveApiBase(): string {
  const hostUri =
    Constants.expoConfig?.hostUri ?? Constants.expoGoConfig?.debuggerHost ?? "";
  const host = hostUri.split(":")[0];
  return `http://${host || "localhost"}:8000`;
}

export const API_BASE = resolveApiBase();

export async function fetchLatest(signal?: AbortSignal): Promise<Bar[]> {
  const res = await fetch(`${API_BASE}/prices/latest`, { signal });
  if (!res.ok) {
    throw new Error(`API returned ${res.status}`);
  }
  const json = (await res.json()) as { bars: Bar[] };
  return json.bars;
}
