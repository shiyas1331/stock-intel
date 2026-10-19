import { StatusBar } from "expo-status-bar";
import {
  ActivityIndicator,
  FlatList,
  RefreshControl,
  SafeAreaView,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { API_BASE, Bar } from "./src/api";
import { usePrices } from "./src/usePrices";

const C = {
  bg: "#0E1116",
  card: "#171C23",
  line: "#242B35",
  text: "#E7ECF2",
  dim: "#8A95A3",
  up: "#3FBF86",
  down: "#F0685E",
  warn: "#D9A441",
};

const inr = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function Row({ bar }: { bar: Bar }) {
  const change = bar.change_pct;
  const tone = change == null ? C.dim : change >= 0 ? C.up : C.down;
  const sign = change != null && change > 0 ? "+" : "";

  return (
    <View style={styles.row}>
      <View style={styles.rowLeft}>
        <Text style={styles.symbol}>{bar.symbol}</Text>
        <Text style={styles.sub}>
          {bar.sma_20 != null ? `SMA20 ${inr.format(bar.sma_20)}` : "—"}
        </Text>
      </View>
      <View style={styles.rowRight}>
        <Text style={styles.price}>₹{inr.format(bar.close)}</Text>
        <Text style={[styles.change, { color: tone }]}>
          {change == null ? "—" : `${sign}${change.toFixed(2)}%`}
        </Text>
      </View>
    </View>
  );
}

export default function App() {
  const { bars, error, updatedAt, loading, refresh } = usePrices();

  return (
    <SafeAreaView style={styles.safe}>
      <StatusBar style="light" />
      <View style={styles.header}>
        <Text style={styles.title}>Stock Intel</Text>
        <Text style={styles.headerSub}>
          {updatedAt
            ? `Updated ${updatedAt.toLocaleTimeString()} · ${bars.length} symbols`
            : "Connecting…"}
        </Text>
      </View>

      {error ? (
        <View style={styles.banner}>
          <Text style={styles.bannerTitle}>Cannot reach the API</Text>
          <Text style={styles.bannerBody}>
            {error}. Expecting it at {API_BASE} — check uvicorn is running.
          </Text>
        </View>
      ) : null}

      {loading && bars.length === 0 ? (
        <View style={styles.center}>
          <ActivityIndicator color={C.dim} />
        </View>
      ) : (
        <FlatList
          data={bars}
          keyExtractor={(b) => b.symbol}
          renderItem={({ item }) => <Row bar={item} />}
          ItemSeparatorComponent={() => <View style={styles.sep} />}
          contentContainerStyle={styles.list}
          refreshControl={
            <RefreshControl
              refreshing={false}
              onRefresh={refresh}
              tintColor={C.dim}
            />
          }
          ListEmptyComponent={
            <View style={styles.center}>
              <Text style={styles.sub}>
                No bars yet. Run the producer and the Spark job.
              </Text>
            </View>
          }
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: C.bg },
  header: {
    paddingHorizontal: 20,
    paddingTop: 12,
    paddingBottom: 16,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: C.line,
  },
  title: { color: C.text, fontSize: 26, fontWeight: "600", letterSpacing: -0.4 },
  headerSub: { color: C.dim, fontSize: 13, marginTop: 4 },
  banner: {
    backgroundColor: "#2A2015",
    borderLeftWidth: 3,
    borderLeftColor: C.warn,
    paddingVertical: 10,
    paddingHorizontal: 16,
  },
  bannerTitle: { color: C.warn, fontSize: 13, fontWeight: "600" },
  bannerBody: { color: C.dim, fontSize: 12, marginTop: 2, lineHeight: 17 },
  list: { paddingVertical: 4 },
  row: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingHorizontal: 20,
    paddingVertical: 13,
  },
  rowLeft: { gap: 3 },
  rowRight: { alignItems: "flex-end", gap: 3 },
  symbol: { color: C.text, fontSize: 16, fontWeight: "500" },
  sub: { color: C.dim, fontSize: 12 },
  price: { color: C.text, fontSize: 16, fontVariant: ["tabular-nums"] },
  change: { fontSize: 13, fontVariant: ["tabular-nums"] },
  sep: {
    height: StyleSheet.hairlineWidth,
    backgroundColor: C.line,
    marginLeft: 20,
  },
  center: { paddingTop: 60, alignItems: "center" },
});
