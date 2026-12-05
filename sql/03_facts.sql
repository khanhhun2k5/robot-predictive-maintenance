-- =====================================================================
-- 03_facts.sql — Fact table cấp mẫu theo mô hình chiều Kimball.
-- Xem docs/ke_hoach_dashboard_v2.md mục 2.3.
--
-- Chạy sau 02_dimensions.sql (cần samples, samples_enriched, condition_failures
-- và các bảng dim_*). Không có tham số, không có bảng nguồn từ Python.
--
-- Quy ước: mọi khóa ngoại đi qua coalesce(..., -1) → không bao giờ NULL (tr. 42).
-- audit_key lấy max(audit_key) của dim_audit (lần build hiện tại), không viết cứng.
-- =====================================================================

-- name: fact_sample
-- Transaction fact (tr. 43). Grain: 1 mẫu của 1 động cơ trong 1 phiên.
-- sample_index là degenerate dimension (tr. 47).
-- temperature, voltage, position là số đo trạng thái: không cộng dồn theo thời
-- gian, chỉ dùng AVG/MIN/MAX hoặc giá trị cuối kỳ.
-- abs_dpos lấy từ view samples_enriched để chỉ có một định nghĩa.
CREATE OR REPLACE TABLE fact_sample AS
SELECT
    coalesce(ds.session_key, -1)                          AS session_key,
    coalesce(dm.motor_key, -1)                            AS motor_key,
    coalesce(dd.date_key, -1)                             AS date_key,
    coalesce(p.profile_key, -1)                           AS profile_key,
    (SELECT max(audit_key) FROM dim_audit)                AS audit_key,
    s.sample_index,
    s.time_s, s.elapsed_s, s.dt_s,
    s.temperature, s.voltage, s.position,
    s.abs_dpos
FROM samples_enriched s
LEFT JOIN dim_session ds
       ON ds.split = s.split AND ds.session_id = s.session_id AND ds.session_key > 0
LEFT JOIN dim_motor dm
       ON dm.motor_id = s.motor_id AND dm.motor_key > 0
LEFT JOIN dim_date dd
       ON dd.full_date = ds.session_date AND dd.date_key > 0
LEFT JOIN dim_sample_profile p
       ON p.profile_key > 0
      AND p.label             IS NOT DISTINCT FROM s.label
      AND p.pos_out_of_range  IS NOT DISTINCT FROM s.pos_out_of_range
      AND p.temp_out_of_range IS NOT DISTINCT FROM s.temp_out_of_range
      AND p.volt_out_of_range IS NOT DISTINCT FROM s.volt_out_of_range
      AND p.pos_spike         IS NOT DISTINCT FROM s.pos_spike
      AND p.temp_spike        IS NOT DISTINCT FROM s.temp_spike
      AND p.volt_spike        IS NOT DISTINCT FROM s.volt_spike
      AND p.is_gap            IS NOT DISTINCT FROM s.is_gap
ORDER BY session_key, motor_key, s.sample_index;

-- name: fact_coverage
-- Factless coverage fact (tr. 44). Grain: 1 phiên × 1 động cơ dự kiến.
-- dim_session gồm cả phiên chỉ có trong Test conditions.xlsx, nên trả lời được
-- "cặp nào thiếu dữ liệu". has_samples = có ít nhất 1 mẫu (CSV chỉ có header → false).
CREATE OR REPLACE TABLE fact_coverage AS
WITH observed AS (
    SELECT DISTINCT session_key, motor_key FROM fact_sample
)
SELECT
    ds.session_key,
    dm.motor_key,
    coalesce(dd.date_key, -1)                             AS date_key,
    (SELECT max(audit_key) FROM dim_audit)                AS audit_key,
    o.session_key IS NOT NULL                             AS has_samples,
    coalesce(cf.declared_failure, 0)                      AS declared_failure
