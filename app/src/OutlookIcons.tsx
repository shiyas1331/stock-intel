import Svg, { Circle, Path, Rect } from "react-native-svg";

/**
 * The small marks the outlook list uses to carry direction and mood at a glance.
 *
 * Drawn rather than typed as "▲" and "▼": the arrow glyphs render at different weights
 * and baselines on every Android build, and two signals that must be read against each
 * other cannot be allowed to drift apart depending on the device's font.
 */

/** Direction, as a filled triangle. `up` false points it down. */
export function Arrow({ up, color, size = 11 }: {
  up: boolean; color: string; size?: number;
}) {
  return (
    <Svg width={size} height={size} viewBox="0 0 12 12">
      <Path
        d={up ? "M6 1.5 L11 10.5 L1 10.5 Z" : "M6 10.5 L1 1.5 L11 1.5 Z"}
        fill={color}
      />
    </Svg>
  );
}

/**
 * Sentiment, as a face. Three states rather than a continuum: the polarity behind it is
 * an average of a handful of headlines, and a dial would imply a precision it has not got.
 */
export function Mood({ tone, color, size = 14 }: {
  tone: "positive" | "negative" | "neutral"; color: string; size?: number;
}) {
  const mouth = {
    positive: "M4.5 9.5 Q7 12 9.5 9.5",
    negative: "M4.5 10.5 Q7 8 9.5 10.5",
    neutral: "M4.5 10 L9.5 10",
  }[tone];
  return (
    <Svg width={size} height={size} viewBox="0 0 14 14">
      <Circle cx="7" cy="7" r="6" stroke={color} strokeWidth={1.3} fill="none" />
      <Circle cx="5" cy="5.6" r="0.85" fill={color} />
      <Circle cx="9" cy="5.6" r="0.85" fill={color} />
      <Path d={mouth} stroke={color} strokeWidth={1.3} fill="none" strokeLinecap="round" />
    </Svg>
  );
}

/**
 * The forecast probability as a short bar.
 *
 * It is drawn from the centre, not from the left: 50% is the no-information point, so
 * the thing worth seeing is how far from the middle it sits and on which side. A bar
 * growing from the left would make 52% look like half a tank rather than what it is —
 * a hair above a coin flip.
 */
export function ProbBar({ probUp, color, line, width = 54, height = 6 }: {
  probUp: number; color: string; line: string; width?: number; height?: number;
}) {
  const mid = width / 2;
  // Clamped: a malformed probability should shorten the bar, not draw outside it.
  const p = Math.max(0, Math.min(1, probUp));
  const span = Math.abs(p - 0.5) * width;
  return (
    <Svg width={width} height={height}>
      <Rect x={0} y={height / 2 - 1} width={width} height={2} rx={1} fill={line} />
      <Rect
        x={p >= 0.5 ? mid : mid - span}
        y={0}
        width={Math.max(span, 1.5)}
        height={height}
        rx={height / 2}
        fill={color}
      />
      {/* The midpoint, so the eye has the 50% reference to judge the fill against. */}
      <Rect x={mid - 0.5} y={0} width={1} height={height} fill={line} />
    </Svg>
  );
}
