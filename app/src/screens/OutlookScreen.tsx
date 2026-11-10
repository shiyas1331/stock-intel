import { SkeletonList } from "../Skeleton";
import { useMemo } from "react";
import { FlatList, Pressable, RefreshControl, StyleSheet, Text, View } from "react-native";

import { ModelMeta, Outlook } from "../api";
import { Palette, outlookColor, useTheme } from "../theme";

type Props = {
  outlook: Outlook[];
  model: ModelMeta;
  disclaimer: string;
  onSelect: (symbol: string) => void;
  onRefresh: () => void;
};

/**
 * The outlook label, with the two signals that produced it shown beside it.
 *
 * The components are not decoration. The direction model scores 51.8% against a 51.1%
 * majority baseline — an edge that is not statistically significant — so a bare
 * "Bullish" would claim far more than the pipeline can support. Showing the forecast
 * probability and the sentiment next to the verdict lets a reader see which signal moved
 * it, and the header states the measured accuracy rather than leaving it to be assumed.
 */
export function OutlookScreen({ outlook, model, disclaimer, onSelect, onRefresh }: Props) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  if (outlook.length === 0) {
    return <SkeletonList rows={6} variant="outlook" />;
  }

  return (
    <FlatList
      data={outlook}
      keyExtractor={(o) => o.symbol}
      contentContainerStyle={styles.list}
      refreshControl={
        <RefreshControl refreshing={false} onRefresh={onRefresh} tintColor={C.dim} />
      }
      ItemSeparatorComponent={() => <View style={styles.sep} />}
      ListHeaderComponent={
        <View style={styles.note}>
          <Text style={styles.noteText}>
            {model.accuracy_pct != null
              ? `Direction model: ${model.accuracy_pct}% accurate over ${model.horizon_min} minutes on held-out data` +
                (model.beats_majority_baseline === false
                  ? ", not significantly better than always predicting DOWN."
                  : ".")
              : "Direction model accuracy unavailable."}
          </Text>
          <Text style={styles.noteText}>{disclaimer}</Text>
        </View>
      }
      renderItem={({ item }) => {
        const tone = outlookColor(C, item.label);
        return (
          <Pressable
            onPress={() => onSelect(item.symbol)}
            style={({ pressed }) => [styles.row, pressed && styles.rowPressed]}
          >
            <View style={styles.head}>
              <View style={styles.headLeft}>
                <Text style={styles.symbol}>{item.symbol}</Text>
                <Text style={styles.name} numberOfLines={1}>{item.name}</Text>
              </View>
              <View style={[styles.pill, { borderColor: tone }]}>
                <Text style={[styles.pillText, { color: tone }]}>{item.label}</Text>
              </View>
            </View>
            <Text style={styles.components}>
              {item.forecast
                ? `forecast ${item.forecast.direction} ${(item.forecast.prob_up * 100).toFixed(0)}%`
                : "no forecast"}
              {"   ·   "}
              {item.sentiment
                ? `news ${item.sentiment.avg_polarity >= 0 ? "+" : ""}${item.sentiment.avg_polarity.toFixed(2)} (${item.sentiment.headlines})`
                : "no news"}
            </Text>
          </Pressable>
        );
      }}
      ListEmptyComponent={
        <View style={styles.center}>
          <Text style={styles.noteText}>
            No outlook yet. Needs forecasts and scored headlines.
          </Text>
        </View>
      }
    />
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  list: { paddingBottom: 8 },
  note: {
    paddingHorizontal: 20, paddingVertical: 12, gap: 4,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.line,
  },
  noteText: { color: C.dim, fontSize: 11.5, lineHeight: 16 },
  row: { paddingHorizontal: 20, paddingVertical: 13, gap: 6 },
  rowPressed: { backgroundColor: C.card },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12 },
  headLeft: { flexDirection: "row", alignItems: "baseline", gap: 8, flex: 1 },
  symbol: { color: C.text, fontSize: 16, fontWeight: "500" },
  name: { color: C.dim, fontSize: 12, flexShrink: 1 },
  pill: {
    paddingHorizontal: 9, paddingVertical: 3, borderRadius: 11, borderWidth: 1,
  },
  pillText: { fontSize: 11, fontWeight: "700", letterSpacing: 0.2 },
  components: { color: C.dim, fontSize: 12, fontVariant: ["tabular-nums"] },
  sep: { height: StyleSheet.hairlineWidth, backgroundColor: C.line, marginLeft: 20 },
  center: { paddingTop: 60, alignItems: "center", paddingHorizontal: 32 },
});
