"""Fixed episode-graph windows and compact time-axis labels."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fpdf import FPDF

from app.models import OwletReading
from app.oxygen_dip_report import (
    PDF_AXIS_LEFT_GUTTER_MM,
    PDF_AXIS_RIGHT_GUTTER_MM,
    PDF_TRACE_WIDTH_MM,
)
from app.oxygen_dip_time_axis import (
    EPISODE_GRAPH_GRID_SECONDS,
    PDF_TIME_FULL_LABEL_FONT_SIZE,
    PDF_TIME_LABEL_GAP_MM,
    PDF_TIME_SHORT_LABEL_FONT_SIZE,
    choose_episode_label_step_seconds,
    choose_episode_window_seconds,
    episode_graph_window,
    format_episode_tick_label,
    format_episode_time_caption,
    is_full_clock_tick,
    iter_aligned_ticks,
    plan_episode_time_labels,
)
from app.oxygen_dips import RawOxygenDip, find_raw_oxygen_dips

TZ = ZoneInfo("Africa/Johannesburg")


def _reading(offset: int, oxygen: float) -> OwletReading:
    stamp = datetime(2026, 12, 29, 1, 52, tzinfo=UTC) + timedelta(seconds=offset)
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=stamp,
        heart_rate=140,
        oxygen_saturation=oxygen,
        movement=1,
        sleep_state="8",
    )


def _dip(start_offset: int, duration_seconds: int) -> RawOxygenDip:
    rows = [_reading(start_offset - 5, 97)]
    for offset in range(0, duration_seconds, 5):
        rows.append(_reading(start_offset + offset, 87))
    rows.append(_reading(start_offset + duration_seconds, 95))
    return find_raw_oxygen_dips(rows, o2_warn=90)[0]


def test_short_episodes_share_the_same_two_minute_window():
    first = episode_graph_window(_dip(0, 20), TZ)
    second = episode_graph_window(_dip(80, 15), TZ)
    assert first[2] == 120
    assert second[2] == 120
    assert (first[1] - first[0]).total_seconds() == 120
    assert (second[1] - second[0]).total_seconds() == 120
    assert first[0].astimezone(TZ).second in {0, 30}
    assert second[0].astimezone(TZ).second in {0, 30}


def test_longer_episode_steps_up_to_the_next_standard_window():
    assert choose_episode_window_seconds(90) == 120
    assert choose_episode_window_seconds(150) == 300
    assert choose_episode_window_seconds(301) == 600
    start, end, window_seconds = episode_graph_window(_dip(0, 160), TZ)
    assert window_seconds == 300
    assert (end - start).total_seconds() == 300


def test_two_minute_window_labels_every_five_seconds_with_full_clocks_on_half_minutes():
    start, end, window_seconds = episode_graph_window(_dip(0, 20), TZ)
    ticks = iter_aligned_ticks(start, end, TZ, EPISODE_GRAPH_GRID_SECONDS)
    assert ticks[0] == start
    assert ticks[-1] == end
    labels = [
        format_episode_tick_label(tick, TZ, full_clock=is_full_clock_tick(tick, TZ))
        for tick in ticks
    ]
    assert any(label.endswith(":00") and len(label) == 8 for label in labels)
    assert ":05" in labels
    assert ":15" in labels
    step, rotate = choose_episode_label_step_seconds(
        window_seconds,
        150,
        short_label_width_mm=4.2,
        full_label_width_mm=12.5,
    )
    assert step == 5
    assert rotate is True
    assert format_episode_time_caption("SAST", 120, 5) == "Time (SAST), 2-min window"


def test_longer_window_keeps_five_second_grid_and_thins_labels():
    step, rotate = choose_episode_label_step_seconds(
        300,
        150,
        short_label_width_mm=4.2,
        full_label_width_mm=12.5,
    )
    assert step > 5
    assert rotate is True
    caption = format_episode_time_caption("SAST", 300, step)
    assert "5-min window" in caption
    assert "5 s gridlines" in caption
    assert f"labels every {step} s" in caption


def _label_widths() -> tuple[float, float, float]:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=PDF_TIME_SHORT_LABEL_FONT_SIZE)
    short_width = pdf.get_string_width(":05")
    pdf.set_font("Helvetica", "B", PDF_TIME_FULL_LABEL_FONT_SIZE)
    full_width = pdf.get_string_width("10:32:00")
    plot_width = PDF_TRACE_WIDTH_MM - PDF_AXIS_LEFT_GUTTER_MM - PDF_AXIS_RIGHT_GUTTER_MM
    return short_width, full_width, plot_width


def test_time_label_extents_do_not_overlap_on_standard_windows():
    short_width, full_width, plot_width = _label_widths()
    start = datetime(2026, 12, 28, 22, 31, 30, tzinfo=UTC)  # 00:31:30 SAST
    for window_seconds in (120, 300, 600, 900):
        end = start + timedelta(seconds=window_seconds)
        _step, rotate, labels = plan_episode_time_labels(
            start,
            end,
            TZ,
            window_seconds=window_seconds,
            plot_left_mm=PDF_AXIS_LEFT_GUTTER_MM,
            plot_width_mm=plot_width,
            short_label_width_mm=short_width,
            full_label_width_mm=full_width,
        )
        assert rotate is True
        assert labels
        assert any(item.full_clock for item in labels)
        for left, right in zip(labels, labels[1:], strict=False):
            assert left.x1_mm + PDF_TIME_LABEL_GAP_MM <= right.x0_mm + 1e-6, (
                window_seconds,
                left.label,
                right.label,
                left.x1_mm,
                right.x0_mm,
            )
