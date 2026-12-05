# Hệ thống thiết kế — Dashboard cảnh báo sớm nhiệt động cơ

Token: [design-tokens.json](design-tokens.json) (nguồn duy nhất). Xem trước: [design-preview.html](design-preview.html).
Lý do tâm lý học của từng quyết định: [../dashboard_v3_canh_bao_som.md](../dashboard_v3_canh_bao_som.md) mục 4.

## Hướng thẩm mỹ: "phòng điều khiển yên lặng"

Dashboard dùng **nền tối và xám trung tính** làm mặc định. Màu chỉ xuất hiện khi có việc cần
làm. Hướng này theo nguyên tắc high-performance HMI (ISA-101): màn hình bình thường phải
"nhàm chán", để bất thường nổi lên mà người xem không phải tìm.

- Nền tối giảm chói khi phải nhìn màn hình suốt ca. Màu trạng thái trên nền tối cũng có độ
  tương phản cao hơn: critical đạt 3,98 : 1 và warning đạt 9,68 : 1 trên `#191919`.
- Dashboard không dùng gradient, kính mờ hay bóng đổ trang trí. Mỗi viền và mỗi màu đều mang
  một nghĩa.

## Màu

| Vai trò | Token | Hex | Dùng khi |
|---|---|---|---|
| Nền trang | `surface.page` | `#0e1013` | Toàn trang |
| Thẻ, biểu đồ | `surface.card` | `#191919` | Mọi khung chứa số và biểu đồ |
| Chữ chính / phụ | `ink.primary` / `ink.secondary` | `#efefef` / `#9c9c9c` | Không bao giờ tô chữ bằng màu series |
| Bình thường | `status.normal` | `#8a8f98` | **Xám, không phải xanh lá**: bình thường phải chìm xuống nền |
| Theo dõi | `status.watch` | `#fbb315` | Chữ trên nền vàng dùng `#0b0b0b` |
| Cảnh báo | `status.alert` | `#f18a59` | |
| Nguy hiểm | `status.critical` | `#dc3c3d` | Mỗi màn hình có nhiều nhất một vùng đỏ lớn (băng tóm tắt) |
| Mất tín hiệu | `status.offline` | `#9887ef` | Tím, cố ý nằm ngoài dải nóng–lạnh: đây là lỗi dữ liệu, không phải lỗi nhiệt |
| Đạt / đã xác nhận | `status.good` | `#0aac23` | Chỉ cho KPI đạt mục tiêu và cảnh báo đã xác nhận |
| Động cơ 1–6 | `motor.1…6` | 6 bước tối của palette `dataviz` | Danh tính động cơ, cố định trên mọi trang |

Kiểm định (chạy `validate_palette.js --mode dark`, nền `#191919`): 6 màu động cơ đều PASS cả 5
phép kiểm. ΔE CVD kề nhau tệ nhất là 10,1 (≥ 8) và ΔE mắt thường tệ nhất là 21,1 (≥ 15). Màu
trạng thái là bộ status đã kiểm định của `dataviz`, và luôn đi kèm **icon + chữ**.

**Quy tắc nhấn mạnh.** Biểu đồ nhiều động cơ vẽ đường bình thường bằng `chart.deemphasis`
dày 1,2 px. Đường của động cơ ở mức ≥ Theo dõi dùng màu động cơ và dày 3 px.

## Chữ và số

| Cấp | Cỡ | Dùng cho |
|---|---|---|
| Hero | 56 px đậm | Số lượng động cơ đang có vấn đề (băng trên cùng) |
| Tile | 40 px đậm | Nhiệt hiện tại trong ô động cơ |
| KPI | 32 px | Thẻ chỉ số trang phân tích |
| Tiêu đề | 18 px | Tiêu đề khối, viết thành câu hỏi nghiệp vụ |
| Thân | 14 px | |
| Nhãn | 12 px, `ink.secondary` | Đơn vị, chú thích trục |

Định dạng số:

| Loại | Định dạng |
|---|---|
| Nhiệt độ | `42 °C` (số nguyên, đúng độ phân giải cảm biến) |
| Mức tăng | `+3,4 °C/5 s` (luôn có dấu) |
| Tỷ lệ | `12 %` (bỏ phần thập phân khi ≥ 10 %) |
| Thời lượng | `45 s`, `3 ph 20 s`, `1,6 giờ` |
| Số đếm | `320.796` (dấu chấm phân nghìn kiểu Việt Nam) |
| Giá trị không có | `—` (không ghi "NaN") |

Cột số trong bảng dùng `tabular-nums` để các chữ số thẳng hàng.

## Icon (Material Symbols, sẵn trong Streamlit)

| Nghĩa | Icon |
|---|---|
| Bình thường / Theo dõi / Cảnh báo / Nguy hiểm / Mất tín hiệu | `check_circle` / `visibility` / `warning` / `local_fire_department` / `sensors_off` |
| Trang 1–8 | `emergency_home`, `monitor_heart`, `receipt_long`, `target`, `trending_up`, `precision_manufacturing`, `fact_check`, `account_tree` |
| Nhiệt độ, tăng nhiệt, ETA | `device_thermostat`, `trending_up`, `timer` |
| Phát / dừng / tốc độ | `play_arrow`, `pause`, `speed` |
| Xác nhận | `task_alt` |

## Khoảng cách và hình khối

Lưới 4 px: 4 · 8 · 12 · 16 · 24 · 32. Thẻ bo góc 10 px, đầu cột 4 px, viền 1 px `surface.border`.
Ô động cơ ở mức ≥ Cảnh báo có viền trái 6 px màu mức. Ô vừa đổi mức có thêm nhãn "MỚI" trong 10 s.

## Dấu (mark) trên biểu đồ

Theo `dataviz/marks-and-anatomy`:
- Đường dày 2 px. Đường nhấn dày 3 px, đường nền dày 1,2 px.
- Marker ≥ 8 px. Giữa các thanh có khe 2 px.
- Lưới mảnh `#303030`.
- Mỗi biểu đồ có một trục y. Không dùng trục kép.
- Biểu đồ có ≥ 2 series thì có chú giải. Khi ≤ 4 series thì ghi tên trực tiếp lên đường.
- Mọi biểu đồ có hover (crosshair cho đường, tooltip cho thanh/ô). Bộ lọc nằm một hàng phía trên.

## Hình xuất báo cáo

Nút "Tải hình" xuất PNG 300 dpi và PDF vector theo `scientific-figure-making`
(`src/reporting/style.py`), dùng nền trắng và cùng màu động cơ để in ra vẫn khớp với dashboard.
