# Kế hoạch làm lại dashboard theo mô hình chiều Kimball

Nguồn lý thuyết: Kimball & Ross, *The Data Warehouse Toolkit*, 3rd ed. (2013). Số trang ghi trong ngoặc là trang sách.
Phạm vi áp dụng: kho DuckDB `data/processed/motors.duckdb` và dashboard Streamlit trên nhánh `feat/dashboard`.

## 1. Hiện trạng và vấn đề

Dashboard hiện lấy dữ liệu từ hai nguồn có grain khác nhau.

| Nguồn | Grain thực tế | Vấn đề theo Kimball |
|---|---|---|
| Bảng `samples` (DuckDB) | 1 mẫu × động cơ × phiên | Đúng grain nguyên tử. Nhưng 7 cờ chất lượng và nhãn nằm rời trong bảng, chưa có dimension mô tả. |
| `conditions`, `condition_failures` | 1 phiên; 1 phiên × động cơ | Thực chất là dimension phiên, đang nối bằng khóa tự nhiên `(split, session_id)`. |
| CSV `reports/alert_*` | Trộn nhiều grain: `by_session_motor` gộp ngưỡng và kịch bản; `window_comparison` gộp kịch bản, tập đánh giá và lookback | Trộn grain trong cùng một bảng (tr. 39: "different grains must not be mixed"). Cột `alert_times_s` là chuỗi nối bằng `" \| "`, tức giá trị đa trị nằm trong một cột. |
| `src/dashboard/data.py` | `alert_log` (dòng 224–265) chấm lại cảnh báo theo đoạn lỗi | Logic chấm điểm tồn tại ở hai nơi (`replay.evaluate` và `data.alert_log`). Lần review trước đã gặp lỗi lệch định nghĩa. `motor_rise`/`replay_motor` chỉ là vỏ bọc gọi `replay.py`, không trùng. |

**Ngưỡng không cố định mà được chọn theo từng phiên.** `out_of_session` (`replay.py:150`) làm leave-one-session-out: với mỗi phiên bị bỏ ra × kịch bản hiệu chỉnh, nó chọn ngưỡng có `event_f1` cao nhất trên các phiên còn lại. Kết quả thật là 21 phiên chọn 5, 2 phiên chọn 6, và có lúc chọn 8. Hệ quả là KPI trong `window_comparison`/`summary` thuộc về một *quy trình chọn ngưỡng*, không thuộc về một cấu hình. Đồng thời có hai trục độc lập:
- *kịch bản hiệu chỉnh* (`include_heavy`/`exclude_heavy`), tức có cho phiên lớn vào tập hiệu chỉnh hay không;
- *tập đánh giá* (`all`/`without_heavy`/`heavy_only`), tức lọc phiên khi tổng hợp.

Các chỗ chưa đồng nhất (conformed) cụ thể:

- Lưới ngưỡng của replay là `THRESHOLDS` với 12 giá trị. Thanh trượt dashboard đi từ 0,5 đến 12 bước 0,5, tức 24 giá trị.
- Phiên "lớn" được mã cứng `HEAVY_SESSION = "20240325_155003"` (`replay.py:15`) và dùng làm mặc định ở `followup.py:20,60`.
- Các tham số bộ phát hiện nằm rải rác: `replay.py` khai báo `LOOKBACK_S`, `SMOOTH_S`, `HOLD_S`, `MAX_GAP_S`; `followup.py` khai báo `WINDOWS`, `BASE_THRESHOLD`, `DEADLINE_S`; `evaluation.py` import lại các hằng này; `dashboard.toml` lặp lại ngưỡng và lookback mặc định.
- Hạn "phát hiện trong 15 s" có hai định nghĩa: `delay.between(0, 15)` (`followup.py:72`) và `delay <= deadline` (`data.py:261`).

## 2. Bốn bước thiết kế chiều (tr. 38–40)

Thứ tự: chọn quy trình nghiệp vụ → khai báo grain → chọn dimension → chọn fact.

### 2.1 Bus matrix (tr. 52)

Mỗi hàng là một quy trình nghiệp vụ và sẽ trở thành một fact table. Mỗi cột là một dimension dùng chung (conformed dimension).

