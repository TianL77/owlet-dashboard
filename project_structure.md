# Project structure

Owlet Dashboard is a FastAPI app with a browser UI and an optional Tauri desktop shell.

## Runtime

- `app/main.py` — HTTP routes, PDF generation, care-event APIs, share-mode twins
- `app/store.py` — SQLite persistence, including additive `care_events` columns
- `app/now_page.py` — Today dashboard, including signed-in feed logging
- `app/shell.py` — shared chrome, dip-inspection modal, share-mode CSS
- `app/dashboard.py` — Data workbench
- `app/oxygen_dips.py` — continuous raw O2 stretch detection and daily dip report payload
- `app/oxygen_dip_summary.py` — episode grouping, feed-cycle buckets, sleep-state tables
- `app/oxygen_dip_report.py` — doctor-ready PDF layout, wrapping tables, labelled event traces
- `app/analytics.py` — shared O2 thresholds and sleep-state labels

## Detection and reports

Live stretches open on a quiet sample below the warning threshold. Motion samples (`movement >= 15`) stay inside an open stretch while O2 remains low, and cannot start a stretch on their own. Imported Owlet history rows stay labelled and are excluded from second-level duration and per-hour statistics.

The daily PDF uses logged `care_events` of kind `Feeding` when present. Otherwise it falls back to estimated 3-hour local anchors and labels that fallback on the page.

## Tests

- `tests/test_oxygen_dips.py` — stretch detection, motion handling, duration filter
- `tests/test_oxygen_dip_summary.py` — episodes, feed cycles, sleep states, imported-row exclusion
- `tests/test_oxygen_dip_pdf.py` — PDF generation, layout labels, timezone handling
- `tests/test_api.py` / `tests/test_share_page.py` — feed logging and share-mode write protection
