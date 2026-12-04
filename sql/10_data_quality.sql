-- =====================================================================
-- 10_data_quality.sql — Đánh giá chất lượng dữ liệu theo 6 chiều:
--   Đầy đủ (completeness) · Hợp lệ (validity) · Duy nhất (uniqueness)
--   Nhất quán (consistency) · Kịp thời / đều đặn (timeliness) · Chính xác (accuracy)
-- =====================================================================

-- name: completeness
-- Đầy đủ: số ô rỗng theo cột và theo tập. Test để trống label là theo thiết kế.
SELECT
    split,
    count(*)                                   AS n_rows,
    count(*) - count(time_s)                   AS null_time,
    count(*) - count(position)                 AS null_position,
    count(*) - count(temperature)              AS null_temperature,
    count(*) - count(voltage)                  AS null_voltage,
    count(*) - count(label)                    AS null_label,
    round(100.0 * (count(*) - count(label)) / count(*), 2) AS pct_null_label
FROM samples
GROUP BY split
ORDER BY split;

-- name: validity_by_motor
-- Hợp lệ: số mẫu ngoài khoảng vật lý và số gai (spike) theo động cơ.
SELECT
    split, motor_id,
    count(*)                                   AS n_rows,
    count(*) FILTER (WHERE pos_out_of_range)   AS pos_out_of_range,
    count(*) FILTER (WHERE temp_out_of_range)  AS temp_out_of_range,
    count(*) FILTER (WHERE volt_out_of_range)  AS volt_out_of_range,
    count(*) FILTER (WHERE pos_spike)          AS pos_spike,
    count(*) FILTER (WHERE temp_spike)         AS temp_spike,
    count(*) FILTER (WHERE volt_spike)         AS volt_spike,
    count(*) FILTER (WHERE any_value_issue)    AS any_value_issue,
    round(100.0 * count(*) FILTER (WHERE any_value_issue) / count(*), 3) AS pct_issue
FROM samples
GROUP BY ALL
ORDER BY split, motor_id;

-- name: quality_rules_summary
-- Bảng điểm: mỗi quy tắc một dòng, kèm tỉ lệ vi phạm (dùng cho Pareto lỗi chất lượng).
WITH rules AS (
    SELECT 'Vị trí ngoài [0, 1000]'        AS rule, 'Hợp lệ'   AS dimension, count(*) FILTER (WHERE pos_out_of_range)  AS n_violations FROM samples
    UNION ALL SELECT 'Nhiệt độ ngoài [0, 100]',      'Hợp lệ',   count(*) FILTER (WHERE temp_out_of_range) FROM samples
    UNION ALL SELECT 'Điện áp ngoài [6000, 9000]',   'Hợp lệ',   count(*) FILTER (WHERE volt_out_of_range) FROM samples
    UNION ALL SELECT 'Gai vị trí',                   'Chính xác', count(*) FILTER (WHERE pos_spike)        FROM samples
    UNION ALL SELECT 'Gai nhiệt độ',                 'Chính xác', count(*) FILTER (WHERE temp_spike)       FROM samples
    UNION ALL SELECT 'Gai điện áp',                  'Chính xác', count(*) FILTER (WHERE volt_spike)       FROM samples
    UNION ALL SELECT 'Khoảng hở lấy mẫu > 0,3 s',     'Đều đặn',  count(*) FILTER (WHERE is_gap)           FROM samples
    UNION ALL SELECT 'Khóa (phiên, động cơ, time) trùng', 'Duy nhất',
        (SELECT count(*) - count(DISTINCT (split, session_id, motor_id, time_s)) FROM samples)
)
SELECT
    rule, dimension, n_violations,
    round(100.0 * n_violations / (SELECT count(*) FROM samples), 4) AS pct_of_rows
FROM rules
ORDER BY n_violations DESC;

-- name: uniqueness
-- Duy nhất: dòng trùng hoàn toàn và khóa trùng.
SELECT
    count(*)                                                           AS n_rows,
    count(DISTINCT (split, session_id, motor_id, sample_index))        AS n_unique_keys,
    count(*) - count(DISTINCT (split, session_id, motor_id, time_s))   AS dup_time_keys,
    count(*) - count(DISTINCT (split, session_id, motor_id, time_s, position, temperature, voltage)) AS dup_full_rows
FROM samples;

