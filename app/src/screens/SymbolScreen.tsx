import { useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import {
  NewsItem,
  fetchAlerts,
  fetchNews,
  fetchOutlook,
  fetchSeries,
  fetchSummary,
} from "../api";
import { Chart } from "../Chart";
import { Appear } from "../Appear";
import { SkeletonDetail } from "../Skeleton";
import { Choice, FilterBar } from "../FilterBar";
import { Palette, dayAndClock, inr, outlookColor, severityColor, useTheme } from "../theme";
import { usePolling } from "../usePolling";

type Props = { symbol: string; onOpen: (item: NewsItem) => void };

// The detail screen's lower half. The chart and outlook stay pinned above as the page's
// identity; only the explanatory content below changes, which keeps the price in view
// while the reader moves between the plain-English summary and the raw rows.
const STEP = 10;

type Section = "summary" | "alerts" | "news";
const SECTIONS: Choice<Section>[] = [
  { value: "summary", label: "Summary" },
  { value: "alerts", label: "Alerts" },
  { value: "news", label: "Headlines" },
];

// Bars to plot. 375 is one full NSE session (09:15-15:29), so "Day" really is a day.
type Range = "60" | "120" | "375";
const RANGES: Choice<Range>[] = [
  { value: "60", label: "1h" },
  { value: "120", label: "2h" },
  { value: "375", label: "Day" },
];

function Legend() {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  return (
    <View style={styles.legend}>
      {[["Close", C.up], ["SMA 5", C.dim], ["SMA 20", C.warn],
        ["Alert", C.high]].map(([label, colour]) => (
        <View key={label} style={styles.legendItem}>
          <View style={[styles.swatch, { backgroundColor: colour }]} />
          <Text style={styles.legendText}>{label}</Text>
        </View>
      ))}
    </View>
  );
}

export function SymbolScreen({ symbol, onOpen }: Props) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  const [range, setRange] = useState<Range>("120");
  const [section, setSection] = useState<Section>("summary");
  const [shown, setShown] = useState(STEP);
  const series = usePolling(
    (s) => fetchSeries(symbol, Number(range), s), [], [symbol, range]);
  // Enough to cover the longest range; the chart keeps only those inside its window.
  const alerts = usePolling((s) => fetchAlerts({ symbol, limit: 60 }, s), [], [symbol]);
  // Fetch a deep slice and reveal it progressively: a symbol has tens of each, and a
  // round trip per "show more" would be slower than it is worth at this size.
  const news = usePolling((s) => fetchNews({ symbol, limit: 60 }, s), [], [symbol]);
  const summary = usePolling((s) => fetchSummary(symbol, s), null, [symbol]);
  // /outlook returns all fifteen; picking one here avoids a second endpoint for a list
  // the app is already holding.
  const outlookAll = usePolling(fetchOutlook, {
    model: { version: null, horizon_min: null, accuracy_pct: null, auc: null,
             beats_majority_baseline: null },
    disclaimer: "", outlook: [],
  });
  const outlook = outlookAll.data.outlook.find((o) => o.symbol === symbol);
  const model = outlookAll.data.model;

  const bars = series.data;
  // Wait for the outlook as well as the bars, even though they are separate polls.
  // Painting as soon as the bars land meant the page appeared without its outlook card
  // and then grew one, shoving the chart and everything below it down the screen a
  // moment after the reader's eyes had settled on it. Holding the skeleton until both
  // have answered costs a few hundred milliseconds and buys a page that arrives whole.
  const booting =
    (series.loading && bars.length === 0) || outlookAll.data.outlook.length === 0;
  const last = bars.length ? bars[bars.length - 1] : null;

  if (booting) {
    return <SkeletonDetail />;
  }

  return (
    <Appear style={styles.flex}>
    <ScrollView
      contentContainerStyle={styles.body}
      // Index 1 is the section tabs. stickyHeaderIndices counts direct children, so the
      // content above and below is grouped into one block each — otherwise the
      // conditional price and outlook blocks would shift the index as they appear.
      stickyHeaderIndices={[1]}
    >
      <View>
      {last ? (
        <View style={styles.priceBlock}>
          <Text style={styles.price}>₹{inr.format(last.close)}</Text>
          <Text style={styles.priceSub}>
            {bars.length} bars · last {dayAndClock(last.ts)}
          </Text>
        </View>
      ) : null}

      {outlook ? (
        <View style={styles.outlook}>
          <View style={styles.outlookHead}>
            <Text style={styles.outlookTitle}>Outlook</Text>
            <View
              style={[styles.outlookPill,
                      { borderColor: outlookColor(C, outlook.label) }]}
            >
              <Text style={[styles.outlookPillText,
                            { color: outlookColor(C, outlook.label) }]}>
                {outlook.label}
              </Text>
            </View>
          </View>
          <Text style={styles.outlookBody}>
            {outlook.forecast
              ? `Forecast ${outlook.forecast.direction} over ${outlook.forecast.horizon_min} min ` +
                `(${(outlook.forecast.prob_up * 100).toFixed(0)}% up)`
              : "No forecast yet"}
            {outlook.sentiment
              ? `  ·  news ${outlook.sentiment.avg_polarity >= 0 ? "+" : ""}${outlook.sentiment.avg_polarity.toFixed(2)} from ${outlook.sentiment.headlines} headlines`
              : "  ·  no scored headlines"}
          </Text>
          {model.accuracy_pct != null ? (
            <Text style={styles.outlookCaveat}>
              The direction model is {model.accuracy_pct}% accurate on held-out data
              {model.beats_majority_baseline === false
                ? " — not significantly better than always predicting DOWN."
                : "."}
            </Text>
          ) : null}
        </View>
      ) : null}

      <FilterBar choices={RANGES} value={range} onChange={setRange} />
      <Chart bars={bars} alerts={alerts.data} />
      <Legend />
      </View>

      {/*
        Pinned below the screen header. Scrolling a hundred alerts otherwise leaves no way
        back to the other sections without scrolling all the way up. The negative margin
        lets it span the full width despite the container's padding, so rows do not show
        through the gutters as they pass behind it.
      */}
      <View style={styles.stickyTabs}>
        <FilterBar
          choices={SECTIONS}
          value={section}
          onChange={(next) => { setSection(next); setShown(STEP); }}
        />
      </View>

      <View>
      {section === "summary" ? (
        summary.data ? (
          <View style={styles.summary}>
            {summary.data.paragraphs.map((para, i) => (
              <Text key={i} style={styles.summaryPara}>{para}</Text>
            ))}
            <Text style={styles.summarySource}>
              Written from {summary.data.based_on.alerts} alerts and{" "}
              {summary.data.based_on.headlines} headlines on record.
            </Text>
          </View>
        ) : summary.error ? (
          // Says what happened. "Building the summary…" implied work was in progress
          // while the endpoint was in fact returning 500, which hid a real break for as
          // long as nobody opened the server log.
          <Text style={styles.summaryError}>
            Could not build the summary: {summary.error}
          </Text>
        ) : (
          <Text style={styles.empty}>Loading…</Text>
        )
      ) : section === "alerts" ? (
        alerts.data.length === 0 ? (
          <Text style={styles.empty}>No alerts for {symbol}.</Text>
        ) : (
          alerts.data.slice(0, shown).map((a) => (
            <View key={`${a.ts}`} style={styles.alertRow}>
              <View style={[styles.pill, { backgroundColor: severityColor(C, a.severity) }]}>
                <Text style={styles.pillText}>{a.severity}</Text>
              </View>
              <View style={styles.alertBody}>
                <Text style={styles.alertReason}>{a.reason}</Text>
                <Text style={styles.alertWhen}>{dayAndClock(a.ts)}</Text>
              </View>
            </View>
          ))
        )
      ) : news.data.length === 0 ? (
        <Text style={styles.empty}>No scored headlines for {symbol}.</Text>
      ) : (
        news.data.slice(0, shown).map((n, i) => (
          <Pressable
            key={`${i}-${n.url.slice(-20)}`}
            onPress={() => onOpen(n)}
            style={styles.newsRow}
          >
            <Text style={styles.newsTitle}>{n.title}</Text>
            <Text style={styles.newsMeta}>
              {n.sentiment_label}
              {n.sentiment_score != null
                ? ` ${n.sentiment_score >= 0 ? "+" : ""}${n.sentiment_score.toFixed(2)}`
                : ""}
              {n.source ? ` · ${n.source}` : ""}
            </Text>
          </Pressable>
        ))
      )}

      {section !== "summary" ? (
        (() => {
          const items = section === "alerts" ? alerts.data : news.data;
          if (items.length <= shown) {
            return items.length ? (
              <Text style={styles.moreNote}>All {items.length} shown</Text>
            ) : null;
          }
          return (
            <Pressable onPress={() => setShown((n) => n + STEP)} style={styles.moreButton}>
              <Text style={styles.moreText}>
                Show more · {shown} of {items.length}
              </Text>
            </Pressable>
          );
        })()
      ) : null}
      </View>

      {/* SEBI rules: this is not investment advice, and the app must not imply it is. */}
      <Text style={styles.disclaimer}>
        Educational project. Not investment advice.
      </Text>
    </ScrollView>
    </Appear>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  flex: { flex: 1 },
  body: { padding: 20, paddingBottom: 36, gap: 4 },
  stickyTabs: {
    backgroundColor: C.bg,
    marginHorizontal: -20, paddingHorizontal: 20,
    paddingTop: 6, paddingBottom: 2,
  },
  priceBlock: { marginBottom: 10 },
  price: { color: C.text, fontSize: 30, fontWeight: "600", fontVariant: ["tabular-nums"] },
  priceSub: { color: C.dim, fontSize: 12, marginTop: 2 },
  outlook: {
    backgroundColor: C.card, borderRadius: 10, padding: 14, gap: 6, marginBottom: 14,
    borderWidth: StyleSheet.hairlineWidth, borderColor: C.line,
  },
  outlookHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  outlookTitle: {
    color: C.text, fontSize: 12, fontWeight: "600",
    textTransform: "uppercase", letterSpacing: 0.6,
  },
  outlookPill: { paddingHorizontal: 9, paddingVertical: 3, borderRadius: 11, borderWidth: 1 },
  outlookPillText: { fontSize: 11, fontWeight: "700" },
  outlookBody: { color: C.text, fontSize: 12.5, lineHeight: 18 },
  outlookCaveat: { color: C.dim, fontSize: 11, lineHeight: 16, fontStyle: "italic" },
  legend: { flexDirection: "row", gap: 16, marginTop: 8, marginBottom: 4 },
  legendItem: { flexDirection: "row", alignItems: "center", gap: 6 },
  swatch: { width: 10, height: 2.5, borderRadius: 2 },
  legendText: { color: C.dim, fontSize: 11 },
  heading: {
    color: C.text, fontSize: 13, fontWeight: "600", marginTop: 22, marginBottom: 8,
    textTransform: "uppercase", letterSpacing: 0.6,
  },
  empty: { color: C.dim, fontSize: 12, paddingVertical: 10 },
  moreButton: {
    marginTop: 12, paddingVertical: 10, borderRadius: 10, alignItems: "center",
    backgroundColor: C.card,
    borderWidth: StyleSheet.hairlineWidth, borderColor: C.line,
  },
  moreText: { color: C.text, fontSize: 12.5, fontWeight: "600" },
  summaryError: { color: C.down, fontSize: 12.5, lineHeight: 18, paddingVertical: 10 },
  moreNote: { color: C.dim, fontSize: 11.5, textAlign: "center", paddingVertical: 14 },
  summary: { gap: 11, paddingTop: 12 },
  summaryPara: { color: C.text, fontSize: 13.5, lineHeight: 20 },
  summarySource: { color: C.dim, fontSize: 11, fontStyle: "italic", marginTop: 2 },
  alertRow: { flexDirection: "row", gap: 10, paddingVertical: 7, alignItems: "flex-start" },
  pill: { paddingHorizontal: 6, paddingVertical: 2, borderRadius: 4, marginTop: 1 },
  pillText: { color: "#0E1116", fontSize: 9, fontWeight: "700" },
  alertBody: { flex: 1, gap: 2 },
  alertReason: { color: C.text, fontSize: 13, lineHeight: 18 },
  alertWhen: { color: C.dim, fontSize: 11, fontVariant: ["tabular-nums"] },
  newsRow: { paddingVertical: 7, gap: 3 },
  newsTitle: { color: C.text, fontSize: 13, lineHeight: 18 },
  newsMeta: { color: C.dim, fontSize: 11, textTransform: "capitalize" },
  disclaimer: {
    color: C.dim, fontSize: 11, marginTop: 28, textAlign: "center", fontStyle: "italic",
  },
});
