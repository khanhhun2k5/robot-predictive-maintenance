# Graph Report - Tâm lý học  (2026-12-05)

## Corpus Check
- 76 files · ~272,654 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 45 file(s) not represented in the graph (top: .csv 40, .ipynb 2, .toml 2)
- WARNING: 45 of 178 files seen (25%) have no supported extractor and are missing from this graph entirely. It may look complete while representing only part of the codebase.

## Summary
- 635 nodes · 1489 edges · 48 communities (20 shown, 28 thin omitted)
- Extraction: 96% EXTRACTED · 4% INFERRED · 0% AMBIGUOUS · INFERRED: 64 edges (avg confidence: 0.92)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `216aee3c`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- test_stats_tools.py
- EDA.ipynb
- alert_followup/README.md
- MotorWarehouse
- utility.py
- numpy
- report.py
- cache.py
- test_reporting_style.py
- report.py
- test_dashboard_data.py
- Robot predictive maintenance
- Phát lại cảnh báo tăng nhiệt
- charts.py
- data.py
- test_detector_config.py
- warehouse.py
- Kế hoạch làm lại dashboard theo mô hình chiều Kimball
- build_warehouse
- 02_dimensions.sql
- QueryLibrary
- is_stale

## God Nodes (most connected - your core abstractions)
1. `MotorWarehouse` - 40 edges
2. `build()` - 17 edges
3. `temperature_rise()` - 17 edges
4. `build_warehouse()` - 16 edges
5. `QueryLibrary` - 15 edges
6. `alert_state()` - 15 edges
7. `alert_log()` - 14 edges
8. `score()` - 14 edges
9. `evaluate()` - 14 edges
10. `save_table()` - 14 edges

## Surprising Connections (you probably didn't know these)
- `2.3 Fact table` --references--> `out_of_session()`  [INFERRED]
  docs/ke_hoach_dashboard_v2.md → src/alerts/replay.py
- `3. Kiến trúc` --references--> `QueryLibrary`  [INFERRED]
  docs/ke_hoach_dashboard_v2.md → src/ingestion/warehouse.py
- `7. Ước lượng và rủi ro` --references--> `is_stale()`  [INFERRED]
  docs/ke_hoach_dashboard_v2.md → src/ingestion/warehouse.py
- `3. Kiến trúc` --references--> `build_warehouse()`  [INFERRED]
  docs/ke_hoach_dashboard_v2.md → src/ingestion/warehouse.py
- `3. Kiến trúc` --references--> `alert_log()`  [INFERRED]
  docs/ke_hoach_dashboard_v2.md → src/dashboard/data.py

## Import Cycles
- None detected.

## Communities (48 total, 28 thin omitted)

### Community 0 - "test_stats_tools.py"
Cohesion: 0.09
Nodes (21): AssociationResult, binary_segmentation(), best_split(), cost(), correlation_ratio(), cramers_v(), dominant_period(), mann_kendall() (+13 more)

### Community 1 - "EDA.ipynb"
Cohesion: 0.07
Nodes (29): 1. Danh mục nguồn, 2. Tệp đo `data_motor_<n>.csv`, 3. Bảng điều kiện thử nghiệm `Test conditions.xlsx`, 4. Mẫu nộp `sample_submission.csv`, 5. Quy ước dùng trên dashboard, Từ điển dữ liệu giám sát động cơ điện, Đánh giá chất lượng dữ liệu theo sáu chiều, 31/31 phiên đồng bộ sáu động cơ (+21 more)

### Community 3 - "MotorWarehouse"
Cohesion: 0.18
Nodes (16): MotorWarehouse, test_completeness_keeps_test_labels_empty(), test_conditions_and_label_consistency(), test_config_label_has_no_trailing_zero(), test_dim_audit(), test_dim_calibration_scenario_matches_toml(), test_dim_detector_config_matches_toml(), test_dim_motor_and_date() (+8 more)

### Community 4 - "utility.py"
Cohesion: 0.05
Nodes (16): cal_classification_perf(), concatenate_features(), extract_selected_feature(), extract_selected_feature_testing(), FaultDetectReg, prepare_sliding_window(), read_all_csvs_one_test(), read_all_test_data_from_path() (+8 more)

### Community 5 - "numpy"
Cohesion: 0.08
Nodes (50): 1. Hiện trạng và vấn đề, compare_alerts(), left_censored_metrics(), load_samples(), main(), run(), score(), summarize_evaluation() (+42 more)

### Community 6 - "report.py"
Cohesion: 0.12
Nodes (17): plot_detection_delays(), plot_onset_diagnostics(), plot_threshold_tradeoffs(), plot_unlabeled_alerts(), plot_window_comparison(), _require(), _window_color(), _comparison() (+9 more)

### Community 7 - "cache.py"
Cohesion: 0.12
Nodes (18): config(), _connection(), _db_version(), missing_data_stop(), motor_rise(), _motor_rise(), _quality(), quality_heatmap() (+10 more)

### Community 8 - "test_reporting_style.py"
Cohesion: 0.13
Nodes (17): apply_publication_style(), _base_path(), _formats(), _markdown(), publication_rc(), publication_style(), save_figure(), save_table() (+9 more)

