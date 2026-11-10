// null means "no filter", which is why the chip values are nullable. Built from the
// palette inside the component, since the tints have to follow the theme.
const SEVERITY_CHOICES: { value: Severity | null; label: string; tint?: keyof Palette }[] = [
  { value: null, label: "All" },
  { value: "HIGH", label: "High", tint: "high" },
  { value: "MEDIUM", label: "Medium", tint: "medium" },
  { value: "LOW", label: "Low", tint: "low" },
];

const LABEL_CHOICES: { value: SentimentLabel | null; label: string; tint?: keyof Palette }[] = [
  { value: null, label: "All" },
  { value: "positive", label: "Positive", tint: "up" },
  { value: "negative", label: "Negative", tint: "down" },
  { value: "neutral", label: "Neutral", tint: "low" },
];

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  BackHandler,
  useColorScheme,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { StatusBar } from "expo-status-bar";
import {
  SafeAreaProvider,
  SafeAreaView,
  useSafeAreaInsets,
} from "react-native-safe-area-context";

import {
  API_BASE,
  NewsItem,
  OutlookResponse,
  SentimentLabel,
  Severity,
  Alert,
  fetchAlertSummary,
  fetchAlerts,
  fetchAlertsPage,
  fetchNews,
  fetchNewsPage,
  fetchOutlook,
  fetchSentiment,
  fetchSymbols,
} from "./src/api";
import { Choice, FilterBar } from "./src/FilterBar";
import { PRICE_SORTS, PriceSort } from "./src/sorting";
import { CollapsibleBar } from "./src/CollapsibleBar";
import { StaggeredRow } from "./src/StaggeredRow";
import { SearchField } from "./src/SearchField";
import { Appear, useRetained } from "./src/Appear";
import { SkeletonList } from "./src/Skeleton";
import { AlertsScreen } from "./src/screens/AlertsScreen";
import { CompareScreen } from "./src/screens/CompareScreen";
import { ArticleScreen } from "./src/screens/ArticleScreen";
import { NewsScreen } from "./src/screens/NewsScreen";
import { OutlookScreen } from "./src/screens/OutlookScreen";
import { PricesScreen } from "./src/screens/PricesScreen";
import { SymbolScreen } from "./src/screens/SymbolScreen";
import { Palette, clock, severityColor, useTheme , DARK, LIGHT, ThemeContext, ThemeModeContext, ThemeMode, useThemeMode, compactCount } from "./src/theme";
import {
  useAlertNotifications,
  useNotificationNavigation,
} from "./src/useAlertNotifications";
import { usePagedList } from "./src/usePagedList";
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


/**
 * Android 15 forces edge-to-edge, so the system bars draw over the app and the insets have
 * to be applied by hand. react-native's own SafeAreaView is a no-op on Android (it only
 * ever worked on iOS), which put the title under the status-bar clock and clipped the last
 * row behind the navigation bar.
 */
export default function App() {
  const [mode, setMode] = useState<ThemeMode>("system");
  const system = useColorScheme();
  // "system" is the default and the only setting that survives a restart, since it is the
  // OS holding it. A manual choice lasts the session; persisting it would mean adding a
  // storage module for one boolean.
  const isDark = mode === "system" ? system !== "light" : mode === "dark";
  const palette = isDark ? DARK : LIGHT;

  return (
    <ThemeModeContext.Provider value={{ mode, setMode, isDark }}>
      <ThemeContext.Provider value={palette}>
        <SafeAreaProvider>
          <Shell />
        </SafeAreaProvider>
      </ThemeContext.Provider>
    </ThemeModeContext.Provider>
  );
}

const MODE_ORDER: ThemeMode[] = ["system", "light", "dark"];
const MODE_LABEL: Record<ThemeMode, string> = {
  system: "Auto", light: "Light", dark: "Dark",
};

