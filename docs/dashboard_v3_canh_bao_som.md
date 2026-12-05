# Dashboard v3 — Cảnh báo sớm quá nhiệt động cơ robot

Tài liệu thiết kế cho bản dashboard đưa vào vận hành. Bản này kế thừa mô hình chiều Kimball
ở [ke_hoach_dashboard_v2.md](ke_hoach_dashboard_v2.md) (bước 1–2 đã xong) và thay đổi ba điểm:

1. **Không chia train/test.** 31 phiên là một lịch sử vận hành liên tục của một robot. Nhãn lỗi
   (có ở 23 phiên) được coi là *sổ sự cố đã ghi nhận*, dùng để đối chiếu chất lượng cảnh báo.
   Nhãn không dùng để huấn luyện. Không có bước chọn ngưỡng LOSO nào nằm trong dashboard.
2. **Dashboard động.** Trang vận hành chạy theo đồng hồ thật, mỗi giây đọc dữ liệu mới, phân
   mức và dự báo lại. Nguồn dữ liệu là một giao diện chung, có hai bản cài đặt:
   - *Phát lại lịch sử*: nối 31 phiên thành một ca làm việc liên tục, chạy ở tốc độ 1×–20×;
   - *Thư mục trực tiếp*: đọc đuôi các tệp `data_motor_<k>.csv` mà bộ ghi của robot đang ghi.
3. **Cảnh báo theo mức** thay cho bật/tắt một ngưỡng. Mỗi động cơ có dự báo nhiệt 60 s tới và
   thời gian còn lại đến giới hạn (ETA).

## 1. Nghiệp vụ

### 1.1 Quy trình (business process)

```mermaid
flowchart LR
  A[Robot chạy ca] --> B[Cảm biến servo 10 Hz<br/>nhiệt, điện áp, vị trí]
  B --> C[Bộ ghi CSV]
  C --> D[Phân mức + dự báo<br/>mỗi giây]
  D -->|Theo dõi| E[Người vận hành để ý]
  D -->|Cảnh báo| F[Giảm tải / tạm dừng trục]
  D -->|Nguy hiểm| G[Dừng robot, gọi bảo trì]
  F & G --> H[Xác nhận cảnh báo<br/>ghi nhật ký]
  H --> I[Kỹ sư xem lại:<br/>hiệu quả, xu thế, chất lượng dữ liệu]
  I -->|Chỉnh giới hạn| D
```

| Bước | Người dùng | Câu hỏi | Trang |
|---|---|---|---|
| Giám sát ca | Người vận hành | Động cơ nào cần xử lý **ngay**? | 1. Trung tâm cảnh báo |
| Chẩn đoán | Người vận hành, kỹ thuật viên | Nhiệt đang đi về đâu, bao lâu nữa chạm giới hạn? | 2. Chi tiết động cơ |
| Xử lý, bàn giao ca | Trưởng ca | Đã có những cảnh báo nào, đã xác nhận chưa? | 3. Nhật ký sự cố |
| Đánh giá luật | Kỹ sư bảo trì | Luật bắt kịp bao nhiêu sự cố, báo giả bao nhiêu? | 4. Hiệu quả cảnh báo |
| Kế hoạch bảo trì | Kỹ sư bảo trì | Nhiệt tăng theo ngày, theo giờ, theo chế độ chạy? | 5. Xu thế & dự báo |
| Ưu tiên thiết bị | Quản lý bảo trì | Động cơ nào yếu nhất, chế độ nào gây nóng? | 6. Sức khỏe động cơ |
| Tin cậy dữ liệu | Kỹ sư dữ liệu | Số liệu có đáng tin không, lỗi ở đâu? | 7. Chất lượng dữ liệu |
| Vận hành kho | Kỹ sư dữ liệu | Pipeline chạy lúc nào, mỗi tầng bao nhiêu dòng? | 8. Kho & pipeline |

### 1.2 Cây chỉ số (KPI tree)

