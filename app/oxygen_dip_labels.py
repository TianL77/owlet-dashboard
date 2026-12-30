"""Plain-language labels for O2 dip PDFs and matching dashboard copy.

Threshold numbers are filled in from the account warning/critical values so
reports say ``90%`` and ``86%`` rather than warn/crit jargon.
"""

from __future__ import annotations

LABEL_MINUTES_MONITORED = "Minutes monitored"
LABEL_LOWEST_O2 = "Lowest O2"
LABEL_SECONDS_BELOW_WARN_PER_HOUR = "Seconds below {warn}% per hour"
LABEL_SECONDS_BELOW_CRITICAL = "Seconds below {critical}%"
LABEL_SECONDS_BELOW_WARN = "Seconds below {warn}%"
LABEL_TIME_BELOW_WARN = "Time below {warn}%"
LABEL_TIME_BELOW_CRITICAL = "Time below {critical}%"
LABEL_MOVEMENT_PEAK = "Movement (peak)"
LABEL_TIME_TO_RECOVER = "Time to recover"
LABEL_TIME_SINCE_PREVIOUS_DIP = "Time since previous dip"
LABEL_HEART_RATE_AT_LOWEST = "Heart rate at lowest O2"
LABEL_HEART_RATE_RANGE = "Heart rate range"
LABEL_DURATION = "Duration"
LABEL_START = "Start"
LABEL_RECOVERY = "Recovery"
LABEL_SLEEP_STATE = "Sleep state"
LABEL_NEARBY_CARE = "Notes and feeds"
LABEL_STATUS = "Reading"
LABEL_DIP_COUNT = "Dips"
LABEL_PERCENT_TIME = "% of monitored time"
LABEL_STRETCHES = "Stretches"
LABEL_AFTER_FEED = "After feed"
LABEL_STATE = "State"
LABEL_LONGEST = "Longest"
LABEL_NOTE = "Note"
LABEL_FEED = "Last feed before"
LABEL_TIME = "Time"

GLOSSARY_INACTIVE_TERM = "Inactive"
GLOSSARY_INACTIVE_MEANING = (
    "Inactive means the sock was reading, but Owlet did not report a clear "
    "sleep stage. This is different from the sock being off or charging; "
    "those gaps are left out of the monitored time."
)

PDF_JARGON_STRINGS = (
    "Mon min",
    "s<warn/h",
    "s<crit",
    "s<warn",
    "nadir",
    "Nadir",
    "@low",
    " pk ",
    " mv ",
    " recov ",
    "Sleep (s<warn/h)",
    "Time <90%",
    "HR jump",
    "warn 90%",
    "crit 86%",
)

NOTE_OFFSET_DURING = "during this dip"
NOTE_OFFSET_BEFORE = "note {minutes} min before"
NOTE_OFFSET_AFTER = "note {minutes} min after"
FEED_BEFORE_NONE = "no logged feed before"
FEED_BEFORE_LABEL = "{window}, {minutes} min earlier"

NOTABLE_EPISODE_MIN_SECONDS = 30
SUMMARY_GRAPHS_PER_PAGE = 4
DAILY_GRAPHS_PER_PAGE = 5
COMPACT_CHART_HEIGHT_MM = 20
COMPACT_LABEL_MIN_GAP_MM = 18
GRAPH_SECTION_MIN_SPACE_MM = 52
COMPACT_GRAPH_BLOCK_MM = 42
PDF_APPENDIX_TITLE = "Appendix"
PDF_RAW_DIP_APPENDIX_TITLE = "All raw dips"
PDF_EPISODE_TABLE_TITLE = "Episodes"
PDF_LONG_DIP_TABLE_TITLE = "Long dips"
PDF_GRAPH_SECTION_TITLE = "Dip graphs"
PDF_GRAPH_LEGEND = (
    "Blue = oxygen, purple = heart rate, gold = movement. "
    "Dashed lines mark the warning and critical oxygen levels."
)


def seconds_below_warn_per_hour_label(warn: int) -> str:
    return LABEL_SECONDS_BELOW_WARN_PER_HOUR.format(warn=int(warn))


def seconds_below_critical_label(critical: int) -> str:
    return LABEL_SECONDS_BELOW_CRITICAL.format(critical=int(critical))


def seconds_below_warn_label(warn: int) -> str:
    return LABEL_SECONDS_BELOW_WARN.format(warn=int(warn))


def time_below_warn_label(warn: int) -> str:
    return LABEL_TIME_BELOW_WARN.format(warn=int(warn))


def time_below_critical_label(critical: int) -> str:
    return LABEL_TIME_BELOW_CRITICAL.format(critical=int(critical))


def count_noun(count: int, singular: str, plural: str | None = None) -> str:
    number = int(count)
    if number == 1:
        return f"{number} {singular}"
    if plural:
        return f"{number} {plural}"
    if singular.endswith(("s", "x", "z", "ch", "sh")):
        return f"{number} {singular}es"
    return f"{number} {singular}s"
