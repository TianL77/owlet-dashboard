"""Plain-language key findings and sleep-state glossary for O2 dip PDFs.

Sentences are generated from the day's readings, dips, suspect flags, feeds,
and notes. Nothing here is hard-coded to a particular date. Wording stays
cautious and never gives medical advice.
"""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from typing import Any

from app.oxygen_dip_flags import (
    DipSuspectAssessment,
    assessment_for_dip,
    dip_is_suspect,
    suspect_start_keys,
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
GLOSSARY_TITLE = "Sleep-state glossary"
FINDINGS_MAX_CREDIBLE_EVENTS = 3
FINDINGS_FEW_FEEDS_COUNT = 3
FINDINGS_PARTIAL_FEED_COVERAGE_FRACTION = 0.50
FINDINGS_CLUSTER_RATIO = 1.25
SLEEP_STATE_DEEP_CODE = "15"

GLOSSARY_ENTRIES = (
    (
        "Deep sleep",
        "Owlet sleep-state code 15. The sock classified this period as deep sleep.",
    ),
    (
        "Light sleep",
        "Owlet sleep-state code 8. The sock classified this period as light sleep.",
    ),
    (
        "Awake",
        "Owlet sleep-state code 1. The sock classified this period as awake.",
    ),
    (
        "Inactive",
        "Owlet sleep-state code 0. This app labels that code Inactive. The dashboard "
        "describes it as Owlet not reporting a clear sleep stage. It is not the same as "
        "an offline gap: offline or charging rows with missing or zero vitals are left "
        "out of dip detection. An Inactive label can still appear on a stretch that has "
        "live oxygen and heart-rate numbers.",
    ),
)


def glossary_payload() -> list[dict[str, str]]:
    return [{"term": term, "meaning": meaning} for term, meaning in GLOSSARY_ENTRIES]


def _fmt_o2(value: float | None) -> str:
    if value is None:
        return "unknown"
    return f"{float(value):.0f}%"


def _fmt_seconds(value: int | None) -> str:
    if value is None:
        return "unknown"
    return f"{int(value)} seconds"


def _count_noun(count: int, singular: str, plural: str | None = None) -> str:
    word = singular if int(count) == 1 else (plural or f"{singular}s")
    return f"{int(count)} {word}"


def _join_clocks(clocks: list[str]) -> str:
    if not clocks:
        return ""
    if len(clocks) == 1:
        return clocks[0]
    if len(clocks) == 2:
        return f"{clocks[0]} and {clocks[1]}"
    return f"{', '.join(clocks[:-1])}, and {clocks[-1]}"


def _nearest_feed(
    moment: datetime,
    feeds: list[datetime],
) -> datetime | None:
    if not feeds:
        return None
    stamp = _as_utc(moment)
    return min(feeds, key=lambda feed: abs((_as_utc(feed) - stamp).total_seconds()))


def _dip_sleep_label(dip: RawOxygenDip) -> str:
    return dip.sleep_state_summary or "Unknown"


def _note_for_index(notes: list[Any], index: int) -> str:
    if index < 0 or index >= len(notes):
        return ""
    item = notes[index]
    if isinstance(item, list):
        parts = [str(note.get("note") or "").strip() for note in item if isinstance(note, dict)]
        return " ".join(part for part in parts if part)
    if isinstance(item, dict):
        return str(item.get("note") or "").strip()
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
    credible.sort(key=lambda dip: (dip.lowest_oxygen, -dip.duration_seconds, _as_utc(dip.start_at)))
    return credible


def _reason_summary(assessments: list[DipSuspectAssessment]) -> str:
    counts: dict[str, int] = {}
    for item in assessments:
        if not item.suspect:
            continue
        for reason in item.reasons:
            counts[reason] = counts.get(reason, 0) + 1
    if not counts:
        return ""
    parts = [f"{reason} ({count})" for reason, count in counts.items()]
    return "; ".join(parts)


def _sleep_cluster_sentence(sleep_rows: list[dict[str, Any]]) -> str | None:
    usable = [
        row
        for row in sleep_rows
        if float(row.get("monitored_minutes") or 0) > 0
    ]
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
    feeds = logged_feed_times(care_events)
    if day_start is not None and day_end is not None:
        window_start = _as_utc(day_start)
        window_end = _as_utc(day_end)
        feeds_in_day = [feed for feed in feeds if window_start <= feed < window_end]
    else:
        feeds_in_day = list(feeds)
    if feed_source == FEED_ANCHOR_SOURCE_ESTIMATED or not feeds_in_day:
        sentences.append(
            "No feeds were logged for this day, so the feed-cycle table uses estimated "
            "3-hour anchors rather than care-log feeds."
        )
        return sentences
    clocks = [format_clock(feed, tz) for feed in feeds_in_day]
    sentences.append(
        f"The feed-cycle table is based on {_count_noun(len(feeds_in_day), 'logged feed')} from the "
        f"care log ({_join_clocks(clocks)}). It only covers the "
        f"{FEED_CYCLE_WINDOW_MINUTES // 60} hours after each of those feeds."
    )
    if len(feeds_in_day) < FINDINGS_FEW_FEEDS_COUNT:
        sentences.append(
            "Few feeds were logged, so the feed-timing pattern is incomplete."
        )
    covered = sum(int(bucket.get("monitored_seconds") or 0) for bucket in feed_cycle)
    if monitored_seconds > 0 and covered / monitored_seconds < FINDINGS_PARTIAL_FEED_COVERAGE_FRACTION:
        sentences.append(
            "Logged feeds do not cover the whole monitored day, so morning or other "
            "unlogged periods are missing from the feed-cycle table."
        )
    elif day_start is not None and feeds_in_day:
        first_feed = min(feeds_in_day)
        if first_feed - _as_utc(day_start) >= timedelta(hours=FEED_CYCLE_WINDOW_MINUTES // 60):
            sentences.append(
                f"The first logged feed was at {format_clock(first_feed, tz)}, so earlier "
                "monitored time is not included in the feed-cycle table."
            )
    credible = _credible_listed_dips(listed, assessments)
    if credible and feeds_in_day:
        near = 0
        for dip in credible:
            nearest = _nearest_feed(dip.start_at, feeds_in_day)
            if nearest is None:
                continue
            delta = abs((_as_utc(dip.start_at) - nearest).total_seconds())
            if delta <= FEED_CYCLE_WINDOW_MINUTES * 60:
                near += 1
        if near:
            sentences.append(
                f"{near} of the {_count_noun(len(credible), 'unflagged listed dip')} started within "
                f"{FEED_CYCLE_WINDOW_MINUTES // 60} hours of a logged feed."
            )
    bucket_rates = [
        (
            str(bucket.get("label") or ""),
            float(bucket.get("seconds_below_warn_per_monitored_hour") or 0),
            float(bucket.get("monitored_minutes") or 0),
        )
        for bucket in feed_cycle
        if float(bucket.get("monitored_minutes") or 0) > 0
    ]
    if bucket_rates:
        top = max(bucket_rates, key=lambda item: item[1])
        if top[1] > 0:
            sentences.append(
                f"Among covered post-feed windows, low-oxygen time was highest "
                f"{top[0]} after a feed ({top[1]:.0f} seconds per monitored hour)."
            )
    return sentences


def _coverage_caveats(
    *,
    readings: list[Any],
    care_events: list[dict[str, Any]],
    partial_day: bool,
    tz: tzinfo,
    day_start: datetime | None,
    day_end: datetime | None,
) -> list[str]:
    sentences: list[str] = []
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
        if offline:
            bits.append("offline or missing-vital")
        sentences.append(
            "The day includes " + " and ".join(bits) + " gaps, so some periods have no live oxygen trace."
        )
    if day_start is not None:
        day_feeds = [
            feed
            for feed in logged_feed_times(care_events)
            if day_end is None or _as_utc(day_start) <= feed < _as_utc(day_end)
        ]
        if day_feeds:
            first = min(day_feeds)
            if first - _as_utc(day_start) >= timedelta(hours=FEED_CYCLE_WINDOW_MINUTES // 60):
                sentences.append(
                    f"Feeds were not logged before {format_clock(first, tz)}, so feed timing "
                    "for the earlier part of the day is unknown."
                )
    if partial_day:
        sentences.append(
            "This is a partial-day report, extracted before the local day ended."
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
        sentences.extend(
            _coverage_caveats(
                readings=report.get("day_readings") or report.get("readings") or [],
                care_events=report.get("care_events") or [],
                partial_day=partial_day,
                tz=tz,
                day_start=day_start,
                day_end=day_end,
            )
        )
        sentences.append(
            "These notes describe recorded sock trends only. They are not a diagnosis "
            "and they do not replace the official Owlet app or Base Station alarms."
        )
        return {
            "title": KEY_FINDINGS_TITLE,
            "sentences": sentences,
            "glossary": glossary_payload(),
            "listed_dip_count": listed_count,
            "suspect_dip_count": 0,
            "credible_dip_count": 0,
        }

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

    as_is_longest = as_is.get("longest_stretch_seconds")
    excl_longest = excluding.get("longest_stretch_seconds")
    as_is_recovery = as_is.get("longest_recovery_seconds")
    excl_recovery = excluding.get("longest_recovery_seconds")
    if suspect_count and excluding:
        sentences.append(
            "Headline figures as recorded: longest stretch "
            f"{_fmt_seconds(as_is_longest)}, longest recovery {_fmt_seconds(as_is_recovery)}. "
            "Excluding suspect stretches: longest stretch "
            f"{_fmt_seconds(excl_longest)}, longest recovery {_fmt_seconds(excl_recovery)}."
        )

    if not credible:
        sentences.append(
            "Every listed dip was flagged as a suspect reading, so this report does not "
            "highlight an unflagged event as more credible."
        )
    else:
        sentences.append("The more credible listed events, meaning those not flagged suspect, include:")
        note_by_start = {
            _as_utc(dip.start_at).isoformat(): _note_for_index(notes, index)
            for index, dip in enumerate(listed)
        }
        for dip in credible[:FINDINGS_MAX_CREDIBLE_EVENTS]:
            nearest = _nearest_feed(dip.start_at, feeds)
            feed_bit = "no logged feed within 3 hours"
            if nearest is not None:
                delta = abs((_as_utc(dip.start_at) - nearest).total_seconds())
                if delta <= FEED_CYCLE_WINDOW_MINUTES * 60:
                    feed_bit = f"nearest logged feed {format_clock(nearest, tz)}"
            note = note_by_start.get(_as_utc(dip.start_at).isoformat()) or ""
            note_bit = f" Note: {note}." if note else ""
            sentences.append(
                f"{format_clock(dip.start_at, tz)} lasted {dip.duration_seconds} seconds, "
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
            feed_cycle=summary.get("feed_cycle_excluding_suspect") or summary.get("feed_cycle") or [],
            feed_source=str(summary.get("feed_anchor_source") or ""),
            monitored_seconds=int(summary.get("monitored_seconds") or 0),
            tz=tz,
            day_start=day_start,
            day_end=day_end,
        )
    )
    sentences.extend(
        _coverage_caveats(
            readings=report.get("day_readings") or report.get("readings") or [],
            care_events=report.get("care_events") or [],
            partial_day=partial_day,
            tz=tz,
            day_start=day_start,
            day_end=day_end,
        )
    )
    sentences.append(
        "These notes describe recorded sock trends only. They are not a diagnosis "
        "and they do not replace the official Owlet app or Base Station alarms."
    )
    return {
        "title": KEY_FINDINGS_TITLE,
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
            f"Based on {len(feeds)} logged feed(s) "
            f"({_join_clocks(clocks)}), for {range_text}. "
            f"Only monitored time in the {FEED_CYCLE_WINDOW_MINUTES // 60} hours after "
            "each of those logged feeds is included. Time before the first logged feed, "
            "and time more than 3 hours after a feed with no later logged feed, is left "
            "out of this table."
        )
    return (
        "No feeds were logged for this day. Feed-cycle rows use estimated 3-hour anchors "
        "at 00:00, 03:00, 06:00, 09:00, 12:00, 15:00, 18:00 and 21:00 local time, "
        f"covering {range_text}."
    )
