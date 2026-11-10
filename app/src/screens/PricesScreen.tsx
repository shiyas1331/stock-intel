import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from "react-native";

import {
  AlertSummary,
  Bar,
  SentimentSummary,
  SymbolRow,
  SymbolSearchResult,
  addSymbol,
  removeSymbol,
  searchSymbols,
} from "../api";
import { ConfirmDialog } from "../ConfirmDialog";
import { SwipeRow } from "../SwipeRow";
import { Sparkline } from "../Sparkline";
import { PriceSort, sortBars } from "../sorting";
import { Palette, inr, severityColor, useTheme } from "../theme";

type Props = {
  bars: Bar[];
  sentiment: SentimentSummary[];
  alerts: AlertSummary[];
  sort: PriceSort;
  symbols: SymbolRow[];
  /** The sort control, rendered under the search field rather than above it. */
  filterBar?: ReactNode;
  /**
   * The search text, owned by the shell. The field itself sits above the view switcher
   * at the very top of the screen, which is outside this component's tree.
   */
  query: string;
  onQueryChange: (next: string) => void;
  onSelect: (symbol: string) => void;
  onRefresh: () => void;
};

/** A watchlist entry with no bars yet — newly added, or its download failed. */
type Waiting = { symbol: string; name: string; status: SymbolRow["status"]; error: string | null };

/**
 * Alert count for the symbol, coloured by the worst severity it has.
 *
 * The list is where someone starts, so it should say which symbols are worth opening.
 * Counts come from /alerts/summary rather than being tallied from the loaded alert rows:
 * the phone holds 60 of 873, so counting locally would understate most symbols.
 */
function AlertBadge({ summary }: { summary: AlertSummary | undefined }) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  if (!summary || summary.total === 0) return null;
  const tone = summary.high > 0
    ? C.high
    : summary.medium > 0 ? C.medium : C.low;
  return (
    <View style={[styles.badge, { borderColor: tone }]}>
      <Text style={[styles.badgeText, { color: tone }]}>{summary.total}</Text>
    </View>
  );
}

/** A small coloured dot carrying the symbol's average news polarity. */
function SentimentDot({ polarity }: { polarity: number | undefined }) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  if (polarity == null) return null;
  // Below |0.15| FinBERT is mostly saying "neutral", so a strong colour would overstate it.
  const tone = polarity > 0.15 ? C.up : polarity < -0.15 ? C.down : C.low;
  return <View style={[styles.dot, { backgroundColor: tone }]} />;
}

