# Project structure

Owlet Dashboard is a FastAPI app with a browser UI and an optional Tauri desktop shell.

## Runtime

- `app/main.py` — HTTP routes, PDF generation, care-event APIs, share-mode twins
- `app/feed_units.py` — millilitre feed volumes, legacy ounce conversion, combined nursing + bottle top-up display, and free-text feed notes (`FEED_NOTE_MAX_CHARS`)
- `app/feed_window.py` — feed start/end windows, derived duration, in-progress vs estimated end, and labels such as `Feed 03:03-03:15 (12 min)`
- `app/feed_window_stats.py` — per-feed O2 and movement during the feed and in the 30/60 minutes after it ends
- `app/store.py` — SQLite persistence, including additive `care_events` columns (`amount_ml`, `amount_unit`, `thickener_ml`, `thickener_name`, `ends_at`)
- `app/config.py` — settings and `display_timezone` for server-rendered clocks
- `app/dip_notes.py` — timestamp-anchored dip notes, matching, deep links, annotation-prompt copy and settings
- `app/now_page.py` — Today dashboard, including signed-in feed logging and dip-note sheets
- `app/night_page.py` — Tonight report, including dip notes on oxygen-event rows
- `app/shell.py` — shared chrome, dip-inspection modal, note forms, share-mode CSS, annotation-prompt settings
- `app/dashboard.py` — Data workbench
- `app/oxygen_dips.py` — continuous raw O2 dip detection and daily dip report payload
- `app/oxygen_dip_clusters.py` — nearby dips grouped into stretches, cluster vs single-dip labels, and ranking by time below threshold
- `app/oxygen_dip_summary.py` — episode grouping, feed-cycle buckets, sleep-state tables
- `app/oxygen_dip_flags.py` — deterministic suspect-reading flags; stretches stay in the report
- `app/oxygen_dip_findings.py` — glanceable key findings, credible-event rows, detail sentences, compact glossary, feed-cycle source note
- `app/oxygen_dip_labels.py` — plain-language PDF and dashboard labels, Inactive glossary sentence, compact graph layout constants
- `app/oxygen_dip_time_axis.py` — fixed 2/5/10-minute episode graph windows, 5-second gridlines, and compact clock labels
- `app/oxygen_dip_metrics.py` — shared lowest-O2, coverage, and reading-based time-below totals
- `app/oxygen_dip_notes.py` — report-day note filter with dated overnight context
- `app/oxygen_dip_weekly.py` — multi-day oxygen summary from the same daily metrics
- `app/oxygen_dip_weekly_report.py` — concise weekly PDF
- `app/oxygen_dip_report.py` — doctor-ready PDF layout, wrapping tables, compact combined dip graphs, inline notes and feeds
- `app/analytics.py` — shared O2 thresholds and sleep-state labels
- `app/poller.py` — live collector, including annotation prompts for live O2 stretches
- `app/push.py` / `app/push_store.py` / `app/pwa.py` — Web Push delivery, device categories, notification click targets

## Detection and reports

Live dips open on a quiet sample below the warning threshold. Motion samples (`movement >= 15`) stay inside an open dip while O2 remains low, and cannot start a dip on their own. Contiguous motion lows immediately before that quiet opener stay with the stretch, so the event lowest and graph window include the lowest reading of the run. Nearby dips whose recovery gap is at most `CLUSTER_NEARBY_GAP_SECONDS` form one stretch. A stretch with one dip is labelled `Single dip, 144 s`. A merged stretch is labelled `Cluster of 9 short dips over 144 s (longest single dip 11 s, 68 s below 90% in total)`. Ranking uses time actually below the warning level, then the longest single dip, not the cluster span. Imported Owlet history rows stay labelled and are excluded from second-level duration and per-hour statistics.

The daily PDF uses logged `care_events` of kind `Feeding` when present. Otherwise it falls back to estimated 3-hour local anchors and labels that fallback on the page. A feed keeps its start in `at`. New rows may also store `ends_at`. Existing rows are not rewritten: if only `duration_min` is present, the end is `at + duration_min`. A recent start-only feed is in progress; an older start-only feed is labelled end estimated and after-feed time starts at the start. The feed-cycle table has a During feed row, then 30-minute rows measured from the feed end. Logged feeds are listed as `Feed 03:03-03:15 (12 min)` with millilitre amounts and the full feed note; a nursing event may also carry a bottle top-up in `amount_ml` and optional thickener fields. Each logged feed also has a short O2 and movement summary during the feed and in the 0-30 and 30-60 minutes after it ends. Daily reports load readings across midnight through the end of those feed windows. Only those per-feed rows use the cross-midnight readings; the aggregate feed-cycle table and day totals stay inside the report day. Feed notes are free text in a growing textarea. Quick phrases append to that text. The API rejects notes over `FEED_NOTE_MAX_CHARS` and never silently truncates them. Signed-in parents log Start and End, each with a Now button.

