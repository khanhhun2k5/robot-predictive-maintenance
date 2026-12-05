"""Lớp dữ liệu của dashboard: nạp báo cáo đã lưu, truy vấn kho DuckDB, phát lại cảnh báo.

Mọi hàm ở đây là pandas/numpy thuần để kiểm thử không cần Streamlit. Quy tắc cảnh
báo lấy trực tiếp từ `src.alerts.replay`; chỉ số tổng hợp đọc từ CSV mà pipeline
báo cáo đã sinh, nên con số trên dashboard luôn khớp báo cáo.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from src.alerts.followup import DEADLINE_S
from src.alerts.replay import LOOKBACK_S, alert_state, episode_bounds, temperature_rise
from src.ingestion.warehouse import MotorWarehouse
from src.paths import PROJECT_ROOT

REPORTS_DIR = PROJECT_ROOT / "reports"
REPORT_FILES = {
    "replay_summary": "alert_replay/summary.csv",
    "by_session_motor": "alert_replay/by_session_motor.csv",
    "episodes": "alert_replay/episodes.csv",
    "selected_thresholds": "alert_replay/selected_thresholds.csv",
    "threshold_tradeoffs": "alert_replay/threshold_tradeoffs.csv",
    "window_comparison": "alert_followup/window_comparison.csv",
    "comparison_episodes": "alert_followup/comparison_episodes.csv",
    "unlabeled_replay": "alert_followup/unlabeled_replay.csv",
    "onset_diagnostics": "alert_followup/onset_diagnostics.csv",
}
PIPELINE_HINT = ("Chạy lại pipeline: python -m src.alerts.replay → src.alerts.followup "
                 "→ src.alerts.evaluation → src.alerts.report")

STATUS_NORMAL = "Bình thường"
STATUS_DETECTED = "Lỗi – đã cảnh báo"
STATUS_MISSED = "Lỗi – bỏ sót"
STATUS_CENSORED = "Lỗi – không rõ khởi phát"
STATUS_FALSE = "Cảnh báo giả"
STATUS_UNLABELED_ALERT = "Có cảnh báo (chưa nhãn)"
STATUS_UNLABELED_QUIET = "Không cảnh báo (chưa nhãn)"
STATUS_ORDER = (STATUS_NORMAL, STATUS_FALSE, STATUS_DETECTED, STATUS_MISSED, STATUS_CENSORED,
                STATUS_UNLABELED_QUIET, STATUS_UNLABELED_ALERT)

OUTCOME_DETECTED = "Đã cảnh báo"
OUTCOME_MISSED = "Bỏ sót"
OUTCOME_CENSORED = "Không rõ khởi phát"
OUTCOME_ORDER = (OUTCOME_DETECTED, OUTCOME_MISSED, OUTCOME_CENSORED)

# Bảng theo cặp phiên–động cơ (cảnh báo giả) chỉ được lưu ở cửa sổ gốc của replay.
PAIR_LOOKBACK_S = LOOKBACK_S


# --------------------------------------------------------------------------- #
# Báo cáo đã lưu
# --------------------------------------------------------------------------- #
def load_report(name: str, reports_dir: Path = REPORTS_DIR) -> pd.DataFrame:
    """Đọc một bảng báo cáo theo tên ngắn trong `REPORT_FILES`."""
    if name not in REPORT_FILES:
        raise KeyError(f"Không có báo cáo '{name}'. Chọn một trong {sorted(REPORT_FILES)}")
    path = Path(reports_dir) / REPORT_FILES[name]
    if not path.exists():
        raise FileNotFoundError(f"Thiếu {path}. {PIPELINE_HINT}")
    text_cols = {"session_id": "string", "alert_times_s": "string", "false_alert_times_s": "string"}
    return pd.read_csv(path, dtype=text_cols, encoding="utf-8-sig")


def unlabeled_alert_times(unlabeled: pd.DataFrame) -> pd.DataFrame:
    """Tách cột `alert_times_s` ("t1 | t2 | …") thành một dòng mỗi lần bật."""
    rows = unlabeled[unlabeled.alerts > 0][["session_id", "motor_id", "alert_times_s"]].copy()
    rows["alert_s"] = rows.pop("alert_times_s").astype("string").fillna("").str.split("|")
    rows = rows.explode("alert_s")
    rows["alert_s"] = pd.to_numeric(rows.alert_s.str.strip(), errors="coerce")
    return rows.dropna(subset=["alert_s"]).reset_index(drop=True)


@dataclass(frozen=True)
class HeadlineKpis:
    sessions: int
    observed_onsets: int
    detected_within_deadline: int
    false_alerts: int
    false_per_motor_hour: float
    median_delay_s: float
    motor_hours: float

    @property
    def detection_rate(self) -> float:
        return self.detected_within_deadline / self.observed_onsets if self.observed_onsets else float("nan")


def headline_kpis(window_comparison: pd.DataFrame, scenario: str, lookback_s: int,
                  evaluation: str = "all") -> HeadlineKpis:
    """Chỉ số chính (leave-one-session-out trên train) cho một cấu hình."""
    rows = window_comparison[(window_comparison.scenario == scenario)
                             & (window_comparison.evaluation == evaluation)
                             & (window_comparison.lookback_s == lookback_s)]
    if len(rows) != 1:
        raise ValueError(f"Cần đúng 1 dòng cho {scenario}/{evaluation}/{lookback_s}s, có {len(rows)}")
    r = rows.iloc[0]
    return HeadlineKpis(
        sessions=int(r.sessions), observed_onsets=int(r.observed_onsets),
        detected_within_deadline=int(r.detected_within_15s), false_alerts=int(r.false_alerts),
        false_per_motor_hour=float(r.false_per_motor_hour), median_delay_s=float(r.median_delay_s),
        motor_hours=float(r.motor_hours),
    )


def episode_outcomes(episodes: pd.DataFrame, scenario: str, lookback_s: int) -> pd.DataFrame:
    """Đoạn lỗi train của một cấu hình, kèm kết luận theo đúng định nghĩa của báo cáo.

    `episodes` là `comparison_episodes` (có `lookback_s`, `detected_within_15s`). Đoạn có
    từ đầu phiên (không thấy khởi phát) không thuộc mẫu số "phát hiện trong 15 s".
    """
    e = episodes[(episodes.scenario == scenario) & (episodes.lookback_s == lookback_s)].copy()
    observed = e.onset_observed.astype(bool)
    detected = observed & e.detected_within_15s.astype(bool)
    e["outcome"] = np.select([~observed, detected], [OUTCOME_CENSORED, OUTCOME_DETECTED],
                             default=OUTCOME_MISSED)
    return e.reset_index(drop=True)


def status_matrix(pairs: pd.DataFrame | None, outcomes: pd.DataFrame | None,
                  unlabeled: pd.DataFrame | None, scenario: str, lookback_s: int) -> pd.DataFrame:
    """Một dòng = (split, phiên, động cơ) kèm trạng thái và mô tả ngắn cho hover.

    Train: `pairs` = `by_session_motor` (danh sách cặp và số cảnh báo giả ở cửa sổ
    `PAIR_LOOKBACK_S`), `outcomes` = `episode_outcomes(...)` cùng cấu hình. Ưu tiên trạng
    thái xấu nhất: có đoạn bỏ sót → bỏ sót, dù đoạn khác của cùng cặp đã được cảnh báo.
    Ở cửa sổ khác `PAIR_LOOKBACK_S` không có số cảnh báo giả theo cặp nên không tô ô đó.
    Test: chỉ có/không cảnh báo vì chưa có nhãn. Bỏ một tập bằng None.
    """
    cols = ["split", "session_id", "motor_id", "status", "detail"]
    parts = []
    if pairs is not None:
        train = pairs.loc[pairs.scenario == scenario, ["session_id", "motor_id", "false_alerts"]].copy()
        if lookback_s != PAIR_LOOKBACK_S:
            train["false_alerts"] = np.nan
        counts = pd.DataFrame(columns=list(OUTCOME_ORDER))
        if outcomes is not None and len(outcomes):
            counts = pd.crosstab([outcomes.session_id, outcomes.motor_id], outcomes.outcome)
        counts = counts.reindex(columns=list(OUTCOME_ORDER), fill_value=0)
        train = train.join(counts, on=["session_id", "motor_id"])
        train[list(OUTCOME_ORDER)] = train[list(OUTCOME_ORDER)].fillna(0).astype(int)
        detected, missed, censored = (train[o] for o in OUTCOME_ORDER)
        train["status"] = np.select(
            [missed > 0, detected > 0, censored > 0, train.false_alerts > 0],
            [STATUS_MISSED, STATUS_DETECTED, STATUS_CENSORED, STATUS_FALSE], default=STATUS_NORMAL,
        )
        detail = (detected.astype(str) + "/" + (detected + missed).astype(str)
                  + " khởi phát được cảnh báo trong 15 s")
        detail = detail.where(censored == 0, detail + ", " + censored.astype(str) + " đoạn không rõ khởi phát")
        false_text = train.false_alerts.map(
            lambda v: f"{int(v)} cảnh báo giả" if pd.notna(v) else f"cảnh báo giả: chỉ có ở {PAIR_LOOKBACK_S} s")
        train["detail"] = detail + "; " + false_text
        parts.append(train.assign(split="train")[cols])
    if unlabeled is not None:
        test = unlabeled.copy()
        test["status"] = np.where(test.alerts > 0, STATUS_UNLABELED_ALERT, STATUS_UNLABELED_QUIET)
        test["detail"] = test.alerts.astype(int).astype(str) + " lần bật (chưa có nhãn)"
        parts.append(test.assign(split="test")[cols])
    if not parts:
        return pd.DataFrame(columns=cols)
    return pd.concat(parts, ignore_index=True)


# --------------------------------------------------------------------------- #
# Kho DuckDB
# --------------------------------------------------------------------------- #
def session_catalog(wh: MotorWarehouse) -> pd.DataFrame:
    """Danh sách phiên: chế độ vận hành, thời lượng, số mẫu, số động cơ có nhãn lỗi."""
    return wh.sql("""
        SELECT s.split, s.session_id,
               any_value(c.description)    AS description,
               any_value(c.operating_mode) AS operating_mode,
               round(max(s.elapsed_s), 1)  AS duration_s,
               count(*)                    AS samples,
               count(DISTINCT s.motor_id) FILTER (WHERE s.label = 1) AS faulty_motors
        FROM samples s LEFT JOIN conditions c USING (split, session_id)
        GROUP BY s.split, s.session_id
        ORDER BY s.split DESC, s.session_id
    """)


def session_samples(wh: MotorWarehouse, split: str, session_id: str) -> pd.DataFrame:
    """Chuỗi đo của cả 6 động cơ trong một phiên, theo đúng thứ tự replay dùng."""
    return wh.con.execute("""
        SELECT motor_id, elapsed_s, temperature, voltage, position, label, any_value_issue
        FROM samples
        WHERE split = ? AND session_id = ?
        ORDER BY motor_id, time_s, sample_index
    """, [split, session_id]).df()


def quality_rules(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.query("quality_rules_summary")


def quality_heatmap(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.query("issue_heatmap")


# --------------------------------------------------------------------------- #
# Phát lại cảnh báo một động cơ
# --------------------------------------------------------------------------- #
def motor_rise(time: np.ndarray, temperature: np.ndarray, lookback_s: int) -> np.ndarray:
    """Mức tăng nhiệt; tách riêng để cache được (không phụ thuộc ngưỡng)."""
    return temperature_rise(np.asarray(time, float), np.asarray(temperature, float), lookback_s)


def replay_motor(time: np.ndarray, rise: np.ndarray, threshold: float) -> np.ndarray:
    """Mặt nạ trạng thái cảnh báo, dùng đúng quy tắc của `src.alerts.replay`."""
    return alert_state(np.asarray(time, float), np.asarray(rise, float), threshold)


def runs(time: np.ndarray, mask: np.ndarray) -> pd.DataFrame:
    """Các đoạn liên tiếp mask = True dưới dạng [start_s, stop_s] (mốc mẫu đầu/cuối)."""
    time = np.asarray(time, float)
    starts, stops = episode_bounds(np.asarray(mask).astype(int))
    return pd.DataFrame({"start_s": time[starts], "stop_s": time[stops - 1]})


def alert_log(time: np.ndarray, active: np.ndarray, label: np.ndarray | None,
              deadline_s: float = DEADLINE_S) -> pd.DataFrame:
    """Nhật ký cảnh báo của một động cơ.

    Đánh giá giống `src.alerts.replay.evaluate`: một lần bật là *giả* nếu mẫu bật có
    nhãn 0. Chỉ lần bật đầu tiên trong một đoạn lỗi được chấm (ghi độ trễ so với khởi
    phát); các lần bật sau trong cùng đoạn ghi "Bật lại trong lỗi".
    `label` = None (tập test) → cột kết luận ghi "Chưa có nhãn".
    """
    time = np.asarray(time, float)
    log = runs(time, active)
    log["duration_s"] = log.stop_s - log.start_s
    if label is None or pd.isna(label).all():
        log["verdict"] = "Chưa có nhãn"
        log["delay_s"] = np.nan
        return log
    label = np.asarray(label).astype(int)
    fault_starts, fault_stops = episode_bounds(label)
    verdicts, delays, scored = [], [], set()
    for start in log.start_s:
        i = int(np.searchsorted(time, start))
        inside = np.flatnonzero((fault_starts <= i) & (i < fault_stops))
        if label[i] == 0 or not len(inside):
            verdicts.append("Giả")
            delays.append(np.nan)
            continue
        onset = fault_starts[inside[0]]
        if onset in scored:
            verdicts.append("Bật lại trong lỗi")
            delays.append(np.nan)
            continue
        scored.add(onset)
        if onset == 0:  # đoạn lỗi có từ đầu phiên: không biết mốc khởi phát
            verdicts.append("Trong lỗi (không rõ khởi phát)")
            delays.append(np.nan)
            continue
        delay = start - time[onset]
        verdicts.append("Đúng" if delay <= deadline_s else "Đúng nhưng trễ")
        delays.append(delay)
    log["verdict"] = verdicts
    log["delay_s"] = delays
    return log
