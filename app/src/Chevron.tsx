import { useEffect, useRef } from "react";
import { Animated, Easing } from "react-native";
import Svg, { Path } from "react-native-svg";

const AnimatedSvg = Animated.createAnimatedComponent(Svg);

/**
 * A drawn chevron that rotates between states.
 *
 * Replaces the "⌄" glyph, which rendered in the system font at whatever weight and
 * baseline that font chose — next to type set in the app's own scale it read as a
 * character that had wandered in rather than part of the design. Drawn here it takes the
 * app's stroke weight and its colour from the palette, and it rotates rather than
 * swapping between two characters.
 */
export function Chevron({ open, color, size = 16 }: {
  open: boolean; color: string; size?: number;
}) {
  const spin = useRef(new Animated.Value(open ? 1 : 0)).current;

  useEffect(() => {
    Animated.timing(spin, {
      toValue: open ? 1 : 0,
      duration: 240,
      easing: Easing.out(Easing.cubic),
      // Rotation is a transform, so this runs on the native thread and stays smooth
      // while the list below is re-laying out.
      useNativeDriver: true,
    }).start();
  }, [open, spin]);

  return (
    <AnimatedSvg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      style={{
        transform: [{
          rotate: spin.interpolate({
            inputRange: [0, 1], outputRange: ["0deg", "180deg"],
          }),
        }],
      }}
    >
      <Path
        d="M5 9l7 7 7-7"
        stroke={color}
        strokeWidth={2.4}
        strokeLinecap="round"
        strokeLinejoin="round"
        fill="none"
      />
    </AnimatedSvg>
  );
}
