"""Kiểm thử đối chiếu chéo các bảng đánh giá và bảng kết quả chính."""

import numpy as np
import pandas as pd
import pytest

from src.alerts.consistency import ReportMismatch, check_evaluation_reports, key_results


def _reports():
    new_pairs = pd.DataFrame(dict(session_id=["t1", "t1"], motor_id=[1, 2], samples=[10, 20],
                                  labeled_samples=[0, 0], scored=[False, False], alerts=[1, 0],
                                  motor_hours=[0.5, 0.25], fault_episodes=np.nan,
                                  observed_onsets=np.nan, detected_within_15s=np.nan))
    summary = pd.DataFrame([
        dict(scope="new_sessions", pairs=2, samples=30, labeled_samples=0, scored_pairs=0, alerts=1,
             motor_hours=0.75, scored_motor_hours=np.nan, fault_episodes=np.nan, observed_onsets=np.nan,
             detected_within_15s=np.nan, false_per_motor_hour=np.nan, median_delay_s=np.nan),
        dict(scope="train_leave_one_session_out", fault_episodes=2, observed_onsets=1,
             detected_within_15s=1, motor_hours=2.0),
    ]).set_index("scope")
    alerts = pd.DataFrame(dict(session_id=["t1"], motor_id=[1], reference_alert_s=[1.5], replay_alert_s=[1.5]))
    unlabeled = pd.DataFrame(dict(session_id=["t1", "t1"], motor_id=[1, 2], alerts=[1, 0]))
    baseline_episodes = pd.DataFrame(dict(onset_observed=[True, False], detected_within_15s=[True, False]))
    baseline_pairs = pd.DataFrame(dict(motor_hours=[1.5, 0.5]))
    episodes = pd.DataFrame(columns=["onset_observed", "detected_within_15s"])
    return dict(new_pairs=new_pairs, new_episodes=episodes, new_summary=summary, new_alerts=alerts,
                unlabeled=unlabeled, baseline_episodes=baseline_episodes, baseline_pairs=baseline_pairs)


def test_consistent_unlabeled_reports_pass():
    check_evaluation_reports(**_reports(), observed_hours=0.75)
    check_evaluation_reports(**_reports())  # bỏ qua phép so với DuckDB


@pytest.mark.parametrize("table, row, column, value, message", [
    ("new_pairs", 0, "alerts", 2, "Số lần bật"),
    ("unlabeled", 1, "alerts", 1, "nhật ký gốc"),
    ("new_summary", "new_sessions", "median_delay_s", 3.0, "để trống"),
    ("baseline_pairs", 0, "motor_hours", 9.0, "Giờ-động cơ lịch sử"),
    ("new_summary", "train_leave_one_session_out", "fault_episodes", 3, "Số đợt lịch sử"),
])
def test_mismatch_raises_with_reason(table, row, column, value, message):
    reports = _reports()
    reports[table].loc[row, column] = value
    with pytest.raises(ReportMismatch, match=message):
        check_evaluation_reports(**reports)


def test_mismatch_against_duckdb_hours():
    with pytest.raises(ReportMismatch, match="DuckDB"):
        check_evaluation_reports(**_reports(), observed_hours=0.8)


def test_scored_reports_compare_episode_counts():
    reports = _reports()
    reports["new_pairs"] = reports["new_pairs"].assign(
        scored=True, fault_episodes=[1, 0], observed_onsets=[1, 0], detected_within_15s=[1, 0])
    reports["new_summary"].loc["new_sessions", ["scored_pairs", "fault_episodes", "observed_onsets",
                                                "detected_within_15s", "scored_motor_hours"]] = [2, 1, 1, 1, 0.75]
    reports["new_episodes"] = pd.DataFrame(dict(onset_observed=[True], detected_within_15s=[True]))
    check_evaluation_reports(**reports)
    reports["new_episodes"] = pd.DataFrame(dict(onset_observed=[True], detected_within_15s=[False]))
    with pytest.raises(ReportMismatch, match="detected_within_15s"):
        check_evaluation_reports(**reports)


def test_key_results_formats_counts_and_names():
    comparison = pd.DataFrame(dict(
        lookback_s=[5], scenario=["include_heavy"], evaluation=["heavy_only"], sessions=[1],
        observed_onsets=[5.0], detected_within_15s=[0.0], false_alerts=[0],
        false_per_motor_hour=[0.0], median_delay_s=[np.nan],
    ))
    row = key_results(comparison).iloc[0]
    assert row["Phát hiện trong 15 s"] == "0/5"
    assert row["Hiệu chỉnh"] == "Có phiên lớn" and row["Phạm vi đánh giá"] == "Chỉ phiên lớn"
    assert np.isnan(row["Trễ trung vị (s)"])
