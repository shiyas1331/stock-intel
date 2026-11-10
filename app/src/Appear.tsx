import { ReactNode, useEffect, useRef, useState } from "react";
import { Animated, Easing, StyleProp, ViewStyle } from "react-native";

/**
 * The app's one screen transition: content fades up into place, and back down on its
 * way out.
 *
 * Every screen used to arrive by simply existing — one frame without it, the next frame
 * with it. At a glance that reads as a jerk rather than as speed, and it reads worst on
 * the screens that are quickest, because there the hard cut is the only thing the eye
 * catches.
 *
 * Deliberately one component rather than a per-screen flourish: a detail page that rises
 * 14px while a tab fades and a list slides would be three different apps in a trench
 * coat. Callers choose `distance` and the two durations, and nothing else, so everything
 * moves on the same curve.
 *
 * Two ways to use it. Left alone it animates in once on mount, which is all a screen that
 * is simply replacing another needs. Pass `visible` and it also animates out, holding its
 * children mounted until the exit has finished — a caller cannot do that for itself,
 * because by the time it knows the screen should go it has usually already thrown away
 * what the screen was showing.
 */
export function Appear({
  children, style, delay = 0, distance = 12, duration = 260,
  visible = true, exitDuration = 190, onExited,
}: {
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  /** Milliseconds to wait before starting. For sequencing a header ahead of a body. */
  delay?: number;
  /** How far below its resting place the content starts, and sinks back to on leaving. */
  distance?: number;
  duration?: number;
  /**
   * False starts the exit; the children stay mounted until it finishes, then unmount.
   * Omitted, the component only ever animates in.
   */
  visible?: boolean;
  /**
   * Leaving is quicker than arriving. An entrance is the screen introducing itself and
   * can take its time; an exit is in the way of whatever the user asked for next.
   */
  exitDuration?: number;
  /**
   * Called once the exit has run to completion, never when it was cut short. Lets a
   * caller that is swapping one screen for another wait for the old one to finish
   * leaving before it mounts the new one, so the two never overlap.
   */
  onExited?: () => void;
}) {
  const anim = useRef(new Animated.Value(0)).current;
  // Mounted state of its own, so the children outlive the decision to hide them.
  const [present, setPresent] = useState(visible);
  // Held in a ref rather than listed as a dependency below. Callers pass an inline
  // arrow, which is a new function on every render; as a dependency it would restart
  // the animation from the top each time the parent re-rendered.
  const exited = useRef(onExited);
  exited.current = onExited;

  useEffect(() => {
    if (visible) {
      setPresent(true);
      Animated.timing(anim, {
        toValue: 1,
        duration,
        delay,
        // Out-cubic: quick off the mark, settling gently. An ease-in-out would hesitate
        // at the start, which on a screen the user has just tapped feels like lag.
        easing: Easing.out(Easing.cubic),
        // Opacity and translate are both native-driver properties, so this runs off the
        // JS thread and survives the render work that follows a screen opening — which
        // is exactly when the thread is busiest and a JS-driven animation would stutter.
        useNativeDriver: true,
      }).start();
      return;
    }
    Animated.timing(anim, {
      toValue: 0,
      duration: exitDuration,
      // In-cubic on the way out, mirroring the entrance: it leaves gently and finishes
      // quickly, rather than lingering at the end where it is still covering the screen.
      easing: Easing.in(Easing.cubic),
      useNativeDriver: true,
    }).start(({ finished }) => {
      // Only on a clean finish. An exit cut short by the screen being asked for again
      // must not then unmount it out from under the new entrance.
      if (!finished) return;
      setPresent(false);
      exited.current?.();
    });
  }, [visible, anim, delay, duration, exitDuration]);

  if (!present) return null;

  return (
    <Animated.View
      // A half-faded overlay is still a view on top of the list underneath it. Without
      // this, a tap aimed at the screen being revealed lands on the one leaving.
      pointerEvents={visible ? "auto" : "none"}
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

/**
 * Remembers the last non-null value it was handed.
 *
 * A screen that is leaving still has to draw itself for as long as the exit lasts, but
 * the state that said which screen it was has already been cleared — that clearing is
 * what started the exit. This holds on to the last real value so there is something to
 * render on the way out.
 */
export function useRetained<T>(value: T | null): T | null {
  const held = useRef<T | null>(value);
  if (value !== null) held.current = value;
  return held.current;
}
