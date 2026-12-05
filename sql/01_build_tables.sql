-- =====================================================================
-- 01_build_tables.sql — Đọc 186 CSV MỘT lần, chuẩn hóa và lưu thành bảng.
-- Chạy tuần tự từ trên xuống (warehouse.build_warehouse làm việc này).
-- Kết quả lưu ở data/processed/motors.duckdb → các truy vấn sau không phải
-- đọc lại CSV nên nhanh hơn nhiều.
--
-- Tham số thay thế: ${raw_dir}, ${processed_dir} (đường dẫn dùng dấu '/').
-- Bảng nguồn conditions_src do Python đăng ký từ 2 file Test conditions.xlsx.
-- =====================================================================

-- name: raw_samples
-- View đọc thẳng CSV; split / session_id / motor_id lấy từ đường dẫn tệp.
CREATE OR REPLACE VIEW raw_samples AS
SELECT
    regexp_extract(filename, '(train|test)[/\\][0-9]{8}_[0-9]{6}[/\\]', 1)      AS split,
    regexp_extract(filename, '([0-9]{8}_[0-9]{6})[/\\]data_motor_', 1)          AS session_id,
    CAST(regexp_extract(filename, 'data_motor_([0-9]+)\.csv', 1) AS TINYINT)    AS motor_id,
    time, position, temperature, voltage, label
FROM read_csv(
    '${raw_dir}/*/*/data_motor_*.csv',
    header   = true,
    filename = true,
    columns  = {'time': 'DOUBLE', 'position': 'INTEGER', 'temperature': 'INTEGER',
                'voltage': 'INTEGER', 'label': 'TINYINT'}
);

-- name: samples
-- Bảng chính: 1 dòng = 1 mẫu của 1 động cơ trong 1 phiên.
-- Khóa: (split, session_id, motor_id, sample_index). Kèm sẵn cờ chất lượng.
CREATE OR REPLACE TABLE samples AS
WITH ordered AS (
    SELECT
        *,
        CAST(row_number() OVER w - 1 AS INTEGER)               AS sample_index,
        time - lag(time) OVER w                                AS dt_s,
        time - min(time) OVER (PARTITION BY split, session_id) AS elapsed_s,
        median(temperature) OVER w5                            AS temp_med5,
        median(voltage)     OVER w5                            AS volt_med5,
        median(position)    OVER w5                            AS pos_med5
    FROM raw_samples
    -- Khóa phụ sau time: khi time trùng, w và w5 vẫn xếp cùng một thứ tự ổn định
    -- (dòng trùng mọi cột thì thứ tự không đổi giá trị).
    WINDOW
        w  AS (PARTITION BY split, session_id, motor_id
               ORDER BY time, position, temperature, voltage, label),
        w5 AS (PARTITION BY split, session_id, motor_id
               ORDER BY time, position, temperature, voltage, label
               ROWS BETWEEN 2 PRECEDING AND 2 FOLLOWING)
), flagged AS (
    SELECT
        split, session_id, motor_id, sample_index,
        time AS time_s, elapsed_s, dt_s,
        position, temperature, voltage, label,
        -- median5 giữ lại để fact_quality_event tính deviation đúng giá trị đã bật cờ gai.
        pos_med5, temp_med5, volt_med5,
        NOT (position    BETWEEN getvariable('pos_min')  AND getvariable('pos_max'))  AS pos_out_of_range,
        NOT (temperature BETWEEN getvariable('temp_min') AND getvariable('temp_max')) AS temp_out_of_range,
        NOT (voltage     BETWEEN getvariable('volt_min') AND getvariable('volt_max')) AS volt_out_of_range,
        abs(position    - pos_med5)  > getvariable('spike_pos')  AS pos_spike,
        abs(temperature - temp_med5) > getvariable('spike_temp') AS temp_spike,
        abs(voltage     - volt_med5) > getvariable('spike_volt') AS volt_spike,
        coalesce(dt_s > getvariable('gap_factor') * getvariable('nominal_dt'), false) AS is_gap
    FROM ordered
)
SELECT
    *,
    (pos_out_of_range OR temp_out_of_range OR volt_out_of_range
     OR pos_spike OR temp_spike OR volt_spike) AS any_value_issue
FROM flagged
ORDER BY split, session_id, motor_id, sample_index;

-- name: conditions
-- Điều kiện thử nghiệm cấp phiên (mô tả + cờ lỗi theo động cơ).
CREATE OR REPLACE TABLE conditions AS
SELECT
    split,
    CAST(session_id AS VARCHAR) AS session_id,
    trim(description)           AS description,
    -- Gom mô tả thành nhóm chế độ vận hành để phân tích theo nhóm.
    CASE
        WHEN lower(trim(description)) LIKE 'not moving%'      THEN 'Đứng yên'
        WHEN lower(trim(description)) LIKE 'pick up%'         THEN 'Gắp & đặt'
        WHEN lower(trim(description)) LIKE 'transfer%'        THEN 'Gắp & đặt'
        ELSE 'Chuyển động 1 động cơ'
    END AS operating_mode,
    strptime(substr(CAST(session_id AS VARCHAR), 1, 8), '%Y%m%d')::DATE AS session_date,
    motor_1_failure, motor_2_failure, motor_3_failure,
    motor_4_failure, motor_5_failure, motor_6_failure
FROM conditions_src;

-- name: condition_failures
-- Dạng dài: 1 dòng = (phiên, động cơ) với cờ lỗi khai báo ở cấp phiên.
CREATE OR REPLACE TABLE condition_failures AS
SELECT
    split, session_id, description, operating_mode, session_date,
    CAST(motor_id AS TINYINT)                       AS motor_id,
    CAST(coalesce(failure_flag, 0) AS TINYINT)      AS declared_failure
FROM (
    -- unnest song song 2 danh sách cùng độ dài → 6 dòng/phiên, giữ cả ô trống.
    SELECT split, session_id, description, operating_mode, session_date,
           unnest([1, 2, 3, 4, 5, 6])                                    AS motor_id,
           unnest([motor_1_failure, motor_2_failure, motor_3_failure,
                   motor_4_failure, motor_5_failure, motor_6_failure])   AS failure_flag
    FROM conditions
);

-- name: samples_enriched
-- View tiện dụng: mẫu + mô tả phiên + chênh lệch vị trí (mức hoạt động cơ học).
CREATE OR REPLACE VIEW samples_enriched AS
SELECT
    s.*,
    c.description,
    c.operating_mode,
    c.session_date,
    -- Độ dịch vị trí giữa 2 mẫu liên tiếp; NULL nếu 1 trong 2 mẫu có lỗi vị trí.
    CASE
        WHEN s.pos_out_of_range OR s.pos_spike
          OR lag(s.pos_out_of_range OR s.pos_spike) OVER w THEN NULL
        ELSE abs(s.position - lag(s.position) OVER w)
    END AS abs_dpos
FROM samples s
LEFT JOIN conditions c USING (split, session_id)
WINDOW w AS (PARTITION BY s.split, s.session_id, s.motor_id ORDER BY s.sample_index);

-- name: drop_raw_view
-- View raw_samples trỏ vào đường dẫn CSV tuyệt đối → bỏ đi để file .duckdb
-- mang sang máy khác vẫn mở được.
DROP VIEW IF EXISTS raw_samples;
