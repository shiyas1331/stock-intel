import { useEffect, useRef } from "react";
import { Platform } from "react-native";
import * as Notifications from "expo-notifications";

import { Alert } from "./api";

const CHANNEL_ID = "alerts";

/**
 * Raise a device notification when a new HIGH alert appears.
 *
 * These are **local** notifications, not server push. The app is polling the alerts
 * endpoint anyway, so it already knows when something new arrives and can post a
 * notification itself. That means no Firebase project and no device-token registry, and
 * it behaves identically from the user's side — but nothing is delivered while the app is
 * closed, which is exactly what server push would add. The report should say so rather
 * than claim push.
 *
 * HIGH only. There are 873 alerts in the table and 123 of them are HIGH; notifying on
 * MEDIUM and LOW would train the user to swipe them away, which is worse than silence.
 */
/**
 * Open the symbol a tapped notification refers to.
 *
 * `useLastNotificationResponse` covers both cases that matter: a tap while the app is
 * running, and a tap that cold-starts it — the second is the one a listener registered in
 * an effect would miss, because the response arrives before React has mounted.
 *
 * The identifier of the handled response is remembered, since the hook keeps returning
 * the same response on every render and would otherwise yank the user back to that symbol
 * every time they navigated away.
 */
export function useNotificationNavigation(onSelectSymbol: (symbol: string) => void) {
  const response = Notifications.useLastNotificationResponse();
  const handled = useRef<string | null>(null);

  useEffect(() => {
    if (!response) return;
    const id = response.notification.request.identifier;
    if (handled.current === id) return;
    const symbol = response.notification.request.content.data?.symbol;
    if (typeof symbol === "string" && symbol) {
      handled.current = id;
      onSelectSymbol(symbol);
    }
  }, [response, onSelectSymbol]);
}


export function useAlertNotifications(alerts: Alert[], enabled = true) {
  // The newest alert already accounted for. Seeded on the first load *without* notifying,
  // so opening the app does not fire one notification per alert already in the table.
  const watermark = useRef<string | null>(null);
  const ready = useRef(false);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;

    (async () => {
      Notifications.setNotificationHandler({
        handleNotification: async () => ({
          shouldShowBanner: true,
          shouldShowList: true,
          shouldPlaySound: false,
          shouldSetBadge: false,
        }),
      });

      if (Platform.OS === "android") {
        // Android needs a channel before anything will show; without one the post
        // silently does nothing on modern versions.
        await Notifications.setNotificationChannelAsync(CHANNEL_ID, {
          name: "Market alerts",
          importance: Notifications.AndroidImportance.DEFAULT,
          sound: null,
        });
      }

      const current = await Notifications.getPermissionsAsync();
      if (!current.granted && current.canAskAgain) {
        await Notifications.requestPermissionsAsync();
      }
      if (!cancelled) ready.current = true;
    })();

    return () => {
      cancelled = true;
    };
  }, [enabled]);

  useEffect(() => {
    if (!enabled || alerts.length === 0) return;

    // The endpoint returns newest first.
    const newest = alerts[0];
    const key = `${newest.symbol}@${newest.ts}`;

    if (watermark.current === null) {
      watermark.current = key;
      return;
    }
    if (key === watermark.current) return;

    // Everything above the previous watermark is new since the last poll.
    const seenAt = alerts.findIndex((a) => `${a.symbol}@${a.ts}` === watermark.current);
    const fresh = seenAt === -1 ? alerts.slice(0, 1) : alerts.slice(0, seenAt);
    watermark.current = key;

    const high = fresh.filter((a) => a.severity === "HIGH");
    if (high.length === 0 || !ready.current) return;

    const lead = high[0];
    const more = high.length - 1;
    Notifications.scheduleNotificationAsync({
      content: {
        title: more > 0
          ? `${lead.symbol} and ${more} more`
          : `${lead.symbol} — unusual move`,
        body: lead.reason ?? "Unusual price action detected.",
        data: { symbol: lead.symbol, ts: lead.ts },
      },
      // A bare { channelId } trigger means "deliver now, on this channel". Passing
      // trigger: null also delivers immediately but drops the channel, and the post then
      // lands on expo's fallback channel — which shows up in Android's notification
      // settings as a generic entry instead of "Market alerts".
      trigger: { channelId: CHANNEL_ID },
    }).catch(() => undefined);
  }, [alerts, enabled]);
}
