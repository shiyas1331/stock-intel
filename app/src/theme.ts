import { createContext, useContext } from "react";

/**
 * Two palettes with identical keys, so every component reads the same names and a screen
 * cannot be written for one theme only.
 *
 * The light values are not the dark ones inverted. Green and red both need more weight on
 * a pale background to reach the same contrast, and `dim` has to darken rather than
 * lighten — a literal inversion produces text that technically differs from the
 * background and is still unreadable.
 */
export type Palette = {
  bg: string;
  card: string;
  line: string;
  text: string;
  dim: string;
  up: string;
  down: string;
  warn: string;
  high: string;
  medium: string;
  low: string;
};

export const DARK: Palette = {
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

export const LIGHT: Palette = {
  bg: "#F6F7F9",
  card: "#FFFFFF",
  line: "#E1E5EA",
  text: "#10151B",
  dim: "#5F6B7A",
  up: "#0E8C5F",
  down: "#C8402F",
  warn: "#9A6B0E",
  high: "#C8402F",
  medium: "#9A6B0E",
  low: "#8A95A3",
};

/** "system" follows the OS, which is also what makes the choice survive a restart. */
export type ThemeMode = "system" | "light" | "dark";

export const ThemeContext = createContext<Palette>(DARK);
export const ThemeModeContext = createContext<{
  mode: ThemeMode;
  setMode: (mode: ThemeMode) => void;
  isDark: boolean;
}>({ mode: "system", setMode: () => undefined, isDark: true });

export function useTheme(): Palette {
  return useContext(ThemeContext);
}

export function useThemeMode() {
  return useContext(ThemeModeContext);
}

export function severityColor(C: Palette, severity: string): string {
  return { HIGH: C.high, MEDIUM: C.medium, LOW: C.low }[severity] ?? C.dim;
}

export function outlookColor(C: Palette, label: string): string {
  return { Bullish: C.up, Bearish: C.down, Neutral: C.dim }[label] ?? C.dim;
}

/** Comparison series. Fixed across themes: these identify stocks, not direction, and
 *  recolouring them per theme would make two screenshots disagree about which is which. */
export const SERIES_COLORS = ["#2E9E6B", "#C08A1E", "#3C84C4", "#9557C0"];

/**
 * Compact counts for the tab row: 2522 -> "2.5k".
 *
 * Showing the real total pushed the five tabs past the screen width and clipped the last
 * one. The honest number still has to fit, and at a glance "2.5k" carries the same
 * meaning — the exact figure is on the list's own footer.
 */
export function compactCount(n: number): string {
  if (n < 1000) return String(n);
  const thousands = n / 1000;
  return `${thousands >= 10 ? Math.round(thousands) : thousands.toFixed(1)}k`;
}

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
