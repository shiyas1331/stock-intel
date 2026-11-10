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
  /** Recent closes, oldest first, for the row's sparkline. */
  spark?: number[];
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

export type Severity = "HIGH" | "MEDIUM" | "LOW";
export type SentimentLabel = "positive" | "negative" | "neutral";

export type Alert = {
  symbol: string;
  ts: string;
  score: number;
  severity: Severity;
  reason: string | null;
  features: Record<string, number | null> | null;
  created_at: string;
};

export type NewsItem = {
  symbol: string;
  title: string;
  source: string | null;
  url: string;
  published_at: string | null;
  sentiment_label: SentimentLabel | null;
  relevant: boolean;
  /** Signed polarity in [-1, 1], not the winning label's confidence. */
  sentiment_score: number | null;
};

export type AlertSummary = {
  symbol: string;
  total: number;
  high: number;
  medium: number;
  low: number;
  latest_ts: string | null;
};

export type SentimentSummary = {
  symbol: string;
  headlines: number;
  avg_polarity: number;
  positive: number;
  negative: number;
  neutral: number;
};

export type OutlookLabel = "Bullish" | "Neutral" | "Bearish";

export type Outlook = {
  symbol: string;
  name: string;
  label: OutlookLabel;
  score: number;
  forecast: {
    direction: "UP" | "DOWN";
    prob_up: number;
    ts: string;
    horizon_min: number;
  } | null;
  sentiment: { avg_polarity: number; headlines: number } | null;
};

/** What the model actually scored, so the app can show the forecast with its accuracy. */
export type ModelMeta = {
  version: string | null;
  horizon_min: number | null;
  accuracy_pct: number | null;
  auc: number | null;
  beats_majority_baseline: boolean | null;
};

export type OutlookResponse = {
  model: ModelMeta;
  disclaimer: string;
  outlook: Outlook[];
};

export type SymbolStatus = "pending" | "ready" | "failed";

export type SymbolRow = {
  symbol: string;
  name: string;
  yahoo: string;
  status: SymbolStatus;
  error: string | null;
  enabled: boolean;
};

export type CompareEntry = {
  symbol: string;
  name: string;
  close: number | null;
  change_pct: number | null;
  /** Move across the plotted window — the only figure that compares fairly across prices. */
  window_change_pct: number | null;
  alerts: { total: number; high: number };
  sentiment: { avg_polarity: number; headlines: number } | null;
  forecast: { direction: "UP" | "DOWN"; prob_up: number } | null;
  outlook: OutlookLabel | null;
  series: { ts: string; close: number }[];
};

export type Summary = {
  symbol: string;
  paragraphs: string[];
  based_on: {
    alerts: number;
    headlines: number;
    has_forecast: boolean;
    latest_bar: string | null;
  };
};

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { signal });
  if (!res.ok) {
    throw new Error(`API returned ${res.status}`);
  }
  return (await res.json()) as T;
}

/**
 * Query parameters go in an options object rather than positionally.
 *
 * These all end with an optional AbortSignal, and with positional parameters an omitted
 * middle argument silently slid the signal into the symbol slot — a mistake TypeScript
 * caught once here and would not catch if the types happened to line up.
 */
