"""Tầng dữ liệu của dashboard v3: chỉ đọc kho DuckDB (dim_*, fact_*, mart_*).

Hàm thuần (nhận `MotorWarehouse`, trả DataFrame) để kiểm thử không cần Streamlit.
Không chia train/test: mọi phiên là một lịch sử vận hành; `label_status` chỉ cho biết phiên
có sổ sự cố để đối chiếu hay không. Không hàm nào ở đây tự chấm cảnh báo — chỉ số lấy từ
fact/mart do `src.ingestion.alert_facts` (engine dùng chung) ghi.
"""

from __future__ import annotations

import pandas as pd

from src.ingestion.warehouse import MotorWarehouse
from src.live import engine

BASE_CONFIG = "(SELECT max(config_key) FROM dim_detector_config WHERE is_base_config)"


def _config_for(threshold: float) -> str:
    return (f"(SELECT config_key FROM dim_detector_config WHERE threshold = {float(threshold)!r} "
            f"AND lookback_s = (SELECT max(lookback_s) FROM dim_detector_config WHERE is_base_config))")


# --------------------------------------------------------------------------- #
# Phát lại trực tiếp
# --------------------------------------------------------------------------- #
def playlist_samples(wh: MotorWarehouse) -> pd.DataFrame:
    """Mọi mẫu, xếp phiên theo thời gian (mã phiên YYYYMMDD_HHMMSS), cho `build_shift`."""
    return wh.sql("""
        SELECT dense_rank() OVER (ORDER BY s.session_id) AS session_order,
               s.session_id, s.motor_id, s.elapsed_s, s.temperature, s.voltage, s.position, s.label
        FROM samples s
        ORDER BY s.session_id, s.motor_id, s.time_s, s.sample_index
    """)