| Quy trình nghiệp vụ → fact table | Loại fact table | `dim_session` | `dim_motor` | `dim_date` | `dim_detector_config` | `dim_calibration_scenario` | `dim_sample_profile` | `dim_quality_rule` | `dim_audit` |
|---|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Đo cảm biến → `fact_sample` | Transaction (tr. 43) | ✔ | ✔ | ✔ | | | ✔ | | ✔ |
| Tổng hợp theo giây → `fact_motor_second` | Aggregate (tr. 45) | ✔ | ✔ | ✔ | | | | | ✔ |
| Phát cảnh báo → `fact_alert_event` | Transaction | ✔ | ✔ | ✔ | ✔ | | | | ✔ |
| Đoạn lỗi → `fact_fault_episode` | Transaction, grain theo đoạn lỗi, mang mốc và lag kiểu accumulating snapshot (tr. 44, 59) | ✔ | ✔ | ✔ | ✔ | | | | ✔ |
| Chấm cấu hình → `fact_detector_eval` | Transaction, grain theo cấu hình × phiên × động cơ | ✔ | ✔ | | ✔ | | | | ✔ |
| Chọn ngưỡng → `fact_threshold_selection` | Transaction, grain theo phiên bị bỏ ra × kịch bản × lookback | ✔ | | | ✔ | ✔ | | | ✔ |
| Lỗi chất lượng dữ liệu → `fact_quality_event` | Error event schema (tr. 68, 458) | ✔ | ✔ | | | | | ✔ | ✔ |
| Độ phủ tệp → `fact_coverage` | Factless coverage (tr. 44) | ✔ | ✔ | ✔ | | | | | |

Dữ liệu là batch tĩnh, không có mốc nào được cập nhật dần. Vì vậy `fact_fault_episode` không phải accumulating snapshot đúng nghĩa. Bảng này chỉ mượn cách bố trí cột mốc và cột lag.

Kimball khuyên triển khai từng hàng một (tr. 52). Lộ trình ở mục 6 theo đúng thứ tự đó.

### 2.2 Dimension

| Dimension | Grain | Thuộc tính chính | Ghi chú kỹ thuật |
|---|---|---|---|
| `dim_session` | 1 phiên | `session_key` (surrogate), `split`, `session_id`, `description`, `operating_mode`, `session_date`, `label_status` ("Có nhãn" / "Chưa có nhãn" / "Không có mẫu" cho phiên chỉ có trong `Test conditions.xlsx`), `is_heavy_session`, `motors_declared_failed` | Khóa surrogate theo tr. 46. Cờ ghi dạng chữ để hiển thị trực tiếp (tr. 48). Cột `is_heavy_session` thay cho hằng mã cứng. |
| `dim_motor` | 1 động cơ | `motor_key`, `motor_id` 1–6, `motor_label` | SCD Type 0 vì không đổi (tr. 54). Chưa rõ vị trí khớp của từng servo; để `NULL` → "Chưa xác định" (tr. 48). |
| `dim_date` | 1 ngày | `date_key`, ngày, thứ, tuần, tháng | Chuẩn lịch theo tr. 48. Nguồn chỉ có ngày lấy từ `session_id`, không có giờ thực. |
| `dim_sample_profile` | 1 tổ hợp cờ thực sự xuất hiện | `label_state` (Bình thường / Lỗi / Chưa có nhãn), `pos_issue`, `temp_issue`, `volt_issue`, `is_gap`, `any_value_issue` | Junk dimension (tr. 49) gom 7 cờ boolean và nhãn. Chỉ chứa tổ hợp có trong dữ liệu, ước tính dưới 100 dòng. |
| `dim_detector_config` | 1 cấu hình bộ phát hiện | `config_key`, `threshold`, `lookback_s`, `smooth_s`, `hold_s`, `max_gap_s`, `deadline_s`, `is_base_config` | Một nguồn duy nhất cho lưới ngưỡng × lookback, thay cho hằng rải rác. Bảng này không chứa cờ "ngưỡng được chọn", vì ngưỡng được chọn thay đổi theo từng phiên. |
| `dim_calibration_scenario` | 1 kịch bản hiệu chỉnh | `scenario_key`, `scenario_code`, `scenario_label` ("Có phiên lớn" / "Loại phiên lớn"), `heavy_in_calibration` | Tách riêng khỏi tập đánh giá. Tập đánh giá là phép lọc theo `dim_session.is_heavy_session`. |
| `dim_quality_rule` | 1 luật chất lượng | `rule_key`, `rule_name`, `column`, `rule_type` (range/spike/gap), `bound_low`, `bound_high` | Lấy từ `sql/00_settings.sql`. |
| `dim_audit` | 1 lần build | `audit_key`, `built_at`, `git_commit`, `sql_hash`, `raw_mtime`, `rows_loaded`, `rows_flagged`, `duplicate_keys` | Audit dimension theo tr. 66 và tr. 460. Dashboard hiển thị lần build ở chân trang và thay cơ chế cảnh báo "kho cũ" hiện tại. |