Page 1 of both the daily full report and the `>=45s` summary is the compact **At a glance** block, then the sleep-state breakdown, the Logged feeds table, and **Around each feed**, then the credible-events table ranked by time below the warning level then the longest single dip, nearby notes and last feed before, a one-line suspect summary, a separate Coverage notes block, disclaimer, and a glossary that explains **Inactive** and **Cluster** on separate lines. The episode summary section is omitted. The summary header counts listed stretches as `Long low-O2 stretches (45 s+)`. The summary then lists every long dip on a compact table with the suspect reason and nearby notes/feeds, then compact graphs with a colour-keyed legend under each plot. Graph axes sit against the plot: O2 on the left, then HR and Mv in separate columns on the right, with regular readable steps. Episode graphs share a fixed time scale, usually a 2-minute window, with 5-second gridlines and compact clock labels. The daily report groups dips into episodes and draws graphs only for notable episodes, each with its own header line. Each graph block (header, plot, caption, legend, and stats line) stays together on one page. Extra credible dips beyond the glance table are counted as `+N more credible dips`. The episode list and the raw-dip appendix are omitted. An **Around each feed** cell says `No sock data` when that window has no live sock samples. A window with samples and no time below the warning level keeps the stats line, including `0s below`. Last-feed wording only considers feeds before the dip and counts from the feed end when an end exists. On days with no logged feeds, the feed-cycle table is omitted. The glance post-feed highlight ignores buckets with fewer than 15 monitored minutes and uses the same recorded feed-cycle rates as the table. A weekly PDF at `/api/report/weekly` summarises a Monday-start week. Feed counts include feeds that overlap the day. Unmonitored or future time-of-day cells stay blank or show a dash. Inactive means the sock was reading but Owlet did not report a clear sleep stage. Lowest O2 is the lowest live reading of the day, with time, and the same figure is used in every section of both reports, including the sleep-state table. When the lowest reading is suspect, the report also shows the next credible low, even if that percentage is unchanged. Suspect readings for that comparison include detected suspect stretches, the first 60 seconds after a sock reconnect or charging gap, and handling-note windows. A lowest reading inside a suspect stretch is labelled that way. Time below the warning level is counted from live readings and matches the sleep-state table. Notes stay inside the report day, except a dated pre-midnight note next to an early dip. Suspect-reading flags mark frozen vitals, a start soon after charging/offline/missing vitals, long flat low stretches with heavy movement, implausible heart-rate jumps, and parent notes that indicate touching or moving the baby or sock, such as a sock refit or nappy change. Power and wifi notes stay as context. Feeding, bottle, burping, and spit-up notes stay as care context. Flagged stretches stay in the tables. Headline metrics are shown as recorded and again excluding suspect stretches.

Dip notes added from Today or Tonight resolve the real raw stretch through `/api/oxygen-dips/window` so `at`, `dip_start_at`, and `dip_end_at` use second-level start times rather than 5-minute rollup bucket starts. A lookup ignores dips farther than 120 seconds unless the windows overlap. New writes drop a 5- or 10-minute bucket snapshot, or a snapshot farther than 120 seconds from the note time. Existing note rows are left unchanged until a later write that includes the time or snapshot; the note editor can correct a stored time.

Dip notes are stored as `care_events` with kind `Dip note`. Each note keeps a clock time in `at`, plus optional `dip_start_at` / `dip_end_at` snapshots. Dashboard matching prefers an overlapping stretch, then the nearest stretch within 120 seconds. PDF tables relate a note from 10 minutes before a dip or episode through 5 minutes after, and show the offset. Notes that match nothing still appear inline in time order.

Live annotation prompts reuse Web Push. They fire after a live stretch lasts at least the account minimum (default 10 seconds), reuse one notification tag as the stretch grows, and honour a cooldown before a new stretch can prompt again. The copy is labelled as an annotation prompt; the Owlet Base Station remains the alarm. Prompt clocks, readiness clocks, PDF fallbacks, feed-window API labels, and rollup API labels use the dashboard display timezone (`app/config.py` `display_timezone`): the saved IANA zone, then the browser zone saved while Auto is selected, then the saved device offset, then `OWLET_DISPLAY_TIMEZONE`. Stored timestamps stay UTC. The prompt shows one clock, such as `13:16:12`. Sample mode skips the page-load timezone save because sample account writes stay read-only.

## Tests

- `tests/test_oxygen_dips.py` — stretch detection, motion handling, duration filter
- `tests/test_oxygen_dip_clusters.py` — cluster vs single-dip labels, nearby-gap grouping, and ranking
- `tests/test_oxygen_dip_summary.py` — episodes, feed cycles, sleep states, imported-row exclusion
- `tests/test_oxygen_dip_flags.py` — suspect-reading rules and as-is vs excluding-suspect metrics
- `tests/test_oxygen_dip_findings.py` — glanceable key findings, last-feed-before wording, glossary, PDF page-1 labels
- `tests/test_oxygen_dip_plain_language.py` — plain PDF labels, note offsets, relate window, bucket-snapshot writes, credible ranking, compact layout
- `tests/test_feed_notes.py` — feed-note length, no silent truncation, PDF note wrapping, share-mode write protection
- `tests/test_oxygen_dip_pdf.py` — PDF generation, layout labels, timezone handling
- `tests/test_oxygen_dip_consistency.py` — shared lowest O2, sleep-second totals, note-day filter, feed sessions, weekly PDF
- `tests/test_oxygen_dip_boundary_fixes.py` — motion-trimmed dip lows, overnight feed windows, in-day feed-cycle totals, suspect lowest readings, and glance feed-bucket rates
- `tests/test_oxygen_dip_axes.py` — heart-rate and movement axis bounds and step sizes
- `tests/test_oxygen_dip_time_axis.py` — fixed episode graph windows and 5-second time labels
- `tests/test_dip_notes.py` — note matching, CRUD, PDF notes, share-mode protection, annotation-prompt trigger/dedupe/cooldown/deep link
- `tests/test_display_timezone.py` — dashboard display timezone for notification and API clocks
- `tests/test_api.py` / `tests/test_share_page.py` — feed logging and share-mode write protection
- `tests/test_feed_units.py` — millilitre conversion, combined feeds, form labels, PDF amounts
- `tests/test_feed_window.py` — feed start/end logging, validation, in-progress feeds, legacy rows, during/after-feed buckets, and PDF window labels
- `tests/test_dip_note_timing.py` — note anchors use raw stretch times; existing rows stay unchanged until edited
- `tests/test_push.py` / `tests/pwa_notification_click.test.cjs` — Web Push categories and notification click targets
