"""Multi-day oxygen summary built from the same daily report metrics."""

from __future__ import annotations

from datetime import date, datetime, timedelta, tzinfo
from typing import Any

from app.models import OwletReading
from app.oxygen_dip_clusters import (
    CLUSTER_LABEL_PREFIX,
    format_stretch_length_label,
    stretch_ranking_key,
)
from app.oxygen_dip_flags import assessment_for_dip
from app.oxygen_dip_metrics import (
    format_lowest_o2_value,
    live_day_readings,
    parse_metric_time,
)
from app.oxygen_dips import (
    CARE_EVENT_FEED_KIND,
    _as_utc,
    build_dip_report,
    format_clock,
    is_backfill_reading,
    local_day_bounds,
)
from app.quality import is_offline_reading

WEEKLY_REPORT_DAY_COUNT = 7
WEEKLY_TOP_CREDIBLE_EVENTS = 5
WEEKLY_HEAT_BLOCK_HOURS = 4
WEEKLY_HEAT_BLOCK_COUNT = 24 // WEEKLY_HEAT_BLOCK_HOURS
WEEKLY_MAX_RANGE_DAYS = 14
MONDAY_WEEKDAY = 0
AVERAGED_DATA_ONLY_LABEL = "averaged data only"
SECONDS_PER_HOUR = 3600
PERCENT_SCALE = 100.0


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday() - MONDAY_WEEKDAY)


def resolve_weekly_range(
    *,
    start_value: str | None,
    end_value: str | None,
    today: date,
) -> tuple[date, date]:
    if start_value:
        start = date.fromisoformat(start_value)
    else:
        start = monday_of(today)
    if end_value:
        end = date.fromisoformat(end_value)
    elif start_value:
        start = monday_of(start) if start.weekday() != MONDAY_WEEKDAY else start
        end = start + timedelta(days=WEEKLY_REPORT_DAY_COUNT - 1)
    else:
        end = today
    if end < start:
        raise ValueError("end must be on or after start")
    if (end - start).days + 1 > WEEKLY_MAX_RANGE_DAYS:
        raise ValueError(f"weekly report covers at most {WEEKLY_MAX_RANGE_DAYS} days")
    return start, end


def _day_readings(
    readings: list[OwletReading],
    day_start: datetime,
    day_end: datetime,
) -> list[OwletReading]:
    return [
        row
        for row in readings
        if day_start <= _as_utc(row.recorded_at) < day_end
    ]


def _averaged_only(readings: list[OwletReading]) -> bool:
    live = live_day_readings(readings)
    imported = [
        row
        for row in readings
        if is_backfill_reading(row) and not is_offline_reading(row)
    ]
    return bool(imported) and not live


def _average_oxygen(readings: list[OwletReading]) -> float | None:
    values = [
        float(row.oxygen_saturation)
        for row in readings
        if row.oxygen_saturation is not None and float(row.oxygen_saturation) > 0
    ]
    if not values:
        return None
    return sum(values) / len(values)


def _heat_blocks(
    readings: list[OwletReading],
    *,
    day_start: datetime,
    tz: tzinfo,
    o2_warn: int,
) -> list[int]:
    from app.oxygen_dip_summary import _live_monitored_samples

    blocks = [0] * WEEKLY_HEAT_BLOCK_COUNT
    for reading, span in _live_monitored_samples(readings):
        oxygen = float(reading.oxygen_saturation)  # type: ignore[arg-type]
        if oxygen >= o2_warn:
            continue
        local = _as_utc(reading.recorded_at).astimezone(tz)
        index = min(
            WEEKLY_HEAT_BLOCK_COUNT - 1,
            local.hour // WEEKLY_HEAT_BLOCK_HOURS,
        )
        blocks[index] += span
    del day_start
    return blocks


