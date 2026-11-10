import { ForwardRefExoticComponent, RefAttributes, useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  BackHandler,
  Linking,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { WebView as RNWebView, WebViewProps } from "react-native-webview";

/**
 * The part of the WebView imperative handle this screen uses.
 *
 * react-native-webview 14 ships two disagreeing declarations: its published index.d.ts
 * declares `class WebView` with these methods, while lib/WebView.d.ts declares a plain
 * FunctionComponent with no ref at all. Under React 19's types the class form makes the
 * component's props resolve to `never` as soon as a ref is attached, so the real props are
 * rejected. The implementation is in fact a forwardRef that exposes goBack and friends
 * through useImperativeHandle, so the component is narrowed to the shape it genuinely has
 * rather than dropped to `any` — which would have silently hidden a real mistake here too.
 */
type WebViewHandle = {
  goBack: () => void;
  goForward: () => void;
  reload: () => void;
};

const WebView = RNWebView as unknown as ForwardRefExoticComponent<
  WebViewProps & RefAttributes<WebViewHandle>
>;

import { NewsItem } from "../api";
import { Palette, useTheme } from "../theme";

type Props = { item: NewsItem; onClose: () => void };

/**
 * Reads a headline in place instead of handing it to the browser app.
 *
 * The stored URL is a Google News redirect, not the article: news.google.com answers it
 * with HTTP 200 and an empty body, then hops to the publisher **in JavaScript**, which
 * takes two to four seconds. So the spinner is not decoration — without it the WebView
 * shows a blank white page for several seconds and looks broken, which is the reason this
 * started out as Linking.openURL.
 *
 * `onNavigationStateChange` is how we know the hop happened: `loading` stays true until
 * the URL is no longer on news.google.com, so the spinner covers the whole redirect rather
 * than clearing when the interstitial itself finishes loading.
 */
export function ArticleScreen({ item, onClose }: Props) {
  const C = useTheme();
  const styles = useMemo(() => makeStyles(C), [C]);

  const [arrived, setArrived] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const [canGoBack, setCanGoBack] = useState(false);
  const web = useRef<WebViewHandle>(null);
  const opened = useRef(false);

  /**
   * Inside an article, back should retrace the page's own history before closing the
   * screen — tapping a link in the article and then pressing back should return to the
   * article, not dump you back to the list.
   *
   * Returning false when there is nowhere to go lets the shell's handler close the
   * screen, so the two compose instead of competing.
   */
  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      if (canGoBack) {
        web.current?.goBack();
        return true;
      }
      return false;
    });
    return () => sub.remove();
  }, [canGoBack]);

  const openExternally = () => {
    opened.current = true;
    Linking.openURL(item.url).catch(() => undefined);
  };

  return (
    <View style={styles.wrap}>
      <View style={styles.bar}>
        <Pressable onPress={onClose} hitSlop={12}>
          <Text style={styles.close}>‹ Back</Text>
        </Pressable>
        <Text style={styles.source} numberOfLines={1}>
          {item.source ?? item.symbol}
        </Text>
        {/* Paywalls and consent walls are a fact of news sites; keep an escape hatch. */}
        <Pressable onPress={openExternally} hitSlop={12}>
          <Text style={styles.external}>Open ↗</Text>
        </Pressable>
      </View>

      {failed ? (
        <View style={styles.center}>
          <Text style={styles.errorTitle}>Could not load the article</Text>
          <Text style={styles.errorBody}>{failed}</Text>
          <Pressable onPress={openExternally} style={styles.button}>
            <Text style={styles.buttonText}>Open in browser</Text>
          </Pressable>
        </View>
      ) : (
        <>
          <WebView
            ref={web}
            source={{ uri: item.url }}
            style={styles.web}
            containerStyle={styles.web}
            onNavigationStateChange={(nav) => {
              if (!nav.url.includes("news.google.com")) setArrived(true);
              setCanGoBack(nav.canGoBack);
            }}
            onError={({ nativeEvent }) =>
              setFailed(nativeEvent.description || "The page failed to load.")}
            javaScriptEnabled
            domStorageEnabled
            startInLoadingState={false}
            setSupportMultipleWindows={false}
          />
          {!arrived ? (
            <View style={styles.overlay} pointerEvents="none">
              <ActivityIndicator color={C.dim} />
              <Text style={styles.loadingText}>Following the link…</Text>
            </View>
          ) : null}
        </>
      )}
    </View>
  );
}

const makeStyles = (C: Palette) => StyleSheet.create({
  wrap: { flex: 1, backgroundColor: C.bg },
  bar: {
    flexDirection: "row", alignItems: "center", justifyContent: "space-between",
    gap: 12, paddingHorizontal: 20, paddingVertical: 12,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.line,
  },
  close: { color: C.dim, fontSize: 14 },
  source: { color: C.text, fontSize: 13, flex: 1, textAlign: "center" },
  external: { color: C.dim, fontSize: 13 },
  // White, not the app's dark background. Publisher pages are light-themed and many leave
  // the body background unset, so a dark surface shows through behind their dark text and
  // the article renders black-on-black. Our own chrome above stays dark; the page gets the
  // canvas it was designed for.
  web: { flex: 1, backgroundColor: "#FFFFFF" },
  overlay: {
    // RN 0.88 dropped StyleSheet.absoluteFillObject, and absoluteFill is a registered
    // style ID rather than a plain object, so it cannot be spread. Written out instead.
    // `top` clears the header bar so Back stays usable while the redirect is in flight.
    position: "absolute",
    top: 54, left: 0, right: 0, bottom: 0,
    backgroundColor: C.bg, alignItems: "center", justifyContent: "center", gap: 12,
  },
  loadingText: { color: C.dim, fontSize: 12.5 },
  center: { flex: 1, alignItems: "center", justifyContent: "center", gap: 10, padding: 32 },
  errorTitle: { color: C.text, fontSize: 15, fontWeight: "600" },
  errorBody: { color: C.dim, fontSize: 12.5, textAlign: "center", lineHeight: 18 },
  button: {
    marginTop: 10, paddingHorizontal: 16, paddingVertical: 9,
    borderRadius: 16, backgroundColor: C.card,
    borderWidth: StyleSheet.hairlineWidth, borderColor: C.line,
  },
  buttonText: { color: C.text, fontSize: 13, fontWeight: "500" },
});
