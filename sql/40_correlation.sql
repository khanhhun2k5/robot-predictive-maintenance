-- =====================================================================
-- 40_correlation.sql — Phân tích tương quan
--   • Liên tục × liên tục  : Pearson (tuyến tính), Spearman (đơn điệu, chịu ngoại lai)
--   • Nhị phân × liên tục  : point-biserial (= Pearson với biến 0/1)
--   • Rời rạc × rời rạc    : bảng chéo (contingency) → χ², Cramér's V tính ở Python
--   • Danh mục × liên tục  : tỉ số tương quan η (eta) tính từ tổng bình phương nhóm
-- =====================================================================

-- name: pearson_pairs
-- Pearson theo từng động cơ cho 3 cặp biến cảm biến + mức hoạt động.
SELECT
    motor_id,
    round(corr(temperature, voltage), 3)    AS r_temp_volt,
    round(corr(temperature, position), 3)   AS r_temp_pos,
    round(corr(voltage, position), 3)       AS r_volt_pos,
    round(corr(temperature, abs_dpos), 3)   AS r_temp_dpos,
    round(corr(voltage, abs_dpos), 3)       AS r_volt_dpos
FROM samples_enriched
WHERE split = 'train' AND NOT any_value_issue
GROUP BY motor_id
ORDER BY motor_id;

-- name: spearman_pairs
-- Spearman = Pearson trên hạng trung bình (xử lý giá trị trùng — rất nhiều vì cảm biến trả số nguyên).
WITH base AS (
    SELECT motor_id, temperature, voltage, position
    FROM samples
    WHERE split = 'train' AND NOT any_value_issue
), ranked AS (
    SELECT
        motor_id,
        rank() OVER (PARTITION BY motor_id ORDER BY temperature)
          + (count(*) OVER (PARTITION BY motor_id, temperature) - 1) / 2.0 AS r_t,
        rank() OVER (PARTITION BY motor_id ORDER BY voltage)
          + (count(*) OVER (PARTITION BY motor_id, voltage) - 1) / 2.0     AS r_v,
        rank() OVER (PARTITION BY motor_id ORDER BY position)
          + (count(*) OVER (PARTITION BY motor_id, position) - 1) / 2.0    AS r_p
    FROM base
)
SELECT
    motor_id,
    round(corr(r_t, r_v), 3) AS rho_temp_volt,
    round(corr(r_t, r_p), 3) AS rho_temp_pos,
    round(corr(r_v, r_p), 3) AS rho_volt_pos
FROM ranked
GROUP BY motor_id
ORDER BY motor_id;

-- name: point_biserial
-- Tương quan nhãn lỗi (0/1) với từng biến liên tục, theo động cơ.
SELECT
    motor_id,
    count(*) FILTER (WHERE label = 1)                AS n_label_1,
    round(corr(CAST(label AS DOUBLE), temperature), 3) AS r_pb_temperature,
    round(corr(CAST(label AS DOUBLE), voltage), 3)     AS r_pb_voltage,
    round(corr(CAST(label AS DOUBLE), position), 3)    AS r_pb_position,
    round(corr(CAST(label AS DOUBLE), abs_dpos), 3)    AS r_pb_abs_dpos
FROM samples_enriched
WHERE split = 'train' AND NOT any_value_issue
GROUP BY motor_id
ORDER BY motor_id;

-- name: contingency
-- Bảng chéo tổng quát cho 2 biến rời rạc (${row_expr}, ${col_expr}) trên tập train.
SELECT
    CAST(${row_expr} AS VARCHAR) AS row_value,
    CAST(${col_expr} AS VARCHAR) AS col_value,
    count(*)                      AS n
FROM samples_enriched
WHERE split = 'train' AND NOT any_value_issue
GROUP BY ALL
ORDER BY ALL;

-- name: eta_squared
-- η² của biến liên tục ${column} theo nhóm ${group_expr}: SS_giữa nhóm / SS_toàn phần.
WITH base AS (
    SELECT CAST(${group_expr} AS VARCHAR) AS grp, CAST(${column} AS DOUBLE) AS y
    FROM samples_enriched
    WHERE split = 'train' AND NOT any_value_issue AND ${column} IS NOT NULL
), g AS (
    SELECT grp, count(*) AS n, avg(y) AS mean_g FROM base GROUP BY grp
), tot AS (
    SELECT avg(y) AS mean_all, sum(y * y) - count(*) * avg(y) * avg(y) AS ss_total FROM base
)
SELECT
    '${column}'                                        AS variable,
    '${group_expr}'                                    AS grouping,
    round(sum(g.n * power(g.mean_g - tot.mean_all, 2)) / any_value(tot.ss_total), 4) AS eta_squared
FROM g, tot;

-- name: scatter_sample
-- Mẫu để vẽ scatter (lấy đủ mẫu lỗi + ngẫu nhiên mẫu bình thường để không bị che lấp).
(SELECT *
 FROM (SELECT motor_id, label, temperature, voltage, position, abs_dpos
       FROM samples_enriched
       WHERE split = 'train' AND NOT any_value_issue AND label = 0)
 USING SAMPLE reservoir(${n} ROWS) REPEATABLE (7))
UNION ALL
(SELECT motor_id, label, temperature, voltage, position, abs_dpos
 FROM samples_enriched
 WHERE split = 'train' AND NOT any_value_issue AND label = 1);

-- name: cross_motor_temperature
-- Tương quan nhiệt độ giữa các động cơ tại cùng thời điểm (cùng sample_index).
WITH wide AS (
    PIVOT (SELECT split, session_id, sample_index, motor_id, temperature
           FROM samples WHERE NOT any_value_issue)
    ON motor_id IN (1, 2, 3, 4, 5, 6)
    USING first(temperature)
    GROUP BY split, session_id, sample_index
)
SELECT * FROM wide WHERE split = 'train' ORDER BY session_id, sample_index;
