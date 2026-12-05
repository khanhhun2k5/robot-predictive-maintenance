"""Kiểm tra chéo các bảng đánh giá cảnh báo đã lưu trong reports/."""

from __future__ import annotations

from math import isclose

import pandas as pd


class ReportMismatch(ValueError):
    """Các bảng báo cáo không khớp nhau."""


def _check(condition, message):
    if not bool(condition):
        raise ReportMismatch(message)


def check_evaluation_reports(new_pairs: pd.DataFrame, new_episodes: pd.DataFrame,
                             new_summary: pd.DataFrame, new_alerts: pd.DataFrame,
                             unlabeled: pd.DataFrame, baseline_episodes: pd.DataFrame,
                             baseline_pairs: pd.DataFrame, observed_hours: float | None = None) -> None:
    """Đối chiếu `reports/alert_evaluation` với nhật ký và kết quả phát lại trước.

    `new_summary` đánh chỉ mục theo `scope`; `baseline_episodes` và `baseline_pairs` là
    các dòng của cấu hình gốc (cửa sổ 5 s, include_heavy). `observed_hours` là tổng giờ
    quan sát tính trực tiếp từ DuckDB; bỏ qua phép so này nếu là None.
    """
    new = new_summary.loc["new_sessions"]
    previous = new_summary.loc["train_leave_one_session_out"]
    scored = new_pairs[new_pairs.scored.astype(bool)]

    _check(len(new_pairs) == new.pairs, "Số cặp phiên–động cơ khác tổng hợp")
    _check(new_pairs.samples.sum() == new.samples, "Tổng số mẫu khác tổng hợp")
    _check(new_pairs.labeled_samples.sum() == new.labeled_samples, "Số mẫu có nhãn khác tổng hợp")
    _check(new_pairs.alerts.sum() == new.alerts == new_alerts.replay_alert_s.count(),
           "Số lần bật khác giữa bảng cặp, tổng hợp và bảng đối chiếu")
    _check(unlabeled.alerts.sum() == new_alerts.reference_alert_s.count(),
           "Số lần bật trong nhật ký gốc khác bảng đối chiếu")
    _check(isclose(new_pairs.motor_hours.sum(), new.motor_hours, abs_tol=1e-7), "Giờ-động cơ khác tổng hợp")
    if observed_hours is not None:
        _check(isclose(observed_hours, new.motor_hours, abs_tol=1e-7), "Giờ-động cơ khác DuckDB")
    _check(len(baseline_episodes) == previous.fault_episodes, "Số đợt lịch sử khác tổng hợp")
    _check(baseline_episodes.onset_observed.astype(bool).sum() == previous.observed_onsets,
           "Số khởi phát lịch sử khác tổng hợp")
    _check(baseline_episodes.detected_within_15s.astype(bool).sum() == previous.detected_within_15s,
           "Số phát hiện trong 15 s lịch sử khác tổng hợp")
    _check(isclose(baseline_pairs.motor_hours.sum(), previous.motor_hours, abs_tol=1e-4),
           "Giờ-động cơ lịch sử khác tổng hợp")
    _check(len(scored) == new.scored_pairs, "Số cặp được chấm khác tổng hợp")
    if scored.empty:
        _check(new_episodes.empty, "Có bảng đợt dù chưa cặp nào được chấm")
        _check(new[["observed_onsets", "detected_within_15s", "false_per_motor_hour",
                    "median_delay_s", "scored_motor_hours"]].isna().all(),
               "Chỉ số cần nhãn phải để trống khi chưa có nhãn")
        return
    _check(len(new_episodes) == scored.fault_episodes.sum() == new.fault_episodes, "Số đợt khác tổng hợp")
    for flag, count in [("onset_observed", "observed_onsets"), ("detected_within_15s", "detected_within_15s")]:
        _check(new_episodes[flag].eq(True).sum() == scored[count].sum() == new[count], f"Cột {count} không khớp")
    _check(isclose(scored.motor_hours.sum(), new.scored_motor_hours, abs_tol=1e-7), "Giờ được chấm khác tổng hợp")


def key_results(window_comparison: pd.DataFrame) -> pd.DataFrame:
    """Bảng kết quả chính: mỗi cửa sổ × cách hiệu chỉnh × phạm vi đánh giá một dòng."""
    d = window_comparison.copy()
    d["detected"] = (d.detected_within_15s.astype(int).astype(str) + "/"
                     + d.observed_onsets.astype(int).astype(str))
    columns = {
        "lookback_s": "Cửa sổ (s)", "scenario": "Hiệu chỉnh", "evaluation": "Phạm vi đánh giá",
        "sessions": "Số phiên", "detected": "Phát hiện trong 15 s", "false_alerts": "Cảnh báo giả",
        "false_per_motor_hour": "Cảnh báo giả/giờ-động cơ", "median_delay_s": "Trễ trung vị (s)",
    }
    d["scenario"] = d.scenario.replace({"include_heavy": "Có phiên lớn", "exclude_heavy": "Loại phiên lớn"})
    d["evaluation"] = d.evaluation.replace({"all": "Tất cả phiên", "without_heavy": "Bỏ phiên lớn",
                                            "heavy_only": "Chỉ phiên lớn"})
    out = d[list(columns)].rename(columns=columns)
    return out.round({"Cảnh báo giả/giờ-động cơ": 3, "Trễ trung vị (s)": 2}).reset_index(drop=True)
