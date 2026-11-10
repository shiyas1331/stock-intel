import { useEffect, useMemo, useRef } from "react";
import { Animated, Easing, StyleSheet, View } from "react-native";

import { Palette, useTheme } from "./theme";

/**
 * A placeholder block that breathes while data loads.
 *
 * A spinner says "something is happening"; a skeleton says what is about to arrive, so
 * the screen does not jump when it does. That only holds if the skeleton matches the
 * layout it stands in for — a generic list of grey bars in front of a chart is its own
 * kind of lie — hence a shape per screen below rather than one shared blob.
 */
export function Shimmer({ width, height, radius = 4 }: {
  width: number | `${number}%`; height: number; radius?: number;
}) {
  const C = useTheme();
  const pulse = useRef(new Animated.Value(0.35)).current;

  useEffect(() => {
    // useNativeDriver: opacity is one of the few properties the native driver handles,
    // so this animates off the JS thread and keeps running while data is being parsed.
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, {
          toValue: 0.8, duration: 700, easing: Easing.inOut(Easing.ease),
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

export type SkeletonVariant = "price" | "alert" | "news" | "outlook";

/** Rows shaped like the list they precede. */
export function SkeletonList({ rows = 7, variant = "price" }: {
  rows?: number; variant?: SkeletonVariant;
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
              <Shimmer width={70} height={30} radius={8} />
              <View style={styles.priceRight}>
                <Shimmer width={76} height={14} />
                <Shimmer width={48} height={10} />
              </View>
            </>
          ) : variant === "alert" ? (
            <View style={styles.block}>
              <View style={styles.inline}>
                <Shimmer width={62} height={18} radius={4} />
                <Shimmer width={96} height={14} />
                <View style={styles.spacer} />
                <Shimmer width={104} height={11} />
              </View>
              <Shimmer width={"96%"} height={11} />
              <Shimmer width={"64%"} height={11} />
            </View>
          ) : variant === "news" ? (
            <View style={styles.block}>
              <View style={styles.inline}>
                <Shimmer width={3} height={13} radius={2} />
                <Shimmer width={78} height={12} />
                <Shimmer width={62} height={11} />
                <View style={styles.spacer} />
                <Shimmer width={92} height={10} />
              </View>
              <Shimmer width={"94%"} height={12} />
              <Shimmer width={"72%"} height={12} />
              <Shimmer width={84} height={10} />
            </View>
          ) : (
            <View style={styles.block}>
              <View style={styles.inline}>
                <Shimmer width={96} height={15} />
                <Shimmer width={120} height={11} />
                <View style={styles.spacer} />
                <Shimmer width={74} height={22} radius={11} />
              </View>
              <Shimmer width={"70%"} height={11} />
            </View>
          )}
        </View>
      ))}
    </View>
  );
}

/** The symbol page: price, outlook card, chart, then the section tabs. */
export function SkeletonDetail() {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);
  return (
    <View style={styles.detail}>
      <Shimmer width={190} height={32} />
      <Shimmer width={150} height={11} />
      <View style={styles.gap} />
      <Shimmer width={"100%"} height={112} radius={10} />
      <View style={styles.gap} />
      <View style={styles.inline}>
        <Shimmer width={66} height={32} radius={16} />
        <Shimmer width={66} height={32} radius={16} />
        <Shimmer width={66} height={32} radius={16} />
      </View>
      <View style={styles.gap} />
      <Shimmer width={"100%"} height={190} radius={8} />
      <View style={styles.gap} />
      <View style={styles.inline}>
        <Shimmer width={92} height={30} radius={15} />
        <Shimmer width={76} height={30} radius={15} />
        <Shimmer width={96} height={30} radius={15} />
      </View>
      <View style={styles.gap} />
      <Shimmer width={"92%"} height={12} />
      <Shimmer width={"98%"} height={12} />
      <Shimmer width={"60%"} height={12} />
    </View>
  );
}

/** The compare page: picker chips, chart, then the table. */
export function SkeletonCompare() {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);
  return (
    <View style={styles.detail}>
      <Shimmer width={"90%"} height={11} />
      <Shimmer width={"72%"} height={11} />
      <View style={styles.gap} />
      <Shimmer width={"100%"} height={210} radius={8} />
      <View style={styles.gap} />
      <View style={styles.inline}>
        <Shimmer width={88} height={12} />
        <Shimmer width={88} height={12} />
      </View>
      <View style={styles.gap} />
      <Shimmer width={"100%"} height={230} radius={10} />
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
  left: { gap: 7, flex: 1 },
  priceRight: { alignItems: "flex-end", gap: 7, width: 104 },
  block: { flex: 1, gap: 8 },
  inline: { flexDirection: "row", alignItems: "center", gap: 9 },
  spacer: { flex: 1 },
  detail: { padding: 20, gap: 9 },
  gap: { height: 6 },
});
