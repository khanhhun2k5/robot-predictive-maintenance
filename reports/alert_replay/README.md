# Phát lại cảnh báo tăng nhiệt

[Bảng theo phiên và động cơ](by_session_motor.csv) có 276 dòng, gồm 23 phiên có nhãn, 6 động cơ mỗi phiên và 2 cách hiệu chỉnh. `alert_times_s` ghi mọi mốc bật theo số giây từ đầu phiên. Ô trống biểu thị trường hợp không có mốc hoặc chỉ số tương ứng.

## Kết quả khi giữ nguyên phiên để đánh giá

| Phiên dùng khi hiệu chỉnh | Phiên đánh giá | Phát hiện trên số đợt có khởi phát | Cảnh báo giả | Cảnh báo giả/giờ-động cơ | Độ trễ trung vị (s) |
|---|---|---:|---:|---:|---:|
| Có phiên 20240325_155003 nếu thuộc tập hiệu chỉnh | Cả 23 phiên | 7/17 | 3 | 0,453 | 2,00 |
| Loại phiên 20240325_155003 | Cả 23 phiên | 5/17 | 3 | 0,453 | 2,00 |
| Có phiên 20240325_155003 | 22 phiên còn lại | 7/12 | 3 | 0,547 | 2,00 |
| Loại phiên 20240325_155003 | 22 phiên còn lại | 5/12 | 3 | 0,547 | 2,00 |
| Hiệu chỉnh bằng 22 phiên còn lại | Chỉ phiên 20240325_155003 | 0/5 | 0 | 0 | — |

Phiên `20240325_155003` chứa 15.329/17.063 mẫu lỗi (89,84%). Khi bỏ phiên này khỏi phần hiệu chỉnh, ngưỡng tăng từ 5 lên 6 ở hai lượt giữ lại phiên `20240503_163963` và `20240503_164675`. Mỗi lượt mất một đợt phát hiện. Ở hai động cơ bắt đầu phiên với nhãn `1` (M2 và M4 của `20240325_155003`), cảnh báo hoạt động trong 0% thời gian lỗi ở cả hai cách hiệu chỉnh. Các chuỗi này có mặt trong chỉ số trạng thái và để trống độ trễ.

Mốc bật ở bảy đợt phát hiện của cấu hình có phiên lớn nằm từ 1,50 đến 6,24 giây sau khi nhãn chuyển `0 → 1`. Trong phép quét ngưỡng trên dữ liệu hiện có, ngưỡng 5 tối đa hóa điểm F1 theo đợt ở cả hai phạm vi dữ liệu. Ngưỡng 6 giảm từ 3 cảnh báo giả xuống 0 trên 6,62 giờ-động cơ và giảm số phát hiện từ 7 xuống 5. Có thể dùng 5 làm ngưỡng ứng viên để thử trên phiên mới. [Bảng quét ngưỡng](threshold_tradeoffs.csv)

## Cách phát lại và chấm điểm

- Mỗi lượt giữ lại nguyên một phiên với cả sáu động cơ rồi chọn ngưỡng từ các phiên còn lại. Khi phiên giữ lại là `20240325_155003`, hai kịch bản dùng chung 22 phiên hiệu chỉnh. Mỗi ngưỡng được thử trên cả phiên, với trạng thái cảnh báo khởi tạo riêng cho từng động cơ. Tám phiên `test` của DuckDB chưa có nhãn nên nằm ngoài bài đánh giá này. [Ngưỡng theo lượt](selected_thresholds.csv)
- Điểm tăng nhiệt tại mẫu hiện tại bằng trung vị nhiệt độ trong cửa sổ lùi 1 giây trừ trung vị đã có tại mẫu gần nhất ở hoặc trước mốc cách 5 giây. Mỗi trung vị cần ít nhất ba mẫu hợp lệ. Dùng khoảng nhiệt độ 0–100 theo cấu hình kho và bỏ mẫu ngoài khoảng khỏi trung vị. Khoảng hở trên 1 giây đặt lại lịch sử. Bật cảnh báo khi mức tăng đạt ngưỡng liên tục ít nhất 0,5 giây và tắt khi điều kiện mất. Ngưỡng tính theo thang nhiệt độ gốc.
- Một đợt là một đoạn liên tiếp có nhãn `1`. Với khởi phát có mốc `0 → 1`, lần bật đầu tiên trong đợt được tính là phát hiện và độ trễ là số giây từ mốc khởi phát đến lần bật đó. Nếu cảnh báo đã bật trước khởi phát, thời gian trùng nhãn `1` được tính cho chỉ số trạng thái. Cột `first_active_in_episode_s` ghi chồng lấp đầu tiên với trạng thái lỗi. [Chi tiết từng đợt](episodes.csv)
- Mỗi lần bật tại mẫu nhãn `0` tính một cảnh báo giả. Giờ-động cơ là tổng thời lượng quan sát của từng động cơ, bỏ khoảng hở trên 1 giây. Bảng cũng có tỷ lệ tính riêng trên giờ mang nhãn `0`. Mỗi khoảng giữa hai mẫu được gán nhãn và trạng thái của mẫu đầu khoảng. [Tổng hợp chỉ số](summary.csv)
- Chọn ngưỡng theo điểm F1 quy ước `2 × TP / (số khởi phát quan sát được + TP + số cảnh báo giả)`, với TP là số đợt có khởi phát phát hiện được. Các lần bật lặp trong một đợt và các lần bật trong đợt đã có nhãn `1` ở đầu phiên không tham gia điểm này. Khi hòa, ưu tiên nhiều đợt phát hiện, ít cảnh báo giả rồi ngưỡng cao hơn. Bảng quét ngưỡng mô tả kết quả trên dữ liệu dùng để hiệu chỉnh. Bảng kết quả chính đo từng phiên với ngưỡng chọn từ các phiên khác.

Chạy lại từ thư mục gốc dự án. Lệnh mở DuckDB ở chế độ chỉ đọc.

```powershell
python -m src.alerts.replay
```
