-- =====================================================================
-- 04_alert_facts.sql — Fact cảnh báo sớm và các view mart cho dashboard v3.
-- Xem docs/dashboard_v3_canh_bao_som.md mục 3.
--
-- Chạy sau 03_facts.sql. Nguồn Python (src/ingestion/alert_facts.py) được register:
--   alert_trace_src, alert_event_src, fault_episode_src, forecast_eval_src, motor_limit_src
-- Không chia train/test: cột split chỉ để nối đúng dim_session.
-- Mọi khóa ngoại qua coalesce(..., -1) (tr. 42). config_key = cấu hình gốc.
-- =====================================================================

-- name: fact_motor_second
-- Aggregate fact (tr. 45). Grain: 1 giây × động cơ × phiên. Chỉ lưu thành phần cộng
-- được (tổng, đếm) và min/max; trung bình tính ở tầng BI = temp_valid_sum / n_temp_valid.
CREATE OR REPLACE TABLE fact_motor_second AS
WITH j AS (
    SELECT s.split, s.session_id, s.motor_id, s.label, s.voltage, s.any_value_issue,
           CAST(floor(s.elapsed_s) AS INTEGER) AS second_of_session,
           CASE WHEN s.temperature BETWEEN 0 AND 100 THEN s.temperature END AS temp_valid,
           a.rise, a.level
    FROM samples s
    JOIN alert_trace_src a USING (split, session_id, motor_id, sample_index)
)
SELECT
    coalesce(ds.session_key, -1)                         AS session_key,
    coalesce(dm.motor_key, -1)                           AS motor_key,
    coalesce(dd.date_key, -1)                            AS date_key,
    (SELECT max(audit_key) FROM dim_audit)               AS audit_key,
    j.second_of_session,
    count(*)                                             AS n_samples,
    count(j.temp_valid)                                  AS n_temp_valid,
    sum(j.temp_valid)                                    AS temp_valid_sum,
    min(j.temp_valid)                                    AS temp_min,
    max(j.temp_valid)                                    AS temp_max,
    sum(j.voltage)                                       AS voltage_sum,
    max(j.rise)                                          AS rise_max,
    max(j.level)                                         AS level_max,
    count(*) FILTER (WHERE j.level IN (2, 3))            AS n_alarm,
    count(*) FILTER (WHERE j.level = 1)                  AS n_watch,
    count(*) FILTER (WHERE j.any_value_issue)            AS n_issue,
    count(j.label)                                       AS n_labeled,
    count(*) FILTER (WHERE j.label = 1)                  AS n_fault
FROM j
LEFT JOIN dim_session ds ON ds.split = j.split AND ds.session_id = j.session_id AND ds.session_key > 0
LEFT JOIN dim_motor dm   ON dm.motor_id = j.motor_id AND dm.motor_key > 0
LEFT JOIN dim_date dd    ON dd.full_date = ds.session_date AND dd.date_key > 0
GROUP BY ALL
ORDER BY session_key, motor_key, second_of_session;

-- name: fact_alert_event
-- Transaction fact. Grain: 1 lần báo động (mức Cảnh báo/Nguy hiểm liên tục) × phiên × động cơ.
-- is_false_alert: 1/0 cộng được; NULL khi phiên chưa có sổ sự cố.
CREATE OR REPLACE TABLE fact_alert_event AS
SELECT
    coalesce(ds.session_key, -1)                         AS session_key,
    coalesce(dm.motor_key, -1)                           AS motor_key,
    coalesce(dd.date_key, -1)                            AS date_key,
    coalesce((SELECT max(config_key) FROM dim_detector_config WHERE is_base_config), -1) AS config_key,
    (SELECT max(audit_key) FROM dim_audit)               AS audit_key,
    CAST(e.event_no AS INTEGER)                          AS event_no,
    e.start_s, e.end_s, e.duration_s,
    CAST(e.peak_level AS TINYINT)                        AS peak_level,
    e.peak_temp, e.peak_rise,
    CAST(e.is_false_alert AS TINYINT)                    AS is_false_alert,
    1                                                    AS alert_count
FROM alert_event_src e
LEFT JOIN dim_session ds ON ds.split = e.split AND ds.session_id = e.session_id AND ds.session_key > 0
LEFT JOIN dim_motor dm   ON dm.motor_id = e.motor_id AND dm.motor_key > 0
LEFT JOIN dim_date dd    ON dd.full_date = ds.session_date AND dd.date_key > 0
ORDER BY session_key, motor_key, event_no;

