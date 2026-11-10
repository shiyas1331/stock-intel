import { SkeletonList } from "../Skeleton";
import { useMemo } from "react";
import { FlatList, Pressable, RefreshControl, StyleSheet, Text, View } from "react-native";

import { ModelMeta, Outlook } from "../api";
import { Arrow, Mood, ProbBar } from "../OutlookIcons";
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
        const up = item.forecast?.direction === "UP";
        const polarity = item.sentiment?.avg_polarity ?? 0;
        // The same cut-points the API labels headlines with, so the face on this row and
        // the word on the news row never disagree about the same number.
        const mood = polarity > 0.05 ? "positive" : polarity < -0.05 ? "negative"
                                                                    : "neutral";
        const moodTone = polarity > 0.05 ? C.up : polarity < -0.05 ? C.down : C.dim;
        return (
          <Pressable
            onPress={() => onSelect(item.symbol)}
            style={({ pressed }) => [styles.row, pressed && styles.rowPressed]}
          >
            {/*
              A coloured edge rather than a tinted row. Washing the whole row in green or
              red would say the verdict is worth more than it is — this model is not
              significantly better than always guessing DOWN — and sixteen tinted rows
              in a column stop reading as information at all.
            */}
            <View style={[styles.edge, { backgroundColor: tone }]} />

            <View style={styles.body}>
              <View style={styles.head}>
                <View style={styles.headLeft}>
                  <Text style={styles.symbol}>{item.symbol}</Text>
                  <Text style={styles.name} numberOfLines={1}>{item.name}</Text>
                </View>
                <View style={[styles.pill, { borderColor: tone, backgroundColor: tone + "1A" }]}>
                  <Text style={[styles.pillText, { color: tone }]}>{item.label}</Text>
                </View>
              </View>

              <View style={styles.signals}>
                <View style={styles.signal}>
                  {item.forecast ? (
                    <>
                      <Arrow up={up} color={up ? C.up : C.down} />
                      <Text style={[styles.signalValue, { color: up ? C.up : C.down }]}>
                        {(item.forecast.prob_up * 100).toFixed(0)}%
                      </Text>
                      <ProbBar
                        probUp={item.forecast.prob_up}
                        color={up ? C.up : C.down}
                        line={C.line}
                      />
                    </>
                  ) : (
                    <Text style={styles.absent}>no forecast</Text>
                  )}
                </View>

                <View style={styles.signal}>
                  {item.sentiment ? (
                    <>
                      <Mood tone={mood} color={moodTone} />
                      <Text style={[styles.signalValue, { color: moodTone }]}>
                        {polarity >= 0 ? "+" : ""}{polarity.toFixed(2)}
                      </Text>
                      <Text style={styles.signalMeta}>
                        {item.sentiment.headlines}
                      </Text>
                    </>
                  ) : (
                    <Text style={styles.absent}>no news</Text>
                  )}
                </View>
              </View>
            </View>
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
  row: { flexDirection: "row", alignItems: "stretch" },
  rowPressed: { backgroundColor: C.card },
  edge: { width: 3 },
  body: { flex: 1, paddingHorizontal: 17, paddingVertical: 13, gap: 9 },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12 },
  headLeft: { flexDirection: "row", alignItems: "baseline", gap: 8, flex: 1 },
  symbol: { color: C.text, fontSize: 16, fontWeight: "500" },
  name: { color: C.dim, fontSize: 12, flexShrink: 1 },
  pill: {
    paddingHorizontal: 9, paddingVertical: 3, borderRadius: 11, borderWidth: 1,
  },
  pillText: { fontSize: 11, fontWeight: "700", letterSpacing: 0.2 },
  // Two fixed-width columns, so the arrows and faces line up down the list and can be
  // compared between symbols without reading every row.
  signals: { flexDirection: "row", gap: 18 },
  signal: { flexDirection: "row", alignItems: "center", gap: 6, minWidth: 128 },
  signalValue: {
    fontSize: 12.5, fontWeight: "600", fontVariant: ["tabular-nums"], minWidth: 36,
  },
  signalMeta: { color: C.dim, fontSize: 11, fontVariant: ["tabular-nums"] },
  absent: { color: C.dim, fontSize: 12, fontStyle: "italic" },
  sep: { height: StyleSheet.hairlineWidth, backgroundColor: C.line, marginLeft: 20 },
  center: { paddingTop: 60, alignItems: "center", paddingHorizontal: 32 },
});
