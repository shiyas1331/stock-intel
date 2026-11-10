import { ComponentRef, useMemo, useRef } from "react";
import { Keyboard, Pressable, StyleSheet, TextInput, View } from "react-native";
import Svg, { Line } from "react-native-svg";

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
  const input = useRef<ComponentRef<typeof TextInput>>(null);

  const clear = () => {
    onChange("");
    // Drop focus and the keyboard too. Clearing is how someone says they are finished
    // searching, and leaving the caret blinking over an empty box with the keyboard
    // covering half the list they wanted back is not that.
    input.current?.blur();
    Keyboard.dismiss();
  };

  return (
    <View style={styles.bar}>
      <View style={styles.field}>
        <TextInput
          ref={input}
          value={value}
          onChangeText={onChange}
          placeholder={placeholder}
          placeholderTextColor={C.dim}
          autoCorrect={false}
          style={styles.input}
          returnKeyType="search"
        />
        {value.length > 0 ? (
          <Pressable
            onPress={clear}
            accessibilityLabel="Clear search"
            // The cross is small, so the touch target is padded out well beyond it.
            hitSlop={12}
            style={({ pressed }) => [styles.clear, pressed && styles.clearPressed]}
          >
            <Svg width={11} height={11} viewBox="0 0 11 11">
              <Line x1="1" y1="1" x2="10" y2="10" stroke={C.bg}
                    strokeWidth={2} strokeLinecap="round" />
              <Line x1="10" y1="1" x2="1" y2="10" stroke={C.bg}
                    strokeWidth={2} strokeLinecap="round" />
            </Svg>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  bar: { paddingHorizontal: 16, paddingTop: 10, paddingBottom: 10 },
  field: {
    flexDirection: "row",
    alignItems: "center",
    backgroundColor: C.card,
    borderRadius: 10,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
    paddingRight: 8,
  },
  input: {
    flex: 1,
    paddingHorizontal: 13,
    paddingVertical: 10,
    color: C.text,
    fontSize: 14,
  },
  // A filled disc rather than a bare glyph: on a card the same colour as the field, a
  // thin cross on its own reads as a smudge instead of a control.
  clear: {
    width: 19, height: 19, borderRadius: 10,
    alignItems: "center", justifyContent: "center",
    backgroundColor: C.dim,
  },
  clearPressed: { opacity: 0.6 },
});
