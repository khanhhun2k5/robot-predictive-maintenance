# Graph Report - Tâm lý học  (2026-12-05)

## Corpus Check
- 72 files · ~266,227 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 44 file(s) not represented in the graph (top: .csv 40, .ipynb 2, (none) 1)
- WARNING: 44 of 173 files seen (25%) have no supported extractor and are missing from this graph entirely. It may look complete while representing only part of the codebase.

## Summary
- 565 nodes · 1340 edges · 44 communities (17 shown, 27 thin omitted)
- Extraction: 98% EXTRACTED · 2% INFERRED · 0% AMBIGUOUS · INFERRED: 29 edges (avg confidence: 0.91)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `2bf6fd0d`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- test_stats_tools.py
- EDA.ipynb
- alert_followup/README.md
- test_warehouse.py
- utility.py
- numpy
- report.py
- cache.py
- test_reporting_style.py
- test_alert_consistency.py
- test_dashboard_pages.py
- Robot predictive maintenance
- Phát lại cảnh báo tăng nhiệt
- charts.py
- test_dashboard_data.py
- alert_log
- load_report
- episode_outcomes

## God Nodes (most connected - your core abstractions)
1. `MotorWarehouse` - 31 edges
2. `build()` - 17 edges
3. `temperature_rise()` - 17 edges
4. `alert_state()` - 15 edges
5. `save_figure()` - 15 edges
6. `QueryLibrary` - 14 edges
7. `save_table()` - 14 edges
8. `load_report()` - 13 edges
9. `plot_window_comparison()` - 13 edges
10. `score()` - 13 edges

## Surprising Connections (you probably didn't know these)
- `Phân đoạn hồi cứu nằm trong ±15 giây quanh 14/17 lần khởi phát` --references--> `binary_segmentation()`  [EXTRACTED]
  EDA.ipynb → src/monitoring/stats_tools.py
- `Kho DuckDB motors.duckdb` --references--> `condition_failures`  [EXTRACTED]
  EDA.ipynb → sql/01_build_tables.sql
- `test_default_config_loads()` --calls--> `load_config()`  [EXTRACTED]
  tests/test_dashboard_data.py → src/dashboard/config.py
- `Kho DuckDB motors.duckdb` --references--> `conditions`  [EXTRACTED]
  EDA.ipynb → sql/01_build_tables.sql
- `Kho DuckDB motors.duckdb` --references--> `samples`  [EXTRACTED]
  EDA.ipynb → sql/01_build_tables.sql

## Import Cycles
- None detected.

## Communities (44 total, 27 thin omitted)

### Community 0 - "test_stats_tools.py"
Cohesion: 0.11
Nodes (21): AssociationResult, binary_segmentation(), best_split(), cost(), correlation_ratio(), cramers_v(), dominant_period(), mann_kendall() (+13 more)

### Community 1 - "EDA.ipynb"
Cohesion: 0.07
Nodes (29): 1. Danh mục nguồn, 2. Tệp đo `data_motor_<n>.csv`, 3. Bảng điều kiện thử nghiệm `Test conditions.xlsx`, 4. Mẫu nộp `sample_submission.csv`, 5. Quy ước dùng trên dashboard, Từ điển dữ liệu giám sát động cơ điện, Đánh giá chất lượng dữ liệu theo sáu chiều, 31/31 phiên đồng bộ sáu động cơ (+21 more)

### Community 3 - "test_warehouse.py"
Cohesion: 0.07
Nodes (25): quality_heatmap(), quality_rules(), session_catalog(), build_warehouse(), load_conditions(), MotorWarehouse, parse_sql_file(), QueryLibrary (+17 more)

### Community 4 - "utility.py"
Cohesion: 0.05
Nodes (16): cal_classification_perf(), concatenate_features(), extract_selected_feature(), extract_selected_feature_testing(), FaultDetectReg, prepare_sliding_window(), read_all_csvs_one_test(), read_all_test_data_from_path() (+8 more)

### Community 5 - "numpy"
Cohesion: 0.10
Nodes (40): compare_alerts(), left_censored_metrics(), load_samples(), main(), run(), score(), summarize_evaluation(), compare() (+32 more)

### Community 6 - "report.py"
Cohesion: 0.07
Nodes (25): plot_detection_delays(), plot_onset_diagnostics(), plot_threshold_tradeoffs(), plot_unlabeled_alerts(), plot_window_comparison(), _require(), _window_color(), AlertReport (+17 more)

### Community 7 - "cache.py"
Cohesion: 0.06
Nodes (24): config(), _connection(), _db_version(), missing_data_stop(), motor_rise(), _motor_rise(), _quality(), quality_heatmap() (+16 more)

