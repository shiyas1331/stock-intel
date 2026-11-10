import { ReactNode, useEffect, useRef } from "react";
import { Animated, Easing, StyleProp, ViewStyle } from "react-native";

/**
 * The app's one entrance animation: content fades up into place instead of appearing.
 *
 * Every screen used to arrive by simply existing — one frame without it, the next frame
 * with it. At a glance that reads as a jerk rather than as speed, and it reads worst on
 * the screens that are quickest, because there the hard cut is the only thing the eye
 * catches.
 *
 * Deliberately one component rather than a per-screen flourish: a detail page that rises
 * 14px while a tab fades and a list slides would be three different apps in a trench
 * coat. Callers choose `distance` and `duration`, and nothing else, so everything moves
 * on the same curve.
 *
 * The animation runs once per mount. To replay it when the content changes rather than
 * the component — the same overlay showing a different stock, say — give it a `key`.
 */
export function Appear({
  children, style, delay = 0, distance = 12, duration = 260,
}: {
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  /** Milliseconds to wait before starting. For sequencing a header ahead of a body. */
  delay?: number;
  /** How far below its resting place the content starts, in points. */
  distance?: number;
  duration?: number;
}) {
  const anim = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    Animated.timing(anim, {
      toValue: 1,
      duration,
      delay,
      // Out-cubic: quick off the mark, settling gently. An ease-in-out would hesitate at
      // the start, which on a screen the user has just tapped feels like lag.
      easing: Easing.out(Easing.cubic),
      // Opacity and translate are both native-driver properties, so this runs off the JS
      // thread and survives the render work that follows a screen opening — which is
      // exactly when the thread is busiest and a JS-driven animation would stutter.
      useNativeDriver: true,
    }).start();
  }, [anim, delay, duration]);

  return (
    <Animated.View
      style={[
        style,
        {
          opacity: anim,
          transform: [{
            translateY: anim.interpolate({
              inputRange: [0, 1], outputRange: [distance, 0],
            }),
          }],
        },
      ]}
    >
      {children}
    </Animated.View>
  );
}