export function PricesScreen({
  bars, sentiment, alerts, sort, symbols, filterBar, query, onQueryChange,
  onSelect, onRefresh,
}: Props) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  const [adding, setAdding] = useState<string | null>(null);
  // The symbol the confirmation is asking about; null when it is closed.
  const [pendingRemove, setPendingRemove] = useState<string | null>(null);
  const [addError, setAddError] = useState<string | null>(null);
  const [found, setFound] = useState<SymbolSearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const inFlight = useRef<AbortController | null>(null);

  const polarity = new Map(sentiment.map((s) => [s.symbol, s.avg_polarity]));
  const alertBy = new Map(alerts.map((a) => [a.symbol, a]));

  const needle = query.trim().toUpperCase();
  const matches = (symbol: string, name: string) =>
    !needle || symbol.includes(needle) || name.toUpperCase().includes(needle);

  const ordered = sortBars(bars, sort).filter((b) =>
    matches(b.symbol, symbols.find((s) => s.symbol === b.symbol)?.name ?? ""));

  // Symbols the watchlist knows about but that have produced no bars yet. Without these
  // a stock added a moment ago would simply not appear, which reads as the add failing.
  const withBars = new Set(bars.map((b) => b.symbol));
  const waiting: Waiting[] = symbols
    .filter((s) => !withBars.has(s.symbol) && matches(s.symbol, s.name))
    .map((s) => ({ symbol: s.symbol, name: s.name, status: s.status, error: s.error }));

  const known = useMemo(
    () => new Set(symbols.map((s) => s.symbol)), [symbols]);

  /**
   * Look the typed text up as a company name, debounced.
   *
   * Typing a name used to be a dead end: the add endpoint wants an exchange ticker, so
   * "TATA POWER" was rejected for the space while the actual symbol, TATAPOWER, was
   * nowhere on screen. Searching turns the name into the ticker, which is the only way a
   * user who does not already know the symbol can add anything.
   */
  useEffect(() => {
    if (needle.length < 2) {
      setFound([]);
      setSearching(false);
      return;
    }
    const timer = setTimeout(() => {
      inFlight.current?.abort();
      const controller = new AbortController();
      inFlight.current = controller;
      setSearching(true);
      searchSymbols(needle, controller.signal)
        .then((results) => {
          if (!controller.signal.aborted) setFound(results);
        })
        .catch(() => {
          if (!controller.signal.aborted) setFound([]);
        })
        .finally(() => {
          if (!controller.signal.aborted) setSearching(false);
        });
    }, 450);
    return () => clearTimeout(timer);
  }, [needle]);

  const doRemove = async () => {
    const symbol = pendingRemove;
    setPendingRemove(null);
    if (!symbol) return;
    try {
      await removeSymbol(symbol);
      onRefresh();
    } catch (err) {
      setAddError(err instanceof Error ? err.message : String(err));
    }
  };

  const add = async (result: SymbolSearchResult) => {
    setAdding(result.symbol);
    setAddError(null);
    try {
      await addSymbol(result.symbol, result.name, result.yahoo);
      onQueryChange("");
      setFound([]);
      onRefresh();
    } catch (err) {
      setAddError(err instanceof Error ? err.message : "Could not add it");
    } finally {
      setAdding(null);
    }
  };

  return (
    <View style={styles.screen}>
      {addError ? (
        <View style={styles.searchBar}>
          <Text style={styles.addError}>{addError}</Text>
        </View>
      ) : null}

      {filterBar}

      <FlatList
        data={ordered}
      keyExtractor={(b) => b.symbol}
      keyboardShouldPersistTaps="handled"
      ListHeaderComponent={
        // undefined, not null — FlatList's prop takes an element or a component.
        needle.length >= 2 || waiting.length > 0 ? (
          <View style={styles.headerBlock}>
            {needle.length >= 2 ? (
              <View style={styles.results}>
                <Text style={styles.resultsHead}>
                  {searching ? "Searching…" : found.length ? "Add a stock" : "No matches"}
                </Text>
                {found.map((r) => (
                  <View key={r.yahoo} style={styles.resultRow}>
                    <View style={styles.resultLeft}>
                      <Text style={styles.resultName} numberOfLines={1}>{r.name}</Text>
                      <Text style={styles.resultMeta}>
                        {r.symbol}{r.exchange ? ` · ${r.exchange}` : ""}
                      </Text>
                    </View>
                    {r.already_added ? (
                      <Text style={styles.resultAdded}>on list</Text>
                    ) : (
                      <Pressable
                        onPress={() => add(r)}
                        disabled={adding !== null}
                        style={styles.addButton}
                      >
                        {adding === r.symbol ? (
                          <ActivityIndicator color={C.bg} size="small" />
                        ) : (
                          <Text style={styles.addText}>Add</Text>
                        )}
                      </Pressable>
                    )}
                  </View>
                ))}
              </View>
            ) : null}

            {waiting.map((w) => (
              <View key={w.symbol} style={styles.waitRow}>
                <Text style={styles.waitSymbol}>{w.symbol}</Text>
                <Text
                  style={[styles.waitStatus,
                          { color: w.status === "failed" ? C.down : C.dim }]}
                  numberOfLines={2}
                >
                  {w.status === "pending"
                    ? "downloading history…"
                    : w.status === "failed"
                      ? (w.error ?? "could not fetch history")
                      : "waiting for the first bars"}
                </Text>
              </View>
            ))}
          </View>
        ) : undefined
      }
      ItemSeparatorComponent={() => <View style={styles.sep} />}
      renderItem={({ item }) => {
        const change = item.change_pct;
        const tone = change == null ? C.dim : change >= 0 ? C.up : C.down;
        const sign = change != null && change > 0 ? "+" : "";
        return (
          <SwipeRow onAction={() => setPendingRemove(item.symbol)}>
          <Pressable
            onPress={() => onSelect(item.symbol)}
            // Long-press as well as the swipe. The swipe is the one people reach for,
            // but it is invisible until tried, and a list anyone can scroll past without
            // discovering how to edit it needs a second way in.
            onLongPress={() => setPendingRemove(item.symbol)}
            delayLongPress={450}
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
            <View style={styles.sparkBox}>
              <Sparkline points={item.spark ?? []} />
            </View>
            <View style={styles.right}>
              <Text style={styles.price}>₹{inr.format(item.close)}</Text>
              <Text style={[styles.change, { color: tone }]}>
                {change == null ? "—" : `${sign}${change.toFixed(2)}%`}
              </Text>
            </View>
          </Pressable>
          </SwipeRow>
        );
      }}
      ListEmptyComponent={
        // Undefined rather than null: FlatList's prop accepts an element or a component,
        // not null, and the waiting rows in the header already say what is going on.
        waiting.length > 0 ? undefined : (
          <View style={styles.center}>
            <Text style={styles.sub}>
              {needle
                ? `Nothing matching "${needle}".`
                : "No bars yet. Run the producer and the Spark job."}
            </Text>
          </View>
        )
        }
      />

      <ConfirmDialog
        visible={pendingRemove !== null}
        title={`Remove ${pendingRemove ?? ""}?`}
        body={"It comes off the watchlist and out of every list. Its price history, " +
              "alerts and headlines are kept, so adding it back restores everything."}
        confirmLabel="Remove"
        destructive
        onConfirm={doRemove}
        onCancel={() => setPendingRemove(null)}
      />
    </View>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  list: { paddingVertical: 4 },
  row: {
    flexDirection: "row", justifyContent: "space-between", alignItems: "center",
    paddingHorizontal: 20, paddingVertical: 13,
  },
  rowPressed: { backgroundColor: C.card },
  left: { gap: 3, flex: 1 },
  // Fixed width, so the sparkline column is straight. Without it the price block sizes
  // itself to its text and "Rs 199.00" and "Rs 11,482.00" push the chart to different
  // places on each row, which reads as a wobble down the list.
  right: { alignItems: "flex-end", gap: 3, width: 104 },
  symbolRow: { flexDirection: "row", alignItems: "center", gap: 7 },
  symbol: { color: C.text, fontSize: 16, fontWeight: "500" },
  dot: { width: 7, height: 7, borderRadius: 4 },
  // Framed and spaced. Bare, the line sat hard against the price and read as part of the
  // number; the card gives it its own ground and keeps the two columns apart.
  sparkBox: {
    backgroundColor: C.card, borderRadius: 8, paddingHorizontal: 6, paddingVertical: 4,
    // Asymmetric on purpose: the chart sits close to the price it describes and leaves
    // the gap on the symbol's side, so the two read as one pairing rather than three
    // evenly spaced columns.
    marginLeft: 46, marginRight: 2,
    borderWidth: StyleSheet.hairlineWidth, borderColor: C.line,
  },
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
  screen: { flex: 1 },
  searchBar: {
    paddingHorizontal: 16, paddingTop: 10, paddingBottom: 10, gap: 8,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.line,
  },
  headerBlock: { paddingHorizontal: 16, paddingTop: 8, gap: 2 },
  addButton: {
    backgroundColor: C.text, borderRadius: 8, paddingVertical: 6, paddingHorizontal: 14,
    alignItems: "center", minWidth: 58,
  },
  addText: { color: C.bg, fontSize: 12.5, fontWeight: "600" },
  results: { gap: 2, marginTop: 2 },
  resultsHead: {
    color: C.dim, fontSize: 11, textTransform: "uppercase", letterSpacing: 0.5,
    marginBottom: 4,
  },
  resultRow: {
    flexDirection: "row", alignItems: "center", justifyContent: "space-between",
    gap: 12, paddingVertical: 8,
  },
  resultLeft: { flex: 1, gap: 2 },
  resultName: { color: C.text, fontSize: 13.5 },
  resultMeta: { color: C.dim, fontSize: 11 },
  resultAdded: { color: C.dim, fontSize: 11.5, fontStyle: "italic" },
  addError: { color: C.down, fontSize: 12, lineHeight: 17 },
  waitRow: {
    flexDirection: "row", alignItems: "center", gap: 10,
    paddingVertical: 9, paddingHorizontal: 4,
  },
  waitSymbol: { color: C.text, fontSize: 14, fontWeight: "500" },
  waitStatus: { flex: 1, fontSize: 11.5, lineHeight: 16 },
});