-- name: sampling_interval
-- Đều đặn: phân vị của khoảng cách giữa hai mẫu liên tiếp (giây).
SELECT
    split,
    count(dt_s)                                  AS n_intervals,
    round(min(dt_s), 4)                          AS min_dt,
    round(quantile_cont(dt_s, 0.01), 4)          AS p01_dt,
    round(median(dt_s), 4)                       AS median_dt,
    round(avg(dt_s), 4)                          AS mean_dt,
    round(quantile_cont(dt_s, 0.99), 4)          AS p99_dt,
    round(max(dt_s), 3)                          AS max_dt,
    count(*) FILTER (WHERE is_gap)               AS n_gaps,
    round(100.0 * count(*) FILTER (WHERE abs(dt_s - getvariable('nominal_dt')) <= 0.02)
          / count(dt_s), 2)                      AS pct_within_20ms
FROM samples
GROUP BY split
ORDER BY split;

-- name: gaps
-- Danh sách khoảng hở lớn để kiểm tra thủ công.
SELECT split, session_id, motor_id, sample_index, round(elapsed_s, 2) AS elapsed_s, round(dt_s, 3) AS dt_s
FROM samples
WHERE is_gap
ORDER BY dt_s DESC
LIMIT ${limit};

-- name: motor_alignment
-- Nhất quán: 6 động cơ trong cùng phiên có cùng số mẫu và cùng mốc thời gian không?
WITH per_index AS (
    SELECT split, session_id, sample_index,
           count(*)                 AS n_motors,
           max(time_s) - min(time_s) AS time_spread
    FROM samples
    GROUP BY ALL
)
SELECT
    split, session_id,
    max(sample_index) + 1                                AS n_samples,
    min(n_motors)                                        AS min_motors_per_index,
    max(n_motors)                                        AS max_motors_per_index,
    round(max(time_spread), 6)                           AS max_time_spread_s,
    (min(n_motors) = 6 AND max(time_spread) < 1e-6)      AS aligned
FROM per_index
GROUP BY ALL
ORDER BY split, session_id;

-- name: label_consistency
-- Nhất quán: cờ lỗi khai báo cấp phiên (xlsx) so với nhãn mẫu thực tế (CSV).
WITH observed AS (
    SELECT split, session_id, motor_id,
           max(label)               AS has_label_1,
           count(*) FILTER (WHERE label = 1) AS n_label_1
    FROM samples
    WHERE split = 'train'
    GROUP BY ALL
)
SELECT
    f.declared_failure,
    o.has_label_1,
    count(*)            AS n_session_motor,
    sum(o.n_label_1)    AS n_label_1_samples
FROM condition_failures f
JOIN observed o USING (split, session_id, motor_id)
GROUP BY ALL
ORDER BY ALL;

-- name: referential_integrity
-- Phiên có trong CSV nhưng thiếu trong xlsx (hoặc ngược lại).
SELECT 'Có CSV, thiếu xlsx' AS issue, s.split, s.session_id
FROM (SELECT DISTINCT split, session_id FROM samples) s
ANTI JOIN conditions c USING (split, session_id)
UNION ALL
SELECT 'Có xlsx, thiếu CSV', c.split, c.session_id
FROM conditions c
ANTI JOIN (SELECT DISTINCT split, session_id FROM samples) s USING (split, session_id);

-- name: constant_series
-- Chính xác: chuỗi phẳng (std = 0) theo phiên × động cơ — với vị trí là bình thường
-- khi động cơ đứng yên, với nhiệt độ/điện áp là dấu hiệu cảm biến "kẹt".
SELECT
    split, session_id, motor_id, count(*) AS n,
    stddev_samp(position)    = 0 AS flat_position,
    stddev_samp(temperature) = 0 AS flat_temperature,
    stddev_samp(voltage)     = 0 AS flat_voltage
FROM samples
GROUP BY ALL
HAVING flat_temperature OR flat_voltage OR flat_position
ORDER BY split, session_id, motor_id;

-- name: issue_heatmap
-- Tỉ lệ (%) mẫu có vấn đề theo phiên × động cơ → heatmap.
SELECT
    split, session_id, motor_id,
    round(100.0 * count(*) FILTER (WHERE any_value_issue OR is_gap) / count(*), 3) AS pct_issue
FROM samples
GROUP BY ALL
ORDER BY split, session_id, motor_id;

-- name: spike_examples
-- Ví dụ gai lớn nhất của một biến để minh họa (${column} ∈ position|temperature|voltage).
SELECT split, session_id, motor_id, sample_index, ${column} AS value
FROM samples
WHERE ${flag}
ORDER BY abs(${column}) DESC
LIMIT ${limit};