```mermaid
flowchart TD
  ROOT[Không để động cơ<br/>quá nhiệt mà không biết trước]
  ROOT --> R1[Bắt kịp sự cố]
  ROOT --> R2[Không làm phiền vô ích]
  ROOT --> R3[Báo đủ sớm để xử lý]
  ROOT --> R4[Dữ liệu tin cậy]
  R1 --> K1[% sự cố được cảnh báo ≤ 15 s]
  R1 --> K2[Số sự cố bỏ sót]
  R2 --> K3[Báo giả / giờ-động cơ]
  R2 --> K4[% thời gian ở mức Theo dõi]
  R3 --> K5[Độ trễ trung vị từ khởi phát]
  R3 --> K6[ETA dự báo đến giới hạn]
  R3 --> K7[Sai số dự báo 30 s MAE]
  R4 --> K8[% mẫu hợp lệ]
  R4 --> K9[Cặp phiên–động cơ thiếu dữ liệu]
```

Mọi tỷ lệ được tính dưới dạng `SUM(tử) / SUM(mẫu)` từ fact cộng được (Kimball tr. 42).

## 2. Mô hình phân mức

Tham số nằm ở `config/detector.toml`, mục `[severity]` và `[forecast]`.

| Mức | Icon | Điều kiện (xét theo thứ tự, mức cao nhất thắng) | Hành động |
|---|---|---|---|
| **Mất tín hiệu** | `sensors_off` | Không có mẫu mới quá `stale_s` = 3 s, hoặc nhiệt ngoài [0, 100] | Kiểm tra cáp/bộ ghi |
| **Nguy hiểm** | `local_fire_department` | Nhiệt ≥ giới hạn động cơ **và** vẫn đang tăng (mức tăng ≥ `watch_rise`) | Dừng robot |
| **Cảnh báo** | `warning` | Luật đã kiểm chứng: mức tăng 5 s ≥ 5 đơn vị, giữ 0,5 s (`replay.alert_state`) | Giảm tải |
| **Theo dõi** | `visibility` | Mức tăng ≥ `watch_rise` = 2,5 giữ liên tục `watch_hold_s` = 2 s | Để ý |
| **Bình thường** | `check_circle` | Còn lại | — |

- Giới hạn từng động cơ là phân vị 99,5 % của mọi mẫu hợp lệ trong lịch sử (không dùng nhãn):
  `[66, 41, 47, 51, 55, 40]` °C. Kỹ sư chỉnh trực tiếp trong TOML.
- Mức "Nguy hiểm" cần thêm điều kiện "đang tăng", vì động cơ 1 và 5 có thể đứng yên lâu ở
  sát giới hạn mà không có sự cố. Nếu thiếu điều kiện này, dashboard sẽ đỏ liên tục và gây
  mỏi báo động (xem 4.2).
- Có **trễ hồi (hysteresis)**: đã lên mức thì phải giữ `clear_s` = 5 s dưới điều kiện mới hạ
  mức. Nhờ vậy ô không nhấp nháy khi tín hiệu dao động quanh ngưỡng.

### Dự báo (không cần huấn luyện)

Mô hình Holt **xu hướng tắt dần** (damped trend; α = 0,5, β = 0,05, φ = 0,95) chạy trên chuỗi
trung vị 1 s. Mô hình cập nhật trực tuyến mỗi giây nên không có tập huấn luyện. Dải tin cậy
80 % lấy từ độ lệch chuẩn sai số một bước trong 90 s gần nhất × √h. Chất lượng được đánh giá
bằng *rolling-origin*: tại mỗi giây, dự báo 30 s tới rồi so với giá trị thật 30 s sau, đặt cạnh
mốc "giữ nguyên" (naive). Đây là cách đo trung thực cho mô hình trực tuyến, không cần chia tập.

**Kết quả trung thực** (25.908 lần dự báo trên 31 phiên): MAE 1,02 °C, gần bằng mốc giữ nguyên
(1,02 °C; kỹ năng ≈ 0,6 %); độ phủ dải 80 % đạt 77 %. Holt thường (φ = 1) còn kém hơn mốc
(MAE 1,41). Lý do: nhiệt servo tăng theo bậc rồi chững lại, nên ngoại suy xu hướng ít lợi.

Hệ quả thiết kế: **ETA và nón dự báo chỉ để hiển thị tham khảo** (ETA ≤ `eta_show_s` = 120 s
mới hiện số), **không kích hoạt mức nào**. Mức Theo dõi chỉ dựa trên mức tăng đã quan sát.
Nhờ vậy thời gian ở mức Theo dõi giảm từ 6,3 % xuống 0,7 % thời gian vận hành (chống mỏi báo
động), trong khi luật Cảnh báo đã kiểm chứng giữ nguyên.

## 3. Kiến trúc

