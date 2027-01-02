"""Plain-language key findings and sleep-state glossary for O2 dip PDFs.

The PDF page-1 block is a compact at-a-glance summary. Full sentences stay in
``sentences`` for the Findings detail section further down. Wording stays
cautious and never gives medical advice.
"""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from typing import Any

from app.dip_notes import format_feed_before_label, format_related_note
from app.feed_window import FEED_DURING_BUCKET_LABEL, overlapping_feed_starts
from app.oxygen_dip_clusters import (
    format_stretch_length_label,
    stretch_ranking_key,
)
from app.oxygen_dip_flags import (
    SUSPECT_REASON_FLAT_MOTION,
    SUSPECT_REASON_FROZEN,
    SUSPECT_REASON_HANDLING,
    SUSPECT_REASON_HR_JUMP,
    SUSPECT_REASON_POST_GAP,
    DipSuspectAssessment,
    assessment_for_dip,
    dip_is_suspect,
    suspect_start_keys,
)
from app.oxygen_dip_labels import (
    GLOSSARY_CLUSTER_MEANING,
    GLOSSARY_CLUSTER_TERM,
    GLOSSARY_INACTIVE_MEANING,
    GLOSSARY_INACTIVE_TERM,
    LABEL_COVERAGE,
    LABEL_LOWEST_O2,
    LABEL_LOWEST_O2_EXCLUDING_SUSPECT,
    LABEL_MONITORED_TIME,
    seconds_below_critical_label,
    seconds_below_warn_per_hour_label,
    time_below_warn_label,
)
from app.oxygen_dip_summary import (
    FEED_ANCHOR_SOURCE_ESTIMATED,
    FEED_ANCHOR_SOURCE_LOGGED,
    logged_feed_times,
)
from app.oxygen_dips import (
    FEED_CYCLE_WINDOW_MINUTES,
    SUMMARY_MIN_DURATION_SECONDS,
    RawOxygenDip,
    _as_utc,
    format_clock,
    live_second_level_dips,
)
from app.quality import is_offline_reading

KEY_FINDINGS_TITLE = "Key findings"
GLANCE_TITLE = "At a glance"
CREDIBLE_EVENTS_TITLE = "Credible events"
FINDINGS_DETAIL_TITLE = "Findings detail"
GLOSSARY_TITLE = "Glossary"
FINDINGS_MAX_CREDIBLE_EVENTS = 3
FINDINGS_GLANCE_MAX_CREDIBLE_EVENTS = 8
FINDINGS_CREDIBLE_OVERFLOW = "+{remaining} more credible dips"
FINDINGS_FEW_FEEDS_COUNT = 3
FINDINGS_PARTIAL_FEED_COVERAGE_FRACTION = 0.50
FINDINGS_MIN_FEED_BUCKET_MONITORED_MINUTES = 15
FINDINGS_POST_FEED_RATE_BASIS = "as recorded"
FINDINGS_CLUSTER_RATIO = 1.25
SLEEP_STATE_DEEP_CODE = "15"
FINDINGS_DISCLAIMER = (
    "Sock trends only. Not a diagnosis. Does not replace the official Owlet app "
    "or Base Station alarms."
)
FINDINGS_NO_FEED_BEFORE = "no logged feed before"
FINDINGS_LAST_FEED_BEFORE_PREFIX = "Feed"

SHORT_SUSPECT_REASONS = {
    SUSPECT_REASON_FROZEN: "oxygen and heart rate stayed nearly unchanged",
    SUSPECT_REASON_POST_GAP: "started soon after charging or a gap",
    SUSPECT_REASON_FLAT_MOTION: "flat low oxygen with heavy movement",
    SUSPECT_REASON_HR_JUMP: "heart rate jumped sharply",
    SUSPECT_REASON_HANDLING: "handling note",
}

GLOSSARY_ENTRIES = (
    (GLOSSARY_INACTIVE_TERM, GLOSSARY_INACTIVE_MEANING),
    (GLOSSARY_CLUSTER_TERM, GLOSSARY_CLUSTER_MEANING),
)


def glossary_payload() -> list[dict[str, str]]:
    return [{"term": term, "meaning": meaning} for term, meaning in GLOSSARY_ENTRIES]


def findings_plain_text(findings: dict[str, Any] | None) -> str:
    """Join glance, table, caveat, and detail text for tests and PDF checks."""
    payload = findings or {}
    parts: list[str] = [
        str(payload.get("title") or ""),
        str(payload.get("glance_title") or ""),
        str(payload.get("credible_title") or ""),
        str(payload.get("suspect_line") or ""),
        str(payload.get("disclaimer") or ""),
        str(payload.get("detail_title") or ""),
    ]
    glance = payload.get("glance") or {}
    parts.extend(str(line) for line in (glance.get("lines") or []))
    for row in glance.get("metrics") or []:
        parts.append(str(row.get("label") or ""))
        parts.append(str(row.get("value") or ""))
    for event in payload.get("credible_events") or []:
        parts.extend(
            str(event.get(key) or "")
            for key in ("time", "duration", "lowest_o2", "sleep_state", "note", "feed")
        )
    parts.extend(str(item) for item in (payload.get("caveats") or []))
    parts.extend(str(item) for item in (payload.get("sentences") or []))
    for entry in payload.get("glossary") or []:
        parts.append(str(entry.get("term") or ""))
        parts.append(str(entry.get("meaning") or ""))
    extra = payload.get("credible_overflow")
    if extra:
        parts.append(str(extra))
    return " ".join(part for part in parts if part)


