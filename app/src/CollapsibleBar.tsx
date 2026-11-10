import { ReactNode, useMemo } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { Collapsible } from "./Collapsible";
import { Palette, useTheme } from "./theme";

/**
 * A summary line you can tap to reveal the controls behind it.
 *
 * Used for both the tab row and the filter chips. Collapsed, the bar still states the
 * current choice — hiding the controls is reasonable, hiding *what is selected* is not,
 * and a list filtered to High alerts with nothing on screen saying so is a way to confuse
 * someone about their own data.
 */
export function CollapsibleBar({ label, value, open, onToggle, children }: {
  label: string;
  value: string;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  return (
    <View style={styles.wrap}>
      <Pressable
        onPress={onToggle}
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        accessibilityLabel={`${label}: ${value}. Tap to ${open ? "collapse" : "expand"}.`}
        style={({ pressed }) => [styles.bar, pressed && styles.barPressed]}
      >
        <Text style={styles.label}>{label}</Text>
        <Text style={styles.value} numberOfLines={1}>{value}</Text>
        {/* A caret rather than an icon font: one glyph, no dependency, and it rotates
            with the state so the direction always matches what tapping will do. */}
        <Text style={[styles.caret, open && styles.caretOpen]}>⌄</Text>
      </Pressable>
      <Collapsible open={open}>{children}</Collapsible>
    </View>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  wrap: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.line },
  bar: {
    flexDirection: "row", alignItems: "center", gap: 8,
    paddingHorizontal: 16, paddingVertical: 11,
  },
  barPressed: { backgroundColor: C.card },
  label: {
    color: C.dim, fontSize: 11, textTransform: "uppercase", letterSpacing: 0.6,
  },
  value: { color: C.text, fontSize: 13, fontWeight: "600", flex: 1 },
  caret: {
    color: C.dim, fontSize: 18, lineHeight: 20, marginTop: -4,
    transform: [{ rotate: "0deg" }],
  },
  caretOpen: { transform: [{ rotate: "180deg" }], marginTop: 2 },
});
