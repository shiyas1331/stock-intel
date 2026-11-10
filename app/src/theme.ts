/** Shared palette. Lived in App.tsx while there was one screen; four screens need it. */
export const C = {
  bg: "#0E1116",
  card: "#171C23",
  line: "#242B35",
  text: "#E7ECF2",
  dim: "#8A95A3",
  up: "#3FBF86",
  down: "#F0685E",
  warn: "#D9A441",
  high: "#F0685E",
  medium: "#D9A441",
  low: "#6E7A89",
};

/** Up to four comparison series. Chosen to stay apart on a dark background and to remain
 * distinguishable for the common red/green colour-vision deficiencies, which rules out
 * pairing the usual up-green with a down-red here. */
export const SERIES_COLORS = ["#3FBF86", "#D9A441", "#5AA9E6", "#B57BE0"];

export const OUTLOOK_COLOR: Record<string, string> = {
  Bullish: C.up,
  Bearish: C.down,
  Neutral: C.dim,
};

export const SEVERITY_COLOR: Record<string, string> = {
  HIGH: C.high,
  MEDIUM: C.medium,
  LOW: C.low,
};

export const inr = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** "14:32" in the phone's own zone — bar timestamps arrive as UTC ISO strings. */
export function clock(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function dayAndClock(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return `${d.toLocaleDateString([], { day: "2-digit", month: "short" })} ${clock(iso)}`;
}
