# Development and API reference

## Local development

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # .venv/bin/... on mac/linux
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8888
```

Open:

- Sign in / sign up: <http://127.0.0.1:8888/>
- Health: <http://127.0.0.1:8888/api/health>
- All readings JSON (session required): <http://127.0.0.1:8888/api/readings>
- Recent readings JSON: <http://127.0.0.1:8888/api/readings?hours=24>
- Readings as CSV (session required), oldest first and streamed, so it also works
  for a long history: <http://127.0.0.1:8888/api/export/readings.csv>. Everything
  by default; narrow it with `?hours=24`, with `?start=2026-07-01T00:00:00Z&end=2026-07-02T00:00:00Z`
  (ISO 8601, start inclusive, end exclusive), and with `device=` / `account=`.
  Same columns and values as the Data page's CSV button.
- Summary JSON: <http://127.0.0.1:8888/api/summary>

Dashboard features:

- installable PWA shell with manifest, icons, service worker, and an in-app install button
- live auto-refresh every 15 seconds with the countdown folded into the Refresh button
- first-load overlay that shows progress while readings load and charts draw, so the dashboard does not feel frozen during startup
- primary full-width vitals trace with synchronized drag/pan/zoom, plus a dotted red 85% SpO₂ reference line for spotting deeper drops
- top-bar device selector with `device=<serial>` URL filtering, compact mobile sock labels, and a one-row mobile control strip with live pulse, notification badge, O₂ challenge shortcut, battery, and refresh icon
- range, smoothing, overlay toggles, and export inside a single grouped main graph toolbar; raw points are the default, and smoothed lines keep offline/no-signal points at zero without letting them contribute to averages
- mobile defaults to a 6-hour range and uses direct horizontal touch-drag panning on time-series charts; desktop drag-select still zooms
- compact `O₂+` menu in the main graph header for creating oxygen challenges from the current graph window or manually entered times
- at-a-glance sleep card shows the current sleep/wake state with duration, while retaining 24h light/deep/awake totals underneath
- oxygen challenge tracking for marked off-oxygen windows, shown as blue chart bands and excluded from normal averages/stats
- mobile-safe oxygen challenge modal with an explicit Add new O₂ challenge form, editable start/end times, notes, delete action, per-challenge duration, avg/min O₂, avg HR, low/critical O₂ samples, sleep/awake time, and same-length prior-window comparison
- compact sleep/wake accessory strip directly under the main vitals trace with aligned time labels, time-based hover mapping, and hover-highlighted sleep-phase bands on the main chart
- optional full-height sleep/wake highlights on the main chart, with exact state windows or a "guess sleep windows" mode
- ballpark sleep/wake highlights exclude exact disconnected/no-signal spans and treat meaningful movement bursts as awake evidence
- compact O₂ trend companion chart inside the main vitals card, calculated after the primary dashboard renders, using a MACD-style 30m average vs 4h baseline signal with darker, thicker red/green bars and visible gaps across offline/missing-data periods
- synchronized horizontal time scrollbar for panning the visible window across all aligned charts, with extra history loaded behind the default range, lazy older-history loading near the left edge, and refreshes that preserve the current zoom/pan window unless the scrollbar is already at the latest edge
- grey disconnected/offline bands when Owlet reports zero-valued vitals or explicit sock disconnected/off flags, including stale nonzero vitals held during disconnects
- offline/no-signal readings are zeroed in the dashboard trace/table, kept in raw payloads for debugging, and excluded from averages, trends, and sleep analysis
- Owlet alert/notification capture for low oxygen, sock disconnect/off, heart-rate, battery, and base-power alerts emitted by Owlet/API data; measured SpO₂ dips are shown in stats/challenges/graphs but do not create notification-pane alerts
- BTC/ETH/XMR price glance powered by CoinGecko, plus an optional hidden-by-default BTC price overlay on the main vitals chart
- "today at a glance" latest vitals card plus top-bar battery indicator with percent and remaining-time tooltip when available
- breathing trend card comparing recent vs prior oxygen averages
- sleep/awake estimate using Owlet sleep-state codes (`1=awake`, `8=light sleep`, `15=deep sleep`)
- 5m/15m/30m/1h/6h/12h/daily drill-down averages for oxygen, HR, sleep, and awake time
- compact mobile layout with true fixed modals for notifications and oxygen challenges
- click a row to inspect that normalized reading
- CSV download for the current filtered view

Analytics endpoints:

- Insights: <http://127.0.0.1:8888/api/insights?hours=24>
- Hourly rollups: <http://127.0.0.1:8888/api/rollups?bucket=hour&hours=24>
- Daily rollups: <http://127.0.0.1:8888/api/rollups?bucket=day&hours=168>
- Notifications: <http://127.0.0.1:8888/api/notifications?hours=24>
- Oxygen challenges: <http://127.0.0.1:8888/api/oxygen-challenges?hours=24>
- Compact widget JSON: <http://127.0.0.1:8888/api/widget?hours=24>
- Individual raw O₂ dips around a moment: <http://127.0.0.1:8888/api/oxygen-dips/window?around=2026-07-02T01:30:00Z&span=45>
- Dip inspection modal: each individual raw dip card includes a compact overlay of O₂ %, heart rate, and movement from 5 seconds before dip start through 5 seconds after recovery (or last low sample if unresolved). Sleep-state colour bands mark Deep sleep, Light sleep, Awake, and Inactive. A stretch starts only on a quiet sample (raw movement < 15). Brief motion while O₂ stays below the warning threshold remains inside that continuous stretch; motion-only stretches never start a dip. Contiguous motion lows just before that quiet opener stay with the stretch so the event lowest matches the day's lowest reading. Each stretch reports duration, lowest O2, seconds below the critical threshold, time to recover from lowest O2, and elevated-movement seconds.
- Weekly O₂ PDF (`?start=YYYY-MM-DD` Monday-start 7 days, or `start` and `end`, optional `?tz=`): <http://127.0.0.1:8888/api/report/weekly>. Days with only imported 10-minute averages are marked `averaged data only` and show `avg O2`. Mixed days say `partly averaged data (live from HH:MM)`. Today is labelled `partial (to HH:MM)`, and future days stay blank.
- Previous day's O₂ dip PDF (optional `?date=YYYY-MM-DD` or `?date=today` for a partial day capped at extraction time, `?tz=` IANA timezone, and `?min_duration_seconds=45` for the summary report): <http://127.0.0.1:8888/api/reports/oxygen-dips.pdf>. Page 1 starts with auto-generated Key findings, credible events ranked by time below the warning level then the longest single dip, nearby notes and last feed before, and a glossary that explains Inactive and Cluster. Nearby dips are grouped into stretches: one dip is labelled `Single dip, 144 s`, and a merged stretch is labelled `Cluster of 9 short dips over 144 s (longest single dip 11 s, 68 s below 90% in total)`. Inactive means the sock was reading but Owlet did not report a clear sleep stage. Suspect readings are tagged and kept; headline metrics appear as recorded and excluding suspect stretches. The summary then lists every long dip with its reason and nearby notes/feeds, then compact graphs. The daily report groups dips into episodes and draws graphs for notable episodes, each kept together with its header, plot, caption, legend, and stats line. The episode list and raw-dip appendix are omitted. Sleep-state and feed-cycle breakdowns appear on the first page before Credible events. Extra credible dips beyond the glance table are counted as `+N more credible dips`. Imported 10-minute averages stay labelled and are excluded from second-level duration and per-hour statistics. Logged feeds are listed with start and end times, millilitre amounts, including nursing plus an optional bottle top-up. During-feed time is its own feed-cycle row, and after-feed rows start when the feed ends. Around each feed uses 0-30 and 30-60 minutes after the feed end, and daily reports load readings past midnight when a feed window crosses the day boundary. Dip notes and logged feeds appear next to related dips or episodes; notes that sit away from every dip still appear inline in time order.
- Dip notes: signed-in users can add, edit and delete timestamped notes on a dip (`POST/PATCH/DELETE /api/events` with kind `Dip note`). Notes stay attached to a clock time, then match an overlapping or nearest dip within 120 seconds on the dashboard. PDF tables relate a note from 10 minutes before through 5 minutes after and show the offset. Adding a note from a Today or Tonight dip row looks up the raw stretch so the stored time is the second-level dip start, not the 5-minute bucket start. New writes drop a bucket-rounded or distant dip snapshot. The note editor can change that time; existing rows are not rewritten automatically. A live stretch can also send an annotation-prompt push; tapping it opens `/?focus=<time>&span=45&note=1`.
- PDF compact graphs combine oxygen, heart rate, and movement, with light major and minor gridlines, labelled O2 / heart-rate / movement axes sitting against the plot, clock ticks, labelled 90% and 86% lines, and a colour-keyed legend below each plot. Heart-rate labels use 5 or 10 bpm steps, and movement labels use whole-number steps from 0. The summary header counts listed stretches as `Long low-O2 stretches (45 s+)`.

The same compact widget payload is available on the tokenized share path at `/share/<token>/api/widget?hours=24`. iOS PWAs cannot create native Home Screen or Lock Screen widgets, but apps like Widgy or Scriptable can poll this JSON URL for a private glanceable widget.

When `OWLET_SHARE_TOKEN` is set, `/share/<token>` opens the same read-only Today dashboard the signed-in owner sees, with Tonight, Rhythms, and Data under `/share/<token>/night`, `/share/<token>/rhythms`, and `/share/<token>/data`. Matching GET APIs live under `/share/<token>/api/...`, including care events, dip inspection windows, and the daily O₂ dip PDF. Share links can read dip notes and cannot sign in, change settings, log or edit notes, or register for push.

## Run tests

```bash
.venv/Scripts/python -m pytest -q   # .venv/bin/... on mac/linux
```

## Built with

Credit to the open-source libraries this project stands on:

- [FastAPI](https://fastapi.tiangolo.com/) + [Uvicorn](https://www.uvicorn.org/) — web framework and ASGI server
- [pyowletapi](https://pypi.org/project/pyowletapi/) — unofficial Owlet cloud client
- [aiosqlite](https://github.com/omnilib/aiosqlite) — async SQLite storage
- [Pydantic](https://docs.pydantic.dev/) + [pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/) — models and configuration
- [Chart.js](https://www.chartjs.org/) + [chartjs-plugin-zoom](https://www.chartjs.org/chartjs-plugin-zoom/latest/) + [Hammer.js](https://hammerjs.github.io/) — charts with drag/pan/zoom
- [argon2-cffi](https://argon2-cffi.readthedocs.io/) — password hashing
- [fpdf2](https://py-pdf.github.io/fpdf2/) — daily O₂ dip PDF reports
- [pytest](https://docs.pytest.org/) + [HTTPX](https://www.python-httpx.org/) + [Ruff](https://docs.astral.sh/ruff/) — tests and linting

## Notes on Owlet API fragility

Owlet has no documented public API for this. This project intentionally isolates the unofficial dependency in `app/owlet_client.py`, so if Owlet changes auth/endpoints, the storage/API/dashboard should remain intact and only the adapter should need updates.

Libraries I checked while scaffolding:

- `pyowletapi` — current PyPI package, used here.
- `jlamendo/ha-sensor.owlet` — Home Assistant integration using the modern API.
- `hmostafa17/owlet-dream-logger` — real-time logger/dashboard with more aggressive reconnect logic.
- `edfincham/owlet-sock-scraper` — Go + Postgres + Grafana approach.