Fact table không được có khóa ngoại `NULL`. Mỗi dimension có một dòng `-1 = "Không xác định"` (tr. 42).

### 2.3 Fact table

**`fact_sample`** — grain: 1 mẫu của 1 động cơ trong 1 phiên. Đây là grain nguyên tử, khoảng 320 nghìn dòng.
- Khóa: `session_key`, `motor_key`, `date_key`, `profile_key`, `audit_key`.
- Degenerate dimension (tr. 47): `sample_index`.
- Fact: `time_s`, `elapsed_s`, `dt_s`, `temperature`, `voltage`, `position`, `abs_dpos`.
- Nhiệt độ, điện áp và vị trí là số đo trạng thái. Chúng không cộng dồn theo thời gian, tương tự số dư tài khoản (tr. 42). Dashboard chỉ dùng `AVG`, `MIN`, `MAX` hoặc giá trị cuối kỳ cho các cột này, không dùng `SUM`.

**`fact_motor_second`** — aggregate gom về 1 giây × động cơ × phiên, khoảng 32 nghìn dòng.
- Fact lưu dưới dạng thành phần cộng được: `n_samples`, `temp_sum`, `temp_min`, `temp_max`, `n_temp_valid`, `temp_valid_sum`, `n_issue`, `n_fault_label`. Trung bình được tính ở tầng BI theo tr. 42.
- `temp_valid_*` chỉ tính các giá trị nằm trong [0, 100], cùng quy tắc mà replay dùng (`replay.py:31`). Nhờ vậy trung bình trên biểu đồ không bị giá trị lỗi kéo lệch.
- Bảng này giúp biểu đồ phiên nhẹ hơn 10 lần. Phần mã truy vấn chọn bảng tổng hợp hay bảng nguyên tử nằm trong một hàm duy nhất (aggregate navigation, tr. 45).

**`fact_alert_event`** — grain: 1 lần cảnh báo bật cho 1 cấu hình × phiên × động cơ.
- Fact: `alert_start_s`, `alert_end_s`, `duration_s`, `peak_rise`, `is_false_alert` (1/0 để cộng được).
- Bảng này thay cột danh sách `alert_times_s`. Phiên test không có nhãn nên `is_false_alert` để `NULL`.

**`fact_fault_episode`** — grain: 1 đoạn lỗi × cấu hình. Chỉ có ở tập train có nhãn.
Các mốc thời gian (milestone) theo tr. 44:

| Mốc | Cột thời điểm | Lag so với mốc khởi phát (tr. 59) |
|---|---|---|
| Nhãn 1 đầu tiên | `first_label_s` | 0 |
| Cảnh báo đầu tiên trong đoạn | `first_alert_s` | `lag_first_alert_s` (= `delay_s` hiện tại) |
| Trạng thái active đầu tiên | `first_active_s` | `lag_first_active_s` |
| Nhãn 1 cuối cùng | `last_label_s` | `lag_last_label_s` (= `last − first`, tức khoảng thời gian, khác với `fault_s` đã trừ khoảng hở) |

- Khi `onset_observed = false`, tức đoạn bị cắt trái và có lỗi ngay từ đầu phiên, mọi cột lag là `NULL`. Lý do: `first_label_s` khi đó chỉ là mẫu đầu tiên, không phải thời điểm khởi phát thật.
- Bộ đếm: `onset_observed`, `detected` (0/1), `detected_within_deadline` (0/1), `has_active` (0/1), `fault_s`, `active_fault_s`.
- `detected_within_deadline` có **một** định nghĩa duy nhất là `0 <= lag_first_alert_s <= deadline_s`. Định nghĩa này thay cho hai cách tính hiện có.
- Lag giữa hai mốc bất kỳ bằng hiệu hai cột lag, nên dashboard không phải tự tính.