-- name: fact_fault_episode
-- Grain: 1 đoạn sự cố đã ghi nhận (nhãn 1 liên tục) × cấu hình (mọi ngưỡng ở lookback gốc). Mốc và lag kiểu
-- accumulating snapshot (tr. 44, 59). Đoạn không thấy khởi phát → lag NULL.
CREATE OR REPLACE TABLE fact_fault_episode AS
SELECT
    coalesce(ds.session_key, -1)                         AS session_key,
    coalesce(dm.motor_key, -1)                           AS motor_key,
    coalesce(dd.date_key, -1)                            AS date_key,
    coalesce(dc.config_key, -1)                          AS config_key,
    (SELECT max(audit_key) FROM dim_audit)               AS audit_key,
    CAST(f.episode AS INTEGER)                           AS episode_no,
    f.first_label_1_s                                    AS first_label_s,
    f.first_alert_in_episode_s                           AS first_alert_s,
    f.first_active_in_episode_s                          AS first_active_s,
    f.last_label_1_s                                     AS last_label_s,
    CASE WHEN f.onset_observed THEN f.delay_s END        AS lag_first_alert_s,
    CASE WHEN f.onset_observed THEN f.first_active_in_episode_s - f.first_label_1_s END AS lag_first_active_s,
    f.last_label_1_s - f.first_label_1_s                 AS lag_last_label_s,
    CAST(f.onset_observed AS TINYINT)                    AS onset_observed,
    CAST(coalesce(f.onset_observed AND NOT isnan(f.delay_s), false) AS TINYINT) AS detected,
    CAST(coalesce(f.onset_observed AND f.delay_s BETWEEN 0 AND
         (SELECT max(deadline_s) FROM dim_detector_config WHERE is_base_config), false) AS TINYINT) AS detected_within_deadline,
    CAST(coalesce(NOT isnan(f.first_active_in_episode_s), false) AS TINYINT) AS has_active,
    f.fault_s, f.active_fault_s
FROM fault_episode_src f
LEFT JOIN dim_session ds ON ds.split = f.split AND ds.session_id = f.session_id AND ds.session_key > 0
LEFT JOIN dim_motor dm   ON dm.motor_id = f.motor_id AND dm.motor_key > 0
LEFT JOIN dim_date dd    ON dd.full_date = ds.session_date AND dd.date_key > 0
LEFT JOIN dim_detector_config dc
       ON dc.threshold = f.threshold AND dc.config_key > 0
      AND dc.lookback_s = (SELECT max(lookback_s) FROM dim_detector_config WHERE is_base_config)
ORDER BY config_key, session_key, motor_key, episode_no;

-- name: fact_detector_eval
-- Grain: 1 cấu hình (ngưỡng, lookback gốc) × phiên × động cơ. Chỉ số đếm cộng được; tỷ lệ
-- (bắt kịp, báo giả/giờ) tính bằng SUM/SUM ở tầng BI (tr. 42). Phiên chưa có nhãn chỉ có
-- motor_hours, alerts, watch_s, alarm_s; các cột đối chiếu nhãn để NULL.
CREATE OR REPLACE TABLE fact_detector_eval AS
SELECT
    coalesce(ds.session_key, -1)                         AS session_key,
    coalesce(dm.motor_key, -1)                           AS motor_key,
    coalesce(dc.config_key, -1)                          AS config_key,
    (SELECT max(audit_key) FROM dim_audit)               AS audit_key,
    e.motor_hours, e.normal_motor_hours, e.watch_s, e.alarm_s,
    CAST(e.alerts AS INTEGER) AS alerts, CAST(e.false_alerts AS INTEGER) AS false_alerts,
    CAST(e.fault_episodes AS INTEGER) AS fault_episodes, CAST(e.observed_onsets AS INTEGER) AS observed_onsets,
    CAST(e.detected_observed AS INTEGER) AS detected_observed,
    e.fault_s, e.active_fault_s, e.active_normal_s
FROM detector_eval_src e
LEFT JOIN dim_session ds ON ds.split = e.split AND ds.session_id = e.session_id AND ds.session_key > 0
LEFT JOIN dim_motor dm   ON dm.motor_id = e.motor_id AND dm.motor_key > 0
LEFT JOIN dim_detector_config dc
       ON dc.threshold = e.threshold AND dc.config_key > 0
      AND dc.lookback_s = (SELECT max(lookback_s) FROM dim_detector_config WHERE is_base_config)
ORDER BY config_key, session_key, motor_key;

-- name: fact_forecast_eval
-- Grain: 1 phiên × động cơ. Tổng sai số tuyệt đối của dự báo rolling-origin (cộng được):
-- MAE = sum_abs_err / n_forecast; độ phủ dải tin cậy = n_covered / n_forecast.
CREATE OR REPLACE TABLE fact_forecast_eval AS
SELECT
    coalesce(ds.session_key, -1)                         AS session_key,
    coalesce(dm.motor_key, -1)                           AS motor_key,
    (SELECT max(audit_key) FROM dim_audit)               AS audit_key,
    CAST(f.horizon_s AS INTEGER)                         AS horizon_s,
    CAST(f.n_forecast AS INTEGER)                        AS n_forecast,
    f.sum_abs_err, f.sum_naive_abs_err,
    CAST(f.n_covered AS INTEGER)                         AS n_covered
FROM forecast_eval_src f
LEFT JOIN dim_session ds ON ds.split = f.split AND ds.session_id = f.session_id AND ds.session_key > 0
LEFT JOIN dim_motor dm   ON dm.motor_id = f.motor_id AND dm.motor_key > 0;

