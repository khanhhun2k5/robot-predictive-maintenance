-- =====================================================================
-- 20_distribution.sql — Xác định phân phối (histogram, Pareto, cân bằng nhãn).
-- Mặc định chỉ dùng mẫu "sạch" (NOT any_value_issue) để gai đo không làm méo phân phối.
-- Tham số định danh (${column}) được Python kiểm tra theo danh sách trắng.
-- =====================================================================

-- name: label_balance
-- Cân bằng nhãn theo tập: tỉ lệ mẫu lỗi rất nhỏ → cần chỉ số phù hợp dữ liệu lệch.
SELECT
    split,
    coalesce(CAST(label AS VARCHAR), 'Chưa có nhãn') AS label,
    count(*)                                          AS n,
    round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY split), 2) AS pct
FROM samples
GROUP BY split, label
ORDER BY split, label;

-- name: histogram
-- Histogram bin cố định cho 1 biến, tách theo nhãn (train).
SELECT
    coalesce(CAST(label AS VARCHAR), 'Chưa có nhãn')       AS label,
    floor(${column} / ${bin_width}) * ${bin_width}          AS bin_start,
    count(*)                                                AS n
FROM samples
WHERE split = '${split}' AND NOT any_value_issue
GROUP BY ALL
ORDER BY label, bin_start;

-- name: moments_by_motor
-- Hình dạng phân phối theo động cơ: độ lệch (skewness), độ nhọn (kurtosis), trung bình vs trung vị.
SELECT
    motor_id,
    round(avg(${column}), 2)          AS mean,
    median(${column})                 AS median,
    round(stddev_samp(${column}), 2)  AS std,
    round(skewness(${column}), 3)     AS skewness,
    round(kurtosis(${column}), 3)     AS excess_kurtosis,
    round(quantile_cont(${column}, 0.25), 1) AS q1,
    round(quantile_cont(${column}, 0.75), 1) AS q3
FROM samples
WHERE NOT any_value_issue
GROUP BY motor_id
ORDER BY motor_id;

-- name: pareto_failures_by_session_motor
-- Pareto: mẫu lỗi (label = 1) dồn vào những (phiên, động cơ) nào?
WITH t AS (
    SELECT session_id || ' · M' || motor_id AS item, count(*) AS n
    FROM samples
    WHERE split = 'train' AND label = 1
    GROUP BY ALL
)
SELECT
    item, n,
    round(100.0 * n / sum(n) OVER (), 2)                                   AS pct,
    round(100.0 * sum(n) OVER (ORDER BY n DESC, item ROWS UNBOUNDED PRECEDING)
          / sum(n) OVER (), 2)                                             AS cum_pct
FROM t
ORDER BY n DESC, item;

-- name: pareto_failures_by_motor
WITH t AS (
    SELECT 'Động cơ ' || motor_id AS item, count(*) AS n
    FROM samples
    WHERE split = 'train' AND label = 1
    GROUP BY ALL
)
SELECT
    item, n,
    round(100.0 * n / sum(n) OVER (), 2) AS pct,
    round(100.0 * sum(n) OVER (ORDER BY n DESC, item ROWS UNBOUNDED PRECEDING) / sum(n) OVER (), 2) AS cum_pct
FROM t
ORDER BY n DESC, item;

-- name: failure_episodes
-- Gom các mẫu label = 1 liên tiếp thành "đợt lỗi" (gaps-and-islands) → phân phối thời lượng đợt lỗi.
WITH marked AS (
    SELECT split, session_id, motor_id, sample_index, elapsed_s, temperature, label,
           sample_index - row_number() OVER (
               PARTITION BY split, session_id, motor_id, label ORDER BY sample_index) AS grp
    FROM samples
    WHERE split = 'train'
)
SELECT
    session_id, motor_id,
    min(sample_index)                         AS start_index,
    count(*)                                  AS n_samples,
    round(max(elapsed_s) - min(elapsed_s), 1) AS duration_s,
    min(temperature)                          AS temp_min,
    max(temperature)                          AS temp_max
FROM marked
WHERE label = 1
GROUP BY session_id, motor_id, grp
ORDER BY session_id, motor_id, start_index;

-- name: values_sample
-- Mẫu ngẫu nhiên có lặp lại được (seed) để vẽ KDE / Q-Q nhanh.
-- Lưu ý: USING SAMPLE áp lên FROM (trước WHERE) → phải lọc trong truy vấn con.
SELECT *
FROM (
    SELECT motor_id, label, position, temperature, voltage
    FROM samples
    WHERE split = 'train' AND NOT any_value_issue
) USING SAMPLE reservoir(${n} ROWS) REPEATABLE (42);
