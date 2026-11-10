import { ReactNode, useEffect, useMemo, useRef } from "react";
import {
  Animated,
  Easing,
  PanResponder,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { Palette, useTheme } from "./theme";

/** How far the row sits open, and how much drag it takes to get there. */
const ACTION_WIDTH = 96;
const OPEN_AT = ACTION_WIDTH * 0.45;

/**
 * The one row currently open, so opening another closes it.
 *
 * A column of rows each holding a Remove button open is not a list anyone can read, and
 * the more of them are open the likelier the next tap hits a destructive button the user
 * had forgotten was there. Module-level rather than context: there is one swipeable list
 * in the app, and a row left open in it should close even if the next one opened lived
 * somewhere else — which is exactly what a single shared slot gives.
 */
let openRow: (() => void) | null = null;

/**
 * A list row that slides left to reveal one action, the way the iOS lists everyone has
 * already learned do.
 *
 * Built on PanResponder rather than a gesture library: the app carries neither
 * react-native-gesture-handler nor reanimated, and pulling in a native module — and the
 * rebuild that comes with it — to move one row sideways is a poor trade. The cost is
 * that the drag is driven from JS, which for a horizontal translate on one row is not
 * something a hand can detect.
 *
 * Swipe reveals the action; it does not fire it. A gesture that deletes the moment it
 * passes a threshold will eventually delete something during a scroll, and this list is
 * scrolled far more than it is edited.
 */
export function SwipeRow({ children, actionLabel = "Remove", onAction }: {
  children: ReactNode;
  actionLabel?: string;
  onAction: () => void;
}) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);
  const x = useRef(new Animated.Value(0)).current;
  // Where the row was when the current gesture began, so a second drag continues from
  // the open position instead of jumping back to zero.
  const start = useRef(0);

  // Stable identity, so the shared slot can tell this row's closer from any other's.
  // Refs only inside it, so creating it once is safe.
  const closeSelf = useRef<(() => void) | null>(null);
  if (!closeSelf.current) closeSelf.current = () => settle(0);

  const settle = (to: number) => {
    if (to === 0) {
      if (openRow === closeSelf.current) openRow = null;
    } else {
      if (openRow && openRow !== closeSelf.current) openRow();
      openRow = closeSelf.current;
    }
    start.current = to;
    Animated.timing(x, {
      toValue: to,
      duration: 180,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  };

  // A row that leaves while open — removed, filtered out, or scrolled far enough for
  // the list to recycle it — must not leave the slot pointing at a closer that can no
  // longer do anything, or the next row to open would find it occupied and never open.
  useEffect(() => () => {
    if (openRow === closeSelf.current) openRow = null;
  }, []);

  const pan = useMemo(
    () => PanResponder.create({
      // Claim the gesture only once it is clearly horizontal. The row sits inside a
      // vertically scrolling list, and a responder that grabs anything with sideways
      // drift in it makes the list feel like it is catching on every row.
      onMoveShouldSetPanResponder: (_e, g) =>
        Math.abs(g.dx) > 12 && Math.abs(g.dx) > Math.abs(g.dy) * 1.6,
      onPanResponderGrant: () => x.stopAnimation((v) => { start.current = v; }),
      onPanResponderMove: (_e, g) => {
        const next = start.current + g.dx;
        // Left only, and no further than the action is wide. Rubber-banding past the
        // action would suggest there is something else out there.
        x.setValue(Math.min(0, Math.max(-ACTION_WIDTH, next)));
      },
      onPanResponderRelease: (_e, g) => {
        const next = start.current + g.dx;
        // A fast flick counts even if it did not travel far, which is how the gesture
        // behaves everywhere else and what a hand expects.
        const flung = g.vx < -0.35;
        settle(flung || next < -OPEN_AT ? -ACTION_WIDTH : 0);
      },
      onPanResponderTerminate: () => settle(0),
    }),
    [x],
  );

  return (
    <View style={styles.wrap}>
      {/*
        Behind the row, not inside the sliding layer: it has to stay still while the row
        moves off it, which is what makes the row read as a card lifting aside rather
        than the whole thing scrolling.
      */}
      <View style={styles.actionLayer} pointerEvents="box-none">
        <Pressable
          onPress={() => { settle(0); onAction(); }}
          style={({ pressed }) => [styles.action, pressed && styles.actionPressed]}
        >
          <Text style={styles.actionText}>{actionLabel}</Text>
        </Pressable>
      </View>

      <Animated.View
        style={[styles.front, { transform: [{ translateX: x }] }]}
        {...pan.panHandlers}
      >
        {children}
      </Animated.View>
    </View>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  wrap: { backgroundColor: C.bg },
  actionLayer: {
    position: "absolute", top: 0, left: 0, right: 0, bottom: 0,
    alignItems: "flex-end",
    justifyContent: "center",
  },
  action: {
    width: ACTION_WIDTH,
    height: "100%",
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: C.down,
  },
  actionPressed: { opacity: 0.8 },
  actionText: {
    // Fixed white rather than C.text: it sits on the red action in both themes, where
    // the light palette's near-black text would be unreadable.
    color: "#FFFFFF",
    fontSize: 13,
    fontWeight: "700",
    letterSpacing: 0.2,
  },
  // Opaque, or the action behind it shows through the row it is supposed to be under.
  front: { backgroundColor: C.bg },
});
