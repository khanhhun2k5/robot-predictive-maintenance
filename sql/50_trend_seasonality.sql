-- =====================================================================
-- 50_trend_seasonality.sql — Khuynh hướng (trend) và tính mùa / chu kỳ (seasonality)
-- SQL làm phần nặng (gộp theo cửa sổ thời gian, hồi quy tuyến tính, tự tương quan);
-- các thuật toán Mann-Kendall, STL, periodogram, change-point chạy ở Python trên kết quả này.
-- =====================================================================

-- name: resampled
-- Gộp chuỗi về bước ${bucket_s} giây (giảm nhiễu lượng tử hóa, giữ hình dạng).
SELECT
    split, session_id, motor_id,
    floor(elapsed_s / ${bucket_s}) * ${bucket_s}  AS t_s,
    avg(temperature)                              AS temperature,
    avg(voltage)                                  AS voltage,
    avg(position)                                 AS position,
    max(label)                                    AS label
FROM samples
WHERE NOT any_value_issue
  AND split = '${split}' AND session_id = '${session_id}'
GROUP BY ALL
ORDER BY motor_id, t_s;

-- name: resampled_all
-- Như 'resampled' nhưng cho MỌI phiên × động cơ một lần (dùng cho Mann-Kendall, STL, change-point).
SELECT
    s.split, s.session_id, c.operating_mode, s.motor_id,
    floor(s.elapsed_s / ${bucket_s}) * ${bucket_s} AS t_s,
    avg(s.temperature)                             AS temperature,
    avg(s.voltage)                                 AS voltage,
    avg(s.position)                                AS position,
    max(s.label)                                   AS label
FROM samples s
LEFT JOIN conditions c USING (split, session_id)
WHERE NOT s.any_value_issue
GROUP BY ALL
ORDER BY s.split, s.session_id, s.motor_id, t_s;

-- name: rolling
-- Trung bình trượt & độ lệch chuẩn trượt ${window} mẫu (mặc định 50 mẫu ≈ 5 s).
SELECT
    split, session_id, motor_id, sample_index, elapsed_s,
    temperature, voltage, position, label,
    avg(temperature) OVER w        AS temp_ma,
    stddev_samp(temperature) OVER w AS temp_mstd,
    avg(voltage) OVER w            AS volt_ma,
    temperature - lag(temperature, ${window}) OVER w0 AS temp_delta_window
FROM samples
WHERE NOT any_value_issue
  AND split = '${split}' AND session_id = '${session_id}'
WINDOW
    w  AS (PARTITION BY motor_id ORDER BY sample_index ROWS BETWEEN ${window} PRECEDING AND CURRENT ROW),
    w0 AS (PARTITION BY motor_id ORDER BY sample_index)
ORDER BY motor_id, sample_index;

-- name: linear_trend
-- Hồi quy OLS nhiệt độ & điện áp theo thời gian cho từng phiên × động cơ.
SELECT
    s.split, s.session_id, c.operating_mode, s.motor_id,
    count(*)                                                AS n,
    round(max(s.elapsed_s), 1)                              AS duration_s,
    round(60 * regr_slope(s.temperature, s.elapsed_s), 3)   AS temp_slope_per_min,
    round(regr_r2(s.temperature, s.elapsed_s), 3)           AS temp_r2,
    round(60 * regr_slope(s.voltage, s.elapsed_s), 2)       AS volt_slope_per_min,
    round(regr_r2(s.voltage, s.elapsed_s), 3)               AS volt_r2,
    max(s.label)                                            AS has_failure
FROM samples s
LEFT JOIN conditions c USING (split, session_id)
WHERE NOT s.any_value_issue
GROUP BY ALL
ORDER BY s.split, s.session_id, s.motor_id;

-- name: autocorrelation
-- ACF bằng self-join theo độ trễ k (mẫu) cho 1 biến của 1 phiên × động cơ.
WITH base AS (
    SELECT sample_index, CAST(${column} AS DOUBLE) AS x
    FROM samples
    WHERE split = '${split}' AND session_id = '${session_id}' AND motor_id = ${motor_id}
      AND NOT any_value_issue
), lags AS (
    SELECT unnest(range(1, ${max_lag} + 1)) AS k
)
SELECT
    l.k                         AS lag,
    round(l.k * 0.1, 1)         AS lag_s,
    corr(a.x, b.x)              AS acf
FROM lags l
JOIN base a ON true
JOIN base b ON b.sample_index = a.sample_index + l.k
GROUP BY l.k
ORDER BY l.k;

-- name: failure_onset
-- Diễn biến quanh thời điểm bắt đầu mỗi đợt lỗi: 10 s trước, 5 s đầu đợt lỗi, 20–30 s sau.
-- step_jump = TB 5 s đầu − TB 10 s trước → độ lớn "bước nhảy" nhiệt độ khi lỗi bắt đầu.
WITH onsets AS (
    SELECT split, session_id, motor_id, sample_index AS onset_index, elapsed_s AS onset_s
    FROM (
        SELECT *, lag(label) OVER (PARTITION BY split, session_id, motor_id ORDER BY sample_index) AS prev_label
        FROM samples WHERE split = 'train'
    )
    WHERE label = 1 AND coalesce(prev_label, 0) = 0
)
SELECT
    o.session_id, o.motor_id, round(o.onset_s, 1) AS onset_s,
    round(avg(s.temperature) FILTER (WHERE s.elapsed_s >= o.onset_s - 10 AND s.elapsed_s < o.onset_s),     2) AS temp_before_10s,
    round(avg(s.temperature) FILTER (WHERE s.elapsed_s >= o.onset_s      AND s.elapsed_s < o.onset_s + 5), 2) AS temp_first_5s,
    round(avg(s.temperature) FILTER (WHERE s.elapsed_s BETWEEN o.onset_s + 20 AND o.onset_s + 30),         2) AS temp_after_30s,
    round(temp_first_5s - temp_before_10s, 2)                                                                  AS step_jump
FROM onsets o
JOIN samples s USING (split, session_id, motor_id)
WHERE NOT s.any_value_issue
GROUP BY ALL
ORDER BY o.session_id, o.motor_id, onset_s;

-- name: by_session_date
-- Khuynh hướng dài hạn theo ngày thử nghiệm (tháng 1 → tháng 5/2024).
SELECT
    c.session_date, s.split,
    count(DISTINCT s.session_id)            AS n_sessions,
    round(avg(s.temperature), 2)            AS temp_mean,
    round(quantile_cont(s.temperature, 0.9), 1) AS temp_p90,
    round(avg(s.voltage), 1)                AS volt_mean,
    round(100.0 * avg(s.label), 2)          AS pct_label_1
FROM samples s
JOIN conditions c USING (split, session_id)
WHERE NOT s.any_value_issue
GROUP BY ALL
ORDER BY c.session_date;

-- name: sessions_by_length
-- Liệt kê phiên theo độ dài để chọn phiên phù hợp cho STL / phổ tần.
SELECT s.split, s.session_id, c.operating_mode, count(*) / 6 AS n_samples_per_motor,
       round(max(s.elapsed_s), 1) AS duration_s, max(s.label) AS has_failure
FROM samples s
LEFT JOIN conditions c USING (split, session_id)
GROUP BY ALL
ORDER BY n_samples_per_motor DESC;
