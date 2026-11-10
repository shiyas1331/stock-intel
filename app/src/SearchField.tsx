import { useMemo } from "react";
import { StyleSheet, TextInput, View } from "react-native";

import { Palette, useTheme } from "./theme";

/**
 * The one search field, so every tab's looks and sits the same.
 *
 * Always above the filter control: looking something up is the commoner action, and a
 * search box below a sort row is the thing people fail to find.
 */
export function SearchField({ value, onChange, placeholder }: {
  value: string; onChange: (next: string) => void; placeholder: string;
}) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);
  return (
    <View style={styles.bar}>
      <TextInput
        value={value}
        onChangeText={onChange}
        placeholder={placeholder}
        placeholderTextColor={C.dim}
        autoCorrect={false}
        style={styles.input}
      />
    </View>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  bar: { paddingHorizontal: 16, paddingTop: 10, paddingBottom: 10 },
  input: {
    backgroundColor: C.card, borderRadius: 10, paddingHorizontal: 13, paddingVertical: 10,
    color: C.text, fontSize: 14,
    borderWidth: StyleSheet.hairlineWidth, borderColor: C.line,
  },
});
