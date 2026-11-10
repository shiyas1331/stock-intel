import { useState } from "react";
import { View } from "react-native";
import Svg, { Line, Path, Text as SvgText } from "react-native-svg";

import { Palette, SERIES_COLORS, useTheme } from "./theme";

export type CompareSeries = {
  symbol: string;
  series: { ts: string; close: number }[];
};

type Props = { data: CompareSeries[]; height?: number };

/**
 * Several stocks on one axis, each rebased to 100 at the start of the window.
 *
 * Rebasing is the whole point. MARUTI trades near Rs 11,500 and ITC near Rs 262, so raw
 * closes on a shared axis would render ITC as a flat line along the bottom and say nothing
 * about how either moved. Expressed as a percentage of where each began, they become
 * comparable — the same reasoning that makes the ML features dimensionless.
 *
 * Points are placed by timestamp, not by index. Roughly 4% of bars are missing from the
 * source data, and those gaps do not fall on the same minute for every symbol, so index
 * alignment would quietly shift one series against another along the time axis.
 */
export function CompareChart({ data, height = 210 }: Props) {
  const C = useTheme();

  const [w, setW] = useState(0);
  const usable = data.filter((d) => d.series.length >= 2);

  if (usable.length === 0) {
    return <View style={{ height }} onLayout={(e) => setW(e.nativeEvent.layout.width)} />;
  }

  const padL = 44;
  const padR = 10;
  const padY = 14;
  const plotW = Math.max(w - padL - padR, 1);
  const plotH = height - padY * 2;

  // Shared time axis: every timestamp any series has, in order.
  const stamps = Array.from(
    new Set(usable.flatMap((d) => d.series.map((p) => p.ts)))).sort();
  const xOf = new Map(stamps.map((ts, i) => [ts, padL + (i / Math.max(stamps.length - 1, 1)) * plotW]));

  const rebased = usable.map((d) => {
    const base = d.series[0].close || 1;
    return { symbol: d.symbol, points: d.series.map((p) => ({ x: xOf.get(p.ts)!, v: (p.close / base) * 100 })) };
  });

  const values = rebased.flatMap((r) => r.points.map((p) => p.v));
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || 1;
  const scaleY = (v: number) => padY + (1 - (v - lo) / span) * plotH;

  // 100 is the baseline every series starts from, so it always gets a line.
  const grid = Array.from(new Set([lo, 100, hi])).sort((a, b) => a - b);

  return (
    <View onLayout={(e) => setW(e.nativeEvent.layout.width)}>
      {w > 0 ? (
        <Svg width={w} height={height}>
          {grid.map((v) => (
            <Line
              key={`g${v}`}
              x1={padL} y1={scaleY(v)} x2={w - padR} y2={scaleY(v)}
              stroke={C.line} strokeWidth={v === 100 ? 1.2 : 1}
              strokeDasharray={v === 100 ? undefined : "3 4"}
            />
          ))}
          {grid.map((v) => (
            <SvgText
              key={`t${v}`} x={padL - 6} y={scaleY(v) + 4}
              fill={C.dim} fontSize={10} textAnchor="end"
            >
              {v === 100 ? "100" : `${v > 100 ? "+" : ""}${(v - 100).toFixed(1)}%`}
            </SvgText>
          ))}
          {rebased.map((r, i) => (
            <Path
              key={r.symbol}
              d={r.points.map((p, j) => `${j ? "L" : "M"}${p.x.toFixed(1)} ${scaleY(p.v).toFixed(1)}`).join(" ")}
              stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
              strokeWidth={1.7}
              fill="none"
            />
          ))}
        </Svg>
      ) : null}
    </View>
  );
}
