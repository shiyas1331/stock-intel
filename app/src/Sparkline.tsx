import { View } from "react-native";
import Svg, { Path } from "react-native-svg";

import { Palette, useTheme } from "./theme";

type Props = { points: number[]; width?: number; height?: number };

/**
 * The shape of a symbol's recent trading, beside its row.
 *
 * No axes, no labels and no grid: at this size they would be unreadable and the point is
 * the shape, not the values — the row already carries the price and the change.
 *
 * Coloured by where the window ends against where it began, which is deliberately NOT the
 * same question the row's change figure answers: that compares the last bar with the one
 * before it. A stock can be flat on the bar and down over the window, and TATASTEEL was
 * exactly that when this was written — 0.00% beside a falling line. Both are true, and
 * the pairing is the useful part, since the row would otherwise say "unchanged" about a
 * stock that has been sliding for two hours.
 */
export function Sparkline({ points, width = 56, height = 22 }: Props) {
  const C = useTheme();

  const clean = points.filter((p) => Number.isFinite(p));
  if (clean.length < 2) {
    return <View style={{ width, height }} />;
  }

  const lo = Math.min(...clean);
  const hi = Math.max(...clean);
  const span = hi - lo || 1;
  const pad = 2;
  const plotH = height - pad * 2;

  const d = clean
    .map((v, i) => {
      const x = (i / (clean.length - 1)) * width;
      const y = pad + (1 - (v - lo) / span) * plotH;
      return `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(" ");

  const rose = clean[clean.length - 1] >= clean[0];

  return (
    <Svg width={width} height={height}>
      <Path d={d} stroke={rose ? C.up : C.down} strokeWidth={1.4} fill="none" />
    </Svg>
  );
}