**`fact_detector_eval`** — grain: 1 cấu hình × phiên × động cơ. Ở tập train: 23 × 6 × số cấu hình.
- Fact cộng được: `motor_hours`, `normal_motor_hours`, `alerts`, `false_alerts`, `fault_episodes`, `observed_onsets`, `detected_observed`, `episodes_with_active`, `fault_s`, `active_fault_s`, `active_normal_s`.
- Tỷ lệ là non-additive và **không lưu**. Các chỉ số `false_per_motor_hour`, `onset_recall`, `fault_state_recall` được định nghĩa một lần trong mart theo dạng `SUM(tử)/SUM(mẫu)` (tr. 42).

**`fact_threshold_selection`** — grain: 1 phiên bị bỏ ra × kịch bản hiệu chỉnh × lookback.
- Khóa: `session_key` (phiên bị bỏ ra), `scenario_key`, `config_key` (ngưỡng được chọn), `audit_key`.
- Fact: `calibration_event_f1`, `calibration_sessions`.
- Đây là kết quả của `out_of_session`, chính là `selected_thresholds.csv` và `comparison_thresholds.csv` hiện tại.

**Cách dựng lại KPI báo cáo.** View `mart_loso_kpi` làm ba bước:
1. Nối `fact_threshold_selection` với `fact_detector_eval` và `fact_fault_episode` trên `(session_key, config_key)` để lấy đúng hàng của ngưỡng được chọn cho từng phiên.
2. Lọc tập đánh giá theo `is_heavy_session` và gom nhóm theo kịch bản × lookback.
3. Tính các chỉ số:
   - Tỷ lệ: `SUM(tử)/SUM(mẫu)`.
   - `median_delay_s`, `p90_delay_s`: `quantile_cont` trên `lag_first_alert_s`. Hàm này nội suy tuyến tính giống pandas.
   - `left_censored_*`: đếm và tổng trên các đoạn có `onset_observed = false`.
   - `detected_within_15s`: `SUM(detected_within_deadline)`.

View `mart_config_kpi` thì gom thẳng `fact_detector_eval` theo `config_key`. View này dành cho trang so sánh cấu hình, nơi người dùng tự chọn một ngưỡng cố định.

**`fact_quality_event`** — error event schema, grain: 1 vi phạm luật × mẫu.
- Khóa: `session_key`, `motor_key`, `rule_key`, `audit_key`, `sample_index`.
- Fact: `observed_value`, `deviation`.
- Chỉ chứa luật áp lên từng mẫu (range, spike, gap). Luật "Khóa trùng" là số đếm toàn bảng (`10_data_quality.sql:49`), nên nó trở thành cột `duplicate_keys` trong `dim_audit`.
- Lý do làm bảng này: một định nghĩa vi phạm cho cả trang chất lượng lẫn drill-down tới mẫu. Hiệu năng không phải lý do, vì 320 nghìn dòng là nhỏ.

**`fact_coverage`** — factless coverage, grain: 1 phiên × động cơ dự kiến (31 × 6 = 186 dòng).
- Cột: `has_samples` (có ít nhất 1 mẫu), `declared_failure`. `dim_session` gồm cả phiên khai báo mà thiếu toàn bộ CSV.
- Ghép với `fact_sample` để trả lời "cặp nào thiếu dữ liệu", tức điều đã không xảy ra (tr. 44).

## 3. Kiến trúc