```mermaid
flowchart LR
  subgraph L0[Nguồn - landing zone]
    RAW[data/raw/**/data_motor_k.csv<br/>lịch sử]
    LIVE[data/live/&lt;robot&gt;/data_motor_k.csv<br/>bộ ghi đang ghi]
    XLSX[Test conditions.xlsx]
    TOML[config/detector.toml]
  end
  subgraph L1[Staging]
    STG[samples, conditions<br/>+ 7 cờ chất lượng]
  end
  subgraph L2[Kho chiều - DuckDB]
    DIM[8 dim_*]
    FACT[fact_sample, fact_coverage,<br/>fact_quality_event]
    FA[fact_alert_event<br/>fact_fault_episode<br/>fact_motor_second]
    MART[mart_* view]
  end
  subgraph L3[Ứng dụng]
    ENG[src/live<br/>phân mức + dự báo]
    APP[Streamlit 8 trang]
  end
  RAW --> STG --> DIM & FACT
  XLSX --> DIM
  TOML --> DIM & ENG
  STG --> ENG --> FA
  FACT & FA & DIM --> MART --> APP
  LIVE --> ENG
  RAW -. phát lại .-> ENG
  ENG --> APP
```

- **Một định nghĩa duy nhất**: trang trực tiếp, bước build kho và trang phân tích đều gọi
  `src.live.engine`. Engine này lại gọi `src.alerts.replay.temperature_rise / alert_state / evaluate`.
- **`fact_alert_event`**, grain: 1 lần lên mức ≥ Cảnh báo × phiên × động cơ, ở cấu hình gốc. Fact
  gồm `start_s`, `end_s`, `duration_s`, `peak_level`, `peak_temp`, `peak_rise`, `is_false_alert`
  (`NULL` khi phiên chưa có nhãn).
- **`fact_fault_episode`**, grain: 1 đoạn lỗi đã ghi nhận. Bảng có các mốc khởi phát → cảnh báo
  đầu → hết lỗi, kèm lag tương ứng (kiểu accumulating snapshot, tr. 44).
- **`fact_motor_second`**, grain: 1 giây × động cơ × phiên. Đây là aggregate gồm các thành phần
  cộng được (`n`, `temp_sum`, `temp_max`, `n_issue`, `n_fault`, `level_max`) và là nguồn cho
  mọi biểu đồ xu thế.
- Trang "Hiệu quả cảnh báo" cho kéo ngưỡng để xem kịch bản giả định (what-if). Nó chạy lại
  engine trên toàn bộ lịch sử có nhãn (cache theo ngưỡng, dưới 2 s). Số liệu ở cấu hình gốc
  phải khớp `fact_alert_event`, và có test kiểm tra điều này.

## 4. Thiết kế dashboard theo tâm lý học nhận thức

### 4.1 Số trang: 8, chia 3 nhóm

| Nhóm (thanh điều hướng) | Trang | Nhịp dùng |
|---|---|---|
| Vận hành — *trực tiếp* | 1 Trung tâm cảnh báo · 2 Chi tiết động cơ · 3 Nhật ký sự cố | Mỗi giây |
| Phân tích — *lịch sử* | 4 Hiệu quả cảnh báo · 5 Xu thế & dự báo · 6 Sức khỏe động cơ | Mỗi tuần |
| Dữ liệu | 7 Chất lượng dữ liệu · 8 Kho & pipeline | Khi build |

- **Định luật Hick**: thời gian chọn tăng theo log số lựa chọn. Mỗi nhóm có 2–3 mục, nên người
  dùng chọn nhóm trước rồi mới chọn trang.
- **Chunking (Miller 7 ± 2)**: 8 trang chia 3 cụm. Mỗi trang có tối đa 4 thẻ số, và trung tâm
  cảnh báo có đúng 6 ô tương ứng 6 động cơ.
- **Kể chuyện theo thứ tự trang**: *chuyện gì đang xảy ra* (1–3) → *vì sao, có lặp lại không*
  (4–6) → *có tin được số liệu không* (7–8). Thứ tự này theo câu thần chú của Shneiderman:
  "overview first, zoom and filter, then details on demand".

### 4.2 Quy tắc bố cục và mã hóa

