-- =====================================================================
-- 02_dimensions.sql — Các bảng dimension theo mô hình chiều Kimball.
-- Xem docs/ke_hoach_dashboard_v2.md mục 2.2.
--
-- Chạy sau 01_build_tables.sql (cần bảng samples, conditions).
-- Tham số: ${heavy_session}.
-- Bảng nguồn do Python đăng ký: detector_src (lưới cấu hình từ
-- config/detector.toml), scenario_src (kịch bản hiệu chỉnh), audit_src (lần build).
--
-- Quy ước:
--   * Khóa surrogate kiểu INTEGER sinh bằng row_number theo thứ tự cố định: chỉ ổn định
--     khi dữ liệu nguồn không đổi. Kho luôn dựng lại toàn bộ nên fact và dim luôn khớp,
--     nhưng KHÔNG lưu khóa ra ngoài DB (URL, cache, CSV); dùng khóa tự nhiên thay thế.
--   * Mỗi dimension có dòng khóa -1 = "Không xác định" để fact không bao giờ
--     mang khóa ngoại NULL (Kimball tr. 42).
--   * Cờ được ghi thành chữ để hiển thị trực tiếp (tr. 48).
-- =====================================================================

-- name: dim_session
-- 1 dòng = 1 phiên. Khóa tự nhiên (split, session_id) giữ làm thuộc tính.
CREATE OR REPLACE TABLE dim_session AS
WITH sampled AS (
    SELECT split, session_id, bool_or(label IS NOT NULL) AS has_label
    FROM samples
    GROUP BY split, session_id
), observed AS (
    -- Hợp với conditions: phiên khai báo mà thiếu toàn bộ CSV vẫn có khóa,
    -- để fact_coverage ghi được 6 dòng has_samples = false (has_label = NULL).
    SELECT split, session_id, s.has_label
    FROM sampled s FULL OUTER JOIN (SELECT DISTINCT split, session_id FROM conditions) c
         USING (split, session_id)
), failures AS (
    SELECT split, session_id,
           CAST(sum(declared_failure) AS TINYINT) AS motors_declared_failed
    FROM condition_failures
    GROUP BY split, session_id
)
SELECT
    CAST(row_number() OVER (ORDER BY o.split DESC, o.session_id) AS INTEGER) AS session_key,
    o.split,
    o.session_id,
    coalesce(c.description, 'Không xác định')      AS description,
    coalesce(c.operating_mode, 'Không xác định')   AS operating_mode,
    coalesce(c.session_date,
             strptime(substr(o.session_id, 1, 8), '%Y%m%d')::DATE) AS session_date,
    CASE WHEN o.has_label IS NULL THEN 'Không có mẫu'
         WHEN o.has_label THEN 'Có nhãn' ELSE 'Chưa có nhãn' END AS label_status,
    o.session_id = '${heavy_session}'              AS is_heavy_session,
    coalesce(f.motors_declared_failed, 0)          AS motors_declared_failed
FROM observed o
LEFT JOIN conditions c USING (split, session_id)
LEFT JOIN failures   f USING (split, session_id)
UNION ALL
SELECT -1, 'Không xác định', 'Không xác định', 'Không xác định', 'Không xác định',
       NULL, 'Không xác định', false, 0;

-- name: dim_motor
-- 1 dòng = 1 động cơ. SCD Type 0: không bao giờ đổi, nên motor_key = motor_id.
CREATE OR REPLACE TABLE dim_motor AS
SELECT
    CAST(m AS INTEGER)                AS motor_key,
    CAST(m AS TINYINT)                AS motor_id,
    'Động cơ ' || m                   AS motor_label,
    'Chưa xác định'                   AS joint_name   -- vị trí khớp chưa có trong nguồn
FROM range(1, 7) t(m)
UNION ALL
SELECT -1, NULL, 'Không xác định', 'Không xác định';

