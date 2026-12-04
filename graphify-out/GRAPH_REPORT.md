# Graph Report - Tâm lý học  (2026-12-05)

## Corpus Check
- 22 files · ~18,129 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 17 file(s) not represented in the graph (top: .csv 14, .ipynb 2, (none) 1)

## Summary
- 250 nodes · 536 edges · 9 communities (7 shown, 2 thin omitted)
- Extraction: 96% EXTRACTED · 4% INFERRED · 0% AMBIGUOUS · INFERRED: 20 edges (avg confidence: 0.9)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- test_stats_tools.py
- EDA.ipynb
- alert_followup/README.md
- test_warehouse.py
- utility.py
- numpy
- Robot predictive maintenance
- Phát lại cảnh báo tăng nhiệt

## God Nodes (most connected - your core abstractions)
1. `MotorWarehouse` - 18 edges
2. `score()` - 13 edges
3. `temperature_rise()` - 13 edges
4. `alert_state()` - 11 edges
5. `QueryLibrary` - 10 edges
6. `build_warehouse()` - 10 edges
7. `evaluate()` - 10 edges
8. `mann_kendall()` - 9 edges
9. `binary_segmentation()` - 9 edges
10. `ratio()` - 9 edges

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

## Communities (9 total, 2 thin omitted)

### Community 0 - "test_stats_tools.py"
Cohesion: 0.10
Nodes (19): AssociationResult, binary_segmentation(), best_split(), cost(), cramers_v(), dominant_period(), mann_kendall(), MannKendallResult (+11 more)

### Community 1 - "EDA.ipynb"
Cohesion: 0.07
Nodes (29): 1. Danh mục nguồn, 2. Tệp đo `data_motor_<n>.csv`, 3. Bảng điều kiện thử nghiệm `Test conditions.xlsx`, 4. Mẫu nộp `sample_submission.csv`, 5. Quy ước dùng trên dashboard, Từ điển dữ liệu giám sát động cơ điện, Đánh giá chất lượng dữ liệu theo sáu chiều, 31/31 phiên đồng bộ sáu động cơ (+21 more)

### Community 3 - "test_warehouse.py"
Cohesion: 0.07
Nodes (21): build_warehouse(), is_stale(), load_conditions(), MotorWarehouse, _newest_source_mtime(), parse_sql_file(), QueryLibrary, render_sql() (+13 more)

### Community 4 - "utility.py"
Cohesion: 0.05
Nodes (16): cal_classification_perf(), concatenate_features(), extract_selected_feature(), extract_selected_feature_testing(), FaultDetectReg, prepare_sliding_window(), read_all_csvs_one_test(), read_all_test_data_from_path() (+8 more)

### Community 5 - "numpy"
Cohesion: 0.14
Nodes (32): compare_alerts(), left_censored_metrics(), load_samples(), main(), run(), score(), summarize_evaluation(), compare() (+24 more)

### Community 14 - "Robot predictive maintenance"
Cohesion: 0.50
Nodes (3): Chuẩn bị dữ liệu, Robot predictive maintenance, Đồ thị tri thức

### Community 15 - "Phát lại cảnh báo tăng nhiệt"
Cohesion: 0.50
Nodes (3): Cách phát lại và chấm điểm, Kết quả khi giữ nguyên phiên để đánh giá, Phát lại cảnh báo tăng nhiệt

## Knowledge Gaps
- **7 isolated node(s):** `Giá trị ngoài miền và gai đo`, `Độ đều lấy mẫu 10 Hz và khoảng hở`, `Nhiệt độ rời rạc, 98,2% mẫu lặp giá trị trước`, `Danh mục 45 truy vấn SQL có tên`, `Biểu đồ EDA trong reports/figures` (+2 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 96 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **2 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `MotorWarehouse` connect `test_warehouse.py` to `EDA.ipynb`?**
  _High betweenness centrality (0.215) - this node is a cross-community bridge._
- **Are the 7 inferred relationships involving `MotorWarehouse` (e.g. with `test_completeness_keeps_test_labels_empty()` and `test_conditions_and_label_consistency()`) actually correct?**
  _`MotorWarehouse` has 7 INFERRED edges - model-reasoned connections that need verification._
- **What connects `Giá trị ngoài miền và gai đo`, `Độ đều lấy mẫu 10 Hz và khoảng hở`, `Nhiệt độ rời rạc, 98,2% mẫu lặp giá trị trước` to the rest of the system?**
  _7 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `test_stats_tools.py` be split into smaller, more focused modules?**
  _Cohesion score 0.0957983193277311 - nodes in this community are weakly interconnected._
- **Why does `binary_segmentation()` connect `test_stats_tools.py` to `EDA.ipynb`, `numpy`?**
  _High betweenness centrality (0.088) - this node is a cross-community bridge._
- **Should `EDA.ipynb` be split into smaller, more focused modules?**
  _Cohesion score 0.06543385490753911 - nodes in this community are weakly interconnected._
- **Why does `Phân đoạn hồi cứu nằm trong ±15 giây quanh 14/17 lần khởi phát` connect `EDA.ipynb` to `test_stats_tools.py`?**
  _High betweenness centrality (0.066) - this node is a cross-community bridge._