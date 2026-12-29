# Push notifications (optional, off by default)

Web Push can notify the installed mobile web app or a supported desktop
browser even when the dashboard tab is closed. In desktop browsers, opt in
manually in Settings; the mobile walkthrough does not appear. Mobile browser
tabs and the native desktop app do not show Web Push controls. Delivery with
the entire desktop browser quit depends on the browser and operating system. It supplements the Owlet app and
Base Station alarms; it is not a medical monitor or a substitute for them.

To turn it on, set two variables and restart:

```bash
WEB_PUSH_ENABLED=true
WEB_PUSH_CONTACT=mailto:you@your-domain.com   # or https://your-domain.com (no path)
```

Use a real address: push services read it as the operator's contact, and Apple
answers `403 BadJwtToken` to placeholder domains such as `example.test`.

Then, in each installed mobile web app or supported desktop browser, open **Settings → Alerts & reports → Push notifications
on this device**, tap **Turn on**, and use **Send test** to check it.

Once push is on, choose the categories for that device:

- **Sock battery (low or critical)** and **Base Station power loss** start checked.
- **Owlet low or critical oxygen** starts unchecked. These messages are based only
  on Owlet's alert flags, not on brief chart dips or dashboard thresholds.
- **Monitoring interrupted** starts unchecked. It covers an Owlet-reported sock-off
  or disconnect. It can send immediately on a new report, but skips it if the
  sock has already reconnected or been docked before the queued push goes out.
  It cannot detect outages that prevent Owlet from reporting any status or stop
  the dashboard from running.
- **O₂ dip annotation prompts** start unchecked. After a live stretch below the
  warning threshold lasts at least the account minimum (default 10 seconds),
  subscribed devices can get a prompt with the dip time, lowest O₂ and duration.
  Tapping it opens that dip with the note box ready. This is an annotation
  prompt, not a medical alarm — keep the Owlet Base Station alarm on.

Account settings under **Alerts & reports** also control annotation prompts:
an on/off toggle, the minimum stretch duration, and a cooldown before a new
stretch can send another prompt. The same stretch updates one notification
instead of sending a new one as it grows.

**Send test** is independent of those choices. After a Home Screen setup test,
**Configure notifications** opens these settings directly.

- **iPhone / iPad (iOS 16.4+)**: add the dashboard to the Home Screen first
  (Share → Add to Home Screen) and open it from that icon. The dashboard must
  be served over HTTPS. Tailscale Funnel or another HTTPS URL is enough; a
  plain `http://` LAN address cannot receive Web Push. After installing, open
  the Home Screen app, sign in, then turn on **Push notifications on this
  device** and check **O₂ dip annotation prompts**.
- **Android**: install the dashboard from the HTTPS URL (Chrome → Install app
  or Add to Home screen), sign in, then enable push and the annotation-prompt
  category in Settings.
- **Privacy**: battery, power, Owlet oxygen and monitoring alerts carry fixed,
  generic text ("Sock battery is low. Open the dashboard to check.") — never
  names, readings, or serial numbers. Dip annotation prompts include the dip
  clock, lowest O₂ and duration so a parent can add a note in the moment.
  Subscriptions belong to the signed-in user; shared read-only links cannot
  subscribe or change notification settings. Signing out on a device also
  turns its notifications off (enforced on the server, so it works even from
  a stale page).
- **Limits**: delivery depends on Apple's/Google's/Mozilla's push services and
  on the device's notification and Focus settings, so it is best-effort: a
  push can be late or never arrive, and silence from the dashboard does not
  mean everything is fine. There is no fixed wait on the first report. Per sock, repeat pushes
  are capped at one every 2 minutes for oxygen (low and critical share a limit),
  5 minutes for monitoring interruptions, and 30 minutes for the other event
  types. Dip annotation prompts reuse one notification per stretch and wait
  for the account cooldown (default 60 seconds) before a new stretch can
  prompt again. A new event is required after the repeat interval; alerts are
  not re-sent on a timer. Only current events (within 5 minutes) can send. If
  the dashboard itself is down, it cannot send anything.
- **Key**: the server creates a VAPID key at `<data dir>/vapid_private.pem`
  (mode 0600) on first use. Keep it with your data backups and out of Git;
  deleting it invalidates every device's subscription. Override the location
  with `WEB_PUSH_VAPID_KEY_FILE`.
- **Turning it off**: set `WEB_PUSH_ENABLED=false` and restart. Nothing else
  changes; the `push_subscriptions` and `push_deliveries` tables are simply
  left unused.