### Community 9 - "report.py"
Cohesion: 0.08
Nodes (18): _check(), check_evaluation_reports(), key_results(), ReportMismatch, AlertReport, build(), load(), main() (+10 more)

### Community 10 - "test_dashboard_data.py"
Cohesion: 0.06
Nodes (26): ConfigError, DashboardConfig, load_config(), episode_outcomes(), headline_kpis(), HeadlineKpis, load_report(), unlabeled_alert_times() (+18 more)

### Community 14 - "Robot predictive maintenance"
Cohesion: 0.33
Nodes (5): Chuẩn bị dữ liệu, Dashboard, Hình và bảng báo cáo, Robot predictive maintenance, Đồ thị tri thức

### Community 15 - "Phát lại cảnh báo tăng nhiệt"
Cohesion: 0.50
Nodes (3): Cách phát lại và chấm điểm, Kết quả khi giữ nguyên phiên để đánh giá, Phát lại cảnh báo tăng nhiệt

### Community 39 - "charts.py"
Cohesion: 0.09
Nodes (18): delay_histogram(), faults_by_motor(), _layout(), motor_timeseries(), quality_heatmap(), quality_pareto(), selected_thresholds(), session_overview() (+10 more)

### Community 42 - "data.py"
Cohesion: 0.22
Nodes (7): quality_heatmap(), quality_rules(), session_catalog(), session_samples(), test_quality_queries(), test_session_catalog(), test_session_samples_sorted()

### Community 44 - "test_detector_config.py"
Cohesion: 0.15
Nodes (8): DetectorConfig, DetectorConfigError, load_detector_config(), _number(), detector_grid(), test_grid_is_thresholds_times_windows(), test_invalid_config_is_rejected(), _write()

### Community 45 - "warehouse.py"
Cohesion: 0.12
Nodes (9): audit_row(), build_fingerprint(), _git_commit(), load_conditions(), _newest_source_mtime(), parse_sql_file(), render_sql(), _run_file() (+1 more)

### Community 46 - "Kế hoạch làm lại dashboard theo mô hình chiều Kimball"
Cohesion: 0.13
Nodes (14): 2.1 Bus matrix (tr. 52), 2.2 Dimension, 2.3 Fact table, 2. Bốn bước thiết kế chiều (tr. 38–40), 3. Kiến trúc, 4. Dashboard mới, 5. Phương án và ADR, 6. Lộ trình (+6 more)

### Community 47 - "build_warehouse"
Cohesion: 0.27
Nodes (6): build_warehouse(), scenario_rows(), fake_warehouse(), test_scenario_rows_keep_fixed_keys_when_subset(), warehouse(), _write_session()

### Community 48 - "02_dimensions.sql"
Cohesion: 0.22
Nodes (8): dim_audit, dim_calibration_scenario, dim_date, dim_detector_config, dim_motor, dim_quality_rule, dim_sample_profile, dim_session

### Community 50 - "is_stale"
Cohesion: 0.29
Nodes (5): 7. Ước lượng và rủi ro, is_stale(), test_is_stale(), test_is_stale_tracks_dimension_sql_and_detector_config(), test_parse_sql_file_errors()

## Knowledge Gaps
- **7 isolated node(s):** `Giá trị ngoài miền và gai đo`, `Độ đều lấy mẫu 10 Hz và khoảng hở`, `Nhiệt độ rời rạc, 98,2% mẫu lặp giá trị trước`, `Danh mục 45 truy vấn SQL có tên`, `Biểu đồ EDA trong reports/figures` (+2 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 245 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **28 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `MotorWarehouse` connect `MotorWarehouse` to `EDA.ipynb`, `numpy`, `cache.py`, `data.py`, `test_dashboard_data.py`, `warehouse.py`, `build_warehouse`?**
  _High betweenness centrality (0.131) - this node is a cross-community bridge._
- **Are the 16 inferred relationships involving `MotorWarehouse` (e.g. with `test_completeness_keeps_test_labels_empty()` and `test_conditions_and_label_consistency()`) actually correct?**
  _`MotorWarehouse` has 16 INFERRED edges - model-reasoned connections that need verification._
- **What connects `Giá trị ngoài miền và gai đo`, `Độ đều lấy mẫu 10 Hz và khoảng hở`, `Nhiệt độ rời rạc, 98,2% mẫu lặp giá trị trước` to the rest of the system?**
  _7 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `test_stats_tools.py` be split into smaller, more focused modules?**
  _Cohesion score 0.0945945945945946 - nodes in this community are weakly interconnected._
- **Why does `Kế hoạch làm lại dashboard theo mô hình chiều Kimball` connect `Kế hoạch làm lại dashboard theo mô hình chiều Kimball` to `is_stale`, `numpy`?**
  _High betweenness centrality (0.027) - this node is a cross-community bridge._
- **Should `EDA.ipynb` be split into smaller, more focused modules?**
  _Cohesion score 0.06543385490753911 - nodes in this community are weakly interconnected._
- **Why does `QueryLibrary` connect `QueryLibrary` to `MotorWarehouse`, `numpy`, `cache.py`, `test_dashboard_data.py`, `warehouse.py`, `Kế hoạch làm lại dashboard theo mô hình chiều Kimball`, `build_warehouse`?**
  _High betweenness centrality (0.023) - this node is a cross-community bridge._