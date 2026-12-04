-- =====================================================================
-- 30_descriptive_stats.sql — Thống kê đặc trưng
-- Bảng giống "Descriptive Statistics" của Excel Data Analysis Tool:
-- Mean, Standard Error, Median, Mode, Std, Variance, Kurtosis, Skewness,
-- Range, Minimum, Maximum, Sum, Count, Confidence Level (95%).
-- =====================================================================

-- name: descriptive_excel_style
WITH long AS (
    UNPIVOT (
        SELECT split, CAST(position AS DOUBLE) AS position,
               CAST(temperature AS DOUBLE) AS temperature,
               CAST(voltage AS DOUBLE) AS voltage
        FROM samples
        WHERE NOT any_value_issue
    )
    ON position, temperature, voltage
    INTO NAME variable VALUE value
)
SELECT
    split, variable,
    round(avg(value), 3)                                AS mean,
    round(stddev_samp(value) / sqrt(count(value)), 4)   AS standard_error,
    median(value)                                       AS median,
    mode(value)                                         AS mode,
    round(stddev_samp(value), 3)                        AS standard_deviation,
    round(var_samp(value), 3)                           AS sample_variance,
    round(kurtosis(value), 4)                           AS kurtosis,
    round(skewness(value), 4)                           AS skewness,
    max(value) - min(value)                             AS range,
    min(value)                                          AS minimum,
    max(value)                                          AS maximum,
    sum(value)                                          AS sum,
    count(value)                                        AS count,
    -- Nửa độ rộng khoảng tin cậy 95%; n lớn nên t ≈ z = 1,96
    round(1.96 * stddev_samp(value) / sqrt(count(value)), 4) AS confidence_level_95
FROM long
GROUP BY ALL
ORDER BY split, variable;

-- name: stats_by_motor_label
-- So sánh mẫu bình thường (0) và bất thường (1) theo từng động cơ (train).
SELECT
    motor_id, label,
    count(*)                                AS n,
    round(avg(temperature), 2)              AS temp_mean,
    round(stddev_samp(temperature), 2)      AS temp_std,
    median(temperature)                     AS temp_median,
    max(temperature)                        AS temp_max,
    round(avg(voltage), 1)                  AS volt_mean,
    round(stddev_samp(voltage), 1)          AS volt_std,
    round(avg(position), 1)                 AS pos_mean
FROM samples
WHERE split = 'train' AND NOT any_value_issue
GROUP BY ALL
ORDER BY motor_id, label;

-- name: stats_by_operating_mode
-- Thống kê theo chế độ vận hành (gom từ cột Description).
SELECT
    split, operating_mode,
    count(DISTINCT session_id)              AS n_sessions,
    count(*)                                AS n_samples,
    round(avg(temperature), 2)              AS temp_mean,
    round(stddev_samp(temperature), 2)      AS temp_std,
    round(avg(voltage), 1)                  AS volt_mean,
    round(avg(abs_dpos), 2)                 AS mean_abs_dpos,
    round(100.0 * avg(label), 2)            AS pct_label_1
FROM samples_enriched
WHERE NOT any_value_issue
GROUP BY ALL
ORDER BY split, operating_mode;

-- name: session_summary
-- Tóm tắt mỗi phiên × động cơ (dùng cho bảng tổng quan dashboard).
SELECT
    split, session_id, operating_mode, motor_id,
    count(*)                                 AS n_samples,
    round(max(elapsed_s), 1)                 AS duration_s,
    arg_min(temperature, sample_index)       AS temp_start,
    arg_max(temperature, sample_index)       AS temp_end,
    max(temperature)                         AS temp_max,
    round(avg(voltage), 0)                   AS volt_mean,
    round(avg(abs_dpos), 2)                  AS mean_abs_dpos,
    round(100.0 * avg(label), 2)             AS pct_label_1
FROM samples_enriched
WHERE NOT any_value_issue
GROUP BY ALL
ORDER BY split, session_id, motor_id;
