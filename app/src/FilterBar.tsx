import { StaggeredRow } from "./StaggeredRow";
import { useMemo } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { Palette, useTheme } from "./theme";

export type Choice<T> = { value: T; label: string; tint?: string };

type Props<T> = {
  choices: Choice<T>[];
  value: T;
  onChange: (value: T) => void;
  /** When present, the chips animate in and out with the containing section. */
  open?: boolean;
};

/**
 * One row of filter/sort chips, shared by every tab so the three read the same way.
 *
 * A plain wrapping View, not a horizontal ScrollView: a horizontal ScrollView inside this
 * flex column collapsed to less than its content's height and clipped every label through
 * the middle. Four short chips fit on a phone anyway, and `flexWrap` handles a narrower
 * screen by dropping to a second line, which a ScrollView would have hidden off-edge.
 *
 * `tint` lets a chip carry the colour it selects (red for HIGH, green for positive) so the
 * row is scannable without reading it.
 */
export function FilterBar<T extends string | null>({
  choices, value, onChange, open,
}: Props<T>) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  return (
    <StaggeredRow open={open ?? true} style={styles.bar}>
      {choices.map((c) => {
        const active = c.value === value;
        const tint = c.tint ?? C.text;
        return (
          <Pressable
            key={String(c.value)}
            onPress={() => onChange(c.value)}
            style={[styles.chip, active && { backgroundColor: tint, borderColor: tint }]}
          >
            <Text style={[styles.text, active && styles.textActive]}>{c.label}</Text>
          </Pressable>
        );
      })}
    </StaggeredRow>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  bar: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 7,
    paddingHorizontal: 16,
    paddingVertical: 9,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: C.line,
  },
  chip: {
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 14,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
    backgroundColor: C.card,
  },
  text: { color: C.dim, fontSize: 12.5, fontWeight: "500" },
  textActive: { color: C.bg },
});