| Hiệu ứng / nguyên lý | Áp dụng cụ thể |
|---|---|
| **Xử lý tiền chú ý (pre-attentive, Treisman)** — màu nổi lên trước khi kịp đọc | Mọi thứ bình thường là xám. Chỉ động cơ bất thường mới có màu, nên mắt tìm ra nó trong khoảng 200 ms. |
| **Hiệu ứng cô lập (von Restorff)** — cái khác biệt được nhớ | Mỗi màn hình có nhiều nhất **một** vùng đỏ là mức cao nhất đang có. Băng tóm tắt trên cùng lấy màu của mức đó. |
| **Đường quét chữ F / Z** | Băng trạng thái và 6 ô động cơ nằm trên cùng bên trái. Bảng chi tiết nằm dưới cùng. |
| **Mỏi báo động / "cậu bé chăn cừu"** | Có 4 mức thay vì 1, có trễ hồi, và mức Nguy hiểm cần "đang tăng". KPI *báo giả/giờ* và *% thời gian Theo dõi* luôn hiển thị cạnh *% bắt kịp* để người dùng thấy cái giá đánh đổi. |
| **Mù thay đổi (change blindness)** | Khi một động cơ lên mức thì hiện toast, ô có viền dày và nhãn "MỚI" trong 10 s. |
| **Mã hóa dư (redundant coding)** — người mù màu chiếm khoảng 8 % nam giới | Trạng thái luôn có đủ **icon + chữ + màu**. Không ô nào chỉ dựa vào màu. |
| **Thang chính xác Cleveland–McGill** — vị trí > độ dài > góc > diện tích | Dùng đường và thanh. Không dùng pie, donut hay đồng hồ kim. Giới hạn là đường kẻ ngang trên trục nhiệt. |
| **Hiệu ứng neo (anchoring)** | Mỗi biểu đồ nhiệt có vạch giới hạn của động cơ đó và dải nền "bình thường" (P5–P95 lịch sử). |
| **Gestalt — tương đồng, gần nhau** | 6 ô có cùng cấu trúc: icon mức → số nhiệt lớn → Δ5 s → ETA → sparkline. Màu động cơ giống nhau trên mọi trang. |
| **Tải nhận thức (Sweller)** | Ít chữ. Số có đơn vị và làm tròn có nghĩa (42 °C, 3,4 °C/5 s, 12 %). Giải thích đặt ở `help` (hover), không in sẵn. |
| **Nhấn mạnh (emphasis)** thay cho 6 màu cùng lúc | Biểu đồ 6 đường: đường của động cơ bất thường có màu và dày, các đường khác xám mảnh. |
| **Định luật Fitts** | Nút "Xác nhận" và "Xem chi tiết" to, nằm ngay trong ô động cơ. |

### 4.3 Chọn loại biểu đồ theo câu hỏi

| Câu hỏi | Dạng | Lý do |
|---|---|---|
| Giá trị hiện tại của 6 động cơ | Ô số (stat tile) + sparkline | Một con số đọc nhanh hơn một biểu đồ |
| Nhiệt đi về đâu | Đường + nón dự báo + vạch giới hạn | Vị trí trên trục chung |
| Sự cố bắt kịp không, sớm hay muộn | Dumbbell: khởi phát → cảnh báo đầu | Khoảng cách hai điểm là độ trễ |
| Đánh đổi ngưỡng | Đường bắt kịp theo báo giả/giờ, điểm đang chọn | Một trục cho mỗi đại lượng, không dùng trục kép |
| Lặp lại theo thời gian | Heatmap ngày/giờ × động cơ; đường theo ngày có hoạt ảnh | Mẫu hình theo lưới |
| Ai gây nhiều nhất | Pareto (thanh xếp hạng + % tích lũy ở biểu đồ riêng) | 80/20 |
| Phân phối | Histogram/violin theo động cơ | Thấy đuôi và đa đỉnh |

## 5. Hệ thống thiết kế

Chi tiết ở [design/DESIGN.md](design/DESIGN.md), token ở [design/design-tokens.json](design/design-tokens.json),
xem trước ở [design/design-preview.html](design/design-preview.html).

## 6. Ngoài phạm vi

- Gửi SMS/email khi Nguy hiểm: để móc (hook) `on_escalate` nhưng chưa nối dịch vụ.
- Nhiều robot: `FolderSource` đã nhận `robot_id`, nhưng giao diện mới hiển thị một robot.
- Đăng web công khai (Streamlit Community Cloud) cần đưa kho DuckDB khoảng 120 MB lên. README hướng dẫn cách làm.