```mermaid
flowchart LR
  subgraph Nguon[Nguồn]
    CSV[186 CSV 10 Hz]
    XLSX[Test conditions.xlsx]
    TOML[config/detector.toml]
  end
  subgraph Back[Back room - ETL]
    STG[stg_samples<br/>= samples hiện tại]
    DQ[Màn lọc chất lượng]
    REPLAY[src/alerts/replay.py<br/>định nghĩa duy nhất]
  end
  subgraph Front[Presentation - DuckDB]
    DIM[dim_*]
    FACT[fact_*]
    MART[mart_* views<br/>KPI định nghĩa 1 lần]
  end
  CSV --> STG --> DQ --> FACT
  XLSX --> DIM
  TOML --> DIM
  STG --> REPLAY --> FACT
  DIM --> MART
  FACT --> MART
  MART --> APP[Streamlit<br/>chỉ đọc mart_*]
  MART --> EXPORT[reports/*.csv<br/>xuất ngược cho notebook]
```

Nguyên tắc:

1. Dashboard chỉ đọc các view `mart_*`. Không đọc CSV và không tự chấm cảnh báo. Hàm `alert_log` trong `data.py` sẽ bị xóa.
2. Replay viết bằng Python, được giữ và test như hiện tại, nhưng tách làm hai hàm:
   - `generate_alerts(time, temperature, config)` không cần nhãn, chạy cho cả train lẫn test;
   - `score(time, label, active)` chỉ chạy cho train.
   Hiện `score_candidates` ném lỗi khi gặp tập test (`replay.py:125`). Kết quả ghi vào các fact cảnh báo ngay trong `build_warehouse`. Xem ADR-1.
3. Thư mục `reports/` trở thành đầu ra xuất từ mart. Hiện nay chiều phụ thuộc ngược lại: dashboard phụ thuộc vào CSV báo cáo.
4. Cấu trúc file SQL mới: `sql/02_dimensions.sql`, `sql/03_facts.sql`, `sql/04_marts.sql`. Mỗi khối vẫn dùng tiêu đề `-- name:` và `QueryLibrary` hiện có.

## 4. Dashboard mới

Mỗi trang ứng với một hàng của bus matrix. Thanh lọc chung chỉ dùng thuộc tính của conformed dimension (split, chế độ vận hành, ngày, động cơ, cấu hình). Nhờ vậy, khi chuyển trang, bộ lọc vẫn giữ nghĩa (drill across, tr. 51).

| Trang | Câu hỏi trả lời | Fact chính | Hình chính |
|---|---|---|---|
| 0. Tổng quan | Quy trình chọn ngưỡng (theo kịch bản × lookback) bắt được bao nhiêu lỗi, báo sai bao nhiêu? | `mart_loso_kpi` | Hàng KPI; heatmap phiên × động cơ |
| 1. Giám sát phiên | Một phiên diễn ra thế nào? | `fact_motor_second`, `fact_alert_event` | Chuỗi nhiệt theo thời gian với dải cảnh báo; tự chuyển sang `fact_sample` khi zoom dưới 60 s |
| 2. Vòng đời đoạn lỗi *(mới)* | Từ khởi phát đến cảnh báo mất bao lâu? Đoạn nào bị bỏ sót? | `fact_fault_episode` | Biểu đồ mốc theo đoạn lỗi; phân phối `lag_first_alert_s`; tỷ lệ phát hiện trong hạn |
| 3. So sánh cấu hình | Đánh đổi ngưỡng × lookback khi giữ ngưỡng cố định | `mart_config_kpi` theo `dim_detector_config` | Đường recall theo báo sai/giờ; thanh trượt chỉ nhận giá trị có trong `dim_detector_config` |
| 4. Chất lượng dữ liệu | Luật nào vi phạm, ở đâu? Thiếu dữ liệu ở đâu? | `fact_quality_event`, `fact_coverage` | Pareto theo luật; heatmap phiên × động cơ; bảng cặp thiếu |
| 5. Phiên test | Cảnh báo trên dữ liệu chưa có nhãn | Các fact trên, lọc `label_status = "Chưa có nhãn"` | Dùng lại trang 1 và trang 3 với bộ lọc cố định; không hiện độ chính xác |
| Chân trang | Dữ liệu được build lúc nào, từ commit nào? | `dim_audit` | Một dòng thông tin |

Trang 4 cũ (Phiên test) trở thành một bộ lọc trên các trang hiện có. Cách này bỏ được một bản sao logic.

## 5. Phương án và ADR

### ADR-1: Tính fact cảnh báo ở đâu?

