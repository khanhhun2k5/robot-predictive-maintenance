# Kiểm tra các đợt bỏ sót và so sánh cửa sổ

Trong tối đa 15 giây đầu còn mang nhãn `1` của mỗi đợt ở phiên `20240325_155003`, mức tăng 5 giây lớn nhất lần lượt là 2, −1, 1, 4 và 2 trên thang nhiệt độ gốc. Cả năm đợt đều dưới ngưỡng 5. Các mẫu trong các đoạn này có nhiệt độ hợp lệ và đều tính được mức tăng 5 giây. Với cửa sổ 10 giây, chỉ đợt M5 chạm mức 5. [Biểu đồ quanh mốc khởi phát](onset_diagnostics.png) ([PDF](onset_diagnostics.pdf)) · [Dữ liệu chẩn đoán](onset_diagnostics.csv)

| Cửa sổ | Hiệu chỉnh | Phát hiện trong 15 s trên 23 phiên | Cảnh báo giả | Cảnh báo giả/giờ-động cơ | Trễ trung vị |
|---|---|---:|---:|---:|---:|
| 5 s | Có phiên lớn khi đủ điều kiện | 7/17 | 3 | 0,453 | 2,00 s |
| 5 s | Loại phiên lớn | 5/17 | 3 | 0,453 | 2,00 s |
| 10 s | Có phiên lớn khi đủ điều kiện | 6/17 | 1 | 0,151 | 2,65 s |
| 10 s | Loại phiên lớn | 6/17 | 1 | 0,151 | 2,65 s |

Giữ nguyên mỗi phiên khi hiệu chỉnh các ngưỡng. Hai cửa sổ dùng cùng thời gian giữ 0,5 giây. Ngưỡng được chọn theo F1 quy ước của lần phát lại trước, tính phát hiện trong toàn đợt. Cột 15 giây là chỉ số đánh giá bổ sung. Cửa sổ 10 giây chọn ngưỡng 8 ở mọi lượt và vẫn phát hiện 0/5 đợt có khởi phát trong phiên lớn. Việc thử cửa sổ 10 giây xuất phát từ quan sát trên kho hiện có, nên cần phiên có nhãn mới để xác nhận lựa chọn cửa sổ. [Kết quả theo phạm vi đánh giá](window_comparison.csv) · [Các ngưỡng được chọn](comparison_thresholds.csv) · [Chi tiết từng đợt](comparison_episodes.csv)

Quy tắc gốc 5 giây, ngưỡng 5, phát 8 cảnh báo trên 6 trong số 8 phiên `test` của DuckDB. Các phiên này chưa có nhãn. Nhật ký có đủ 48 cặp phiên–động cơ và mốc bật theo giây từ đầu phiên để đối chiếu khi có nhãn. [Nhật ký phát lại](unlabeled_replay.csv)

Chạy lại từ thư mục gốc dự án bằng `python -m src.alerts.followup`.
