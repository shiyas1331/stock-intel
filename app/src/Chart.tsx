import { useState } from "react";
import { View } from "react-native";
import Svg, { Circle, Line, Path, Text as SvgText } from "react-native-svg";

import { Alert, Bar } from "./api";
import { Palette, inr, severityColor, useTheme } from "./theme";

type Props = { bars: Bar[]; alerts?: Alert[]; height?: number };

function line(values: (number | null)[], xs: number[], scaleY: (v: number) => number) {
  // Gaps matter: sma_20 is null until its window fills, and joining across a null would
  // draw a line through data that does not exist. Start a new subpath instead.
  let d = "";
  let pen = false;
  values.forEach((v, i) => {
    if (v == null || !Number.isFinite(v)) {
      pen = false;
      return;
    }
    d += `${pen ? "L" : "M"}${xs[i].toFixed(1)} ${scaleY(v).toFixed(1)} `;
    pen = true;
  });
  return d.trim();
}

/**
 * Close price with its two moving averages. Hand-drawn in SVG rather than pulled from a
 * chart library: the whole need is three polylines on a shared scale, and a library would
 * add a dependency and its own styling to override.
 */
export function Chart({ bars, alerts = [], height = 190 }: Props) {
  const C = useTheme();

  const [w, setW] = useState(0);
  if (bars.length < 2) {
    return <View style={{ height }} onLayout={(e) => setW(e.nativeEvent.layout.width)} />;
  }

  const padL = 46;
  const padR = 10;
  const padY = 12;
  const plotW = Math.max(w - padL - padR, 1);
  const plotH = height - padY * 2;

  const closes = bars.map((b) => b.close);
  const sma5 = bars.map((b) => b.sma_5);
  const sma20 = bars.map((b) => b.sma_20);
  const pool = [...closes, ...sma5, ...sma20].filter(
    (v): v is number => v != null && Number.isFinite(v));
  const lo = Math.min(...pool);
  const hi = Math.max(...pool);
  const span = hi - lo || 1;

  const xs = bars.map((_, i) => padL + (i / (bars.length - 1)) * plotW);
  const scaleY = (v: number) => padY + (1 - (v - lo) / span) * plotH;

  const gridValues = [lo, lo + span / 2, hi];

  // Put each alert on the bar it belongs to, by timestamp. Alerts outside the plotted
  // window are dropped rather than clamped to an edge, which would claim an anomaly
  // happened at a time it did not.
  const indexByTs = new Map(bars.map((b, i) => [b.ts, i]));
  const marks = alerts
    .map((a) => ({ i: indexByTs.get(a.ts), severity: a.severity }))
    .filter((m): m is { i: number; severity: Alert["severity"] } => m.i !== undefined);

  return (
    <View onLayout={(e) => setW(e.nativeEvent.layout.width)}>
      {w > 0 ? (
        <Svg width={w} height={height}>
          {gridValues.map((v) => (
            <Line
              key={v}
              x1={padL} y1={scaleY(v)} x2={w - padR} y2={scaleY(v)}
              stroke={C.line} strokeWidth={1}
            />
          ))}
          {gridValues.map((v) => (
            <SvgText
              key={`t${v}`}
              x={padL - 6} y={scaleY(v) + 4}
              fill={C.dim} fontSize={10} textAnchor="end"
            >
              {inr.format(v)}
            </SvgText>
          ))}
          <Path d={line(sma20, xs, scaleY)} stroke={C.warn} strokeWidth={1.2} fill="none" />
          <Path d={line(sma5, xs, scaleY)} stroke={C.dim} strokeWidth={1.2} fill="none" />
          {/* Drawn under the price line so a marker never hides the move it refers to. */}
          {marks.map((m) => (
            <Line
              key={`m${m.i}`}
              x1={xs[m.i]} y1={padY} x2={xs[m.i]} y2={padY + plotH}
              stroke={severityColor(C, m.severity)} strokeWidth={1} strokeOpacity={0.34}
            />
          ))}
          <Path d={line(closes, xs, scaleY)} stroke={C.up} strokeWidth={1.8} fill="none" />
          {marks.map((m) => (
            <Circle
              key={`d${m.i}`}
              cx={xs[m.i]} cy={scaleY(closes[m.i])} r={3}
              fill={severityColor(C, m.severity)}
            />
          ))}
        </Svg>
      ) : null}
    </View>
  );
}
