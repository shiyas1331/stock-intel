import { useCallback, useEffect, useState } from "react";
import {
  ActivityIndicator,
  BackHandler,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { StatusBar } from "expo-status-bar";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";

import {
  API_BASE,
  NewsItem,
  OutlookResponse,
  SentimentLabel,
  Severity,
  fetchAlertSummary,
  fetchAlerts,
  fetchNews,
  fetchOutlook,
  fetchSentiment,
  fetchSymbols,
} from "./src/api";
import { Choice, FilterBar } from "./src/FilterBar";
import { PRICE_SORTS, PriceSort } from "./src/sorting";
import { AlertsScreen } from "./src/screens/AlertsScreen";
import { CompareScreen } from "./src/screens/CompareScreen";
import { ArticleScreen } from "./src/screens/ArticleScreen";
import { NewsScreen } from "./src/screens/NewsScreen";
import { OutlookScreen } from "./src/screens/OutlookScreen";
import { PricesScreen } from "./src/screens/PricesScreen";
import { SymbolScreen } from "./src/screens/SymbolScreen";
import { C, SEVERITY_COLOR, clock } from "./src/theme";
import {
  useAlertNotifications,
  useNotificationNavigation,
} from "./src/useAlertNotifications";
import { usePolling } from "./src/usePolling";
import { usePrices } from "./src/usePrices";

type Tab = "prices" | "outlook" | "compare" | "alerts" | "news";
const TABS: { key: Tab; label: string }[] = [
  { key: "prices", label: "Prices" },
  { key: "outlook", label: "Outlook" },
  { key: "compare", label: "Compare" },
  { key: "alerts", label: "Alerts" },
  { key: "news", label: "News" },
];

const EMPTY_OUTLOOK: OutlookResponse = {
  model: {
    version: null, horizon_min: null, accuracy_pct: null, auc: null,
    beats_majority_baseline: null,
  },
  disclaimer: "Educational project. Not investment advice.",
  outlook: [],
};

// null means "no filter", which is why the chip values are nullable.
const SEVERITIES: Choice<Severity | null>[] = [
  { value: null, label: "All" },
  { value: "HIGH", label: "High", tint: SEVERITY_COLOR.HIGH },
  { value: "MEDIUM", label: "Medium", tint: SEVERITY_COLOR.MEDIUM },
  { value: "LOW", label: "Low", tint: SEVERITY_COLOR.LOW },
];

const LABELS: Choice<SentimentLabel | null>[] = [
  { value: null, label: "All" },
  { value: "positive", label: "Positive", tint: C.up },
  { value: "negative", label: "Negative", tint: C.down },
  { value: "neutral", label: "Neutral", tint: C.low },
];

/**
 * Android 15 forces edge-to-edge, so the system bars draw over the app and the insets have
 * to be applied by hand. react-native's own SafeAreaView is a no-op on Android (it only
 * ever worked on iOS), which put the title under the status-bar clock and clipped the last
 * row behind the navigation bar.
 */
export default function App() {
  return (
    <SafeAreaProvider>
      <Shell />
    </SafeAreaProvider>
  );
}

function Shell() {
  const [tab, setTab] = useState<Tab>("prices");
  // A selected symbol overlays the tabs rather than replacing them. One piece of state is
  // enough for this depth; a navigation library would be more moving parts than screens.
  const [symbol, setSymbol] = useState<string | null>(null);
  // An open article covers the whole shell, including the header, so the publisher's page
  // gets the full screen and the app's own chrome does not compete with theirs.
  const [article, setArticle] = useState<NewsItem | null>(null);
  const [sort, setSort] = useState<PriceSort>("symbol");
  const [severity, setSeverity] = useState<Severity | null>(null);
  const [label, setLabel] = useState<SentimentLabel | null>(null);

  const prices = usePrices();
  // The filters are in `deps`, so changing a chip refetches at once rather than waiting
  // out the poll interval.
  const alerts = usePolling(
    (s) => fetchAlerts({ severity: severity ?? undefined }, s), [], [severity]);
  const news = usePolling(
    (s) => fetchNews({ label: label ?? undefined }, s), [], [label]);
  const sentiment = usePolling(fetchSentiment, []);
  const alertSummary = usePolling(fetchAlertSummary, []);
  const outlook = usePolling(fetchOutlook, EMPTY_OUTLOOK);
  const symbols = usePolling(fetchSymbols, []);

  // Fed from the unfiltered alert poll, not the tab's filtered view: a notification
  // should not depend on which severity chip happens to be selected.
  const allAlerts = usePolling((s) => fetchAlerts({ limit: 60 }, s), []);
  useAlertNotifications(allAlerts.data);

  // Tapping an alert should land on that symbol, not the home screen. Closing any open
  // article too, so the detail screen is actually what comes up.
  const openSymbol = useCallback((symbol: string) => {
    setArticle(null);
    setSymbol(symbol);
  }, []);
  useNotificationNavigation(openSymbol);

  /**
   * Android's hardware back must unwind the same way the on-screen "‹ Back" does.
   * Without this it fell straight through to the OS and closed the app from the symbol
   * and article screens, which on Android reads as a broken app rather than a missing
   * feature.
   *
   * Returning false hands the press to the next handler and finally to the OS, so at the
   * tab root back still exits — which is what an Android user expects there. ArticleScreen
   * registers its own handler for WebView history; being mounted later it is asked first,
   * and returns false once the page has nowhere left to go back to.
   */
  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      if (article) {
        setArticle(null);
        return true;
      }
      if (symbol) {
        setSymbol(null);
        return true;
      }
      return false;
    });
    return () => sub.remove();
  }, [article, symbol]);

  // Pull-to-refresh pulls everything that tab shows, not just its main list: on Prices the
  // badges and dots come from two other endpoints, and refreshing only the prices would
  // leave them visibly stale next to freshly updated numbers.
  const refreshPrices = () => {
    prices.refresh();
    sentiment.refresh();
    alertSummary.refresh();
    symbols.refresh();
  };

  // Alerts and news are historical, so only the price poll says the pipeline is alive.
  const error =
    prices.error ?? alerts.error ?? news.error ?? sentiment.error ?? outlook.error;
  const booting = prices.loading && prices.bars.length === 0;

  const counts: Record<Tab, number> = {
    prices: prices.bars.length,
    outlook: outlook.data.outlook.length,
    // No count: "Compare 15" would suggest fifteen comparisons rather than fifteen
    // choices, and the tab is an action rather than a list.
    compare: 0,
    alerts: alerts.data.length,
    news: news.data.length,
  };

  if (article) {
    return (
      <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
        <StatusBar style="light" />
        <ArticleScreen item={article} onClose={() => setArticle(null)} />
      </SafeAreaView>
    );
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
      <StatusBar style="light" />

      <View style={styles.header}>
        {symbol ? (
          <Pressable onPress={() => setSymbol(null)} hitSlop={12}>
            <Text style={styles.back}>‹ Back</Text>
          </Pressable>
        ) : null}
        <Text style={styles.title}>{symbol ?? "Stock Intel"}</Text>
        <Text style={styles.headerSub}>
          {symbol
            ? "Price, alerts and headlines"
            : prices.updatedAt
              ? `Updated ${clock(prices.updatedAt.toISOString())} · ${prices.bars.length} symbols`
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

      {symbol ? (
        <SymbolScreen symbol={symbol} onOpen={setArticle} />
      ) : booting ? (
        <View style={styles.center}>
          <ActivityIndicator color={C.dim} />
        </View>
      ) : (
        <>
          <View style={styles.tabs}>
            {TABS.map((t) => (
              <Pressable
                key={t.key}
                onPress={() => setTab(t.key)}
                style={[styles.tab, tab === t.key && styles.tabActive]}
              >
                <Text style={[styles.tabText, tab === t.key && styles.tabTextActive]}>
                  {t.label}
                  {counts[t.key] ? ` ${counts[t.key]}` : ""}
                </Text>
              </Pressable>
            ))}
          </View>

          {tab === "prices" ? (
            <>
              <FilterBar choices={PRICE_SORTS} value={sort} onChange={setSort} />
              <PricesScreen
                bars={prices.bars}
                sentiment={sentiment.data}
                alerts={alertSummary.data}
                sort={sort}
                symbols={symbols.data}
                onSelect={setSymbol}
                onRefresh={refreshPrices}
              />
            </>
          ) : tab === "outlook" ? (
            <OutlookScreen
              outlook={outlook.data.outlook}
              model={outlook.data.model}
              disclaimer={outlook.data.disclaimer}
              onSelect={setSymbol}
              onRefresh={outlook.refresh}
            />
          ) : tab === "compare" ? (
            <CompareScreen bars={prices.bars} onSelect={setSymbol} />
          ) : tab === "alerts" ? (
            <>
              <FilterBar choices={SEVERITIES} value={severity} onChange={setSeverity} />
              <AlertsScreen
                alerts={alerts.data}
                onSelect={setSymbol}
                onRefresh={alerts.refresh}
              />
            </>
          ) : (
            <>
              <FilterBar choices={LABELS} value={label} onChange={setLabel} />
              <NewsScreen
                news={news.data}
                onRefresh={news.refresh}
                onOpen={setArticle}
              />
            </>
          )}
        </>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: C.bg },
  header: {
    paddingHorizontal: 20, paddingTop: 12, paddingBottom: 14,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.line,
  },
  back: { color: C.dim, fontSize: 14, marginBottom: 4 },
  title: { color: C.text, fontSize: 26, fontWeight: "600", letterSpacing: -0.4 },
  headerSub: { color: C.dim, fontSize: 13, marginTop: 4 },
  banner: {
    backgroundColor: "#2A2015", borderLeftWidth: 3, borderLeftColor: C.warn,
    paddingVertical: 10, paddingHorizontal: 16,
  },
  bannerTitle: { color: C.warn, fontSize: 13, fontWeight: "600" },
  bannerBody: { color: C.dim, fontSize: 12, marginTop: 2, lineHeight: 17 },
  tabs: {
    flexDirection: "row", gap: 8, paddingHorizontal: 16, paddingVertical: 10,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.line,
  },
  tab: { paddingHorizontal: 14, paddingVertical: 7, borderRadius: 16, backgroundColor: C.card },
  tabActive: { backgroundColor: C.text },
  tabText: { color: C.dim, fontSize: 13, fontWeight: "500" },
  tabTextActive: { color: C.bg },
  center: { paddingTop: 60, alignItems: "center" },
});