def build_weekly_report(
    *,
    readings: list[OwletReading],
    care_events: list[dict[str, Any]],
    start_day: date,
    end_day: date,
    tz: tzinfo,
    o2_warn: int,
    o2_critical: int,
    movement_source: str,
    extracted_at: datetime | None = None,
) -> dict[str, Any]:
    days: list[dict[str, Any]] = []
    credible_events: list[dict[str, Any]] = []
    sleep_totals: dict[str, dict[str, float]] = {}
    feed_buckets: dict[str, dict[str, float]] = {}
    logged_feed_days = 0
    cursor = start_day
    while cursor <= end_day:
        day_start, day_end = local_day_bounds(cursor, tz)
        window_end = day_end
        partial = False
        if extracted_at is not None and cursor == extracted_at.astimezone(tz).date():
            window_end = extracted_at.astimezone(day_end.tzinfo)
            partial = True
        day_rows = _day_readings(readings, day_start, window_end)
        day_events = [
            event
            for event in care_events
            if (moment := parse_metric_time(event.get("at"))) is not None
            and day_start - timedelta(hours=3) <= moment < window_end + timedelta(minutes=5)
        ]
        averaged_only = _averaged_only(day_rows)
        feeds_logged = sum(
            1
            for event in day_events
            if str(event.get("kind") or "") == CARE_EVENT_FEED_KIND
            and (moment := parse_metric_time(event.get("at"))) is not None
            and day_start <= moment < window_end
        )
        if averaged_only:
            days.append(
                {
                    "date": cursor.isoformat(),
                    "averaged_only": True,
                    "label": AVERAGED_DATA_ONLY_LABEL,
                    "average_oxygen": _average_oxygen(day_rows),
                    "partial": partial,
                    "feeds_logged": feeds_logged,
                }
            )
            cursor += timedelta(days=1)
            continue
        report = build_dip_report(
            day_rows,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
            movement_source=movement_source,
            day_start=day_start,
            day_end=window_end,
            care_events=day_events,
            tz=tz,
        )
        summary = report.get("executive_summary") or {}
        metrics = report.get("day_metrics") or {}
        monitored = int(metrics.get("monitored_seconds") or 0)
        warn_seconds = int(metrics.get("seconds_below_warn") or 0)
        critical_seconds = int(metrics.get("seconds_below_critical") or 0)
        stretches = list(report.get("dips") or [])
        single_count = sum(
            1
            for stretch in stretches
            if not str(format_stretch_length_label(stretch, warn=o2_warn)).startswith(
                CLUSTER_LABEL_PREFIX
            )
        )
        cluster_count = len(stretches) - single_count
        assessments = report.get("listed_suspect_assessments") or []
        suspect_count = sum(1 for item in assessments if item.suspect)
        credible_count = len(stretches) - suspect_count
        days.append(
            {
                "date": cursor.isoformat(),
                "averaged_only": False,
                "partial": partial,
                "monitored_hours": round(monitored / SECONDS_PER_HOUR, 2),
                "coverage_percent": float(metrics.get("coverage_percent") or 0),
                "seconds_below_warn": warn_seconds,
                "seconds_below_critical": critical_seconds,
                "percent_below_warn": (
                    0.0
                    if monitored <= 0
                    else round(PERCENT_SCALE * warn_seconds / monitored, 2)
                ),
                "percent_below_critical": (
                    0.0
                    if monitored <= 0
                    else round(PERCENT_SCALE * critical_seconds / monitored, 2)
                ),
                "seconds_below_warn_per_hour": (
                    0.0
                    if monitored <= 0
                    else round(warn_seconds * SECONDS_PER_HOUR / monitored, 1)
                ),
                "lowest_oxygen": metrics.get("lowest_oxygen"),
                "lowest_oxygen_at": metrics.get("lowest_oxygen_at"),
                "lowest_oxygen_excluding_suspect": metrics.get(
                    "lowest_oxygen_excluding_suspect"
                ),
                "lowest_label": format_lowest_o2_value(
                    None
                    if metrics.get("lowest_oxygen") is None
                    else float(metrics["lowest_oxygen"]),
                    parse_metric_time(metrics.get("lowest_oxygen_at")),
                    tz,
                ),
                "single_count": single_count,
                "cluster_count": cluster_count,
                "credible_count": credible_count,
                "suspect_count": suspect_count,
                "feeds_logged": feeds_logged,
                "heat_blocks": _heat_blocks(
                    day_rows, day_start=day_start, tz=tz, o2_warn=o2_warn
                ),
            }
        )
        if feeds_logged:
            logged_feed_days += 1
            for bucket in summary.get("feed_cycle") or []:
                label = str(bucket.get("label") or "")
                row = feed_buckets.setdefault(
                    label,
                    {"monitored_seconds": 0, "seconds_below_warn": 0},
                )
                row["monitored_seconds"] += int(bucket.get("monitored_seconds") or 0)
                row["seconds_below_warn"] += int(bucket.get("seconds_below_warn") or 0)
        for sleep_row in summary.get("sleep_states") or []:
            label = str(sleep_row.get("label") or "")
            row = sleep_totals.setdefault(
                label,
                {"monitored_seconds": 0, "seconds_below_warn": 0},
            )
            row["monitored_seconds"] += int(sleep_row.get("monitored_seconds") or 0)
            row["seconds_below_warn"] += int(sleep_row.get("seconds_below_warn") or 0)
        notes = report.get("dip_notes") or []
        for index, stretch in enumerate(stretches):
            assessment = assessment_for_dip(stretch, assessments)
            if assessment is not None and assessment.suspect:
                continue
            note_text = ""
            if index < len(notes) and notes[index]:
                note_text = str(notes[index][0].get("note") or "")
            if not note_text:
                from app.dip_notes import format_feed_before_label

                note_text = format_feed_before_label(
                    stretch.start_at, report.get("care_events") or [], tz
                )
            credible_events.append(
                {
                    "day": cursor.isoformat(),
                    "time": format_clock(stretch.start_at, tz),
                    "kind": format_stretch_length_label(stretch, warn=o2_warn),
                    "longest_single": int(
                        getattr(stretch, "longest_single_dip_seconds", None)
                        or stretch.duration_seconds
                    ),
                    "seconds_below_warn": int(
                        getattr(stretch, "seconds_below_warn", None)
                        or stretch.duration_seconds
                    ),
                    "sleep_state": stretch.sleep_state_summary or "Unknown",
                    "note": note_text,
                    "rank": stretch_ranking_key(stretch),
                    "start_at": stretch.start_at,
                }
            )
        cursor += timedelta(days=1)

    credible_events.sort(key=lambda item: item["rank"])
    top_events = credible_events[:WEEKLY_TOP_CREDIBLE_EVENTS]
    live_days = [day for day in days if not day.get("averaged_only")]
    verdict = _trend_verdict(live_days)
    findings = _weekly_findings(days, live_days, top_events, o2_warn, o2_critical)
    sleep_rows = []
    for label, row in sleep_totals.items():
        monitored = int(row["monitored_seconds"])
        sleep_rows.append(
            {
                "label": label,
                "monitored_minutes": round(monitored / 60, 1),
                "seconds_below_warn": int(row["seconds_below_warn"]),
                "seconds_below_warn_per_hour": (
                    0.0
                    if monitored <= 0
                    else round(
                        int(row["seconds_below_warn"]) * SECONDS_PER_HOUR / monitored, 1
                    )
                ),
            }
        )
    feed_rows = []
    for label, row in feed_buckets.items():
        monitored = int(row["monitored_seconds"])
        feed_rows.append(
            {
                "label": label,
                "monitored_minutes": round(monitored / 60, 1),
                "seconds_below_warn_per_hour": (
                    0.0
                    if monitored <= 0
                    else round(
                        int(row["seconds_below_warn"]) * SECONDS_PER_HOUR / monitored, 1
                    )
                ),
            }
        )
    return {
        "start": start_day.isoformat(),
        "end": end_day.isoformat(),
        "o2_warn": o2_warn,
        "o2_critical": o2_critical,
        "days": days,
        "trend_verdict": verdict,
        "findings": findings,
        "top_events": top_events,
        "sleep_rows": sleep_rows,
        "feed_rows": feed_rows,
        "logged_feed_days": logged_feed_days,
    }


