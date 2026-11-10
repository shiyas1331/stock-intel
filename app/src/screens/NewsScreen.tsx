import { ListFooter } from "../ListFooter";
import { SkeletonList } from "../Skeleton";
import { ReactNode, useMemo } from "react";
import {
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { NewsItem } from "../api";
import { Palette, dayAndClock, useTheme } from "../theme";

type Props = {
  news: NewsItem[];
  onRefresh: () => void;
  onEndReached: () => void;
  loadingMore: boolean;
  loading: boolean;
  header?: ReactNode;
  total: number;
  onOpen: (item: NewsItem) => void;
  showSymbol?: boolean;
};

/**
 * Colour follows FinBERT's own label, not the polarity number.
 *
 * Thresholding the polarity independently let the two disagree on screen: a headline
 * labelled "Neutral" with polarity +0.18 came out green, which reads as a rendering bug
 * to anyone looking at it. The label is the model's actual verdict, so it decides the
 * colour; the signed number beside it already carries the strength.
 */
function labelTone(C: Palette, label: string | null): string {
  if (label === "positive") return C.up;
  if (label === "negative") return C.down;
  return C.low;
}

export function NewsScreen({
  news, onRefresh, onOpen, onEndReached, loadingMore, loading, total, header, showSymbol = true,
}: Props) {
  const shownCount = news.length;
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  return (
    <View style={styles.screen}>
      {header}
      {loading && news.length === 0 ? (
        <SkeletonList rows={6} variant="news" />
      ) : (
    <FlatList
      data={news}
      keyExtractor={(n, i) => `${n.symbol}-${i}-${n.url.slice(-24)}`}
      contentContainerStyle={styles.list}
      onEndReached={onEndReached}
      // Fires when the end is within half a screen, so the next page is usually already
      // there by the time the reader arrives.
      onEndReachedThreshold={0.5}
      ListFooterComponent={
        <ListFooter shown={shownCount} total={total} loading={loadingMore} />
      }
      refreshControl={
        <RefreshControl refreshing={false} onRefresh={onRefresh} tintColor={C.dim} />
      }
      ItemSeparatorComponent={() => <View style={styles.sep} />}
      renderItem={({ item }) => (
        <Pressable
          onPress={() => onOpen(item)}
          style={({ pressed }) => [styles.row, pressed && styles.rowPressed]}
        >
          <View style={styles.head}>
            <View style={styles.headLeft}>
              <View
                style={[styles.bar, { backgroundColor: labelTone(C, item.sentiment_label) }]}
              />
              {showSymbol ? <Text style={styles.symbol}>{item.symbol}</Text> : null}
              <Text style={[styles.label, { color: labelTone(C, item.sentiment_label) }]}>
                {item.sentiment_label ?? "unscored"}
                {item.sentiment_score != null
                  ? ` ${item.sentiment_score >= 0 ? "+" : ""}${item.sentiment_score.toFixed(2)}`
                  : ""}
              </Text>
            </View>
            <Text style={styles.when}>{dayAndClock(item.published_at)}</Text>
          </View>
          <Text style={styles.title}>{item.title}</Text>
          {item.source ? <Text style={styles.source}>{item.source}</Text> : null}
        </Pressable>
      )}
      ListEmptyComponent={
        <View style={styles.center}>
          <Text style={styles.sub}>
            No scored headlines. Run the news fetcher, then
            `python -m ml.score_sentiment`.
          </Text>
        </View>
      }
        />
      )}
    </View>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  screen: { flex: 1 },
  list: { paddingVertical: 4 },
  row: { paddingHorizontal: 20, paddingVertical: 13, gap: 6 },
  rowPressed: { backgroundColor: C.card },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  headLeft: { flexDirection: "row", alignItems: "center", gap: 8 },
  bar: { width: 3, height: 13, borderRadius: 2 },
  symbol: { color: C.text, fontSize: 13, fontWeight: "600" },
  label: { fontSize: 11, textTransform: "capitalize", fontVariant: ["tabular-nums"] },
  when: { color: C.dim, fontSize: 11, fontVariant: ["tabular-nums"] },
  title: { color: C.text, fontSize: 14, lineHeight: 19 },
  source: { color: C.dim, fontSize: 11 },
  sub: { color: C.dim, fontSize: 12, textAlign: "center", paddingHorizontal: 32, lineHeight: 18 },
  sep: { height: StyleSheet.hairlineWidth, backgroundColor: C.line, marginLeft: 20 },
  center: { paddingTop: 60, alignItems: "center" },
});
