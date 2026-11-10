import { Children, ReactNode, useEffect, useRef } from "react";
import { Animated, Easing, StyleProp, ViewStyle } from "react-native";

/**
 * Reveals its children one after another rather than all at once.
 *
 * A single height animation makes a row of chips appear as one slab, which at this size
 * reads as a jump rather than a transition. Staggering them gives the eye something to
 * follow and makes a 240ms animation feel deliberate instead of abrupt.
 *
 * Closing runs the stagger in reverse — last chip first — so the row gathers back towards
 * the control that opened it instead of unravelling away from it.
 */
export function StaggeredRow({ open, style, children }: {
  open: boolean;
  style?: StyleProp<ViewStyle>;
  children: ReactNode;
}) {
  const items = Children.toArray(children);
  const anims = useRef<Animated.Value[]>([]);
  if (anims.current.length !== items.length) {
    anims.current = items.map(
      (_, i) => anims.current[i] ?? new Animated.Value(open ? 1 : 0));
  }

  useEffect(() => {
    // Closing is quicker per item and tighter between them, so the whole row is gone
    // before the container's height finishes collapsing. Opening can afford to be
    // leisurely; leaving should not keep anyone waiting.
    const steps = anims.current.map((value) =>
      Animated.timing(value, {
        toValue: open ? 1 : 0,
        duration: open ? 220 : 150,
        easing: open ? Easing.out(Easing.cubic) : Easing.in(Easing.cubic),
        useNativeDriver: true,
      }));
    // Reversed on close: the row gathers back towards the control that opened it rather
    // than unravelling away from it.
    Animated.stagger(open ? 30 : 18, open ? steps : [...steps].reverse()).start();
  }, [open, items.length]);

  return (
    <Animated.View style={style}>
      {items.map((child, i) => (
        <Animated.View
          key={i}
          style={{
            opacity: anims.current[i],
            transform: [
              {
                translateY: anims.current[i].interpolate({
                  inputRange: [0, 1], outputRange: [-14, 0],
                }),
              },
              {
                scale: anims.current[i].interpolate({
                  inputRange: [0, 1], outputRange: [0.94, 1],
                }),
              },
            ],
          }}
        >
          {child}
        </Animated.View>
      ))}
    </Animated.View>
  );
}
