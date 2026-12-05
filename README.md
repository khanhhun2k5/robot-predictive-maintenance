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

## Tiến độ:
* Chọn dataset, xử lý bằng SQL, và khám phá dữ liệu.
* Chạy một số mô hình phân tích, đang trong quá trình đánh giá.
* Đã thiết kế giao diện dashboard
* Tiếp theo: Chỉnh sửa và hoàn thiện
