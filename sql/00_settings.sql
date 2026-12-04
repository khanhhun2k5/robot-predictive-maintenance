-- =====================================================================
-- 00_settings.sql — Ngưỡng dùng chung cho mọi truy vấn (DuckDB ≥ 1.1)
-- Đổi ngưỡng ở đây; các file khác đọc bằng getvariable('<tên>').
-- Khoảng hợp lệ lấy theo remove_outliers() trong data/raw/utility.py (Kaggle).
-- =====================================================================

-- name: settings
SET VARIABLE pos_min      = 0;      -- vị trí servo hợp lệ: 0..1000
SET VARIABLE pos_max      = 1000;
SET VARIABLE temp_min     = 0;      -- nhiệt độ hợp lệ: 0..100
SET VARIABLE temp_max     = 100;
SET VARIABLE volt_min     = 6000;   -- điện áp hợp lệ: 6000..9000 (thang gốc, ~mV)
SET VARIABLE volt_max     = 9000;
SET VARIABLE spike_temp   = 10;     -- lệch khỏi trung vị cửa sổ 5 mẫu > 10 → gai nhiệt độ
SET VARIABLE spike_volt   = 500;    -- lệch > 500 → gai điện áp
SET VARIABLE spike_pos    = 300;    -- lệch > 300 → gai vị trí
SET VARIABLE nominal_dt   = 0.1;    -- chu kỳ lấy mẫu danh định 10 Hz
SET VARIABLE gap_factor   = 3;      -- dt > 3 × 0.1 s → coi là khoảng hở (gap)
