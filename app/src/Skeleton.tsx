import { useEffect, useMemo, useRef } from "react";
import { Animated, Easing, StyleSheet, View } from "react-native";

import { Palette, useTheme } from "./theme";

/**
 * A placeholder block that breathes while data loads.
 *
 * Replaces a bare spinner on first load. A spinner says "something is happening"; a
 * skeleton says what is about to arrive, so the screen does not jump when it does — and
 * on a list that is nearly always the more useful signal.
 */
function Shimmer({ width, height, radius = 4 }: {
  width: number | `${number}%`; height: number; radius?: number;
}) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  const pulse = useRef(new Animated.Value(0.35)).current;

  useEffect(() => {
    // useNativeDriver: opacity is one of the few properties the native driver handles,
    // so this animates off the JS thread and keeps running while data is being parsed.
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, {
          toValue: 0.75, duration: 700, easing: Easing.inOut(Easing.ease),
          useNativeDriver: true,
        }),
        Animated.timing(pulse, {
          toValue: 0.35, duration: 700, easing: Easing.inOut(Easing.ease),
          useNativeDriver: true,
        }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [pulse]);

  return (
    <Animated.View
      style={{ width, height, borderRadius: radius, backgroundColor: C.card,
               opacity: pulse }}
    />
  );
}

/** Stand-in rows shaped like the list they precede. */
export function SkeletonList({ rows = 7, variant = "price" }: {
  rows?: number; variant?: "price" | "text";
}) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  return (
    <View style={styles.wrap}>
      {Array.from({ length: rows }).map((_, i) => (
        <View key={i} style={styles.row}>
          {variant === "price" ? (
            <>
              <View style={styles.left}>
                <Shimmer width={92} height={14} />
                <Shimmer width={120} height={10} />
              </View>
              <View style={styles.right}>
                <Shimmer width={76} height={14} />
                <Shimmer width={48} height={10} />
              </View>
            </>
          ) : (
            <View style={styles.block}>
              <Shimmer width={"62%"} height={12} />
              <Shimmer width={"92%"} height={10} />
              <Shimmer width={"78%"} height={10} />
            </View>
          )}
        </View>
      ))}
    </View>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  wrap: { paddingTop: 6 },
  row: {
    flexDirection: "row", justifyContent: "space-between", alignItems: "center",
    paddingHorizontal: 20, paddingVertical: 14,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.line,
  },
  left: { gap: 7 },
  right: { alignItems: "flex-end", gap: 7 },
  block: { flex: 1, gap: 7 },
});
