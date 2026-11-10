import { ReactNode, useEffect, useRef, useState } from "react";
import { Animated, Easing, StyleSheet, View } from "react-native";

/**
 * Expands and collapses its children, animating height and opacity together.
 *
 * Animated rather than LayoutAnimation: LayoutAnimation is not reliably supported under
 * the New Architecture, and silently doing nothing is a worse failure than a few lines of
 * explicit animation.
 *
 * The content is measured once while laid out, then the wrapper animates to that height.
 * `useNativeDriver` is false because height is a layout property the native driver cannot
 * touch; opacity alone could run natively, but splitting them across two drivers makes
 * them drift apart visibly.
 */
export function Collapsible({ open, children }: { open: boolean; children: ReactNode }) {
  const [height, setHeight] = useState<number | null>(null);
  const anim = useRef(new Animated.Value(open ? 1 : 0)).current;

  useEffect(() => {
    // Opening and closing are not mirror images. On the way in the height leads and the
    // children follow it down the page. On the way out the children have to leave first,
    // so the height holds briefly and then takes longer than the stagger needs — closing
    // in 220ms simply clipped the content away before any of it had animated, which read
    // as the panel snapping shut.
    Animated.sequence([
      Animated.delay(open ? 0 : 90),
      Animated.timing(anim, {
        toValue: open ? 1 : 0,
        duration: open ? 240 : 260,
        easing: open ? Easing.out(Easing.cubic) : Easing.in(Easing.cubic),
        useNativeDriver: false,
      }),
    ]).start();
  }, [open, anim]);

  // Before the first measurement, render at natural height so nothing is ever invisible
  // because a layout pass has not happened yet.
  if (height === null) {
    return (
      <View onLayout={(e) => setHeight(e.nativeEvent.layout.height)}>{children}</View>
    );
  }

  return (
    <Animated.View
      style={{
        height: anim.interpolate({ inputRange: [0, 1], outputRange: [0, height] }),
        opacity: anim,
        overflow: "hidden",
      }}
    >
      <View style={styles.inner}>{children}</View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  // Pinned to the top so the content does not squash as the wrapper shrinks.
  inner: { position: "absolute", left: 0, right: 0, top: 0 },
});
