# Graph Report - Tâm lý học  (2026-12-05)

## Corpus Check
- 58 files · ~29,271 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 43 file(s) not represented in the graph (top: .csv 40, .ipynb 2, (none) 1)
- WARNING: 43 of 157 files seen (27%) have no supported extractor and are missing from this graph entirely. It may look complete while representing only part of the codebase.

## Summary
- 399 nodes · 868 edges · 39 communities (11 shown, 28 thin omitted)
- Extraction: 97% EXTRACTED · 3% INFERRED · 0% AMBIGUOUS · INFERRED: 23 edges (avg confidence: 0.91)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `2dc63330`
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
- test_reporting_style.py
- pytest
- test_alert_reports.py
- Robot predictive maintenance
- Phát lại cảnh báo tăng nhiệt

## God Nodes (most connected - your core abstractions)
1. `MotorWarehouse` - 18 edges
2. `build()` - 17 edges
3. `save_figure()` - 15 edges
4. `save_table()` - 14 edges
5. `plot_window_comparison()` - 13 edges
6. `temperature_rise()` - 13 edges
7. `score()` - 13 edges
8. `plot_detection_delays()` - 12 edges
9. `plot_unlabeled_alerts()` - 11 edges
10. `alert_state()` - 11 edges

## Surprising Connections (you probably didn't know these)
- `Phân đoạn hồi cứu nằm trong ±15 giây quanh 14/17 lần khởi phát` --references--> `binary_segmentation()`  [EXTRACTED]
  EDA.ipynb → src/monitoring/stats_tools.py
- `Kho DuckDB motors.duckdb` --references--> `condition_failures`  [EXTRACTED]
  EDA.ipynb → sql/01_build_tables.sql
- `Kho DuckDB motors.duckdb` --references--> `conditions`  [EXTRACTED]
  EDA.ipynb → sql/01_build_tables.sql
- `Kho DuckDB motors.duckdb` --references--> `samples`  [EXTRACTED]
  EDA.ipynb → sql/01_build_tables.sql
- `Kho DuckDB motors.duckdb` --references--> `samples_enriched`  [EXTRACTED]
  EDA.ipynb → sql/01_build_tables.sql

## Import Cycles
- None detected.

## Communities (39 total, 28 thin omitted)

### Community 0 - "test_stats_tools.py"
Cohesion: 0.11
Nodes (21): AssociationResult, binary_segmentation(), best_split(), cost(), correlation_ratio(), cramers_v(), dominant_period(), mann_kendall() (+13 more)

### Community 1 - "EDA.ipynb"
Cohesion: 0.07
Nodes (29): 1. Danh mục nguồn, 2. Tệp đo `data_motor_<n>.csv`, 3. Bảng điều kiện thử nghiệm `Test conditions.xlsx`, 4. Mẫu nộp `sample_submission.csv`, 5. Quy ước dùng trên dashboard, Từ điển dữ liệu giám sát động cơ điện, Đánh giá chất lượng dữ liệu theo sáu chiều, 31/31 phiên đồng bộ sáu động cơ (+21 more)

### Community 3 - "test_warehouse.py"
Cohesion: 0.08
Nodes (21): build_warehouse(), is_stale(), load_conditions(), MotorWarehouse, _newest_source_mtime(), parse_sql_file(), QueryLibrary, render_sql() (+13 more)

### Community 4 - "utility.py"
Cohesion: 0.05
Nodes (16): cal_classification_perf(), concatenate_features(), extract_selected_feature(), extract_selected_feature_testing(), FaultDetectReg, prepare_sliding_window(), read_all_csvs_one_test(), read_all_test_data_from_path() (+8 more)

### Community 5 - "numpy"
Cohesion: 0.10
Nodes (39): compare_alerts(), left_censored_metrics(), load_samples(), main(), run(), score(), summarize_evaluation(), compare() (+31 more)

### Community 6 - "report.py"
Cohesion: 0.09
Nodes (22): plot_detection_delays(), plot_onset_diagnostics(), plot_threshold_tradeoffs(), plot_unlabeled_alerts(), plot_window_comparison(), _require(), _window_color(), AlertReport (+14 more)

### Community 8 - "test_reporting_style.py"
Cohesion: 0.11
Nodes (17): apply_publication_style(), _base_path(), _formats(), _markdown(), publication_rc(), publication_style(), save_figure(), save_table() (+9 more)

### Community 9 - "pytest"
Cohesion: 0.18
Nodes (10): _check(), check_evaluation_reports(), key_results(), ReportMismatch, _reports(), test_consistent_unlabeled_reports_pass(), test_key_results_formats_counts_and_names(), test_mismatch_against_duckdb_hours() (+2 more)

### Community 10 - "test_alert_reports.py"
Cohesion: 0.27
Nodes (3): test_build_writes_png_pdf_and_tables(), test_headline_numbers_match_saved_reports(), test_notebook_code_cells_compile_and_rebuild_before_evaluation()

### Community 14 - "Robot predictive maintenance"
Cohesion: 0.40
Nodes (4): Chuẩn bị dữ liệu, Hình và bảng báo cáo, Robot predictive maintenance, Đồ thị tri thức

### Community 15 - "Phát lại cảnh báo tăng nhiệt"
Cohesion: 0.50
Nodes (3): Cách phát lại và chấm điểm, Kết quả khi giữ nguyên phiên để đánh giá, Phát lại cảnh báo tăng nhiệt

## Knowledge Gaps
- **7 isolated node(s):** `Giá trị ngoài miền và gai đo`, `Độ đều lấy mẫu 10 Hz và khoảng hở`, `Nhiệt độ rời rạc, 98,2% mẫu lặp giá trị trước`, `Danh mục 45 truy vấn SQL có tên`, `Biểu đồ EDA trong reports/figures` (+2 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 161 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **28 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `MotorWarehouse` connect `test_warehouse.py` to `EDA.ipynb`?**
  _High betweenness centrality (0.144) - this node is a cross-community bridge._
- **Are the 7 inferred relationships involving `MotorWarehouse` (e.g. with `test_completeness_keeps_test_labels_empty()` and `test_conditions_and_label_consistency()`) actually correct?**
  _`MotorWarehouse` has 7 INFERRED edges - model-reasoned connections that need verification._
- **What connects `Giá trị ngoài miền và gai đo`, `Độ đều lấy mẫu 10 Hz và khoảng hở`, `Nhiệt độ rời rạc, 98,2% mẫu lặp giá trị trước` to the rest of the system?**
  _7 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `test_stats_tools.py` be split into smaller, more focused modules?**
  _Cohesion score 0.11379800853485064 - nodes in this community are weakly interconnected._
- **Why does `binary_segmentation()` connect `test_stats_tools.py` to `EDA.ipynb`?**
  _High betweenness centrality (0.048) - this node is a cross-community bridge._
- **Should `EDA.ipynb` be split into smaller, more focused modules?**
  _Cohesion score 0.06543385490753911 - nodes in this community are weakly interconnected._
- **Why does `warehouse()` connect `test_warehouse.py` to `numpy`?**
  _High betweenness centrality (0.034) - this node is a cross-community bridge._