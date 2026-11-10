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
    Animated.timing(anim, {
      toValue: open ? 1 : 0,
      duration: 220,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: false,
    }).start();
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
