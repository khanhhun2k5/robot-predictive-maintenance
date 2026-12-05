"""Kiểm thử biểu đồ báo cáo cảnh báo trên dữ liệu tổng hợp nhỏ."""

import numpy as np
import pandas as pd
import pytest
from matplotlib.figure import Figure

from src.alerts.plots import (
    plot_detection_delays, plot_onset_diagnostics, plot_threshold_tradeoffs,
    plot_unlabeled_alerts, plot_window_comparison,
)


def _tradeoffs():
    rows = []
    for scope in ("all", "without_heavy"):
        for threshold, recall, fph in [(4, 0.6, 3.0), (5, 0.4, 0.45), (6, 0.3, 0.0)]:
            rows.append(dict(scope=scope, threshold=threshold, recall=recall,
                             false_per_motor_hour=fph, event_f1=recall / 2))
    return pd.DataFrame(rows)


def _comparison():
    rows = []
    for window, detected, fp in [(5, 7, 0.45), (10, 6, 0.15)]:
        for scenario in ("include_heavy", "exclude_heavy"):
            for evaluation, onsets in [("all", 17), ("heavy_only", 5)]:
                rows.append(dict(lookback_s=window, scenario=scenario, evaluation=evaluation,
                                 observed_onsets=onsets, detected_within_15s=detected if onsets == 17 else 0,
                                 false_alerts=3, false_per_motor_hour=fp))
    return pd.DataFrame(rows)


def test_threshold_tradeoffs_has_three_panels_and_chosen_marker():
    fig = plot_threshold_tradeoffs(_tradeoffs(), chosen=5)
    assert isinstance(fig, Figure)
    assert len(fig.axes) == 3
    assert all(any(list(line.get_xdata()) == [5, 5] for line in ax.get_lines()) for ax in fig.axes)
    assert fig.axes[1].get_ylim()[0] == 0


def test_threshold_tradeoffs_requires_columns():
    with pytest.raises(ValueError, match="event_f1"):
        plot_threshold_tradeoffs(_tradeoffs().drop(columns="event_f1"))


def test_window_comparison_labels_bars_with_counts():
    fig = plot_window_comparison(_comparison())
    labels = [t.get_text() for t in fig.axes[0].texts]
    assert labels.count("7/17") == 2 and labels.count("6/17") == 2
    assert "0,45" in [t.get_text() for t in fig.axes[1].texts]
    with pytest.raises(ValueError, match="không_có"):
        plot_window_comparison(_comparison(), evaluation="không_có")


def test_detection_delays_counts_missed_episodes():
    episodes = pd.DataFrame(dict(
        scenario=["include_heavy"] * 4 + ["exclude_heavy"],
        lookback_s=[5, 5, 5, 10, 5],
        onset_observed=[True, True, False, True, True],
        delay_s=[2.0, np.nan, np.nan, 3.0, 1.0],
    ))
    fig = plot_detection_delays(episodes)
    ticks = [t.get_text() for t in fig.axes[0].get_yticklabels()]
    assert ticks == ["Cửa sổ 5 s\n1 phát hiện · 1 bỏ sót", "Cửa sổ 10 s\n1 phát hiện · 0 bỏ sót"]


def test_unlabeled_alerts_handles_sessions_without_alerts():
    unlabeled = pd.DataFrame(dict(
        session_id=["s1", "s1", "s2"], motor_id=[1, 5, 2],
        alert_times_s=["", "10.5 | 20.25", np.nan],
    ))
    fig = plot_unlabeled_alerts(unlabeled, durations=pd.Series({"s1": 30.0, "s2": 12.0}))
    ax = fig.axes[0]
    points = np.concatenate([c.get_offsets() for c in ax.collections if len(c.get_offsets())])
    assert sorted(points[:, 0]) == [10.5, 20.25]
    assert [t.get_text() for t in ax.get_yticklabels()] == ["s1", "s2"]

    empty = plot_unlabeled_alerts(unlabeled.assign(alert_times_s=""))
    assert "Không có lần bật nào" in [t.get_text() for t in empty.axes[0].texts]


def test_onset_diagnostics_one_row_per_trace_and_empty_input():
    relative = np.linspace(-15, 15, 61)
    trace = dict(motor_id=3, onset_s=88.579, relative_s=relative, temperature=40 + 0 * relative,
                 within=(relative >= 0) & (relative <= 2), rises={5: relative / 10, 10: relative / 5})
    fig = plot_onset_diagnostics([trace, trace | {"motor_id": 5}], threshold=5, session_id="phiên")
    assert len(fig.axes) == 4
    assert fig.axes[0].get_ylabel() == "M3\n88,6 s"

    empty = plot_onset_diagnostics([], threshold=5)
    assert "Không có mốc khởi phát" in empty.axes[0].texts[0].get_text()


def test_detection_delays_late_alert_counts_as_missed_like_detected_within_15s():
    episodes = pd.DataFrame(dict(scenario="include_heavy", lookback_s=[10, 10], onset_observed=True,
                                 delay_s=[2.0, 20.0]))
    fig = plot_detection_delays(episodes, deadline_s=15)
    assert fig.axes[0].get_yticklabels()[0].get_text() == "Cửa sổ 10 s\n1 phát hiện · 1 bỏ sót"
    assert fig.axes[0].get_xlim()[1] > 20  # điểm bật muộn vẫn nằm trong khung


def test_window_comparison_blank_labels_for_missing_scenario():
    comparison = _comparison()
    comparison = comparison[~(comparison.lookback_s.eq(10) & comparison.scenario.eq("exclude_heavy"))]
    fig = plot_window_comparison(comparison)
    texts = [t.get_text() for ax in fig.axes for t in ax.texts]
    assert not any("nan" in t for t in texts)