def _trend_verdict(live_days: list[dict[str, Any]]) -> str:
    rates = [
        float(day.get("seconds_below_warn_per_hour") or 0)
        for day in live_days
        if float(day.get("monitored_hours") or 0) > 0
    ]
    if len(rates) < 2:
        return "Not enough live days to judge a trend."
    first = sum(rates[: max(1, len(rates) // 2)]) / max(1, len(rates) // 2)
    second = sum(rates[len(rates) // 2 :]) / max(1, len(rates) - len(rates) // 2)
    if second > first * 1.15:
        return "Time below the warning level rose later in the week."
    if second < first * 0.85:
        return "Time below the warning level eased later in the week."
    return "Time below the warning level stayed broadly similar across the week."


def _weekly_findings(
    days: list[dict[str, Any]],
    live_days: list[dict[str, Any]],
    top_events: list[dict[str, Any]],
    o2_warn: int,
    o2_critical: int,
) -> list[str]:
    averaged = [day["date"] for day in days if day.get("averaged_only")]
    lines = [
        f"This weekly report covers {len(days)} day(s). "
        f"Dip and cluster counts use live second-level readings only."
    ]
    if averaged:
        lines.append(
            "Averaged data only on "
            + ", ".join(averaged)
            + "; those days show average O2 and are left out of dip stats."
        )
    if live_days:
        worst = max(
            live_days,
            key=lambda day: float(day.get("seconds_below_warn_per_hour") or 0),
        )
        lines.append(
            f"The highest time below {o2_warn}% per monitored hour was on {worst['date']} "
            f"({float(worst.get('seconds_below_warn_per_hour') or 0):.1f} s/h)."
        )
        lowest_day = min(
            (day for day in live_days if day.get("lowest_oxygen") is not None),
            key=lambda day: float(day["lowest_oxygen"]),
            default=None,
        )
        if lowest_day is not None:
            lines.append(
                f"The lowest live O2 of the week was {lowest_day['lowest_label']} "
                f"on {lowest_day['date']}."
            )
        critical_total = sum(int(day.get("seconds_below_critical") or 0) for day in live_days)
        lines.append(
            f"Live days recorded {critical_total} seconds below {o2_critical}%."
        )
    if top_events:
        lines.append(
            f"The most significant credible event started on {top_events[0]['day']} "
            f"at {top_events[0]['time']}."
        )
    lines.append(
        "These notes describe recorded sock trends only. They are not a diagnosis "
        "and they do not replace the official Owlet app or Base Station alarms."
    )
    return lines