### Community 8 - "test_reporting_style.py"
Cohesion: 0.13
Nodes (17): apply_publication_style(), _base_path(), _formats(), _markdown(), publication_rc(), publication_style(), save_figure(), save_table() (+9 more)

### Community 9 - "test_alert_consistency.py"
Cohesion: 0.19
Nodes (10): _check(), check_evaluation_reports(), key_results(), ReportMismatch, _reports(), test_consistent_unlabeled_reports_pass(), test_key_results_formats_counts_and_names(), test_mismatch_against_duckdb_hours() (+2 more)

### Community 10 - "test_dashboard_pages.py"
Cohesion: 0.14
Nodes (6): headline_kpis(), HeadlineKpis, test_overview_kpis_follow_lookback(), test_page_runs(), test_unlabeled_pages_show_no_accuracy(), _texts()

### Community 14 - "Robot predictive maintenance"
Cohesion: 0.33
Nodes (5): Chuẩn bị dữ liệu, Dashboard, Hình và bảng báo cáo, Robot predictive maintenance, Đồ thị tri thức

### Community 15 - "Phát lại cảnh báo tăng nhiệt"
Cohesion: 0.50
Nodes (3): Cách phát lại và chấm điểm, Kết quả khi giữ nguyên phiên để đánh giá, Phát lại cảnh báo tăng nhiệt

### Community 39 - "charts.py"
Cohesion: 0.14
Nodes (18): delay_histogram(), faults_by_motor(), _layout(), motor_timeseries(), quality_heatmap(), quality_pareto(), selected_thresholds(), session_overview() (+10 more)

### Community 40 - "test_dashboard_data.py"
Cohesion: 0.21
Nodes (9): ConfigError, test_episode_detection_requires_new_alert_and_observed_onset(), test_alert_log_verdicts(), test_default_config_loads(), test_headline_kpis_selects_one_row(), test_invalid_config_rejected(), test_load_report_errors(), test_missing_config_key() (+1 more)

### Community 41 - "alert_log"
Cohesion: 0.16
Nodes (7): alert_log(), motor_rise(), runs(), test_alert_log_agrees_with_replay_evaluate(), test_alert_log_fault_from_start_and_unlabeled(), test_live_replay_reproduces_unlabeled_log(), test_runs()

### Community 42 - "load_report"
Cohesion: 0.20
Nodes (6): load_report(), unlabeled_alert_times(), test_episode_outcomes_add_up_to_kpi(), test_headline_kpis_match_report_table(), test_unlabeled_alert_times_count_matches_log(), test_unlabeled_alert_times_handles_one_and_many()

### Community 43 - "episode_outcomes"
Cohesion: 0.29
Nodes (5): episode_outcomes(), status_matrix(), _episodes(), test_episode_outcomes(), test_status_matrix_categories()

## Knowledge Gaps
- **7 isolated node(s):** `Giá trị ngoài miền và gai đo`, `Độ đều lấy mẫu 10 Hz và khoảng hở`, `Nhiệt độ rời rạc, 98,2% mẫu lặp giá trị trước`, `Danh mục 45 truy vấn SQL có tên`, `Biểu đồ EDA trong reports/figures` (+2 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 215 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **27 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `MotorWarehouse` connect `test_warehouse.py` to `test_dashboard_data.py`, `EDA.ipynb`, `alert_log`, `cache.py`?**
  _High betweenness centrality (0.138) - this node is a cross-community bridge._
- **Are the 7 inferred relationships involving `MotorWarehouse` (e.g. with `test_completeness_keeps_test_labels_empty()` and `test_conditions_and_label_consistency()`) actually correct?**
  _`MotorWarehouse` has 7 INFERRED edges - model-reasoned connections that need verification._
- **What connects `Giá trị ngoài miền và gai đo`, `Độ đều lấy mẫu 10 Hz và khoảng hở`, `Nhiệt độ rời rạc, 98,2% mẫu lặp giá trị trước` to the rest of the system?**
  _7 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `test_stats_tools.py` be split into smaller, more focused modules?**
  _Cohesion score 0.11379800853485064 - nodes in this community are weakly interconnected._
- **Why does `QueryLibrary` connect `test_warehouse.py` to `test_dashboard_data.py`, `alert_log`, `cache.py`?**
  _High betweenness centrality (0.021) - this node is a cross-community bridge._
- **Should `EDA.ipynb` be split into smaller, more focused modules?**
  _Cohesion score 0.06543385490753911 - nodes in this community are weakly interconnected._
- **Should `test_warehouse.py` be split into smaller, more focused modules?**
  _Cohesion score 0.07272727272727272 - nodes in this community are weakly interconnected._