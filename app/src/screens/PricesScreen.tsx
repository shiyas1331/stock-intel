import {
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { AlertSummary, Bar, SentimentSummary } from "../api";
import { PriceSort, sortBars } from "../sorting";
import { C, SEVERITY_COLOR, inr } from "../theme";

type Props = {
  bars: Bar[];
  sentiment: SentimentSummary[];
  alerts: AlertSummary[];
  sort: PriceSort;
  onSelect: (symbol: string) => void;
  onRefresh: () => void;
};

/**
 * Alert count for the symbol, coloured by the worst severity it has.
 *
 * The list is where someone starts, so it should say which symbols are worth opening.
 * Counts come from /alerts/summary rather than being tallied from the loaded alert rows:
 * the phone holds 60 of 873, so counting locally would understate most symbols.
 */
function AlertBadge({ summary }: { summary: AlertSummary | undefined }) {
  if (!summary || summary.total === 0) return null;
  const tone = summary.high > 0
    ? SEVERITY_COLOR.HIGH
    : summary.medium > 0 ? SEVERITY_COLOR.MEDIUM : SEVERITY_COLOR.LOW;
  return (
    <View style={[styles.badge, { borderColor: tone }]}>
      <Text style={[styles.badgeText, { color: tone }]}>{summary.total}</Text>
    </View>
  );
}

/** A small coloured dot carrying the symbol's average news polarity. */
function SentimentDot({ polarity }: { polarity: number | undefined }) {
  if (polarity == null) return null;
  // Below |0.15| FinBERT is mostly saying "neutral", so a strong colour would overstate it.
  const tone = polarity > 0.15 ? C.up : polarity < -0.15 ? C.down : C.low;
  return <View style={[styles.dot, { backgroundColor: tone }]} />;
}

export function PricesScreen({
  bars, sentiment, alerts, sort, onSelect, onRefresh,
}: Props) {
  const polarity = new Map(sentiment.map((s) => [s.symbol, s.avg_polarity]));
  const alertBy = new Map(alerts.map((a) => [a.symbol, a]));
  const ordered = sortBars(bars, sort);

  return (
    <FlatList
      data={ordered}
      keyExtractor={(b) => b.symbol}
      contentContainerStyle={styles.list}
      refreshControl={
        <RefreshControl refreshing={false} onRefresh={onRefresh} tintColor={C.dim} />
      }
      ItemSeparatorComponent={() => <View style={styles.sep} />}
      renderItem={({ item }) => {
        const change = item.change_pct;
        const tone = change == null ? C.dim : change >= 0 ? C.up : C.down;
        const sign = change != null && change > 0 ? "+" : "";
        return (
          <Pressable
            onPress={() => onSelect(item.symbol)}
            style={({ pressed }) => [styles.row, pressed && styles.rowPressed]}
          >
            <View style={styles.left}>
              <View style={styles.symbolRow}>
                <Text style={styles.symbol}>{item.symbol}</Text>
                <SentimentDot polarity={polarity.get(item.symbol)} />
                <AlertBadge summary={alertBy.get(item.symbol)} />
              </View>
              <Text style={styles.sub}>
                {item.sma_20 != null ? `SMA20 ${inr.format(item.sma_20)}` : "—"}
              </Text>
            </View>
            <View style={styles.right}>
              <Text style={styles.price}>₹{inr.format(item.close)}</Text>
              <Text style={[styles.change, { color: tone }]}>
                {change == null ? "—" : `${sign}${change.toFixed(2)}%`}
              </Text>
            </View>
          </Pressable>
        );
      }}
      ListEmptyComponent={
        <View style={styles.center}>
          <Text style={styles.sub}>No bars yet. Run the producer and the Spark job.</Text>
        </View>
      }
    />
  );
}

const styles = StyleSheet.create({
  list: { paddingVertical: 4 },
  row: {
    flexDirection: "row", justifyContent: "space-between", alignItems: "center",
    paddingHorizontal: 20, paddingVertical: 13,
  },
  rowPressed: { backgroundColor: C.card },
  left: { gap: 3 },
  right: { alignItems: "flex-end", gap: 3 },
  symbolRow: { flexDirection: "row", alignItems: "center", gap: 7 },
  symbol: { color: C.text, fontSize: 16, fontWeight: "500" },
  dot: { width: 7, height: 7, borderRadius: 4 },
  badge: {
    minWidth: 20, paddingHorizontal: 5, paddingVertical: 1, borderRadius: 9,
    borderWidth: 1, alignItems: "center",
  },
  badgeText: { fontSize: 10.5, fontWeight: "700", fontVariant: ["tabular-nums"] },
  sub: { color: C.dim, fontSize: 12 },
  price: { color: C.text, fontSize: 16, fontVariant: ["tabular-nums"] },
  change: { fontSize: 13, fontVariant: ["tabular-nums"] },
  sep: { height: StyleSheet.hairlineWidth, backgroundColor: C.line, marginLeft: 20 },
  center: { paddingTop: 60, alignItems: "center" },
});