def session_info(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.sql("""
        SELECT session_id, session_date, operating_mode, description, label_status
        FROM dim_session WHERE session_key > 0 ORDER BY session_id
    """)


def normal_band(wh: MotorWarehouse) -> pd.DataFrame:
    """Dải nhiệt thường gặp P5–P95 mỗi động cơ (neo thị giác trên biểu đồ) và giới hạn."""
    return wh.sql("""
        SELECT s.motor_id,
               quantile_cont(s.temperature, 0.05) AS p05,
               quantile_cont(s.temperature, 0.50) AS p50,
               quantile_cont(s.temperature, 0.95) AS p95,
               any_value(l.temp_limit) AS temp_limit
        FROM samples s
        JOIN dim_motor dm ON dm.motor_id = s.motor_id AND dm.motor_key > 0
        JOIN dim_motor_limit l ON l.motor_key = dm.motor_key
        WHERE s.temperature BETWEEN 0 AND 100
        GROUP BY s.motor_id ORDER BY s.motor_id
    """)


def audit(wh: MotorWarehouse) -> pd.Series:
    return wh.sql("SELECT * FROM dim_audit WHERE audit_key > 0 ORDER BY audit_key DESC LIMIT 1").iloc[0]


# --------------------------------------------------------------------------- #
# Hiệu quả cảnh báo (mọi phiên có sổ sự cố)
# --------------------------------------------------------------------------- #
def detector_kpi(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.sql("SELECT * FROM mart_detector_kpi ORDER BY threshold")


def episodes(wh: MotorWarehouse, threshold: float) -> pd.DataFrame:
    """Đoạn sự cố đã ghi nhận ở một ngưỡng, kèm kết luận (Kịp / Trễ / Bỏ sót / Không rõ khởi phát)."""
    df = wh.sql(f"""
        SELECT ds.session_id, ds.session_date, ds.operating_mode, dm.motor_id, f.episode_no,
               f.first_label_s, f.first_alert_s, f.last_label_s, f.lag_first_alert_s,
               f.lag_last_label_s, f.onset_observed, f.detected, f.detected_within_deadline,
               f.fault_s, f.active_fault_s
        FROM fact_fault_episode f
        JOIN dim_session ds USING (session_key)
        JOIN dim_motor dm USING (motor_key)
        WHERE f.config_key = {_config_for(threshold)}
        ORDER BY ds.session_id, dm.motor_id, f.episode_no
    """)
    df["outcome"] = "Bỏ sót"
    df.loc[df.detected == 1, "outcome"] = "Trễ"
    df.loc[df.detected_within_deadline == 1, "outcome"] = "Kịp"
    df.loc[df.onset_observed == 0, "outcome"] = "Không rõ khởi phát"
    return df


def detector_by_motor(wh: MotorWarehouse, threshold: float) -> pd.DataFrame:
    return wh.sql(f"""
        WITH e AS (
            SELECT dm.motor_id, sum(f.normal_motor_hours) AS normal_motor_hours,
                   sum(f.false_alerts) AS false_alerts, sum(f.observed_onsets) AS observed_onsets
            FROM fact_detector_eval f JOIN dim_motor dm USING (motor_key)
            JOIN dim_session ds USING (session_key)
            WHERE f.config_key = {_config_for(threshold)} AND ds.label_status = 'Có nhãn'
            GROUP BY dm.motor_id
        ), p AS (
            SELECT dm.motor_id, sum(detected_within_deadline) AS detected_within_deadline
            FROM fact_fault_episode f JOIN dim_motor dm USING (motor_key)
            WHERE f.config_key = {_config_for(threshold)} GROUP BY dm.motor_id
        )
        SELECT e.*, coalesce(p.detected_within_deadline, 0) AS detected_within_deadline,
               coalesce(p.detected_within_deadline, 0) / nullif(e.observed_onsets, 0) AS recall_deadline,
               e.false_alerts / nullif(e.normal_motor_hours, 0) AS false_per_motor_hour
        FROM e LEFT JOIN p USING (motor_id) ORDER BY motor_id
    """)


# --------------------------------------------------------------------------- #
# Lịch sử, xu thế, sức khỏe
# --------------------------------------------------------------------------- #
def session_motor(wh: MotorWarehouse) -> pd.DataFrame:
    df = wh.sql("SELECT * FROM mart_session_motor ORDER BY session_id, motor_id")
    df["temp_mean"] = df.temp_valid_sum / df.n_temp_valid
    df["hours"] = df.seconds / 3600
    return df


def alert_history(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.sql("""
        SELECT ds.session_id, ds.session_date, ds.operating_mode, ds.label_status, dm.motor_id,
               e.event_no, e.start_s, e.end_s, e.duration_s, e.peak_level, e.peak_temp,
               e.peak_rise, e.is_false_alert
        FROM fact_alert_event e
        JOIN dim_session ds USING (session_key)
        JOIN dim_motor dm USING (motor_key)
        ORDER BY ds.session_id, e.start_s
    """)


def daily_motor(wh: MotorWarehouse) -> pd.DataFrame:
    """Theo ngày × động cơ: nhiệt trung bình/cao nhất, khoảng cách tới giới hạn, % thời gian báo động."""
    return wh.sql("""
        SELECT dd.full_date AS day, dm.motor_id, any_value(l.temp_limit) AS temp_limit,
               sum(f.temp_valid_sum) / nullif(sum(f.n_temp_valid), 0) AS temp_mean,
               max(f.temp_max) AS temp_max,
               max(f.temp_max) - any_value(l.temp_limit) AS headroom,
               sum(f.n_alarm) / sum(f.n_samples) AS alarm_share,
               sum(f.n_watch) / sum(f.n_samples) AS watch_share,
               count(*) / 3600.0 AS hours
        FROM fact_motor_second f
        JOIN dim_date dd USING (date_key)
        JOIN dim_motor dm USING (motor_key)
        JOIN dim_motor_limit l USING (motor_key)
        GROUP BY ALL ORDER BY day, motor_id
    """)


def session_frames(wh: MotorWarehouse) -> pd.DataFrame:
    """Khung hoạt ảnh: mỗi phiên (theo thời gian) × động cơ, nhiệt cao nhất so với giới hạn."""
    df = wh.sql("""
        SELECT ds.session_id, ds.session_date, ds.operating_mode, dm.motor_id,
               max(f.temp_max) AS temp_max, any_value(l.temp_limit) AS temp_limit,
               sum(f.temp_valid_sum) / nullif(sum(f.n_temp_valid), 0) AS temp_mean,
               max(f.level_max) AS level_max, sum(f.n_alarm) AS n_alarm
        FROM fact_motor_second f
        JOIN dim_session ds USING (session_key)
        JOIN dim_motor dm USING (motor_key)
        JOIN dim_motor_limit l USING (motor_key)
        GROUP BY ALL ORDER BY ds.session_id, dm.motor_id
    """)
    df["pct_of_limit"] = df.temp_max / df.temp_limit
    return df


def hourly_motor(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.sql("""
        SELECT CAST(substr(ds.session_id, 10, 2) AS INTEGER) AS hour, dm.motor_id,
               sum(f.temp_valid_sum) / nullif(sum(f.n_temp_valid), 0) AS temp_mean,
               sum(f.n_alarm + f.n_watch) / sum(f.n_samples) AS attention_share,
               count(*) / 3600.0 AS hours
        FROM fact_motor_second f
        JOIN dim_session ds USING (session_key)
        JOIN dim_motor dm USING (motor_key)
        GROUP BY ALL ORDER BY hour, motor_id
    """)


def mode_temperature(wh: MotorWarehouse) -> pd.DataFrame:
    """Nhiệt trung bình mỗi giây theo chế độ vận hành × động cơ (cho box plot)."""
    return wh.sql("""
        SELECT ds.operating_mode, dm.motor_id, f.temp_valid_sum / f.n_temp_valid AS temp,
               (f.temp_valid_sum / f.n_temp_valid) - l.temp_limit AS headroom
        FROM fact_motor_second f
        JOIN dim_session ds USING (session_key)
        JOIN dim_motor dm USING (motor_key)
        JOIN dim_motor_limit l USING (motor_key)
        WHERE f.n_temp_valid > 0
    """)


def forecast_quality(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.sql("""
        SELECT dm.motor_id, any_value(f.horizon_s) AS horizon_s, sum(f.n_forecast) AS n_forecast,
               sum(f.sum_abs_err) / nullif(sum(f.n_forecast), 0) AS mae,
               sum(f.sum_naive_abs_err) / nullif(sum(f.n_forecast), 0) AS mae_naive,
               sum(f.n_covered) / nullif(sum(f.n_forecast), 0) AS coverage
        FROM fact_forecast_eval f JOIN dim_motor dm USING (motor_key)
        GROUP BY ROLLUP (dm.motor_id) ORDER BY dm.motor_id NULLS LAST
    """)


def correlation(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.query("pearson_pairs")


def pair_trace(wh: MotorWarehouse, session_id: str, motor_id: int) -> pd.DataFrame:
    """Chuỗi một phiên × động cơ đã phân tích bằng engine (drill-through từ nhật ký)."""
    g = wh.con.execute("""
        SELECT elapsed_s, temperature, voltage, position, label FROM samples
        WHERE session_id = ? AND motor_id = ? ORDER BY time_s, sample_index
    """, [session_id, int(motor_id)]).df()
    tr = engine.analyze_motor(g.elapsed_s.to_numpy(), g.temperature.to_numpy(), int(motor_id))
    tr["label"] = g.label.to_numpy()
    tr["voltage"] = g.voltage.to_numpy()
    return tr


# --------------------------------------------------------------------------- #
# Chất lượng dữ liệu
# --------------------------------------------------------------------------- #
def quality_kpis(wh: MotorWarehouse) -> pd.Series:
    return wh.sql("""
        SELECT (SELECT count(*) FROM fact_sample) AS rows_total,
               (SELECT count(*) FROM samples WHERE any_value_issue) AS rows_flagged,
               (SELECT count(*) FROM fact_quality_event) AS violations,
               (SELECT count(*) FROM fact_coverage WHERE NOT has_samples) AS missing_pairs,
               (SELECT count(*) FROM fact_coverage) AS expected_pairs,
               (SELECT max(duplicate_keys) FROM dim_audit WHERE audit_key > 0) AS duplicate_keys
    """).iloc[0]


def quality_pareto(wh: MotorWarehouse) -> pd.DataFrame:
    df = wh.sql("""
        SELECT r.rule_name, r.rule_type, count(*) AS violations
        FROM fact_quality_event q JOIN dim_quality_rule r USING (rule_key)
        GROUP BY ALL ORDER BY violations DESC
    """)
    df["cum_share"] = df.violations.cumsum() / df.violations.sum()
    return df


def quality_heatmap(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.sql("""
        SELECT ds.session_id, dm.motor_id, count(q.rule_key) AS violations,
               any_value(c.has_samples) AS has_samples
        FROM fact_coverage c
        JOIN dim_session ds USING (session_key)
        JOIN dim_motor dm USING (motor_key)
        LEFT JOIN fact_quality_event q ON q.session_key = c.session_key AND q.motor_key = c.motor_key
        GROUP BY ALL ORDER BY ds.session_id, dm.motor_id
    """)


def missing_pairs(wh: MotorWarehouse) -> pd.DataFrame:
    return wh.sql("""
        SELECT ds.session_id, ds.description, dm.motor_id
        FROM fact_coverage c JOIN dim_session ds USING (session_key) JOIN dim_motor dm USING (motor_key)
        WHERE NOT c.has_samples ORDER BY ds.session_id, dm.motor_id
    """)


def worst_spike_pair(wh: MotorWarehouse) -> pd.Series:
    """Cặp phiên × động cơ có nhiều vi phạm nhiệt nhất (ví dụ trước/sau làm sạch)."""
    return wh.sql("""
        SELECT ds.session_id, dm.motor_id, count(*) AS n
        FROM fact_quality_event q JOIN dim_quality_rule r USING (rule_key)
        JOIN dim_session ds USING (session_key) JOIN dim_motor dm USING (motor_key)
        WHERE r.source_column = 'temperature'
        GROUP BY ALL ORDER BY n DESC, ds.session_id LIMIT 1
    """).iloc[0]


def before_after(wh: MotorWarehouse, session_id: str, motor_id: int) -> pd.DataFrame:
    """Nhiệt thô và nhiệt sau làm sạch (bỏ ngoài [0, 100], trung vị 1 s) của một cặp."""
    return wh.con.execute("""
        SELECT elapsed_s, temperature AS raw, temp_med5,
               CASE WHEN temperature BETWEEN 0 AND 100 AND NOT coalesce(temp_spike, false)
                    THEN temperature END AS cleaned,
               temp_out_of_range, temp_spike
        FROM samples WHERE session_id = ? AND motor_id = ? ORDER BY time_s, sample_index
    """, [session_id, int(motor_id)]).df()


# --------------------------------------------------------------------------- #
# Kho & pipeline
# --------------------------------------------------------------------------- #
TABLE_GROUPS = {
    "Staging": ["samples", "conditions", "condition_failures"],
    "Dimension": ["dim_session", "dim_motor", "dim_motor_limit", "dim_date", "dim_sample_profile",
                  "dim_detector_config", "dim_calibration_scenario", "dim_quality_rule", "dim_audit"],
    "Fact": ["fact_sample", "fact_coverage", "fact_quality_event", "fact_motor_second",
             "fact_alert_event", "fact_fault_episode", "fact_detector_eval", "fact_forecast_eval"],
    "Mart (view)": ["mart_session_motor", "mart_detector_kpi"],
}
TABLE_GRAIN = {
    "samples": "1 mẫu × động cơ × phiên (staging)", "conditions": "1 phiên (khai báo)",
    "condition_failures": "1 phiên × động cơ khai báo lỗi",
    "dim_session": "1 phiên", "dim_motor": "1 động cơ", "dim_motor_limit": "1 động cơ (outrigger)",
    "dim_date": "1 ngày", "dim_sample_profile": "1 tổ hợp cờ (junk)", "dim_detector_config": "1 cấu hình",
    "dim_calibration_scenario": "1 kịch bản", "dim_quality_rule": "1 luật", "dim_audit": "1 lần build",
    "fact_sample": "1 mẫu", "fact_coverage": "1 phiên × động cơ dự kiến (factless)",
    "fact_quality_event": "1 vi phạm × mẫu", "fact_motor_second": "1 giây × động cơ × phiên",
    "fact_alert_event": "1 lần báo động", "fact_fault_episode": "1 đoạn sự cố × cấu hình",
    "fact_detector_eval": "1 cấu hình × phiên × động cơ", "fact_forecast_eval": "1 phiên × động cơ",
    "mart_session_motor": "1 phiên × động cơ", "mart_detector_kpi": "1 cấu hình",
}


def table_counts(wh: MotorWarehouse) -> pd.DataFrame:
    rows = []
    for group, names in TABLE_GROUPS.items():
        for name in names:
            n = int(wh.con.execute(f"SELECT count(*) FROM {name}").fetchall()[0][0])
            # Dimension có dòng −1 "Không xác định" (Kimball tr. 42): tách riêng để thấy số thật.
            unknown = 0
            if name.startswith("dim_") and name != "dim_motor_limit":
                key = {"dim_session": "session_key", "dim_motor": "motor_key", "dim_date": "date_key",
                       "dim_sample_profile": "profile_key", "dim_detector_config": "config_key",
                       "dim_calibration_scenario": "scenario_key", "dim_quality_rule": "rule_key",
                       "dim_audit": "audit_key"}[name]
                unknown = int(wh.con.execute(f"SELECT count(*) FROM {name} WHERE {key} < 0").fetchall()[0][0])
            rows.append(dict(group=group, table=name, grain=TABLE_GRAIN.get(name, ""), rows=n,
                             unknown_rows=unknown))
    return pd.DataFrame(rows)


def raw_file_count(wh: MotorWarehouse) -> int:
    return int(wh.sql("SELECT count(*) AS n FROM (SELECT DISTINCT split, session_id, motor_id FROM samples)").n.iloc[0])
