"""Kiểm thử các hàm dựng hình Plotly của dashboard."""

import numpy as np
import pandas as pd

from src.dashboard import charts, data


def _matrix() -> pd.DataFrame:
    return pd.DataFrame({
        "split": ["train", "train", "test"], "session_id": ["s1", "s1", "t1"],
        "motor_id": [1, 2, 1], "threshold": [5, 5, 5], "alerts": [1, 0, 2],
        "status": [data.STATUS_DETECTED, data.STATUS_NORMAL, data.STATUS_UNLABELED_ALERT],
        "detail": ["1/1 khởi phát", "0/0 khởi phát", "2 lần bật"],
    })


def test_status_heatmap_codes_and_legend() -> None:
    fig = charts.status_heatmap(_matrix())
    heat = fig.data[0]
    assert list(heat.y) == ["train · s1", "test · t1"]
    legend = [t.name for t in fig.data[1:]]
    assert legend == [data.STATUS_NORMAL, data.STATUS_DETECTED, data.STATUS_UNLABELED_ALERT]
    # Mỗi mã trạng thái nằm giữa đúng một dải màu.
    assert heat.zmin == -0.5 and heat.zmax == len(legend) - 0.5
    assert np.isnan(heat.z[1][1])  # test · t1 không có động cơ 2
    assert heat.text[0][0] == data.STATUS_DETECTED + "<br>1/1 khởi phát"
    assert "cửa sổ 10 s" in charts.status_heatmap(_matrix(), 10).layout.title.text


def test_faults_by_motor_stacks_outcomes() -> None:
    outcomes = pd.DataFrame({"motor_id": [1, 1, 6, 6, 6],
                             "outcome": [data.OUTCOME_DETECTED, data.OUTCOME_MISSED, data.OUTCOME_MISSED,
                                         data.OUTCOME_CENSORED, data.OUTCOME_DETECTED]})
    fig = charts.faults_by_motor(outcomes, 5)
    assert [t.name for t in fig.data] == list(data.OUTCOME_ORDER)
    assert list(fig.data[0].y) == [1, 0, 0, 0, 0, 1]
    assert list(fig.data[2].y) == [0, 0, 0, 0, 0, 1]


def test_motor_timeseries_shading() -> None:
    time = np.arange(50) * 1.0
    label = np.r_[np.zeros(20), np.ones(10), np.zeros(20)].astype(int)
    active = np.zeros(50, bool)
    active[22:25] = True
    fig = charts.motor_timeseries(time, time, time, active, label, 5.0, motor_id=3)
    rects = [s for s in fig.layout.shapes if s.type == "rect"]
    assert len(rects) == 4  # 1 đoạn lỗi + 1 cảnh báo, mỗi đoạn tô ở 2 hàng
    assert fig.layout.title.text == "Động cơ 3"
    unlabeled = charts.motor_timeseries(time, time, time, active, None, 5.0, motor_id=3)
    assert len([s for s in unlabeled.layout.shapes if s.type == "rect"]) == 2


def test_tradeoff_and_window_charts() -> None:
    tradeoffs = pd.DataFrame({"threshold": [1, 5, 1], "recall": [0.8, 0.4, 0.9],
                              "false_per_motor_hour": [50, 0.5, 40], "scope": ["all", "all", "without_heavy"]})
    fig = charts.threshold_tradeoff(tradeoffs, "all", 5)
    assert list(fig.data[0].x) == [1, 5] and list(fig.data[0].y) == [80, 40]
    window = pd.DataFrame({
        "scenario": ["include_heavy", "exclude_heavy"] * 2, "evaluation": ["all"] * 4,
        "lookback_s": [5, 5, 10, 10], "detected_within_15s": [7, 6, 5, 4],
        "observed_onsets": [17] * 4, "false_alerts": [3, 2, 1, 1],
    })
    w = charts.window_comparison(window)
    assert len(w.data) == 4 and list(w.data[0].text) == ["7/17", "6/17"]


def test_delay_histogram_and_quality() -> None:
    episodes = pd.DataFrame({"scenario": ["include_heavy"] * 3, "delay_s": [1.0, np.nan, 4.0]})
    assert "2 đoạn" in charts.delay_histogram(episodes, "include_heavy").layout.title.text
    rules = pd.DataFrame({"rule": ["a", "b"], "dimension": ["x", "y"], "n_violations": [5, 1],
                          "pct_of_rows": [0.5, 0.1]})
    assert list(charts.quality_pareto(rules).data[0].y) == ["b", "a"]
    heat = pd.DataFrame({"split": ["train"] * 2, "session_id": ["s1", "s1"], "motor_id": [1, 2],
                         "pct_issue": [0.0, 2.5]})
    assert charts.quality_heatmap(heat, "train").data[0].z.shape == (1, 2)
