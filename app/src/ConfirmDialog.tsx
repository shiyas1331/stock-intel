import { useEffect, useRef } from "react";
import {
  Animated,
  Easing,
  Modal,
  Pressable,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";

import { Palette, useTheme } from "./theme";

/**
 * The app's confirmation dialog.
 *
 * `Alert.alert` was doing this job, and it was the one surface in the app that ignored
 * the theme: a stark system dialog with system type and flat blue text buttons, landing
 * on top of screens that are otherwise all rounded cards and tabular numbers. It also
 * renders differently on each OS version, so it is the one thing in a demo nobody can
 * predict the look of.
 *
 * Deliberately a `Modal` rather than an absolutely-positioned view: a confirmation has to
 * sit above everything, take the hardware back button, and block what is underneath —
 * all of which Modal does natively and a positioned view has to reimplement badly.
 */
export function ConfirmDialog({
  visible, title, body, confirmLabel = "Confirm", cancelLabel = "Cancel",
  destructive = false, onConfirm, onCancel,
}: {
  visible: boolean;
  title: string;
  body?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Tints the confirm button red and gives it the weight, for an irreversible action. */
  destructive?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const C = useTheme();
  const styles = makeStyles(C);
  const { width } = useWindowDimensions();
  const anim = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    // Only the entrance is animated. Modal unmounts its content as soon as `visible`
    // goes false, so an exit here would never be seen — the dismissal animation that
    // matters is the platform's own, and fighting it looks worse than leaving it.
    anim.setValue(0);
    if (!visible) return;
    Animated.timing(anim, {
      toValue: 1,
      duration: 180,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  }, [visible, anim]);

  const confirmTone = destructive ? C.down : C.text;

  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      // Android's back button has to cancel, not fall through to the screen underneath
      // and pop it while a question about it is still on screen.
      onRequestClose={onCancel}
      statusBarTranslucent
    >
      {/* Tapping outside cancels, which is what every dialog on the platform does. */}
      <Pressable style={styles.scrim} onPress={onCancel}>
        <Animated.View
          style={[
            styles.card,
            { maxWidth: Math.min(width - 48, 420) },
            {
              opacity: anim,
              transform: [
                { scale: anim.interpolate({ inputRange: [0, 1], outputRange: [0.94, 1] }) },
              ],
            },
          ]}
        >
          {/* Stops a tap on the card itself reaching the scrim and dismissing it. */}
          <Pressable onPress={() => {}}>
            <Text style={styles.title}>{title}</Text>
            {body ? <Text style={styles.body}>{body}</Text> : null}
            <View style={styles.actions}>
              <Pressable
                onPress={onCancel}
                style={({ pressed }) => [styles.button, pressed && styles.buttonPressed]}
              >
                <Text style={styles.cancelText}>{cancelLabel}</Text>
              </Pressable>
              <Pressable
                onPress={onConfirm}
                style={({ pressed }) => [
                  styles.button,
                  styles.confirmButton,
                  { borderColor: confirmTone },
                  pressed && styles.buttonPressed,
                ]}
              >
                <Text style={[styles.confirmText, { color: confirmTone }]}>
                  {confirmLabel}
                </Text>
              </Pressable>
            </View>
          </Pressable>
        </Animated.View>
      </Pressable>
    </Modal>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  scrim: {
    flex: 1,
    // Fixed black rather than a palette colour: this sits over whatever the screen
    // happens to be, and it has to darken it in both themes.
    backgroundColor: "rgba(0,0,0,0.55)",
    alignItems: "center",
    justifyContent: "center",
    padding: 24,
  },
  card: {
    width: "100%",
    backgroundColor: C.card,
    borderRadius: 18,
    paddingHorizontal: 22,
    paddingTop: 20,
    paddingBottom: 14,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
    // Lifts the card off the scrim on Android, where a flat panel on a dim background
    // reads as part of the screen rather than on top of it.
    elevation: 8,
    shadowColor: "#000",
    shadowOpacity: 0.3,
    shadowRadius: 18,
    shadowOffset: { width: 0, height: 8 },
  },
  title: {
    color: C.text,
    fontSize: 18,
    fontWeight: "600",
    letterSpacing: -0.3,
  },
  body: {
    color: C.dim,
    fontSize: 13.5,
    lineHeight: 20,
    marginTop: 8,
  },
  actions: {
    flexDirection: "row",
    justifyContent: "flex-end",
    gap: 10,
    marginTop: 20,
  },
  button: {
    paddingHorizontal: 18,
    paddingVertical: 10,
    borderRadius: 11,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "transparent",
    minWidth: 88,
    alignItems: "center",
  },
  buttonPressed: { opacity: 0.6 },
  confirmButton: { borderWidth: 1 },
  cancelText: { color: C.dim, fontSize: 14, fontWeight: "600" },
  confirmText: { fontSize: 14, fontWeight: "700" },
});