| Tiêu chí | A. Giữ CSV làm nguồn (hiện tại) | **B. Python replay ghi thẳng vào fact DuckDB** | C. Viết lại replay bằng SQL window |
|---|---|---|---|
| Một định nghĩa duy nhất | Không. Dashboard đang tính lại replay | Có | Có, nhưng phải viết lại logic đã test |
| Công sức | 0 | Trung bình | Cao |
| Rủi ro sai lệch với báo cáo | Cao. Đã xảy ra trước đây | Thấp. Có thể dùng lại test parity | Trung bình |
| Truy vấn theo dimension | Kém. Grain bị trộn | Tốt | Tốt |

**Quyết định: chọn B.** Lý do: giữ nguyên mã replay đã có test và chỉ đổi nơi ghi kết quả. C chỉ đáng làm khi dữ liệu lớn đến mức không còn vừa bộ nhớ của pandas.
**Hệ quả:** thời gian build tăng thêm một lượt replay trên toàn bộ lưới cấu hình. Ước tính ở mục 7.

### ADR-2: Khóa surrogate hay khóa tự nhiên?

Dữ liệu tĩnh và nhỏ, nên khóa tự nhiên `(split, session_id)` vẫn dùng được. Kimball khuyên dùng surrogate (tr. 46) vì hai lý do: có dòng "Không xác định" và khóa nối gọn hơn.
**Quyết định:** dùng surrogate kiểu `INTEGER` cho `session`, `detector_config`, `profile`, `rule` và `audit`. Cột `motor_key` giữ bằng `motor_id` vì động cơ không bao giờ đổi. Khóa tự nhiên vẫn được giữ làm thuộc tính để tra cứu.

### ADR-3: Lưới cấu hình

**Quyết định:** tạo một file duy nhất `config/detector.toml` khai báo ngưỡng, lookback, smooth, hold, max gap và hạn phát hiện. Các file `replay.py`, `followup.py`, `evaluation.py` và dashboard đều đọc từ đó.
- Giai đoạn đầu giữ **nguyên lưới 12 giá trị** để parity so được với báo cáo cũ. Thanh trượt dashboard cũng chỉ nhận 12 giá trị này.
- Lưới dày 0,5–12 bước 0,5 (24 giá trị) là một bước riêng, làm sau khi parity xanh.

**Hệ quả:** ngưỡng được chọn bằng argmax `event_f1` trên lưới, nên khi lưới dày hơn, ngưỡng chọn có thể đổi. Bước đổi lưới phải kèm báo cáo chênh lệch so với `selected_thresholds.csv`.

### ADR-4: Nhãn test có thể đến sau

`evaluation.py` vẫn nhận nhãn test về sau.
**Quyết định:** `label_status` trong `dim_session` được ghi đè theo SCD Type 1 (tr. 54). Toàn bộ kho được build lại từ đầu, nên không cần Type 2. Nếu sau này cần giữ kết quả cũ thì lấy từ `dim_audit` cùng git commit.

## 6. Lộ trình

Mỗi bước kết thúc với test xanh và dashboard cũ vẫn chạy được.

| # | Việc | Đầu ra | Điều kiện xong |
|---|---|---|---|
| 0 | Chốt bus matrix và grain (tài liệu này). Profile dữ liệu: đếm tổ hợp cờ thực tế, kiểm tra 6 tệp/phiên | Bảng profile | Người dùng duyệt |
| 1 | `config/detector.toml` (lưới 12 giá trị cũ) và `dim_*` (ADR-2, ADR-3) | `sql/02_dimensions.sql` | Test: mỗi dimension có dòng −1; khóa duy nhất; các file `replay.py`, `followup.py`, `evaluation.py` đọc hằng từ TOML mà kết quả không đổi |
| 2 | `fact_sample`, `fact_coverage`, `fact_quality_event` | `sql/03_facts.sql` | Test: số dòng `fact_sample` = `samples`; tổng vi phạm theo luật mẫu khớp `quality_rules_summary` (trừ luật khóa trùng) |
| 3 | Tách `generate_alerts`/`score`; replay ghi 4 fact cảnh báo (ADR-1); dựng `mart_loso_kpi` | Sửa `replay.py`, `followup.py` | Test parity: `mart_loso_kpi` khớp `window_comparison.csv` và `summary.csv` theo kịch bản × tập đánh giá × lookback, dung sai 1e-6, NaN ≡ NULL; `fact_threshold_selection` khớp `selected_thresholds.csv` |
| 3b | Đổi sang lưới 24 ngưỡng | `config/detector.toml` | Báo cáo chênh lệch ngưỡng chọn và KPI; người dùng duyệt |
| 4 | `fact_motor_second` và `mart_config_kpi` | `sql/04_marts.sql` | KPI chỉ định nghĩa trong SQL; mỗi KPI có test |
| 5 | Viết lại tầng dữ liệu của dashboard: `data.py` chỉ gọi `wh.query("mart_…")`; cache khóa theo mtime của file DB | `src/dashboard/data.py`, `cache.py` | `alert_log` bị xóa; `data.py` không còn tự chấm cảnh báo |
| 6 | Trang mới: Vòng đời đoạn lỗi; gộp trang Phiên test thành bộ lọc; chân trang audit | `pages/*.py` | AppTest xanh; xem bằng Playwright |
| 7 | Xuất ngược `reports/*.csv` từ mart; cập nhật README và DATA_DICTIONARY | `src/alerts/report.py` | Notebook vẫn chạy |

