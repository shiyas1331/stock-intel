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

import { Alert } from "../api";
import { Palette, dayAndClock, severityColor, useTheme } from "../theme";

type Props = {
  alerts: Alert[];
  onSelect: (symbol: string) => void;
  onRefresh: () => void;
  onEndReached: () => void;
  loadingMore: boolean;
  loading: boolean;
  header?: ReactNode;
  total: number;
};

export function AlertsScreen({
  alerts, onSelect, onRefresh, onEndReached, loadingMore, loading, total, header,
}: Props) {
  const shownCount = alerts.length;
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  return (
    <View style={styles.screen}>
      {header}
      {loading && alerts.length === 0 ? (
        <SkeletonList rows={6} variant="alert" />
      ) : (
    <FlatList
      data={alerts}
      keyExtractor={(a) => `${a.symbol}-${a.ts}`}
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
          onPress={() => onSelect(item.symbol)}
          style={({ pressed }) => [styles.row, pressed && styles.rowPressed]}
        >
          <View style={styles.head}>
            <View style={styles.headLeft}>
              <View
                style={[styles.pill, { backgroundColor: severityColor(C, item.severity) }]}
              >
                <Text style={styles.pillText}>{item.severity}</Text>
              </View>
              <Text style={styles.symbol}>{item.symbol}</Text>
            </View>
            <Text style={styles.when}>{dayAndClock(item.ts)}</Text>
          </View>
          {/* The reason is the whole point: a score on its own tells the reader nothing. */}
          <Text style={styles.reason}>{item.reason ?? "unusual combination of features"}</Text>
        </Pressable>
      )}
      ListEmptyComponent={
        <View style={styles.center}>
          <Text style={styles.sub}>
            No alerts yet. Run `python -m ml.score_anomaly --backfill`, or stream with
            scoring enabled.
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
  row: { paddingHorizontal: 20, paddingVertical: 13, gap: 7 },
  rowPressed: { backgroundColor: C.card },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  headLeft: { flexDirection: "row", alignItems: "center", gap: 9 },
  pill: { paddingHorizontal: 7, paddingVertical: 2, borderRadius: 4 },
  pillText: { color: "#0E1116", fontSize: 10, fontWeight: "700", letterSpacing: 0.3 },
  symbol: { color: C.text, fontSize: 15, fontWeight: "500" },
  when: { color: C.dim, fontSize: 12, fontVariant: ["tabular-nums"] },
  reason: { color: C.dim, fontSize: 13, lineHeight: 18 },
  sub: { color: C.dim, fontSize: 12, textAlign: "center", paddingHorizontal: 32, lineHeight: 18 },
  sep: { height: StyleSheet.hairlineWidth, backgroundColor: C.line, marginLeft: 20 },
  center: { paddingTop: 60, alignItems: "center" },
});