-- name: dim_date
-- 1 dòng = 1 ngày, phủ liên tục từ ngày phiên sớm nhất đến muộn nhất.
-- date_key dạng YYYYMMDD (khóa thông minh cho ngày là ngoại lệ Kimball chấp nhận, tr. 48).
CREATE OR REPLACE TABLE dim_date AS
WITH bounds AS (
    SELECT min(session_date) AS lo, max(session_date) AS hi
    FROM dim_session WHERE session_key > 0
)
SELECT
    CAST(strftime(d, '%Y%m%d') AS INTEGER)       AS date_key,
    CAST(d AS DATE)                               AS full_date,
    CAST(isodow(d) AS TINYINT)                    AS iso_day_of_week,
    ['Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy', 'Chủ Nhật'][isodow(d)] AS day_name,
    CAST(weekofyear(d) AS TINYINT)                AS iso_week,
    CAST(month(d) AS TINYINT)                     AS month,
    'Tháng ' || month(d)                          AS month_name,
    CAST(year(d) AS SMALLINT)                     AS year,
    isodow(d) >= 6                                AS is_weekend
FROM bounds, range(bounds.lo, bounds.hi + INTERVAL 1 DAY, INTERVAL 1 DAY) t(d)
UNION ALL
SELECT -1, NULL, NULL, 'Không xác định', NULL, NULL, 'Không xác định', NULL, false;

-- name: dim_sample_profile
-- Junk dimension (tr. 49): nhãn + 7 cờ chất lượng, chỉ những tổ hợp có trong dữ liệu.
CREATE OR REPLACE TABLE dim_sample_profile AS
WITH combos AS (
    SELECT DISTINCT label, pos_out_of_range, temp_out_of_range, volt_out_of_range,
                    pos_spike, temp_spike, volt_spike, is_gap, any_value_issue
    FROM samples
)
SELECT
    CAST(row_number() OVER (ORDER BY label NULLS LAST, pos_out_of_range, temp_out_of_range,
                            volt_out_of_range, pos_spike, temp_spike, volt_spike, is_gap)
         AS INTEGER)                                         AS profile_key,
    label,
    CASE label WHEN 0 THEN 'Bình thường' WHEN 1 THEN 'Lỗi' ELSE 'Chưa có nhãn' END AS label_state,
    pos_out_of_range, temp_out_of_range, volt_out_of_range,
    pos_spike, temp_spike, volt_spike, is_gap, any_value_issue,
    CASE WHEN any_value_issue IS NULL     THEN 'Thiếu giá trị'
         WHEN any_value_issue OR is_gap   THEN 'Có vấn đề'
         ELSE 'Sạch' END                                     AS quality_state
FROM combos
UNION ALL
SELECT -1, NULL, 'Không xác định', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 'Không xác định';

-- name: dim_detector_config
-- 1 dòng = 1 cấu hình (ngưỡng × lookback) lấy từ config/detector.toml.
-- Không có cờ "ngưỡng được chọn": ngưỡng chọn đổi theo từng phiên (LOSO).
CREATE OR REPLACE TABLE dim_detector_config AS
SELECT
    CAST(row_number() OVER (ORDER BY lookback_s, threshold) AS INTEGER) AS config_key,
    CAST(threshold  AS DOUBLE) AS threshold,
    CAST(lookback_s AS DOUBLE) AS lookback_s,
    CAST(smooth_s   AS DOUBLE) AS smooth_s,
    CAST(hold_s     AS DOUBLE) AS hold_s,
    CAST(max_gap_s  AS DOUBLE) AS max_gap_s,
    CAST(deadline_s AS DOUBLE) AS deadline_s,
    CAST(is_base_config AS BOOLEAN) AS is_base_config,
    'Ngưỡng ' || printf('%g', threshold) || ' · cửa sổ ' || printf('%g', lookback_s) || ' s'
                                AS config_label