FROM dim_session ds
CROSS JOIN dim_motor dm
LEFT JOIN dim_date dd
       ON dd.full_date = ds.session_date AND dd.date_key > 0
LEFT JOIN observed o
       ON o.session_key = ds.session_key AND o.motor_key = dm.motor_key
LEFT JOIN condition_failures cf
       ON cf.split = ds.split AND cf.session_id = ds.session_id AND cf.motor_id = dm.motor_id
WHERE ds.session_key > 0 AND dm.motor_key > 0
ORDER BY ds.session_key, dm.motor_key;

-- name: fact_quality_event
-- Error event schema (tr. 68, 458). Grain: 1 vi phạm luật × 1 mẫu.
-- Chỉ luật áp lên từng mẫu (7 cột cờ trong samples, cùng tên với
-- dim_quality_rule.rule_code). Luật khóa trùng là số đếm toàn bảng → dim_audit.
--   observed_value: giá trị bị kiểm (với luật gap là dt_s).
--   deviation: phần vượt ra ngoài ngưỡng, luôn > 0
--     range → khoảng cách tới biên gần nhất; spike → |v − median5| − ngưỡng gai;
--     gap → dt_s − ngưỡng khoảng hở.
-- Cờ và median5 đọc thẳng từ samples (cùng giá trị đã bật cờ ở 01); khóa
-- lấy từ fact_sample qua khóa tự nhiên để chỉ có một cách gán khóa.
CREATE OR REPLACE TABLE fact_quality_event AS
WITH s AS (
    SELECT f.session_key, f.motor_key, f.date_key, f.audit_key, f.sample_index,
           x.position, x.temperature, x.voltage, x.dt_s,
           x.pos_med5, x.temp_med5, x.volt_med5,
           x.pos_out_of_range, x.temp_out_of_range, x.volt_out_of_range,
           x.pos_spike, x.temp_spike, x.volt_spike, x.is_gap
    FROM samples x
    JOIN dim_session ds ON ds.split = x.split AND ds.session_id = x.session_id
    JOIN fact_sample f
      ON f.session_key = ds.session_key AND f.motor_key = x.motor_id
     AND f.sample_index = x.sample_index
    WHERE coalesce(x.any_value_issue, false) OR x.is_gap
), events AS (
    SELECT *, 'pos_out_of_range'  AS rule_code, position    AS observed_value, NULL::DOUBLE AS med5 FROM s WHERE pos_out_of_range
    UNION ALL
    SELECT *, 'temp_out_of_range', temperature, NULL FROM s WHERE temp_out_of_range
    UNION ALL
    SELECT *, 'volt_out_of_range', voltage,     NULL FROM s WHERE volt_out_of_range
    UNION ALL
    SELECT *, 'pos_spike',         position,    pos_med5  FROM s WHERE pos_spike
    UNION ALL
    SELECT *, 'temp_spike',        temperature, temp_med5 FROM s WHERE temp_spike
    UNION ALL
    SELECT *, 'volt_spike',        voltage,     volt_med5 FROM s WHERE volt_spike
    UNION ALL
    SELECT *, 'is_gap',            dt_s,        NULL FROM s WHERE is_gap
)
SELECT
    e.session_key, e.motor_key, e.date_key,
    coalesce(q.rule_key, -1)                              AS rule_key,
    e.audit_key,
    e.sample_index,
    CAST(e.observed_value AS DOUBLE)                      AS observed_value,
    CAST(CASE q.rule_type
        WHEN 'range' THEN greatest(q.bound_low - e.observed_value, e.observed_value - q.bound_high)
        WHEN 'spike' THEN abs(e.observed_value - e.med5) - q.bound_high
        WHEN 'gap'   THEN e.observed_value - q.bound_high
    END AS DOUBLE)                                        AS deviation
FROM events e
LEFT JOIN dim_quality_rule q ON q.rule_code = e.rule_code AND q.rule_key > 0
ORDER BY e.session_key, e.motor_key, e.sample_index, rule_key;