## 7. Ước lượng và rủi ro

**Ước lượng:**
- `fact_sample`: khoảng 320 nghìn dòng × khoảng 60 B, tức chừng 20 MB.
- `fact_motor_second`: khoảng 32 nghìn dòng.
- Lưới cấu hình: 12 ngưỡng × 2 lookback = 24 cấu hình, sau bước 3b là 48. `fact_detector_eval` chỉ có ở train: 138 cặp × 48 ≈ 6.600 dòng. `fact_fault_episode` có khoảng 19 đoạn × 48 cấu hình, chừng 900 dòng. `fact_threshold_selection` có 23 × 2 × 2 = 92 dòng.
- Replay được tính lại theo lookback (2 lần). So ngưỡng chỉ là phép so sánh vector, nên thời gian build dự kiến tăng vài giây. Cần đo ở bước 3.

| Rủi ro | Khả năng | Ảnh hưởng | Giảm thiểu |
|---|---|---|---|
| KPI mới lệch báo cáo đã nộp | Trung bình | Cao | Test parity ở bước 3 trước khi xóa đường CSV |
| Ngưỡng đã chọn đổi khi lưới dày hơn | Trung bình | Trung bình | Tách thành bước 3b riêng, có báo cáo chênh lệch; người dùng duyệt xong mới đổi lưới |
| Junk dimension có nhiều tổ hợp hơn dự kiến | Thấp | Thấp | Profile ở bước 0; nếu quá 1.000 tổ hợp thì tách cờ nhãn ra riêng |
| Làm quá tay so với dữ liệu nhỏ | Trung bình | Trung bình | Giữ `samples` làm staging; mart là view, không thêm hạ tầng mới |
| Kho cũ khi CSV thay đổi | Thấp | Trung bình | Lúc chạy, vẫn so `dim_audit.raw_mtime` với `data/raw` như `is_stale` hiện tại |
| Dashboard giữ khóa file DuckDB nên build không ghi được (Windows) | Trung bình | Trung bình | Build ghi vào file tạm rồi đổi tên (đã có), và dừng dashboard trước khi build; ghi rõ trong README |
| Test parity khó qua vì kết quả LOSO nhạy với thứ tự sắp xếp khi đồng hạng | Thấp | Trung bình | Giữ nguyên khóa sắp xếp `event_f1, tp, false_alerts, threshold` của `replay.py:158` |

**Không làm** trong vòng này: dữ liệu thời gian thực (tr. 68 và tr. 520), SCD Type 2, nhiều người dùng hoặc phân quyền.

## Skill đã dùng

- `system-design` (điều phối) và `engineering:system-design` (thiết kế lõi).
- Review: subagent `reviewer`, độc lập. Kết quả là 4 lỗi mức cao về chọn ngưỡng LOSO, kịch bản hiệu chỉnh, thứ tự lộ trình và KPI không cộng được. Cả 4 đã được sửa trong bản này.
- Dùng dự phòng: ADR viết tay thay cho `engineering:architecture`; rủi ro dùng mục 7 thay cho `operations:risk-assessment`.
