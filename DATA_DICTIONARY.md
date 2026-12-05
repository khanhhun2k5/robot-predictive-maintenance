# Từ điển dữ liệu giám sát động cơ điện

Bộ dữ liệu ghi lại vị trí, nhiệt độ và điện áp của sáu động cơ servo trên robot ArmPi FPV. Các đoạn nhiệt độ tăng bất thường được mô phỏng và gán nhãn để phục vụ bài toán phát hiện lỗi. Tần số thu danh định là 10 Hz, tương ứng khoảng 0,1 giây giữa hai mẫu. [Mô tả chính thức của Kaggle](https://www.kaggle.com/competitions/robot-predictive-maintenance-season-2024)

## 1. Danh mục nguồn

| Đường dẫn | Một dòng biểu diễn | Quy mô |
|---|---|---:|
| `data/raw/train/<session_id>/data_motor_<n>.csv` | Một mẫu đo của một động cơ trong một phiên huấn luyện | 23 phiên, 138 tệp, 235.854 mẫu |
| `data/raw/test/<session_id>/data_motor_<n>.csv` | Một mẫu đo của một động cơ trong một phiên kiểm thử | 8 phiên, 48 tệp, 84.942 mẫu |
| `data/raw/train/Test conditions.xlsx` | Mô tả một phiên huấn luyện và cờ lỗi cấp phiên của sáu động cơ | 23 dòng |
| `data/raw/test/Test conditions.xlsx` | Mô tả một phiên kiểm thử | 8 dòng |
| `data/raw/sample_submission.csv` | Một mẫu thời gian của phiên kiểm thử, với sáu cột dự đoán tương ứng sáu động cơ | 14.157 dòng |

Các số dòng trong bảng tính phần nội dung sau tiêu đề. `data/raw/utility.py` là mã hỗ trợ do nguồn dữ liệu cung cấp. [Trang dữ liệu Kaggle](https://www.kaggle.com/competitions/robot-predictive-maintenance-season-2024/data)

## 2. Tệp đo `data_motor_<n>.csv`

| Cột nguồn | Kiểu dữ liệu khi đọc | Ý nghĩa và quy ước |
|---|---|---|
| `time` | Số thực | Mốc đo theo trục thời gian nguồn. Lấy hiệu với mốc đầu phiên để hiển thị thời gian đã trôi qua theo giây. Tệp không ghi mốc lịch hay múi giờ. |
| `position` | Số nguyên | Giá trị vị trí do servo trả về. Giữ thang đo gốc khi chưa xác minh được quy đổi sang độ. |
| `temperature` | Số nguyên | Giá trị nhiệt độ do servo trả về, bao gồm đoạn tăng nhiệt được mô phỏng. Tiêu đề CSV không ghi đơn vị. |
| `voltage` | Số nguyên | Giá trị điện áp do servo trả về. Giữ thang đo gốc khi chưa xác minh được hệ số quy đổi. |
| `label` | Số nguyên có thể rỗng | `0` là mẫu bình thường, `1` là mẫu thuộc đoạn tăng nhiệt bất thường. Tập `train` có nhãn cho toàn bộ mẫu. Tập `test` để trống toàn bộ cột. |

`session_id` lấy từ tên thư mục, ví dụ `20240105_164214`. Đọc mã dưới dạng chuỗi. `motor_id` lấy từ hậu tố số trong tên tệp, nhận giá trị từ `1` đến `6`.

## 3. Bảng điều kiện thử nghiệm `Test conditions.xlsx`

Cả hai tệp dùng sheet `Sheet1`. Ghép `Test id` với `session_id` trong cùng tập dữ liệu. Mỗi mã xuất hiện đúng một lần trong bảng điều kiện của tập tương ứng.

| Cột nguồn | Tập có cột | Kiểu dữ liệu | Ý nghĩa |
|---|---|---|---|
| `Test id` | `train`, `test` | Chuỗi | Mã phiên, khớp với tên thư mục chứa các tệp đo. |
| `Description` | `train`, `test` | Chuỗi | Chế độ vận hành trong phiên, ví dụ `Not moving`, `Moving one motor` hoặc `Transfer goods`. |
| `Motor_1_failure` … `Motor_6_failure` | `train` | Số nguyên có thể rỗng | `1` đánh dấu động cơ có ít nhất một mẫu `label = 1` trong phiên. Trong bản dữ liệu hiện có, 17 ô mang giá trị `1` đều khớp với CSV và 121 ô trống tương ứng với các tệp chỉ có nhãn `0`. |

## 4. Mẫu nộp `sample_submission.csv`

| Cột nguồn | Kiểu dữ liệu | Ý nghĩa |
|---|---|---|
| `idx` | Số nguyên | Chỉ số dòng dùng để nộp kết quả Kaggle, liên tục từ `0` đến `14156`. |
| `data_motor_1_label` … `data_motor_6_label` | Số nguyên | Sáu cột dành cho dự đoán `0` hoặc `1`. Giá trị `-1` trong tệp mẫu là chỗ điền dự đoán. |
| `test_condition` | Chuỗi | Mã phiên kiểm thử, khớp với `Test id` của tập `test`. |

## 5. Quy ước dùng trên dashboard

| Trường đề xuất | Kiểu dữ liệu | Cách xác định |
|---|---|---|
| `split` | Chuỗi | `train` hoặc `test`, lấy từ thư mục nguồn. |
| `session_id` | Chuỗi | Tên thư mục phiên. |
| `motor_id` | Số nguyên | Số động cơ lấy từ tên tệp. |
| `sample_index` | Số nguyên | Thứ tự bản ghi gốc trong tệp động cơ, bắt đầu từ `0`. |
| `elapsed_s` | Số thực | `time` tại mẫu hiện tại trừ `time` ở mẫu đầu tiên của phiên. |

- Dùng `(split, session_id, motor_id, sample_index)` để định danh mẫu. Sáu tệp trong mỗi phiên hiện có cùng chuỗi mốc đo. Kiểm tra điều kiện này trước khi ghép các động cơ theo thứ tự mẫu với dữ liệu bổ sung.
- Giữ nhãn trống ở tập `test` và hiển thị **Chưa có nhãn**. Báo cáo đánh giá chỉ dùng các mẫu có nhãn `0` hoặc `1`.
- Dữ liệu gốc có giá trị vị trí và điện áp âm, đồng thời có giá trị nhiệt độ trên 100 theo thang gốc. Gắn cờ chất lượng trước khi dùng các giá trị này cho cảnh báo. Các khoảng lọc minh họa trong `utility.py` phục vụ tiền xử lý của ví dụ Kaggle. Ngưỡng cảnh báo của dự án cần được cấu hình riêng.

## 6. Bảng cảnh báo sớm trong kho (`sql/04_alert_facts.sql`)

Tính từ `samples` bằng cùng mã với dashboard trực tiếp (`src/live/engine.py`), nên số trên
trang lịch sử và trang trực tiếp luôn khớp. Không chia train/test: cột `split` chỉ để nối
`dim_session`. Số dòng ghi ở đây là của kho build từ bộ dữ liệu đầy đủ.

| Bảng | Loại | Grain (1 dòng =) | Số dòng | Ghi chú |
|---|---|---|---|---|
| `fact_motor_second` | Aggregate fact | 1 giây × phiên × động cơ | 32.460 | Tổng/đếm cộng được: `n_samples`, `temp_valid_sum`, `n_watch`, `n_alarm`, `n_issue`; `level_max`, `rise_max` là max trong giây. |
| `fact_alert_event` | Transaction fact | 1 lần báo động (mức Cảnh báo/Nguy hiểm liên tục) | 18 | Cấu hình gốc. `is_false_alert` = 1/0, NULL nếu phiên chưa có sổ sự cố. `alert_count` = 1 để cộng. |
| `fact_fault_episode` | Accumulating snapshot | 1 đoạn sự cố × ngưỡng | 228 | Mốc khởi phát, lần báo động đầu, độ trễ; `detected_within_deadline` dùng cho KPI "bắt kịp ≤ 15 s". |
| `fact_detector_eval` | Periodic snapshot | 1 ngưỡng × phiên × động cơ | 2.232 | Số đếm cộng được (giờ-động cơ, báo động, báo giả, khởi phát quan sát được); tỷ lệ tính SUM/SUM ở tầng BI. |
| `fact_forecast_eval` | Aggregate fact | 1 phiên × động cơ | 186 | Tổng sai số tuyệt đối của dự báo 30 s và của mốc "giữ nguyên"; `n_covered` cho độ phủ dải 80 %. |
| `dim_motor_limit` | Outrigger của `dim_motor` | 1 động cơ | 6 | Giới hạn nhiệt từ `config/detector.toml` (`[severity] temp_limit`). |
| `mart_detector_kpi` | View | 1 cấu hình ngưỡng | 12 | Bắt kịp, báo giả/giờ-động cơ, trung vị và P90 độ trễ, tỷ lệ thời gian Theo dõi; chỉ phiên có nhãn. |
| `mart_session_motor` | View | 1 phiên × động cơ | 186 | Nguồn của trang Sức khỏe động cơ và heatmap phiên × động cơ. |

Mức nghiêm trọng (`level`): 0 Bình thường, 1 Theo dõi, 2 Cảnh báo, 3 Nguy hiểm, 4 Mất tín hiệu.
Định nghĩa từng mức ở `docs/dashboard_v3_canh_bao_som.md` mục 2.

Lưu ý về mức 4 (Mất tín hiệu): trong kho, mức này chỉ ghi khi giá trị đo nằm ngoài [0, 100] liên tục
≥ `stale_s`. Trên trang trực tiếp còn thêm trường hợp **không có mẫu mới** quá `stale_s` (bộ ghi dừng,
đứt cáp). Khoảng hở dữ liệu trong lịch sử vì vậy không xuất hiện ở mức 4 của `fact_motor_second`.

Nằm **trên giới hạn liên tục `over_limit_hold_s` (20 s)** thì lên mức 3, kể cả khi nhiệt tăng chậm (nóng do hệ thống).
Một đợt liên tục trên giới hạn là một sự cố: đã lên mức 2 thì giữ ít nhất mức 2 cho tới khi xuống dưới giới hạn.
Build lại kho với luật này vẫn ra đúng 18 báo động, cùng số báo giả, recall và độ trễ. Chỉ 3 báo động dài thêm 0,4–8,3 s.

## 7. Dữ liệu mô phỏng (bản sao số)

Không lưu trong kho và không sửa `data/raw`. Dữ liệu được sinh khi chạy, từ tham số ước lượng trên `samples`
(`src/twin/calibrate.py`). Cột giống phiên thật: `motor_id, t, temperature` (số nguyên °C), `voltage` (mV), `position`.
Nhãn sự cố là **trạng thái ẩn** của nhà máy mô phỏng. Bộ tư vấn không đọc được nó; trang Điều hành chỉ hiện ra sau khi lệnh đã được chấm.
`python -m src.twin.evaluate` ghi `reports/twin/policy_episodes.csv` (1 dòng = 1 ca × chính sách) và
`policy_actions.csv` (1 dòng = 1 lệnh, kèm phán quyết và nguyên nhân thật).
