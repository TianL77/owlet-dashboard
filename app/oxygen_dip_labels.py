"""Plain-language labels for O2 dip PDFs and matching dashboard copy.

Threshold numbers are filled in from the account warning/critical values so
reports say ``90%`` and ``86%`` rather than warn/crit jargon.
"""

from __future__ import annotations

LABEL_MINUTES_MONITORED = "Minutes monitored"
LABEL_LOWEST_O2 = "Lowest O2"
LABEL_LOWEST_O2_EXCLUDING_SUSPECT = "Lowest O2 excluding suspect stretches"
LABEL_MONITORED_TIME = "Monitored time"
LABEL_COVERAGE = "Coverage"
LABEL_LAST_FEED_FROM_END = (
    "Last feed before counts from the feed end when an end time exists."
)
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
GLOSSARY_CLUSTER_TERM = "Cluster"
GLOSSARY_CLUSTER_MEANING = (
    "A cluster is several short dips close together. The span is the time "
    "from the first dip to the last, not one continuous dip."
)
CLUSTER_LABEL_PREFIX = "Cluster of"
SINGLE_DIP_LABEL_PREFIX = "Single dip"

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
DAILY_GRAPHS_PER_PAGE = 4
COMPACT_CHART_HEIGHT_MM = 26
COMPACT_LABEL_MIN_GAP_MM = 18
GRAPH_SECTION_LEADING_GAP_MM = 3
GRAPH_SECTION_TITLE_LINE_MM = 7
GRAPH_SECTION_TITLE_FONT_SIZE = 12
COMPACT_GRAPH_HEADER_FONT_SIZE = 9
COMPACT_GRAPH_HEADER_LINE_MM = 4.5
COMPACT_GRAPH_NOTE_LINE_MM = 4.0
COMPACT_GRAPH_EMPTY_OVERLAY_LINE_MM = 5.0
COMPACT_GRAPH_AFTER_PLOT_GAP_MM = 1.0
COMPACT_GRAPH_CAPTION_FONT_SIZE = 6
COMPACT_GRAPH_CAPTION_LINE_MM = 3.2
COMPACT_GRAPH_STATS_LINE_MM = 4.0
COMPACT_GRAPH_BLOCK_GAP_MM = 1.5
COMPACT_GRAPH_BLOCK_PAD_MM = 1.5
PDF_LEGEND_FONT_SIZE = 6.5
PDF_LEGEND_TOP_GAP_MM = 2.2
PDF_LEGEND_ROW_MM = 3.6
PDF_LEGEND_AFTER_ROW_MM = 1.6
PDF_SLEEP_LEGEND_FONT_SIZE = 6
PDF_SLEEP_LEGEND_LABEL_WIDTH_MM = 16
PDF_SLEEP_LEGEND_SWATCH_MM = 3.0
PDF_SLEEP_LEGEND_SWATCH_GAP_MM = 3.6
PDF_SLEEP_LEGEND_TEXT_GAP_MM = 3.4
PDF_SLEEP_LEGEND_ROW_MM = 3.4
PDF_SLEEP_LEGEND_AFTER_MM = 3.6
O2_AXIS_MAJOR_STEP_PERCENT = 5
O2_AXIS_MINOR_STEP_PERCENT = 1
PDF_O2_LABEL_STEP_PERCENT = 1
PDF_O2_LABEL_CROWDED_STEP_PERCENT = 2
PDF_O2_LABEL_MIN_GAP_MM = 2.3
PDF_AXIS_TARGET_MAX_LABELS = 8
PDF_HR_AXIS_STEP_BPM = 5
PDF_HR_AXIS_WIDE_STEP_BPM = 10
PDF_HR_AXIS_WIDER_STEP_BPM = 20
PDF_HR_AXIS_PAD_BPM = 2
PDF_MOVE_AXIS_STEPS = (1, 2, 5, 10, 20, 50)
PDF_MOVE_AXIS_PAD = 1
PDF_AXIS_LABEL_MIN_GAP_MM = 2.4
PDF_DIP_MINOR_TICK_SECONDS = 5
PDF_DIP_MAJOR_TICK_SECONDS = 30
PDF_LONG_CHART_MINOR_TICK_MINUTES = 15
PDF_LONG_CHART_MAJOR_TICK_MINUTES = 60
DASHBOARD_O2_MAJOR_STEP_PERCENT = 5
DASHBOARD_O2_MINOR_STEP_PERCENT = 1
DASHBOARD_LONG_MINOR_TICK_MINUTES = 15
DASHBOARD_LONG_MAJOR_TICK_MINUTES = 60
PDF_LONG_DIP_TABLE_TITLE = "Long dips"
PDF_GRAPH_SECTION_TITLE = "Dip graphs"
PDF_GRAPH_LEGEND = (
    "Blue = oxygen, purple = heart rate, gold = movement. "
    "Dashed lines mark the warning and critical oxygen levels."
)
PDF_SUMMARY_STRETCH_COUNT_LABEL = "Long low-O2 stretches ({seconds} s+)"
PDF_SUMMARY_RANKING_NOTE = (
    "Listed and ranked by time actually below the warning level, then the "
    "longest single dip."
)
PDF_LEGEND_TEXT_COLOR = (30, 30, 30)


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