FROM detector_src
UNION ALL
SELECT -1, NULL, NULL, NULL, NULL, NULL, NULL, false, 'Không xác định';

-- name: dim_calibration_scenario
-- Kịch bản hiệu chỉnh ngưỡng LOSO. Khác với tập đánh giá (lọc theo
-- dim_session.is_heavy_session).
-- Khóa cố định theo mã (SCENARIO_KEYS trong detector_config.py).
CREATE OR REPLACE TABLE dim_calibration_scenario AS
SELECT CAST(scenario_key AS INTEGER) AS scenario_key, scenario_code, scenario_label,
       CAST(heavy_in_calibration AS BOOLEAN) AS heavy_in_calibration
FROM scenario_src
UNION ALL
SELECT -1, 'unknown', 'Không xác định', NULL;

-- name: dim_quality_rule
-- 1 dòng = 1 luật chất lượng áp lên từng mẫu. rule_code trùng tên cột cờ
-- trong samples để bước dựng fact_quality_event unpivot trực tiếp.
-- Ngưỡng lấy từ 00_settings.sql.
CREATE OR REPLACE TABLE dim_quality_rule AS
SELECT * FROM (VALUES
    (1, 'pos_out_of_range',  'Vị trí ngoài khoảng',   'position',    'range',
        CAST(getvariable('pos_min')  AS DOUBLE), CAST(getvariable('pos_max')  AS DOUBLE)),
    (2, 'temp_out_of_range', 'Nhiệt độ ngoài khoảng', 'temperature', 'range',
        CAST(getvariable('temp_min') AS DOUBLE), CAST(getvariable('temp_max') AS DOUBLE)),
    (3, 'volt_out_of_range', 'Điện áp ngoài khoảng',  'voltage',     'range',
        CAST(getvariable('volt_min') AS DOUBLE), CAST(getvariable('volt_max') AS DOUBLE)),
    (4, 'pos_spike',         'Gai vị trí',            'position',    'spike',
        NULL, CAST(getvariable('spike_pos')  AS DOUBLE)),
    (5, 'temp_spike',        'Gai nhiệt độ',          'temperature', 'spike',
        NULL, CAST(getvariable('spike_temp') AS DOUBLE)),
    (6, 'volt_spike',        'Gai điện áp',           'voltage',     'spike',
        NULL, CAST(getvariable('spike_volt') AS DOUBLE)),
    (7, 'is_gap',            'Khoảng hở lấy mẫu',     'time',        'gap',
        NULL, CAST(getvariable('gap_factor') * getvariable('nominal_dt') AS DOUBLE)),
    (-1, 'unknown',          'Không xác định',        NULL,          NULL, NULL, NULL)
) t(rule_key, rule_code, rule_name, source_column, rule_type, bound_low, bound_high);

-- name: dim_audit
-- 1 dòng = 1 lần build (tr. 66, 460). Kèm kiểm tra cấp bảng mà fact không chứa
-- được, như số khóa mẫu bị trùng.
CREATE OR REPLACE TABLE dim_audit AS
SELECT
    -- audit_key = 1: kho dựng lại toàn bộ mỗi lần build; 03_facts.sql đọc khóa
    -- từ bảng này (max(audit_key)) nên đổi sang dạng nối thêm vẫn không lệch.
    1                                   AS audit_key,
    a.built_at,
    a.git_commit,
    a.sql_hash,
    a.raw_mtime,
    (SELECT count(*) FROM samples)                       AS rows_loaded,
    (SELECT count(*) FROM samples
     WHERE coalesce(any_value_issue, true) OR is_gap)    AS rows_flagged,
    (SELECT count(*) - count(DISTINCT (split, session_id, motor_id, sample_index))
     FROM samples)                                       AS duplicate_keys
FROM audit_src a
UNION ALL
SELECT -1, NULL, 'Không xác định', 'Không xác định', NULL, 0, 0, 0;
