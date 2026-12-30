# Project structure

Owlet Dashboard is a FastAPI app with a browser UI and an optional Tauri desktop shell.

## Runtime

- `app/main.py` — HTTP routes, PDF generation, care-event APIs, share-mode twins
- `app/feed_units.py` — millilitre feed volumes, legacy ounce conversion, combined nursing + bottle top-up display, and free-text feed notes (`FEED_NOTE_MAX_CHARS`)
- `app/store.py` — SQLite persistence, including additive `care_events` columns (`amount_ml`, `amount_unit`, `thickener_ml`, `thickener_name`)
- `app/dip_notes.py` — timestamp-anchored dip notes, matching, deep links, annotation-prompt copy and settings
- `app/now_page.py` — Today dashboard, including signed-in feed logging and dip-note sheets
- `app/night_page.py` — Tonight report, including dip notes on oxygen-event rows
- `app/shell.py` — shared chrome, dip-inspection modal, note forms, share-mode CSS, annotation-prompt settings
- `app/dashboard.py` — Data workbench
- `app/oxygen_dips.py` — continuous raw O2 stretch detection and daily dip report payload
- `app/oxygen_dip_summary.py` — episode grouping, feed-cycle buckets, sleep-state tables
- `app/oxygen_dip_flags.py` — deterministic suspect-reading flags; stretches stay in the report
- `app/oxygen_dip_findings.py` — glanceable key findings, credible-event rows, detail sentences, compact glossary, feed-cycle source note
- `app/oxygen_dip_report.py` — doctor-ready PDF layout, wrapping tables, labelled event traces, dip notes
- `app/analytics.py` — shared O2 thresholds and sleep-state labels
- `app/poller.py` — live collector, including annotation prompts for live O2 stretches
- `app/push.py` / `app/push_store.py` / `app/pwa.py` — Web Push delivery, device categories, notification click targets

## Detection and reports

Live stretches open on a quiet sample below the warning threshold. Motion samples (`movement >= 15`) stay inside an open stretch while O2 remains low, and cannot start a stretch on their own. Imported Owlet history rows stay labelled and are excluded from second-level duration and per-hour statistics.

The daily PDF uses logged `care_events` of kind `Feeding` when present. Otherwise it falls back to estimated 3-hour local anchors and labels that fallback on the page. The feed-cycle header names the logged feeds and the report time range, and states that only the three hours after each logged feed are included. Logged feeds are listed with millilitre amounts and the full feed note; a nursing event may also carry a bottle top-up in `amount_ml` and optional thickener fields. Feed notes are free text in a growing textarea. Quick phrases append to that text. The API rejects notes over `FEED_NOTE_MAX_CHARS` and never silently truncates them.

Page 1 of both the daily full report and the `>=45s` summary starts with a compact **At a glance** block, a credible-events mini-table, a one-line suspect summary, terse caveats, a one-line disclaimer, and a compact sleep-state glossary. Full **Findings detail** sentences follow later in the report. Last-feed wording and the "within 3 hours" count only consider feeds before the dip. Inactive is Owlet sleep-state code 0. Suspect-reading flags mark frozen vitals, a start soon after charging/offline/missing vitals, long flat low stretches with heavy movement, implausible heart-rate jumps, and parent notes that indicate handling. Flagged stretches stay in the tables. Headline metrics are shown as recorded and again excluding suspect stretches.

Dip notes added from Today or Tonight resolve the real raw stretch through `/api/oxygen-dips/window` so `at`, `dip_start_at`, and `dip_end_at` use second-level start times rather than 5-minute rollup bucket starts. Existing note rows are left unchanged; the note editor can correct a stored time.

Dip notes are stored as `care_events` with kind `Dip note`. Each note keeps a clock time in `at`, plus optional `dip_start_at` / `dip_end_at` snapshots. Matching prefers an overlapping stretch, then the nearest stretch within 120 seconds. Notes that match nothing still appear on the day view and PDF.

Live annotation prompts reuse Web Push. They fire after a live stretch lasts at least the account minimum (default 10 seconds), reuse one notification tag as the stretch grows, and honour a cooldown before a new stretch can prompt again. The copy is labelled as an annotation prompt; the Owlet Base Station remains the alarm.

## Tests

- `tests/test_oxygen_dips.py` — stretch detection, motion handling, duration filter
- `tests/test_oxygen_dip_summary.py` — episodes, feed cycles, sleep states, imported-row exclusion
- `tests/test_oxygen_dip_flags.py` — suspect-reading rules and as-is vs excluding-suspect metrics
- `tests/test_oxygen_dip_findings.py` — glanceable key findings, last-feed-before wording, glossary, PDF page-1 labels
- `tests/test_feed_notes.py` — feed-note length, no silent truncation, PDF note wrapping, share-mode write protection
- `tests/test_oxygen_dip_pdf.py` — PDF generation, layout labels, timezone handling
- `tests/test_dip_notes.py` — note matching, CRUD, PDF notes, share-mode protection, annotation-prompt trigger/dedupe/cooldown/deep link
- `tests/test_api.py` / `tests/test_share_page.py` — feed logging and share-mode write protection
- `tests/test_feed_units.py` — millilitre conversion, combined feeds, form labels, PDF amounts
- `tests/test_dip_note_timing.py` — note anchors use raw stretch times; existing rows stay unchanged until edited
- `tests/test_push.py` / `tests/pwa_notification_click.test.cjs` — Web Push categories and notification click targets
