"""Bước ETL Python: chạy engine cảnh báo sớm trên toàn bộ lịch sử và tạo nguồn cho các fact.

Không chia train/test: mọi phiên được phân tích như nhau ở cấu hình gốc. Nhãn (khi có) chỉ
dùng để đối chiếu — đánh dấu báo giả và dựng đoạn sự cố đã ghi nhận.

Kết quả là các DataFrame được `register` vào DuckDB rồi `sql/04_alert_facts.sql` gắn khóa
dimension. Một định nghĩa duy nhất: `src.live.engine` (gọi lại `src.alerts.replay`).
"""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd

from src.alerts.detector_config import DETECTOR
from src.alerts.replay import evaluate, observed_durations
from src.live import engine
from src.live.settings import FORECAST, SEVERITY, ForecastSettings, SeveritySettings

SAMPLE_QUERY = """
    SELECT split, session_id, motor_id, sample_index, elapsed_s, temperature, label
    FROM samples
    ORDER BY session_id, motor_id, time_s, sample_index
"""


@dataclass
class AlertFactSources:
    trace: pd.DataFrame      # 1 dòng / mẫu, cấu hình gốc: rise, eta_s, level
    events: pd.DataFrame     # 1 dòng / sự kiện báo động, cấu hình gốc
    episodes: pd.DataFrame   # 1 dòng / đoạn sự cố × ngưỡng (phiên có nhãn)
    evals: pd.DataFrame      # 1 dòng / ngưỡng × phiên × động cơ: số đếm cộng được
    forecast: pd.DataFrame   # 1 dòng / phiên × động cơ: tổng sai số dự báo (cộng được)


EVAL_KEYS = ("motor_hours", "normal_motor_hours", "alerts", "false_alerts", "fault_episodes",
             "observed_onsets", "detected_observed", "fault_s", "active_fault_s", "active_normal_s")


def analyze_pair(g: pd.DataFrame, motor_id: int, sev: SeveritySettings = SEVERITY,
                 fc: ForecastSettings = FORECAST,
                 thresholds: tuple[float, ...] = DETECTOR.thresholds) -> dict:
    """Phân tích một cặp phiên × động cơ (g đã sắp theo thời gian) ở mọi ngưỡng của lưới.

    Phần nặng (mức tăng, Holt) tính một lần; chỉ bước phân mức chạy lại theo ngưỡng.
    """
    t = g.elapsed_s.to_numpy(float)
    base = engine.motor_base(t, g.temperature.to_numpy(), motor_id, sev, fc)
    label = g.label.to_numpy()
    labeled = not pd.isna(label).any()
    duration = observed_durations(t)
    out: dict = {"evals": [], "episodes": []}
    for threshold in thresholds:
        cfg = sev.with_threshold(threshold)
        trace = engine.classify(base, motor_id, cfg)
        mask = engine.alarm_mask(trace)
        row = dict(threshold=float(threshold),
                   watch_s=float(duration[trace.level.to_numpy() == engine.WATCH].sum()),
                   alarm_s=float(duration[mask].sum()))
        if labeled:
            metrics, episodes = evaluate(t, label.astype(int), mask)
            row.update({k: metrics[k] for k in EVAL_KEYS})
            out["episodes"] += [{**e, "threshold": float(threshold)} for e in episodes]
        else:
            starts = mask & ~np.r_[False, mask[:-1]]
            row.update(motor_hours=duration.sum() / 3600, alerts=int(starts.sum()))
        out["evals"].append(row)
        if threshold == sev.threshold:
            events = engine.alarm_events(trace)
            if len(events):
                start_label = label[events.start_index.to_numpy()]
                events["is_false_alert"] = (start_label == 0).astype(float) if labeled else np.nan
            out["trace"], out["events"] = trace, events
    states = engine.motor_states(t, g.temperature.to_numpy(), fc)
    err = engine.forecast_errors(states, fc.eval_horizon_s, fc.phi, fc.z, fc.history_s)
    out["forecast"] = dict(n_forecast=len(err), sum_abs_err=float(err.abs_err.sum()),
                           sum_naive_abs_err=float(err.naive_abs_err.sum()),
                           n_covered=int(err.covered.sum()), horizon_s=fc.eval_horizon_s)
    return out


def compute_sources(samples: pd.DataFrame, sev: SeveritySettings = SEVERITY,
                    fc: ForecastSettings = FORECAST,
                    thresholds: tuple[float, ...] = DETECTOR.thresholds) -> AlertFactSources:
    if sev.threshold not in thresholds:
        raise ValueError("Ngưỡng gốc phải thuộc lưới ngưỡng")
    traces, events, episodes, evals, forecasts = [], [], [], [], []
    for (split, sid, motor_id), g in samples.groupby(["split", "session_id", "motor_id"], sort=True):
        key = dict(split=split, session_id=sid, motor_id=int(motor_id))
        res = analyze_pair(g, int(motor_id), sev, fc, thresholds)
        tr = res["trace"]
        traces.append(pd.DataFrame({
            **key, "sample_index": g.sample_index.to_numpy(), "rise": tr.rise.to_numpy(),
            "eta_s": tr.eta_s.replace(np.inf, np.nan).to_numpy(), "level": tr.level.to_numpy(),
        }))
        if len(res["events"]):
            events.append(res["events"].assign(**key, event_no=np.arange(1, len(res["events"]) + 1)))
        episodes += [{**key, **e} for e in res["episodes"]]
        evals += [{**key, **e} for e in res["evals"]]
        forecasts.append({**key, **res["forecast"]})
    ev_cols = ["split", "session_id", "motor_id", "event_no", "start_s", "end_s", "duration_s",
               "peak_level", "peak_temp", "peak_rise", "is_false_alert"]
    ep_cols = ["split", "session_id", "motor_id", "threshold", "episode", "onset_observed",
               "first_label_1_s", "last_label_1_s", "first_alert_in_episode_s",
               "first_active_in_episode_s", "delay_s", "fault_s", "active_fault_s"]
    eval_cols = ["split", "session_id", "motor_id", "threshold", "watch_s", "alarm_s", *EVAL_KEYS]
    return AlertFactSources(
        trace=pd.concat(traces, ignore_index=True),
        events=pd.concat(events, ignore_index=True)[ev_cols] if events else pd.DataFrame(columns=ev_cols),
        episodes=pd.DataFrame(episodes, columns=ep_cols),
        evals=pd.DataFrame(evals).reindex(columns=eval_cols),
        forecast=pd.DataFrame(forecasts),
    )


def register_sources(con: duckdb.DuckDBPyConnection, sev: SeveritySettings = SEVERITY,
                     fc: ForecastSettings = FORECAST) -> list[str]:
    """Tính nguồn từ bảng `samples` của kết nối và register; trả về tên đã register."""
    src = compute_sources(con.execute(SAMPLE_QUERY).df(), sev, fc)
    limits = pd.DataFrame({"motor_id": range(1, len(sev.temp_limit) + 1), "temp_limit": sev.temp_limit})
    names = {"alert_trace_src": src.trace, "alert_event_src": src.events,
             "fault_episode_src": src.episodes, "detector_eval_src": src.evals,
             "forecast_eval_src": src.forecast,
             "motor_limit_src": limits}
    for name, frame in names.items():
        con.register(name, frame)
    return list(names)