/** Cycles Auto -> Light -> Dark. Three states, so one control is enough for all of them. */
function ThemeToggle() {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);
  const { mode, setMode } = useThemeMode();
  return (
    <Pressable
      onPress={() => setMode(MODE_ORDER[(MODE_ORDER.indexOf(mode) + 1) % MODE_ORDER.length])}
      hitSlop={10}
      accessibilityRole="button"
      accessibilityLabel={`Theme: ${MODE_LABEL[mode]}. Tap to change.`}
      style={styles.themeButton}
    >
      <Text style={styles.themeText}>{MODE_LABEL[mode]}</Text>
    </Pressable>
  );
}

/**
 * Header for an overlaid screen: a back affordance that is actually a target.
 *
 * The old "‹ Back" was 11pt text in the corner with a hit area to match. This is a round
 * 36pt button — above the 44pt-with-hitSlop people can reliably hit — sitting on the same
 * line as the title rather than stacked above it, so the eye finds the title first and
 * the control sits where a thumb already is.
 */
function ScreenHeader({ title, subtitle, onBack }: {
  title: string; subtitle?: string; onBack: () => void;
}) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  return (
    <View style={styles.screenHeader}>
      <Pressable
        onPress={onBack}
        hitSlop={10}
        accessibilityRole="button"
        accessibilityLabel="Back"
        style={({ pressed }) => [styles.backButton, pressed && styles.backPressed]}
      >
        <Text style={styles.backChevron}>‹</Text>
      </Pressable>
      <View style={styles.screenHeaderText}>
        <Text style={styles.screenTitle} numberOfLines={1}>{title}</Text>
        {subtitle ? <Text style={styles.headerSub}>{subtitle}</Text> : null}
      </View>
    </View>
  );
}

