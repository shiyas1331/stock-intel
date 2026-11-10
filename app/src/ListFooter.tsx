import { ActivityIndicator, StyleSheet, Text, View } from "react-native";

import { Palette, useTheme } from "./theme";
import { useMemo } from "react";

/**
 * The end of a paged list, stating how much of it you have seen.
 *
 * Without a figure here a capped list looks complete: the Alerts tab showed 60 rows of
 * 2,522 and ended with nothing to suggest otherwise.
 */
export function ListFooter({ shown, total, loading }: {
  shown: number; total: number; loading: boolean;
}) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);
  if (loading) {
    return (
      <View style={styles.wrap}>
        <ActivityIndicator color={C.dim} size="small" />
      </View>
    );
  }
  if (total === 0) return null;
  return (
    <View style={styles.wrap}>
      <Text style={styles.text}>
        {shown >= total
          ? `All ${total.toLocaleString()} shown`
          : `Showing ${shown.toLocaleString()} of ${total.toLocaleString()} — scroll for more`}
      </Text>
    </View>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  wrap: { paddingVertical: 20, alignItems: "center" },
  text: { color: C.dim, fontSize: 11.5 },
});