function query(params: Record<string, string | number | boolean | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined) q.set(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

export type Cursor = { ts: string | null; id: number };

export type Page<T> = { items: T[]; total: number; next: Cursor | null };

export type AlertQuery = { symbol?: string; severity?: Severity; limit?: number };
export type NewsQuery = { symbol?: string; label?: SentimentLabel; limit?: number };

/** `spark` asks for recent closes per symbol; the list draws them beside each row. */
export async function fetchLatest(signal?: AbortSignal, spark = 24): Promise<Bar[]> {
  const json = await getJson<{ bars: Bar[] }>(
    `/prices/latest${query({ spark })}`, signal);
  return json.bars;
}

export async function fetchSeries(symbol: string, limit = 120,
                                  signal?: AbortSignal): Promise<Bar[]> {
  const json = await getJson<{ bars: Bar[] }>(
    `/prices/${encodeURIComponent(symbol)}${query({ limit })}`, signal);
  return json.bars;
}

export async function fetchAlerts(q: AlertQuery = {},
                                  signal?: AbortSignal): Promise<Alert[]> {
  const json = await getJson<{ alerts: Alert[] }>(
    `/alerts${query({ limit: 60, ...q })}`, signal);
  return json.alerts;
}

/** One page, with the cursor for the next. `next` is null at the end of the list. */
export async function fetchAlertsPage(q: AlertQuery = {}, cursor?: Cursor | null,
                                      signal?: AbortSignal): Promise<Page<Alert>> {
  const json = await getJson<{ alerts: Alert[]; total: number; next: Cursor | null }>(
    `/alerts${query({ limit: 40, ...q,
                      cursor_ts: cursor?.ts ?? undefined,
                      cursor_id: cursor?.id })}`, signal);
  return { items: json.alerts, total: json.total, next: json.next };
}

export async function fetchNews(q: NewsQuery = {},
                                signal?: AbortSignal): Promise<NewsItem[]> {
  const json = await getJson<{ news: NewsItem[] }>(
    `/news${query({ limit: 60, ...q })}`, signal);
  return json.news;
}

export async function fetchNewsPage(q: NewsQuery = {}, cursor?: Cursor | null,
                                    signal?: AbortSignal): Promise<Page<NewsItem>> {
  const json = await getJson<{ news: NewsItem[]; total: number; next: Cursor | null }>(
    `/news${query({ limit: 40, ...q,
                    cursor_ts: cursor?.ts ?? undefined,
                    cursor_id: cursor?.id })}`, signal);
  return { items: json.news, total: json.total, next: json.next };
}

export async function fetchAlertSummary(signal?: AbortSignal): Promise<AlertSummary[]> {
  const json = await getJson<{ symbols: AlertSummary[] }>("/alerts/summary", signal);
  return json.symbols;
}

export async function fetchSymbols(signal?: AbortSignal): Promise<SymbolRow[]> {
  const json = await getJson<{ symbols: SymbolRow[] }>("/symbols", signal);
  return json.symbols;
}

export type SymbolSearchResult = {
  symbol: string;
  yahoo: string;
  name: string;
  exchange: string | null;
  already_added: boolean;
};

export async function searchSymbols(q: string,
                                    signal?: AbortSignal): Promise<SymbolSearchResult[]> {
  const json = await getJson<{ results: SymbolSearchResult[] }>(
    `/symbols/search${query({ q })}`, signal);
  return json.results;
}

/**
 * FastAPI reports errors two different ways and both have to be readable.
 *
 * An HTTPException puts a string in `detail`; a 422 validation failure puts an array of
 * {loc, msg, ...} objects there instead. Interpolating that array straight into a message
 * rendered "[object Object]" on screen, which tells the user nothing at all.
 */
async function errorMessage(res: Response): Promise<string> {
  const body = await res.json().catch(() => null);
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((d: { msg?: string }) => d?.msg)
      .filter((m): m is string => typeof m === "string");
    if (parts.length) return parts.join("; ");
  }
  return `API returned ${res.status}`;
}

/** Adds the stock and returns once the row exists; the history download continues after. */
export async function addSymbol(
  symbol: string, name?: string, yahoo?: string,
): Promise<SymbolRow> {
  const res = await fetch(`${API_BASE}/symbols`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    // The Yahoo ticker comes from the search result rather than being rebuilt from the
    // symbol: the two differ for every listing outside the NSE, and guessing it wrong
    // adds a stock whose history can never download.
    body: JSON.stringify({
      symbol, name: name || undefined, yahoo: yahoo || undefined,
    }),
  });
  if (!res.ok) {
    throw new Error(await errorMessage(res));
  }
  return (await res.json()) as SymbolRow;
}

export async function fetchCompare(symbols: string[], limit = 120,
                                   signal?: AbortSignal): Promise<CompareEntry[]> {
  const json = await getJson<{ compare: CompareEntry[] }>(
    `/compare${query({ symbols: symbols.join(","), limit })}`, signal);
  return json.compare;
}

export async function fetchSummary(symbol: string,
                                   signal?: AbortSignal): Promise<Summary> {
  return getJson<Summary>(`/summary/${encodeURIComponent(symbol)}`, signal);
}

export async function fetchOutlook(signal?: AbortSignal): Promise<OutlookResponse> {
  return getJson<OutlookResponse>("/outlook", signal);
}

export async function fetchSentiment(signal?: AbortSignal): Promise<SentimentSummary[]> {
  const json = await getJson<{ symbols: SentimentSummary[] }>("/sentiment/summary", signal);
  return json.symbols;
}


export async function removeSymbol(symbol: string): Promise<void> {
  const res = await fetch(`${API_BASE}/symbols/${encodeURIComponent(symbol)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    throw new Error(await errorMessage(res));
  }
}