function Shell() {
  const C = useTheme();
  const { isDark } = useThemeMode();
  // The overlays are absolutely positioned, so they sit outside SafeAreaView's padding and
  // would otherwise draw their header over the status-bar clock. They need the insets
  // applied directly.
  const insets = useSafeAreaInsets();
  const styles = useMemo(() => makeStyles(C), [C]);

  const severityChoices = useMemo<Choice<Severity | null>[]>(
    () => SEVERITY_CHOICES.map((c) => ({ ...c, tint: c.tint ? C[c.tint] : undefined })), [C]);
  const labelChoices = useMemo<Choice<SentimentLabel | null>[]>(
    () => LABEL_CHOICES.map((c) => ({ ...c, tint: c.tint ? C[c.tint] : undefined })), [C]);

  const [tab, setTab] = useState<Tab>("prices");
  // The tab still fading out, if any. Without it a switch would unmount the outgoing
  // screen on the spot and there would be nothing left to animate away.
  const [leavingTab, setLeavingTab] = useState<Tab | null>(null);
  const drawnTab = useRef<Tab>(tab);
  useEffect(() => {
    if (drawnTab.current === tab) return;
    setLeavingTab(drawnTab.current);
    drawnTab.current = tab;
  }, [tab]);
  // Both start closed: the content is what someone came for, and the controls are one tap
  // away with the current choice still on screen.
  const [tabsOpen, setTabsOpen] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [listSearch, setListSearch] = useState("");
  // The Prices search is a different search — it looks up companies to add, rather than
  // filtering rows already on screen — but it occupies the same slot, so the shell owns
  // the text for both and hands this one down.
  const [priceQuery, setPriceQuery] = useState("");
  // A selected symbol overlays the tabs rather than replacing them. One piece of state is
  // enough for this depth; a navigation library would be more moving parts than screens.
  const [symbol, setSymbol] = useState<string | null>(null);
  // An open article covers the whole shell, including the header, so the publisher's page
  // gets the full screen and the app's own chrome does not compete with theirs.
  const [article, setArticle] = useState<NewsItem | null>(null);
  // What the overlays should draw, which outlives what they are *for* by the length of
  // one exit animation.
  const shownSymbol = useRetained(symbol);
  const shownArticle = useRetained(article);
  const [sort, setSort] = useState<PriceSort>("symbol");
  const [severity, setSeverity] = useState<Severity | null>(null);
  const [label, setLabel] = useState<SentimentLabel | null>(null);

  const prices = usePrices();
  // The filters are in `deps`, so changing a chip refetches at once rather than waiting
  // out the poll interval.
  const symbols = usePolling(fetchSymbols, []);

  /**
   * The typed text resolved to one symbol, or undefined.
   *
   * The endpoints filter on an exact symbol, and a free-text box cannot supply one: typing
   * "TA" would match nothing and the list would simply empty. Resolving against the known
   * watchlist means a prefix narrows the list as soon as it is unambiguous, and does
   * nothing until then — which is what a reader expects from a search box.
   */
  const searchedSymbol = useMemo(() => {
    const needle = listSearch.trim().toUpperCase();
    if (needle.length < 2) return undefined;
    const hits = symbols.data
      .map((s) => s.symbol)
      .filter((s) => s.startsWith(needle));
    return hits.length === 1 ? hits[0] : undefined;
  }, [listSearch, symbols.data]);

  const alerts = usePagedList<Alert>(
    (cursor, s) => fetchAlertsPage(
      { severity: severity ?? undefined, symbol: searchedSymbol }, cursor, s),
    [severity, searchedSymbol]);
  const news = usePagedList<NewsItem>(
    (cursor, s) => fetchNewsPage(
      { label: label ?? undefined, symbol: searchedSymbol }, cursor, s),
    [label, searchedSymbol]);
  const sentiment = usePolling(fetchSentiment, []);
  const alertSummary = usePolling(fetchAlertSummary, []);
  const outlook = usePolling(fetchOutlook, EMPTY_OUTLOOK);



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
      // Prices is home. From any other tab, back returns there rather than leaving the
      // app, so a single press never discards what someone was doing. From Prices itself
      // it falls through and Android closes the app, which is what is expected there.
      if (tab !== "prices") {
        setTab("prices");
        return true;
      }
      return false;
    });
    return () => sub.remove();
  }, [article, symbol, tab]);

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

  // Real totals, not page sizes. "Alerts 60" read as the number of anomalies found when
  // the figure was simply how many had been fetched; there are 2,522.
  const counts: Record<Tab, number> = {
    prices: prices.bars.length,
    outlook: outlook.data.outlook.length,
    // No count: "Compare 15" would suggest fifteen comparisons rather than fifteen
    // choices, and the tab is an action rather than a list.
    compare: 0,
    alerts: alerts.total,
    news: news.total,
  };

  /**
   * One tab's screen. A function rather than inline JSX because during a switch two
   * of them are on screen at once — the one leaving and the one arriving — and the
   * same markup has to serve both.
   */
  const renderTab = (which: Tab) => (
    <>
              {which === "prices" ? (
                <>
                  <PricesScreen
                    // Rendered by the screen, below the list's own header. The search field
                    // that used to sit above it has moved to the top of the shell.
                    filterBar={
                      <CollapsibleBar
                        label="Sort"
                        value={PRICE_SORTS.find((c) => c.value === sort)?.label ?? ""}
                        open={filtersOpen}
                        onToggle={() => setFiltersOpen((v) => !v)}
                      >
                        <FilterBar
                          choices={PRICE_SORTS} value={sort} onChange={setSort}
                          open={filtersOpen}
                        />
                      </CollapsibleBar>
                    }
                    query={priceQuery}
                    onQueryChange={setPriceQuery}
                    bars={prices.bars}
                    sentiment={sentiment.data}
                    alerts={alertSummary.data}
                    sort={sort}
                    symbols={symbols.data}
                    onSelect={setSymbol}
                    onRefresh={refreshPrices}
                  />
                </>
              ) : which === "outlook" ? (
                <OutlookScreen
                  outlook={outlook.data.outlook}
                  model={outlook.data.model}
                  disclaimer={outlook.data.disclaimer}
                  onSelect={setSymbol}
                  onRefresh={outlook.refresh}
                />
              ) : which === "compare" ? (
                <CompareScreen bars={prices.bars} onSelect={setSymbol} />
              ) : which === "alerts" ? (
                <AlertsScreen
                  alerts={alerts.items}
                  total={alerts.total}
                  loadingMore={alerts.loadingMore}
                  loading={alerts.loading}
                  onEndReached={alerts.loadMore}
                  onSelect={setSymbol}
                  onRefresh={alerts.refresh}
                  header={
                    <>
                      <CollapsibleBar
                        label="Severity"
                        value={severityChoices.find((c) => c.value === severity)?.label ?? "All"}
                        open={filtersOpen}
                        onToggle={() => setFiltersOpen((v) => !v)}
                      >
                        <FilterBar
                          choices={severityChoices} value={severity} onChange={setSeverity}
                          open={filtersOpen}
                        />
                      </CollapsibleBar>
                    </>
                  }
                />
              ) : (
                <NewsScreen
                  news={news.items}
                  total={news.total}
                  loadingMore={news.loadingMore}
                  loading={news.loading}
                  onEndReached={news.loadMore}
                  onRefresh={news.refresh}
                  onOpen={setArticle}
                  header={
                    <>
                      <CollapsibleBar
                        label="Sentiment"
                        value={labelChoices.find((c) => c.value === label)?.label ?? "All"}
                        open={filtersOpen}
                        onToggle={() => setFiltersOpen((v) => !v)}
                      >
                        <FilterBar
                          choices={labelChoices} value={label} onChange={setLabel}
                          open={filtersOpen}
                        />
                      </CollapsibleBar>
                    </>
                  }
                />
              )}
    </>
  );

  return (
    <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
      <StatusBar style={isDark ? "light" : "dark"} />

      <View style={styles.header}>
        <View style={styles.headerRow}>
          <Text style={styles.title}>Stock Intel</Text>
          <ThemeToggle />
        </View>
        <Text style={styles.headerSub}>
          {prices.updatedAt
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

      {booting ? (
        // A skeleton rather than a spinner: it shows the shape of what is coming, so the
        // screen does not jump when the first poll lands.
        <SkeletonList rows={8} />
      ) : (
        <>
          {/*
            Above the view switcher, not below it. Search is the first thing anyone does
            on a list this long, so it belongs at the top of the screen rather than
            wedged between the tab switcher and the filter — which is where it reads as
            just another control in a stack of them.
          */}
          {tab === "prices" || tab === "alerts" || tab === "news" ? (
            <SearchField
              value={tab === "prices" ? priceQuery : listSearch}
              onChange={tab === "prices" ? setPriceQuery : setListSearch}
              placeholder={
                tab === "prices" ? "Search a company or ticker" : "Filter by symbol"
              }
            />
          ) : null}

          <CollapsibleBar
            label="View"
            value={
              (TABS.find((t) => t.key === tab)?.label ?? "") +
              (counts[tab] ? ` · ${compactCount(counts[tab])}` : "")
            }
            open={tabsOpen}
            onToggle={() => setTabsOpen((v) => !v)}
          >
            <StaggeredRow open={tabsOpen} style={styles.tabs}>
              {TABS.map((t) => (
                <Pressable
                  key={t.key}
                  onPress={() => { setTab(t.key); setTabsOpen(false); }}
                  style={[styles.tab, tab === t.key && styles.tabActive]}
                >
                  <Text style={[styles.tabText, tab === t.key && styles.tabTextActive]}>
                    {t.label}
                    {counts[t.key] ? ` ${compactCount(counts[t.key])}` : ""}
                  </Text>
                </Pressable>
              ))}
            </StaggeredRow>
          </CollapsibleBar>

          {/*
            The outgoing tab fades out while the incoming one fades in over the top of
            it, both filling the same box. Fading one out and only then mounting the
            other left a fifth of a second of blank screen between them — the tail of the
            exit, the new list's first render and the start of its entrance all land with
            nothing visible — which read far worse than the hard cut it replaced.

            Overlapping costs almost nothing: the outgoing list is already rendered and
            laid out, so holding it a moment longer is compositing an existing view at a
            changing opacity, which the native driver does off the JS thread.

            The switcher's label follows `tab`, so it answers the tap at once rather than
            waiting for the content to catch up.
          */}
          <View style={styles.flex}>
            {(leavingTab !== null && leavingTab !== tab
              ? [leavingTab, tab] : [tab]).map((which) => (
              <Appear
                key={which}
                visible={which === tab}
                onExited={() => setLeavingTab(null)}
                style={StyleSheet.absoluteFill}
                distance={10}
                duration={240}
                exitDuration={170}
              >
                {renderTab(which)}
              </Appear>
            ))}
          </View>
        </>
      )}

      {/*
        Detail screens overlay the tabs rather than replacing them. Swapping the tree out
        unmounted the list, so returning from a stock always landed back at the top —
        losing the reader's place every time they looked at something. Kept mounted
        underneath, the FlatList keeps its offset for free.
      */}
      {/*
        Rendered from the retained symbol rather than the live one, so the page still has
        something to draw while it fades out — `symbol` is already null by then, which is
        precisely what tells it to go. Keyed on the symbol so opening a second stock
        replays the entrance instead of silently swapping the contents of a page that is
        already on screen.
      */}
      {shownSymbol ? (
        <Appear
          key={shownSymbol}
          visible={symbol !== null}
          style={[styles.overlay,
                  { paddingTop: insets.top, paddingBottom: insets.bottom }]}
          distance={16}
        >
          <ScreenHeader
            title={shownSymbol}
            subtitle="Price, alerts and headlines"
            onBack={() => setSymbol(null)}
          />
          <SymbolScreen symbol={shownSymbol} onOpen={setArticle} />
        </Appear>
      ) : null}

      {shownArticle ? (
        <Appear
          key={shownArticle.url}
          visible={article !== null}
          style={[styles.overlay,
                  { paddingTop: insets.top, paddingBottom: insets.bottom }]}
          distance={16}
        >
          <ArticleScreen item={shownArticle} onClose={() => setArticle(null)} />
        </Appear>
      ) : null}
    </SafeAreaView>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  safe: { flex: 1, backgroundColor: C.bg },
  flex: { flex: 1 },
  headerRow: {
    flexDirection: "row", alignItems: "center", justifyContent: "space-between",
  },
  themeButton: {
    paddingHorizontal: 11, paddingVertical: 5, borderRadius: 13,
    backgroundColor: C.card,
    borderWidth: StyleSheet.hairlineWidth, borderColor: C.line,
  },
  themeText: { color: C.dim, fontSize: 11.5, fontWeight: "600" },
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
    // Wraps rather than scrolling. Showing the real alert total pushed the fifth tab
    // clean off the right edge — not clipped, unreachable — and a horizontal scroll
    // would have hidden it just as effectively. A second line keeps every tab visible.
    flexDirection: "row", flexWrap: "wrap", gap: 8,
    paddingHorizontal: 16, paddingVertical: 10,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.line,
  },
  tab: { paddingHorizontal: 14, paddingVertical: 7, borderRadius: 16, backgroundColor: C.card },
  tabActive: { backgroundColor: C.text },
  tabText: { color: C.dim, fontSize: 13, fontWeight: "500" },
  tabTextActive: { color: C.bg },
  center: { paddingTop: 60, alignItems: "center" },
  overlay: {
    position: "absolute", top: 0, left: 0, right: 0, bottom: 0,
    backgroundColor: C.bg,
  },
  screenHeader: {
    flexDirection: "row", alignItems: "center", gap: 12,
    paddingHorizontal: 16, paddingTop: 10, paddingBottom: 14,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.line,
  },
  screenHeaderText: { flex: 1, gap: 2 },
  screenTitle: { color: C.text, fontSize: 22, fontWeight: "600", letterSpacing: -0.3 },
  backButton: {
    width: 36, height: 36, borderRadius: 18, alignItems: "center",
    justifyContent: "center", backgroundColor: C.card,
    borderWidth: StyleSheet.hairlineWidth, borderColor: C.line,
  },
  backPressed: { backgroundColor: C.line },
  backChevron: {
    color: C.text, fontSize: 24, lineHeight: 26, marginTop: -3, marginLeft: -2,
  },
});