-- name: dim_motor_limit
-- Outrigger của dim_motor (tr. 106): giới hạn nhiệt cấu hình, đọc từ config/detector.toml.
CREATE OR REPLACE TABLE dim_motor_limit AS
SELECT dm.motor_key, l.temp_limit
FROM motor_limit_src l JOIN dim_motor dm ON dm.motor_id = l.motor_id AND dm.motor_key > 0;

-- name: mart_detector_kpi
-- KPI theo cấu hình trên mọi phiên có sổ sự cố (không chia tập). Một định nghĩa cho trang
-- Hiệu quả cảnh báo; median độ trễ lấy từ fact_fault_episode (không cộng được → không lưu).
CREATE OR REPLACE VIEW mart_detector_kpi AS
WITH e AS (
    SELECT config_key, sum(motor_hours) AS motor_hours, sum(normal_motor_hours) AS normal_motor_hours,
           sum(alerts) AS alerts, sum(false_alerts) AS false_alerts,
           sum(observed_onsets) AS observed_onsets, sum(fault_episodes) AS fault_episodes,
           sum(watch_s) AS watch_s, sum(alarm_s) AS alarm_s
    FROM fact_detector_eval f JOIN dim_session ds USING (session_key)
    WHERE ds.label_status = 'Có nhãn'
    GROUP BY config_key
), p AS (
    SELECT config_key, sum(detected_within_deadline) AS detected_within_deadline,
           sum(detected) AS detected, median(lag_first_alert_s) AS median_lag_s,
           quantile_cont(lag_first_alert_s, 0.9) AS p90_lag_s
    FROM fact_fault_episode GROUP BY config_key
)
SELECT dc.config_key, dc.threshold, dc.lookback_s, dc.deadline_s, dc.is_base_config,
       e.* EXCLUDE (config_key), p.* EXCLUDE (config_key),
       p.detected_within_deadline / nullif(e.observed_onsets, 0) AS recall_deadline,
       e.false_alerts / nullif(e.normal_motor_hours, 0)          AS false_per_motor_hour,
       e.watch_s / nullif(e.motor_hours * 3600, 0)               AS watch_share
FROM e JOIN dim_detector_config dc USING (config_key)
LEFT JOIN p USING (config_key)
ORDER BY dc.threshold;

-- name: mart_session_motor
-- Mart cho dashboard: 1 dòng phiên × động cơ. Tỷ lệ không lưu, tính bằng SUM/SUM ở BI.
CREATE OR REPLACE VIEW mart_session_motor AS
WITH sec AS (
    SELECT session_key, motor_key,
           sum(n_samples) AS n_samples, sum(n_temp_valid) AS n_temp_valid,
           sum(temp_valid_sum) AS temp_valid_sum, max(temp_max) AS temp_max,
           sum(n_alarm) AS n_alarm, sum(n_watch) AS n_watch, sum(n_issue) AS n_issue,
           sum(n_labeled) AS n_labeled, sum(n_fault) AS n_fault,
           count(*) AS seconds
    FROM fact_motor_second GROUP BY ALL
), ev AS (
    SELECT session_key, motor_key, sum(alert_count) AS alerts, sum(is_false_alert) AS false_alerts,
           count(*) FILTER (WHERE peak_level = 3) AS critical_alerts
    FROM fact_alert_event GROUP BY ALL
), ep AS (
    SELECT session_key, motor_key, count(*) AS fault_episodes, sum(onset_observed) AS observed_onsets,
           sum(detected_within_deadline) AS detected_within_deadline, sum(fault_s) AS fault_s
    FROM fact_fault_episode
    WHERE config_key = (SELECT max(config_key) FROM dim_detector_config WHERE is_base_config)
    GROUP BY ALL
)
SELECT ds.session_id, ds.session_date, ds.operating_mode, ds.description, ds.label_status,
       CAST(substr(ds.session_id, 10, 2) AS INTEGER) AS hour_of_day,
       dm.motor_id, dm.motor_label, ml.temp_limit,
       sec.*  EXCLUDE (session_key, motor_key),
       coalesce(ev.alerts, 0) AS alerts, coalesce(ev.false_alerts, 0) AS false_alerts,
       coalesce(ev.critical_alerts, 0) AS critical_alerts,
       coalesce(ep.fault_episodes, 0) AS fault_episodes, coalesce(ep.observed_onsets, 0) AS observed_onsets,
       coalesce(ep.detected_within_deadline, 0) AS detected_within_deadline, coalesce(ep.fault_s, 0) AS fault_s
FROM sec
JOIN dim_session ds ON ds.session_key = sec.session_key
JOIN dim_motor dm   ON dm.motor_key = sec.motor_key
LEFT JOIN dim_motor_limit ml ON ml.motor_key = sec.motor_key
LEFT JOIN ev ON ev.session_key = sec.session_key AND ev.motor_key = sec.motor_key
LEFT JOIN ep ON ep.session_key = sec.session_key AND ep.motor_key = sec.motor_key;
