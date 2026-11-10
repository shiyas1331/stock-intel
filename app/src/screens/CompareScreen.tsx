import { useMemo, useState } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";

import { Bar, CompareEntry, fetchCompare } from "../api";
import { CompareChart } from "../CompareChart";
import { SkeletonCompare } from "../Skeleton";
import { Palette, SERIES_COLORS, inr, outlookColor, useTheme } from "../theme";
import { usePolling } from "../usePolling";

type Props = { bars: Bar[]; onSelect: (symbol: string) => void };

const MIN_PICKED = 2;
const MAX_PICKED = 4;

/** Rows of the table, in the order they read best: identity, then move, then signals. */
const ROWS: { key: string; label: string; of: (e: CompareEntry) => string }[] = [
  { key: "close", label: "Price", of: (e) => (e.close == null ? "—" : `₹${inr.format(e.close)}`) },
  {
    key: "window", label: "Window", of: (e) =>
      e.window_change_pct == null ? "—"
        : `${e.window_change_pct >= 0 ? "+" : ""}${e.window_change_pct.toFixed(2)}%`,
  },
  { key: "alerts", label: "Alerts", of: (e) => `${e.alerts.total} (${e.alerts.high} high)` },
  {
    key: "news", label: "News", of: (e) =>
      e.sentiment == null ? "—"
        : `${e.sentiment.avg_polarity >= 0 ? "+" : ""}${e.sentiment.avg_polarity.toFixed(2)}`,
  },
  {
    key: "forecast", label: "Forecast", of: (e) =>
      e.forecast == null ? "—"
        : `${e.forecast.direction} ${(e.forecast.prob_up * 100).toFixed(0)}%`,
  },
  { key: "outlook", label: "Outlook", of: (e) => e.outlook ?? "—" },
];

export function CompareScreen({ bars, onSelect }: Props) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  const symbols = bars.map((b) => b.symbol).sort();
  const [picked, setPicked] = useState<string[]>(symbols.slice(0, 2));

  const toggle = (symbol: string) => {
    setPicked((current) => {
      if (current.includes(symbol)) {
        // Never fall below two: one stock is not a comparison, and the endpoint rejects it.
        return current.length <= MIN_PICKED ? current : current.filter((s) => s !== symbol);
      }
      // At the cap, the oldest choice makes way, so tapping a fifth does something
      // sensible rather than nothing.
      return current.length >= MAX_PICKED
        ? [...current.slice(1), symbol]
        : [...current, symbol];
    });
  };

  const key = picked.join(",");
  const compare = usePolling(
    (s) => fetchCompare(picked, 120, s), [] as CompareEntry[], [key]);
  const data = compare.data;

  return (
    <ScrollView
      contentContainerStyle={styles.body}
      refreshControl={
        <RefreshControl refreshing={false} onRefresh={compare.refresh} tintColor={C.dim} />
      }
    >
      <Text style={styles.hint}>
        Pick {MIN_PICKED}–{MAX_PICKED} stocks. Lines are rebased to 100 at the start of the
        window, so a ₹262 stock and a ₹11,000 one can be compared on the same axis.
      </Text>

      <View style={styles.picker}>
        {symbols.map((symbol) => {
          const index = picked.indexOf(symbol);
          const on = index >= 0;
          const tint = on ? SERIES_COLORS[index % SERIES_COLORS.length] : C.line;
          return (
            <Pressable
              key={symbol}
              onPress={() => toggle(symbol)}
              style={[styles.chip, on && { borderColor: tint, backgroundColor: C.card }]}
            >
              {on ? <View style={[styles.dot, { backgroundColor: tint }]} /> : null}
              <Text style={[styles.chipText, on && { color: C.text }]}>{symbol}</Text>
            </Pressable>
          );
        })}
      </View>

      {data.length === 0 ? (
        <SkeletonCompare />
      ) : (
        <>
          <CompareChart data={data} />

          <View style={styles.legend}>
            {data.map((e, i) => (
              <Pressable
                key={e.symbol}
                onPress={() => onSelect(e.symbol)}
                style={styles.legendItem}
              >
                <View
                  style={[styles.swatch,
                          { backgroundColor: SERIES_COLORS[i % SERIES_COLORS.length] }]}
                />
                <Text style={styles.legendText}>{e.symbol}</Text>
              </Pressable>
            ))}
          </View>

          <View style={styles.table}>
            <View style={styles.headRow}>
              <Text style={[styles.cell, styles.rowLabel]} />
              {data.map((e) => (
                <Text key={e.symbol} style={[styles.cell, styles.headCell]} numberOfLines={1}>
                  {e.symbol}
                </Text>
              ))}
            </View>
            {ROWS.map((row) => (
              <View key={row.key} style={styles.tableRow}>
                <Text style={[styles.cell, styles.rowLabel]}>{row.label}</Text>
                {data.map((e) => {
                  const value = row.of(e);
                  const tone =
                    row.key === "outlook" ? outlookColor(C, value) ?? C.text
                      : row.key === "window" && e.window_change_pct != null
                        ? e.window_change_pct >= 0 ? C.up : C.down
                        : C.text;
                  return (
                    <Text key={e.symbol} style={[styles.cell, { color: tone }]}>
                      {value}
                    </Text>
                  );
                })}
              </View>
            ))}
          </View>
        </>
      )}
    </ScrollView>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  body: { padding: 16, paddingBottom: 32, gap: 12 },
  hint: { color: C.dim, fontSize: 11.5, lineHeight: 16 },
  picker: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
  chip: {
    flexDirection: "row", alignItems: "center", gap: 5,
    paddingHorizontal: 9, paddingVertical: 5, borderRadius: 13,
    borderWidth: StyleSheet.hairlineWidth, borderColor: C.line, backgroundColor: C.bg,
  },
  dot: { width: 6, height: 6, borderRadius: 3 },
  chipText: { color: C.dim, fontSize: 11.5, fontWeight: "500" },
  empty: { color: C.dim, fontSize: 12, paddingVertical: 24, textAlign: "center" },
  legend: { flexDirection: "row", flexWrap: "wrap", gap: 14, marginTop: 2 },
  legendItem: { flexDirection: "row", alignItems: "center", gap: 6 },
  swatch: { width: 11, height: 2.5, borderRadius: 2 },
  legendText: { color: C.dim, fontSize: 11.5 },
  table: {
    marginTop: 6, borderWidth: StyleSheet.hairlineWidth, borderColor: C.line,
    borderRadius: 10, overflow: "hidden",
  },
  headRow: { flexDirection: "row", backgroundColor: C.card, paddingVertical: 9 },
  tableRow: {
    flexDirection: "row", paddingVertical: 9,
    borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: C.line,
  },
  cell: { flex: 1, color: C.text, fontSize: 12, textAlign: "right", paddingHorizontal: 6,
          fontVariant: ["tabular-nums"] },
  headCell: { fontWeight: "700", color: C.text },
  rowLabel: { flex: 0.8, color: C.dim, textAlign: "left", fontWeight: "500" },
});