def _fmt_o2(value: float | None) -> str:
    if value is None:
        return "unknown"
    return f"{float(value):.0f}%"


def _fmt_o2_one(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{float(value):.1f}%"


def _fmt_seconds(value: int | None) -> str:
    if value is None:
        return "unknown"
    return f"{int(value)} seconds"


def _fmt_seconds_short(value: int | None) -> str:
    if value is None:
        return "-"
    return f"{int(value)}s"


def _count_noun(count: int, singular: str, plural: str | None = None) -> str:
    from app.oxygen_dip_labels import count_noun

    return count_noun(count, singular, plural)


def _join_clocks(clocks: list[str]) -> str:
    if not clocks:
        return ""
    if len(clocks) == 1:
        return clocks[0]
    if len(clocks) == 2:
        return f"{clocks[0]} and {clocks[1]}"
    return f"{', '.join(clocks[:-1])}, and {clocks[-1]}"


def _last_feed_before(
    moment: datetime,
    feeds: list[datetime],
) -> datetime | None:
    stamp = _as_utc(moment)
    prior = [feed for feed in feeds if _as_utc(feed) < stamp]
    if not prior:
        return None
    return max(prior, key=_as_utc)


def _feed_before_label(
    moment: datetime,
    feeds: list[datetime],
    tz: tzinfo,
    care_events: list[dict[str, Any]] | None = None,
) -> str:
    if care_events:
        return format_feed_before_label(moment, care_events, tz)
    last = _last_feed_before(moment, feeds)
    if last is None:
        return FINDINGS_NO_FEED_BEFORE
    minutes = int((_as_utc(moment) - _as_utc(last)).total_seconds() // 60)
    clock = format_clock(last, tz)
    return f"Feed {clock}, {minutes} min earlier"


def _dip_sleep_label(dip: RawOxygenDip) -> str:
    return dip.sleep_state_summary or "Unknown"


def _note_for_index(notes: list[Any], index: int, tz: tzinfo | None = None) -> str:
    if index < 0 or index >= len(notes):
        return ""
    item = notes[index]
    if isinstance(item, list):
        if tz is None:
            parts = [str(note.get("note") or "").strip() for note in item if isinstance(note, dict)]
            return " ".join(part for part in parts if part)
        parts = [format_related_note(note, tz) for note in item if isinstance(note, dict)]
        return "; ".join(part for part in parts if part)
    if isinstance(item, dict):
        if tz is None:
            return str(item.get("note") or "").strip()
        return format_related_note(item, tz)
    return str(item or "").strip()


def _credible_listed_dips(
    listed: list[RawOxygenDip],
    assessments: list[DipSuspectAssessment],
) -> list[RawOxygenDip]:
    keys = suspect_start_keys(assessments)
    credible = [
        dip
        for dip in live_second_level_dips(listed)
        if not dip_is_suspect(dip, keys)
    ]
    credible.sort(key=stretch_ranking_key)
    return credible


def _credible_listed_dips_by_time(
    listed: list[RawOxygenDip],
    assessments: list[DipSuspectAssessment],
) -> list[RawOxygenDip]:
    credible = _credible_listed_dips(listed, assessments)
    credible.sort(key=lambda dip: _as_utc(dip.start_at))
    return credible


def _reason_summary(assessments: list[DipSuspectAssessment], *, short: bool = False) -> str:
    counts: dict[str, int] = {}
    for item in assessments:
        if not item.suspect:
            continue
        for reason in item.reasons:
            label = SHORT_SUSPECT_REASONS.get(reason, reason) if short else reason
            counts[label] = counts.get(label, 0) + 1
    if not counts:
        return ""
    parts = [f"{reason} ({count})" for reason, count in counts.items()]
    return "; ".join(parts)


def _sleep_rows_for_glance(
    sleep_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        row
        for row in sleep_rows
        if float(row.get("monitored_minutes") or 0) > 0
    ]


def _sleep_extremes(
    sleep_rows: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    usable = _sleep_rows_for_glance(sleep_rows)
    if not usable:
        return None, None
    ranked = sorted(
        usable,
        key=lambda row: float(row.get("seconds_below_warn_per_monitored_hour") or 0),
    )
    return ranked[0], ranked[-1]


def _sleep_cluster_sentence(sleep_rows: list[dict[str, Any]]) -> str | None:
    usable = _sleep_rows_for_glance(sleep_rows)
    if len(usable) < 2:
        return None
    ranked = sorted(
        usable,
        key=lambda row: float(row.get("seconds_below_warn_per_monitored_hour") or 0),
        reverse=True,
    )
    highest = ranked[0]
    deep = next((row for row in usable if str(row.get("sleep_state")) == SLEEP_STATE_DEEP_CODE), None)
    high_label = str(highest.get("label") or "Unknown")
    high_rate = float(highest.get("seconds_below_warn_per_monitored_hour") or 0)
    if deep is None:
        return (
            f"Low-oxygen time was highest in {high_label} "
            f"({high_rate:.0f} seconds per monitored hour)."
        )
    deep_rate = float(deep.get("seconds_below_warn_per_monitored_hour") or 0)
    if high_label == "Deep sleep":
        return (
            "Deep sleep had the most low-oxygen time per monitored hour "
            f"({deep_rate:.0f} seconds)."
        )
    if deep_rate <= 0:
        return (
            f"Low-oxygen time clustered more in {high_label} "
            f"({high_rate:.0f} seconds per monitored hour) than in deep sleep, "
            "which showed no time below the warning threshold."
        )
    if high_rate >= deep_rate * FINDINGS_CLUSTER_RATIO:
        return (
            f"Low-oxygen time clustered more in {high_label} "
            f"({high_rate:.0f} seconds per monitored hour) than in deep sleep "
            f"({deep_rate:.0f} seconds per monitored hour)."
        )
    return (
        f"Low-oxygen time per monitored hour was similar across sleep states; "
        f"{high_label} was highest at {high_rate:.0f} seconds, and deep sleep "
        f"was {deep_rate:.0f} seconds."
    )


def _deep_sleep_dip_sentence(
    listed: list[RawOxygenDip],
    assessments: list[DipSuspectAssessment],
) -> str:
    deep_dips = [
        dip
        for dip in listed
        if int((dip.sleep_state_seconds or {}).get(SLEEP_STATE_DEEP_CODE) or 0) > 0
    ]
    if not deep_dips:
        return "None of the listed dips occurred during deep sleep."
    keys = suspect_start_keys(assessments)
    credible_deep = [dip for dip in deep_dips if not dip_is_suspect(dip, keys)]
    suspect_deep = [dip for dip in deep_dips if dip_is_suspect(dip, keys)]
    if credible_deep and suspect_deep:
        return (
            f"Deep sleep included {_count_noun(len(deep_dips), 'listed dip')}; "
            f"{len(suspect_deep)} of those "
            f"{'was' if len(suspect_deep) == 1 else 'were'} flagged suspect, and "
            f"{len(credible_deep)} "
            f"{'was' if len(credible_deep) == 1 else 'were'} not."
        )
    if suspect_deep and not credible_deep:
        if len(deep_dips) == 1:
            return (
                "Deep sleep included 1 listed dip, and that dip was flagged as a suspect reading."
            )
        return (
            f"Deep sleep included {_count_noun(len(deep_dips), 'listed dip')}, and each of those "
            "was flagged as a suspect reading."
        )
    return (
        f"Deep sleep included {_count_noun(len(deep_dips), 'listed dip')} "
        "that were not flagged suspect."
        if len(deep_dips) != 1
        else "Deep sleep included 1 listed dip that was not flagged suspect."
    )


def _feeds_in_window(
    care_events: list[dict[str, Any]],
    day_start: datetime | None,
    day_end: datetime | None,
) -> list[datetime]:
    if day_start is None or day_end is None:
        return logged_feed_times(care_events)
    return overlapping_feed_starts(care_events, _as_utc(day_start), _as_utc(day_end))


def _feed_coverage_partial(
    *,
    feed_cycle: list[dict[str, Any]],
    monitored_seconds: int,
    feeds_in_day: list[datetime],
    day_start: datetime | None,
) -> bool:
    covered = sum(int(bucket.get("monitored_seconds") or 0) for bucket in feed_cycle)
    if monitored_seconds > 0 and covered / monitored_seconds < FINDINGS_PARTIAL_FEED_COVERAGE_FRACTION:
        return True
    if day_start is not None and feeds_in_day:
        first_feed = min(feeds_in_day)
        if first_feed >= _as_utc(day_start) and first_feed - _as_utc(day_start) >= timedelta(
            hours=FEED_CYCLE_WINDOW_MINUTES // 60
        ):
            return True
    return False


def _top_post_feed_bucket(
    feed_cycle: list[dict[str, Any]],
) -> tuple[str, float] | None:
    bucket_rates = [
        (
            str(bucket.get("label") or ""),
            float(bucket.get("seconds_below_warn_per_monitored_hour") or 0),
            float(bucket.get("monitored_minutes") or 0),
        )
        for bucket in feed_cycle
        if float(bucket.get("monitored_minutes") or 0)
        >= FINDINGS_MIN_FEED_BUCKET_MONITORED_MINUTES
        and str(bucket.get("label") or "") != FEED_DURING_BUCKET_LABEL
    ]
    if not bucket_rates:
        return None
    top = max(bucket_rates, key=lambda item: item[1])
    if top[1] <= 0:
        return None
    return top[0], top[1]


def _feed_pattern_sentence(
    *,
    listed: list[RawOxygenDip],
    assessments: list[DipSuspectAssessment],
    care_events: list[dict[str, Any]],
    feed_cycle: list[dict[str, Any]],
    feed_source: str,
    monitored_seconds: int,
    tz: tzinfo,
    day_start: datetime | None,
    day_end: datetime | None,
) -> list[str]:
    sentences: list[str] = []
    feeds_in_day = _feeds_in_window(care_events, day_start, day_end)
    if feed_source == FEED_ANCHOR_SOURCE_ESTIMATED or not feeds_in_day:
        sentences.append(
            "No feeds were logged for this day, so the feed-cycle table is omitted."
        )
        return sentences
    clocks = [format_clock(feed, tz) for feed in feeds_in_day]
    sentences.append(
        f"The feed-cycle table is based on {_count_noun(len(feeds_in_day), 'logged feed')} from the "
        f"care log ({_join_clocks(clocks)}). Time during each feed is listed separately. "
        f"After-feed rows start when the feed ends, or from the start when only a start was logged, "
        f"and cover the {FEED_CYCLE_WINDOW_MINUTES // 60} hours after that point."
    )
    if len(feeds_in_day) < FINDINGS_FEW_FEEDS_COUNT:
        sentences.append(
            "Few feeds were logged, so the feed-timing pattern is incomplete."
        )
    if _feed_coverage_partial(
        feed_cycle=feed_cycle,
        monitored_seconds=monitored_seconds,
        feeds_in_day=feeds_in_day,
        day_start=day_start,
    ):
        if (
            monitored_seconds > 0
            and sum(int(bucket.get("monitored_seconds") or 0) for bucket in feed_cycle)
            / monitored_seconds
            < FINDINGS_PARTIAL_FEED_COVERAGE_FRACTION
        ):
            sentences.append(
                "Logged feeds do not cover the whole monitored day, so morning or other "
                "unlogged periods are missing from the feed-cycle table."
            )
        elif day_start is not None and feeds_in_day:
            first_feed = min(feeds_in_day)
            sentences.append(
                f"The first logged feed was at {format_clock(first_feed, tz)}, so earlier "
                "monitored time is not included in the feed-cycle table."
            )
    credible = _credible_listed_dips(listed, assessments)
    if credible and feeds_in_day:
        near = 0
        window_seconds = FEED_CYCLE_WINDOW_MINUTES * 60
        for dip in credible:
            last = _last_feed_before(dip.start_at, feeds_in_day)
            if last is None:
                continue
            delta = (_as_utc(dip.start_at) - _as_utc(last)).total_seconds()
            if 0 < delta <= window_seconds:
                near += 1
        if near:
            sentences.append(
                f"{near} of the {_count_noun(len(credible), 'unflagged listed dip')} started within "
                f"{FEED_CYCLE_WINDOW_MINUTES // 60} hours after a logged feed."
            )
    top = _top_post_feed_bucket(feed_cycle)
    if top is not None:
        sentences.append(
            f"Among covered post-feed windows, low-oxygen time was highest "
            f"{top[0]} after a feed ({top[1]:.0f} seconds per monitored hour, "
            f"{FINDINGS_POST_FEED_RATE_BASIS})."
        )
    return sentences


def _coverage_caveat_flags(
    *,
    readings: list[Any],
    care_events: list[dict[str, Any]],
    partial_day: bool,
    tz: tzinfo,
    day_start: datetime | None,
    day_end: datetime | None,
    feed_source: str,
    feed_cycle: list[dict[str, Any]],
    monitored_seconds: int,
) -> tuple[list[str], list[str]]:
    terse: list[str] = []
    detail: list[str] = []
    charging = 0
    offline = 0
    for reading in readings:
        if bool(getattr(reading, "charging", False)):
            charging += 1
        elif is_offline_reading(reading) or getattr(reading, "oxygen_saturation", None) is None:
            offline += 1
    if charging or offline:
        bits = []
        if charging:
            bits.append("charging")
            terse.append("Charging gaps")
        if offline:
            bits.append("offline or missing-vital")
            terse.append("Offline or missing-vital gaps")
        detail.append(
            "The day includes " + " and ".join(bits) + " gaps, so some periods have no live oxygen trace."
        )
    feeds_in_day = _feeds_in_window(care_events, day_start, day_end)
    if feed_source == FEED_ANCHOR_SOURCE_ESTIMATED or not feeds_in_day:
        terse.append("No logged feeds")
    elif day_start is not None and feeds_in_day:
        first = min(feeds_in_day)
        if first >= _as_utc(day_start) and first - _as_utc(day_start) >= timedelta(
            hours=FEED_CYCLE_WINDOW_MINUTES // 60
        ):
            short_clock = first.astimezone(tz).strftime("%H:%M")
            terse.append(f"Feeds logged from {short_clock} only")
            detail.append(
                f"Feeds were not logged before {format_clock(first, tz)}, so feed timing "
                "for the earlier part of the day is unknown."
            )
    if _feed_coverage_partial(
        feed_cycle=feed_cycle,
        monitored_seconds=monitored_seconds,
        feeds_in_day=feeds_in_day,
        day_start=day_start,
    ) and feeds_in_day:
        if "Feeds logged from" not in " ".join(terse):
            terse.append("Partial feed coverage")
    if partial_day:
        terse.append("Partial day")
        detail.append(
            "This is a partial-day report, extracted before the local day ended."
        )
    # Keep unique terse caveats in insertion order.
    seen: set[str] = set()
    unique_terse: list[str] = []
    for item in terse:
        if item in seen:
            continue
        seen.add(item)
        unique_terse.append(item)
    return unique_terse, detail


def _glance_metrics(
    *,
    report: dict[str, Any],
    listed_count: int,
    suspect_count: int,
    credible_count: int,
    as_is: dict[str, Any],
    excluding: dict[str, Any],
    sleep_rows: list[dict[str, Any]],
    feed_cycle: list[dict[str, Any]],
    feed_source: str,
    feeds_in_day: list[datetime],
    monitored_seconds: int,
    day_start: datetime | None,
    summary_report: bool,
    min_duration: int,
    raw_count: int,
    tz: tzinfo,
) -> tuple[list[dict[str, str]], list[str]]:
    from app.oxygen_dip_metrics import format_lowest_o2_value, parse_metric_time

    metrics_payload = report.get("day_metrics") or {}
    summary = report.get("executive_summary") or {}
    lowest = metrics_payload.get("lowest_oxygen", report.get("lowest_oxygen"))
    lowest_at = parse_metric_time(
        metrics_payload.get("lowest_oxygen_at") or report.get("lowest_oxygen_at")
    )
    excluding_lowest = metrics_payload.get("lowest_oxygen_excluding_suspect")
    excluding_at = parse_metric_time(
        metrics_payload.get("lowest_oxygen_at_excluding_suspect")
    )
    longest_credible = excluding.get("longest_stretch_label") or excluding.get(
        "longest_stretch_seconds"
    )
    if not longest_credible:
        longest_credible = as_is.get("longest_stretch_label") or as_is.get(
            "longest_stretch_seconds"
        )
    calmest, worst = _sleep_extremes(sleep_rows)
    metrics = [
        {
            "label": "Long dips" if summary_report else "Listed dips",
            "value": (
                f"{listed_count} total / {suspect_count} suspect / {credible_count} credible"
            ),
        },
        {
            "label": LABEL_LOWEST_O2,
            "value": (
                format_lowest_o2_value(float(excluding_lowest), excluding_at, tz)
                if metrics_payload.get("lowest_excluding_suspect_differs")
                and excluding_lowest is not None
                else format_lowest_o2_value(
                    None if lowest is None else float(lowest),
                    lowest_at,
                    tz,
                    list(metrics_payload.get("lowest_oxygen_reasons") or []),
                )
            ),
        },
        {
            "label": time_below_warn_label(int(report.get("o2_warn") or 90)),
            "value": (
                f"{_fmt_seconds_short(summary.get('seconds_below_warn'))} recorded / "
                f"{_fmt_seconds_short(summary.get('seconds_below_warn_excluding_suspect'))} excluding suspect"
            ),
        },
        {
            "label": seconds_below_critical_label(int(report.get("o2_critical") or 86)),
            "value": (
                f"{_fmt_seconds_short(summary.get('seconds_below_critical'))} recorded / "
                f"{_fmt_seconds_short(summary.get('seconds_below_critical_excluding_suspect'))} excluding suspect"
            ),
        },
        {
            "label": LABEL_MONITORED_TIME,
            "value": (
                f"{float(summary.get('monitored_minutes') or 0):.1f} min"
            ),
        },
        {
            "label": LABEL_COVERAGE,
            "value": str(
                metrics_payload.get("coverage_label")
                or f"{float(metrics_payload.get('coverage_percent') or 0):.1f}%"
            ),
        },
        {
            "label": "Longest credible stretch",
            "value": (
                str(longest_credible)
                if isinstance(longest_credible, str)
                else _fmt_seconds_short(
                    None if longest_credible is None else int(longest_credible)
                )
            ),
        },
    ]
    if calmest is not None and worst is not None:
        metrics.append(
            {
                "label": "Sleep: " + seconds_below_warn_per_hour_label(int(report.get("o2_warn") or 90)),
                "value": (
                    f"calmest {calmest.get('label')} "
                    f"({float(calmest.get('seconds_below_warn_per_monitored_hour') or 0):.0f}) · "
                    f"worst {worst.get('label')} "
                    f"({float(worst.get('seconds_below_warn_per_monitored_hour') or 0):.0f})"
                ),
            }
        )
    top = _top_post_feed_bucket(feed_cycle)
    if feed_source == FEED_ANCHOR_SOURCE_ESTIMATED or not feeds_in_day:
        metrics.append(
            {
                "label": "Post-feed low O2",
                "value": "no logged feeds; feed-cycle table omitted",
            }
        )
    elif top is not None:
        coverage = (
            "partial coverage"
            if _feed_coverage_partial(
                feed_cycle=feed_cycle,
                monitored_seconds=monitored_seconds,
                feeds_in_day=feeds_in_day,
                day_start=day_start,
            )
            else "logged windows"
        )
        metrics.append(
            {
                "label": "Post-feed low O2",
                "value": (
                    f"{top[0]} ({top[1]:.0f} seconds below "
                    f"{int(report.get('o2_warn') or 90)}% per hour, "
                    f"{FINDINGS_POST_FEED_RATE_BASIS}); {coverage}"
                ),
            }
        )
    if metrics_payload.get("lowest_excluding_suspect_differs"):
        metrics.insert(
            2,
            {
                "label": "Suspect recorded reading (excluded)",
                "value": format_lowest_o2_value(
                    None if lowest is None else float(lowest),
                    lowest_at,
                    tz,
                    list(metrics_payload.get("lowest_oxygen_reasons") or []),
                ),
            },
        )
    lines = [f"{row['label']}: {row['value']}" for row in metrics]
    if summary_report:
        lines.insert(
            0,
            f"{listed_count} stretches with at least {min_duration}s below the warning level "
            f"of {raw_count} raw dips",
        )
    return metrics, lines


def _credible_listed_dips_by_significance(
    listed: list[RawOxygenDip],
    assessments: list[DipSuspectAssessment],
) -> list[RawOxygenDip]:
    credible = _credible_listed_dips(listed, assessments)
    credible.sort(
        key=lambda dip: (
            *stretch_ranking_key(dip),
        )
    )
    return credible


def _credible_event_rows(
    *,
    listed: list[RawOxygenDip],
    assessments: list[DipSuspectAssessment],
    notes: list[Any],
    feeds: list[datetime],
    tz: tzinfo,
    care_events: list[dict[str, Any]] | None = None,
    o2_warn: int = 90,
) -> tuple[list[dict[str, str]], str]:
    credible = _credible_listed_dips_by_significance(listed, assessments)
    note_by_start = {
        _as_utc(dip.start_at).isoformat(): _note_for_index(notes, index, tz)
        for index, dip in enumerate(listed)
    }
    rows: list[dict[str, str]] = []
    shown = credible[:FINDINGS_GLANCE_MAX_CREDIBLE_EVENTS]
    for dip in shown:
        rows.append(
            {
                "time": format_clock(dip.start_at, tz),
                "duration": format_stretch_length_label(dip, warn=o2_warn),
                "lowest_o2": _fmt_o2(dip.lowest_oxygen),
                "sleep_state": _dip_sleep_label(dip),
                "note": note_by_start.get(_as_utc(dip.start_at).isoformat()) or "",
                "feed": _feed_before_label(dip.start_at, feeds, tz, care_events),
            }
        )
    overflow = ""
    remaining = len(credible) - len(shown)
    if remaining > 0:
        overflow = FINDINGS_CREDIBLE_OVERFLOW.format(remaining=remaining)
    return rows, overflow


def _detail_sentences(
    *,
    report: dict[str, Any],
    listed: list[RawOxygenDip],
    listed_assessments: list[DipSuspectAssessment],
    credible: list[RawOxygenDip],
    tz: tzinfo,
    partial_day: bool,
    day_start: datetime | None,
    day_end: datetime | None,
    coverage_detail: list[str],
) -> list[str]:
    summary = report.get("executive_summary") or {}
    as_is = summary.get("episode_summary") or {}
    excluding = summary.get("episode_summary_excluding_suspect") or {}
    sleep_rows = summary.get("sleep_states") or []
    sleep_excluding = summary.get("sleep_states_excluding_suspect") or sleep_rows
    min_duration = int(report.get("min_duration_seconds") or 0)
    summary_report = min_duration >= SUMMARY_MIN_DURATION_SECONDS
    raw_count = int(report.get("raw_dip_count") or 0)
    listed_count = len(listed)
    suspect_count = sum(1 for item in listed_assessments if item.suspect)
    notes = report.get("dip_notes") or []
    feeds = logged_feed_times(report.get("care_events") or [])
    sentences: list[str] = []

    if listed_count == 0:
        if summary_report and raw_count > 0:
            sentences.append(
                f"No dips lasted {min_duration} seconds or longer. "
                f"{_count_noun(raw_count, 'shorter raw dip')} "
                f"{'was' if raw_count == 1 else 'were'} recorded and "
                f"{'is' if raw_count == 1 else 'are'} omitted from this summary report."
            )
        else:
            sentences.append(
                "No dips below the oxygen warning threshold were recorded on this day."
            )
        sentences.extend(
            _feed_pattern_sentence(
                listed=listed,
                assessments=listed_assessments,
                care_events=report.get("care_events") or [],
                feed_cycle=summary.get("feed_cycle") or [],
                feed_source=str(summary.get("feed_anchor_source") or ""),
                monitored_seconds=int(summary.get("monitored_seconds") or 0),
                tz=tz,
                day_start=day_start,
                day_end=day_end,
            )
        )
        sentences.extend(coverage_detail)
        sentences.append(
            "These notes describe recorded sock trends only. They are not a diagnosis "
            "and they do not replace the official Owlet app or Base Station alarms."
        )
        return sentences

    if summary_report:
        sentences.append(
            f"This summary lists {_count_noun(listed_count, 'dip')} of {min_duration} seconds or longer, "
            f"out of {_count_noun(raw_count, 'raw dip')} below the warning threshold."
        )
    else:
        sentences.append(
            f"This report lists {_count_noun(listed_count, 'dip')} below the oxygen warning threshold."
        )

    if suspect_count:
        reason_text = _reason_summary(listed_assessments)
        verb = "is" if suspect_count == 1 else "are"
        listed_noun = "dip" if listed_count == 1 else "dips"
        sentences.append(
            f"{suspect_count} of those listed {listed_noun} {verb} flagged as suspect readings"
            + (f": {reason_text}." if reason_text else ".")
            + " Flagged stretches stay in the report and are not deleted."
        )
    else:
        sentences.append("None of the listed dips met a suspect-reading rule.")

    as_is_longest = as_is.get("longest_stretch_label") or _fmt_seconds(
        as_is.get("longest_stretch_seconds")
    )
    excl_longest = excluding.get("longest_stretch_label") or _fmt_seconds(
        excluding.get("longest_stretch_seconds")
    )
    as_is_recovery = as_is.get("longest_recovery_seconds")
    excl_recovery = excluding.get("longest_recovery_seconds")
    if suspect_count and excluding:
        sentences.append(
            "Headline figures as recorded: longest stretch "
            f"{as_is_longest}, longest recovery {_fmt_seconds(as_is_recovery)}. "
            "Excluding suspect stretches: longest stretch "
            f"{excl_longest}, longest recovery {_fmt_seconds(excl_recovery)}."
        )

    if not credible:
        sentences.append(
            "Every listed dip was flagged as a suspect reading, so this report does not "
            "highlight an unflagged event as more credible."
        )
    else:
        sentences.append("The more credible listed events, meaning those not flagged suspect, include:")
        note_by_start = {
            _as_utc(dip.start_at).isoformat(): _note_for_index(notes, index, tz)
            for index, dip in enumerate(listed)
        }
        ranked = _credible_listed_dips_by_significance(listed, listed_assessments)
        for dip in ranked[:FINDINGS_MAX_CREDIBLE_EVENTS]:
            feed_bit = _feed_before_label(
                dip.start_at, feeds, tz, report.get("care_events") or []
            )
            note = note_by_start.get(_as_utc(dip.start_at).isoformat()) or ""
            note_bit = f" Note: {note}." if note else ""
            sentences.append(
                f"{format_clock(dip.start_at, tz)}: {format_stretch_length_label(dip, warn=int(report.get('o2_warn') or 90))}, "
                f"lowest oxygen {_fmt_o2(dip.lowest_oxygen)}, sleep state {_dip_sleep_label(dip)}, "
                f"{feed_bit}.{note_bit}"
            )

    cluster = _sleep_cluster_sentence(sleep_excluding if suspect_count else sleep_rows)
    if cluster:
        if suspect_count:
            sentences.append("After excluding suspect stretches, " + cluster[0].lower() + cluster[1:])
        else:
            sentences.append(cluster)
    sentences.append(_deep_sleep_dip_sentence(listed, listed_assessments))
    sentences.extend(
        _feed_pattern_sentence(
            listed=listed,
            assessments=listed_assessments,
            care_events=report.get("care_events") or [],
            feed_cycle=summary.get("feed_cycle") or [],
            feed_source=str(summary.get("feed_anchor_source") or ""),
            monitored_seconds=int(summary.get("monitored_seconds") or 0),
            tz=tz,
            day_start=day_start,
            day_end=day_end,
        )
    )
    sentences.extend(coverage_detail)
    sentences.append(
        "These notes describe recorded sock trends only. They are not a diagnosis "
        "and they do not replace the official Owlet app or Base Station alarms."
    )
    return sentences


def build_key_findings(
    *,
    report: dict[str, Any],
    tz: tzinfo,
    partial_day: bool = False,
    day_start: datetime | None = None,
    day_end: datetime | None = None,
) -> dict[str, Any]:
    listed: list[RawOxygenDip] = list(report.get("dips") or [])
    assessments: list[DipSuspectAssessment] = list(
        report.get("listed_suspect_assessments") or report.get("suspect_assessments") or []
    )
    listed_assessments = []
    for dip in listed:
        item = assessment_for_dip(dip, assessments)
        if item is None:
            item = DipSuspectAssessment(start_at=dip.start_at)
        listed_assessments.append(item)
    summary = report.get("executive_summary") or {}
    as_is = summary.get("episode_summary") or {}
    excluding = summary.get("episode_summary_excluding_suspect") or {}
    sleep_rows = summary.get("sleep_states") or []
    sleep_excluding = summary.get("sleep_states_excluding_suspect") or sleep_rows
    min_duration = int(report.get("min_duration_seconds") or 0)
    summary_report = min_duration >= SUMMARY_MIN_DURATION_SECONDS
    raw_count = int(report.get("raw_dip_count") or 0)
    listed_count = len(listed)
    suspect_count = sum(1 for item in listed_assessments if item.suspect)
    credible = _credible_listed_dips(listed, listed_assessments)
    notes = report.get("dip_notes") or []
    feeds = logged_feed_times(report.get("care_events") or [])
    feed_source = str(summary.get("feed_anchor_source") or "")
    feed_cycle = summary.get("feed_cycle") or []
    monitored_seconds = int(summary.get("monitored_seconds") or 0)
    feeds_in_day = _feeds_in_window(report.get("care_events") or [], day_start, day_end)
    caveats, coverage_detail = _coverage_caveat_flags(
        readings=report.get("day_readings") or report.get("readings") or [],
        care_events=report.get("care_events") or [],
        partial_day=partial_day,
        tz=tz,
        day_start=day_start,
        day_end=day_end,
        feed_source=feed_source,
        feed_cycle=feed_cycle,
        monitored_seconds=monitored_seconds,
    )
    glance_sleep = sleep_excluding if suspect_count else sleep_rows
    metrics, glance_lines = _glance_metrics(
        report=report,
        listed_count=listed_count,
        suspect_count=suspect_count,
        credible_count=len(credible),
        as_is=as_is,
        excluding=excluding,
        sleep_rows=glance_sleep,
        feed_cycle=feed_cycle,
        feed_source=feed_source,
        feeds_in_day=feeds_in_day,
        monitored_seconds=monitored_seconds,
        day_start=day_start,
        summary_report=summary_report,
        min_duration=min_duration,
        raw_count=raw_count,
        tz=tz,
    )
    credible_events, overflow = _credible_event_rows(
        listed=listed,
        assessments=listed_assessments,
        notes=notes,
        feeds=feeds,
        tz=tz,
        care_events=report.get("care_events") or [],
        o2_warn=int(report.get("o2_warn") or 90),
    )
    reason_text = _reason_summary(listed_assessments, short=True)
    if suspect_count:
        suspect_line = f"Suspect: {suspect_count}" + (f" - {reason_text}" if reason_text else "")
    else:
        suspect_line = "Suspect: 0"
    sentences = _detail_sentences(
        report=report,
        listed=listed,
        listed_assessments=listed_assessments,
        credible=credible,
        tz=tz,
        partial_day=partial_day,
        day_start=day_start,
        day_end=day_end,
        coverage_detail=coverage_detail,
    )
    return {
        "title": KEY_FINDINGS_TITLE,
        "glance_title": GLANCE_TITLE,
        "credible_title": CREDIBLE_EVENTS_TITLE,
        "detail_title": FINDINGS_DETAIL_TITLE,
        "glance": {"metrics": metrics, "lines": glance_lines},
        "credible_events": credible_events,
        "credible_overflow": overflow,
        "suspect_line": suspect_line,
        "caveats": caveats,
        "disclaimer": FINDINGS_DISCLAIMER,
        "sentences": sentences,
        "glossary": glossary_payload(),
        "listed_dip_count": listed_count,
        "suspect_dip_count": suspect_count,
        "credible_dip_count": len(credible),
    }


def format_feed_cycle_source_note(
    *,
    source: str,
    care_events: list[dict[str, Any]],
    tz: tzinfo,
    day_iso: str,
    window_start: datetime | None,
    window_end: datetime | None,
) -> str:
    feeds = logged_feed_times(care_events)
    if window_start is not None and window_end is not None:
        feeds = [
            feed
            for feed in feeds
            if _as_utc(window_start) - timedelta(minutes=FEED_CYCLE_WINDOW_MINUTES)
            <= feed
            < _as_utc(window_end)
        ]
        range_text = (
            f"{day_iso} {format_clock(window_start, tz)} - {format_clock(window_end, tz)}"
        )
    else:
        range_text = day_iso
    if source == FEED_ANCHOR_SOURCE_LOGGED and feeds:
        clocks = [format_clock(feed, tz) for feed in feeds]
        return (
            "Logged feeds from the care log. "
            f"Based on {_count_noun(len(feeds), 'logged feed')} "
            f"({_join_clocks(clocks)}), for {range_text}. "
            "Time during each feed is its own row. After-feed rows start when the feed "
            f"ends, or from the start when only a start was logged, and cover the "
            f"{FEED_CYCLE_WINDOW_MINUTES // 60} hours after that point. "
            "Time before the first logged feed, and time more than 3 hours after a feed "
            "with no later logged feed, is left out of this table."
        )
    return (
        "No feeds were logged for this day. Feed-cycle rows use estimated 3-hour anchors "
        "at 00:00, 03:00, 06:00, 09:00, 12:00, 15:00, 18:00 and 21:00 local time, "
        f"covering {range_text}."
    )
