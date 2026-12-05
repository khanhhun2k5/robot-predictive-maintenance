# Robot predictive maintenance

Phân tích dữ liệu cảm biến và phát lại cảnh báo tăng nhiệt trên robot sáu động cơ.

```text
config/            # Cấu hình dashboard và ngưỡng cảnh báo
data/
  raw/
    train/         # Phiên đo huấn luyện và Test conditions.xlsx
    test/          # Phiên đo kiểm thử và Test conditions.xlsx
    sample_submission.csv
    utility.py
  processed/       # Dữ liệu sau khi làm sạch và chuẩn hóa
artifacts/
  models/          # Mô hình đã huấn luyện
pages/             # Các trang dashboard
src/
  paths.py         # Đường dẫn dùng chung
  ingestion/       # Đọc, kiểm tra và chuẩn hóa dữ liệu
  monitoring/      # Tính chỉ số và xác định tình trạng động cơ
  alerts/          # Áp dụng quy tắc và tạo cảnh báo
tests/             # Kiểm thử
```

Các tệp đo có dạng `data/raw/<train|test>/<mã phiên>/data_motor_<1–6>.csv`. Mã Python dùng các hằng đường dẫn từ `src.paths`, ví dụ `TRAIN_DATA_DIR` để đọc dữ liệu huấn luyện và `PROCESSED_DATA_DIR` để lưu dữ liệu đã xử lý.

## Chuẩn bị dữ liệu

Tải bộ dữ liệu [Robot predictive maintenance – Season 2024](https://www.kaggle.com/competitions/robot-predictive-maintenance-season-2024/data)
và đặt `train/`, `test/` và `sample_submission.csv` trong `data/raw/`.
Từ thư mục gốc dự án, tạo kho DuckDB để chạy lại các notebook.

```powershell
python -m pip install duckdb pandas numpy openpyxl
python -c "from src.ingestion.warehouse import build_warehouse; build_warehouse()"
```

## Hình và bảng báo cáo

Mọi hình được lưu hai định dạng cùng tên: PNG 300 dpi (chèn slide) và PDF vector có nhúng
phông (in báo cáo). Bảng quan trọng được lưu ở CSV UTF-8 (mở được trong Excel) và Markdown.
Phong cách chung nằm ở `src/reporting`.

| Thư mục | Nội dung | Tạo bởi |
|---|---|---|
| `reports/figures/` | Hình EDA (`1_1_sessions`, …, `6_6_by_date`) | `EDA.ipynb` |
| `reports/figures/alerts/` | Quét ngưỡng, so sánh cửa sổ, độ trễ, nhật ký phiên test | `python -m src.alerts.report` |
| `reports/alert_followup/onset_diagnostics.{png,pdf}` | Chuỗi quanh mốc khởi phát bị bỏ sót | `python -m src.alerts.followup` |
| `reports/tables/` | `eda_table_<mục>_<số>` và `alert_*` | `EDA.ipynb`, `python -m src.alerts.report` |

Thứ tự chạy lại phần cảnh báo: `src.alerts.replay` → `src.alerts.followup` →
`src.alerts.evaluation` → `src.alerts.report` (notebook `Alert_Replay.ipynb` làm theo đúng thứ tự này).

```powershell
python -m pip install duckdb pandas numpy openpyxl matplotlib seaborn scipy tabulate pytest
python -m pytest -q
```

## Dashboard

```powershell
python -m pip install streamlit plotly
streamlit run app.py
```

Cần kho `data/processed/motors.duckdb` và các CSV trong `reports/` (chạy pipeline cảnh báo ở trên trước).
Ngưỡng, cửa sổ và giá trị mặc định nằm ở `config/dashboard.toml`.

| Trang | Trả lời câu hỏi |
|---|---|
| Tổng quan | Quy tắc cảnh báo đạt bao nhiêu (leave-one-session-out), phiên–động cơ nào lỗi/bỏ sót/cảnh báo giả |
| Giám sát phiên | Nhiệt độ và mức tăng nhiệt của từng động cơ; kéo ngưỡng để phát lại cảnh báo ngay |
| Phiên test | Cảnh báo trên 8 phiên chưa có nhãn (không chấm điểm) |
| Đánh giá cảnh báo | Đánh đổi theo ngưỡng, cửa sổ 5 s và 10 s, độ trễ, ngưỡng được chọn |
| Chất lượng dữ liệu | Quy tắc vi phạm và phiên–động cơ có nhiều mẫu lỗi |

Mã nằm ở `src/dashboard/` (`data.py`, `charts.py` là hàm thuần, kiểm thử được; `cache.py` bọc
cache Streamlit). Quy tắc cảnh báo gọi thẳng `src.alerts.replay`, chỉ số đọc từ CSV báo cáo nên
khớp với bảng kết quả chính.

## Đồ thị tri thức

Mở [graph.html](graphify-out/graph.html) trong trình duyệt hoặc đọc
[báo cáo đồ thị](graphify-out/GRAPH_REPORT.md). Chạy `graphify update .`
sau khi thay đổi mã.
