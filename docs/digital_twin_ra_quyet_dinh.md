# Bản sao số động cơ và hỗ trợ ra quyết định

Tài liệu kỹ thuật cho trang **Điều hành sự cố (mô phỏng)** và gói `src/twin/`.

## 1. Vấn đề

Cả 18 báo động trong lịch sử đều chỉ kéo dài từ 0,3 đến 16 s. Đó là các xung nhiệt **thoáng qua** tự tắt.
Đợt lỗi có nhãn dài nhất (phiên `20240325_155003`, ĐC1) lại là kiểu khác: nhiệt **tăng chậm** khoảng 0,14–0,17 °C/s
suốt 90 s, kèm sụt áp khoảng 6 %. Luật cảnh báo cũ (tăng ≥ 5 °C trong 5 s) không bao giờ bật với kiểu này.
Luật "Nguy hiểm" cũ còn yêu cầu nhiệt *đang tăng nhanh*, nên một động cơ nằm trên giới hạn 10 °C mà tăng chậm vẫn được coi là "Bình thường".

Dashboard cũ chỉ phát lại lịch sử. Người điều hành không thể can thiệp, và vì vậy cũng không thấy hậu quả của quyết định.

## 2. Giải pháp

| Thành phần | Tệp | Vai trò |
|---|---|---|
| Hiệu chỉnh | `src/twin/calibrate.py` | Ước lượng τ, T_môi trường, nhiễu; dựng hồ sơ tải từ phiên thật |
| Nhà máy | `src/twin/plant.py` | Mô hình nhiệt hai nút, sự cố ẩn, tác động lệnh (trễ, hiệu quả ngẫu nhiên) |
| Kịch bản | `src/twin/scenarios.py` | Sinh sự cố thoáng qua và sự cố hệ thống theo phân bố lấy từ dữ liệu |
| Tư vấn | `src/twin/advisor.py` | Phân loại, chẩn đoán Bayes, mô phỏng phương án, chấm kết quả |
| Nguồn | `src/twin/source.py` | `TwinSource`: cùng giao diện `LiveSource`, nên trang 1–3 chạy được trên mô phỏng |
| Đánh giá | `src/twin/evaluate.py` | So sánh chính sách trong vòng kín (CSV ghi vào `reports/twin/`) |
| Cấu hình | `config/twin.toml` | Mọi tham số; thêm `over_limit_hold_s` vào `config/detector.toml` |

Dữ liệu gốc (`data/raw`) **không bị sửa**. Dữ liệu mô phỏng được sinh khi chạy và không ghi đè lên kho.

## 3. Mô hình nhiệt

```
dT/dt = p(t)·L + q_lỗi(L) − g·(T − T_amb)/(τ·κ)     thân động cơ
dS/dt = h(t) − S/τ_hot                               điểm nóng (τ_hot = 3 s)
đọc   = làm_tròn(T + S + nhiễu)                      số nguyên °C như cảm biến thật
```

- **p(t)**: nhiệt nạp danh định, suy ngược từ một phiên thật khỏe: p = dT̂/dt + (T̂ − T_amb)/τ.
  Khi không có sự cố, mô phỏng tái tạo đúng T̂, sai số dưới 0,05 °C. Hồ sơ nào sai quá 1 °C bị loại (hiện giữ 2/5 phiên).
- **τ** được ước lượng bằng AR(1) trên trung vị 5 s: 56–400 s tùy động cơ. **T_amb** là P1 nhiệt hợp lệ.
- **Thoáng qua** chỉ nạp vào S. Biên độ 5–12 °C, xung 1,5–4 s, lấy từ 18 báo động lịch sử.
- **Sự cố hệ thống** nạp vào T. Cường độ được đặt sao cho nhiệt cân bằng mới vượt giới hạn 4–12 °C:
  - quá tải: q ∝ L², sụt áp mạnh;
  - ma sát: q ∝ L·hoạt động, sụt áp vừa;
  - mất làm mát: κ = 2–3, không sụt áp.
- Mỗi động cơ chỉ mang **một** lỗi hệ thống tại một thời điểm. Lỗi mới khởi phát khi lỗi cũ chưa được xử lý sẽ bị bỏ.

## 4. Lệnh và hậu quả

| Lệnh | Tác động danh nghĩa | Khi nào phản tác dụng |
|---|---|---|
| Tiếp tục theo dõi | Không | Sự cố hệ thống: nhiệt tiếp tục tăng |
| Tăng làm mát | g × 1,6 | Mất làm mát: chỉ được × 1,1, nhiệt vẫn tăng hoặc giữ |
| Giảm tải 40 % | L = 0,6 | Mất làm mát: chỉ chậm lại |
| Chuyển tải sang ĐC cặp | L = 0,6; ĐC cặp + 0,4 | ĐC cặp có thể lên báo động, tính là **tệ đi** |
| Khởi động lại | Tắt 5 s rồi chạy lại (kể cả sau "Dừng"), có xung dòng 3–5 °C | Lỗi vẫn còn (xác suất xóa lỗi: quá tải 50 %, ma sát 10 %, làm mát 0 %) |
| Dừng động cơ | L = 0 | Chi phí sản xuất cao |
| Dừng & gọi bảo trì | Dừng 90 s, sau đó hết lỗi | Chi phí cao nhất |

Mỗi lệnh có trễ chấp hành 1–4 s và hiệu quả thực tế 70–115 % so với danh nghĩa. Cả hai đều **ẩn** với người điều hành và với bộ tư vấn.
Lệnh đặt giá trị **tuyệt đối**, không cộng dồn: tăng làm mát hai lần vẫn chỉ là g ≈ 1,6, và giảm tải không gỡ phần tải ĐC cặp đang dồn sang.
Mô phỏng phương án của bộ tư vấn áp lệnh theo đúng cùng quy tắc đó.

## 5. Bộ tư vấn

Bộ tư vấn chỉ đọc mẫu cảm biến và nhật ký lệnh. Test `test_advice_never_reads_hidden_state` khóa điều này.

1. **Xu hướng.** Dùng Theil–Sen 45 s trên trung vị 1 s, chỉ lấy các cặp điểm cách nhau ≥ ½ cửa sổ.
   Cảm biến báo số nguyên nên nhiệt tăng chậm thành bậc thang; cặp gần nhau toàn độ dốc 0 và kéo trung vị về 0.
2. **Phân loại.**
   - **Thoáng qua**: có xung nhưng không có nguồn nhiệt dai dẳng.
   - **Theo dõi**: có nhiệt dư nhưng dự kiến không vượt giới hạn.
   - **Cần quyết định**: đã trên giới hạn, hoặc cận dưới xu hướng (phân vị 25 %) dự báo vượt trong 300 s theo hồi phục bậc nhất T + xu hướng·τ·(1 − e^(−300/τ)).
     Dự báo này không phụ thuộc nhiệt nền, nên đoạn khởi động máy ấm dần lên không bị coi là lỗi.
   - **Cổng xác nhận** trước khi khuyến nghị can thiệp (`confirm_*`, `urgent_rate_cps` trong `config/twin.toml`).
     Vấn đề: động cơ khỏe ấm dần ~0,6 °C/phút sát giới hạn; cảm biến số nguyên tạo bậc 1 °C, khi một bậc rơi vào cửa sổ 45 s
     thì xu hướng bị ước lượng ~2 °C/phút và "cần quyết định" nhấp nháy 10–20 s. Đó là nguồn của hầu hết lệnh thừa.
     "Cần quyết định" chỉ được giữ khi **cả hai** điều kiện đúng:
     1. trạng thái thô "cần quyết định" kéo dài liên tục ≥ 30 s (kiểm lại mỗi 5 s, tính từ chính dữ liệu quá khứ nên không phụ thuộc nhịp làm mới);
     2. xu hướng Theil–Sen **120 s** (ít bị bậc thang đánh lừa) vẫn dự báo vượt giới hạn + 0,5 °C.

     Bỏ qua cổng khi nhiệt đã vượt giới hạn, hoặc tăng ≥ 0,06 °C/s (3,6 °C/phút) mà cận dưới dự báo vẫn vượt — sự cố hệ thống thật
     tăng nhanh như vậy nên không bị trì hoãn. Chưa qua cổng thì hạ về **Theo dõi**, ghi rõ "đang xác nhận (x/30 s)"
     và khuyến nghị **Tiếp tục theo dõi**. Ở trạng thái Theo dõi, bộ tư vấn không khuyến nghị can thiệp; chỉ có thể gợi ý
     "Trở lại vận hành thường".
3. **Chẩn đoán Bayes.**
   - Tiên nghiệm: quá tải 0,4 / làm mát 0,3 / ma sát 0,3.
   - Khả năng của sụt áp: kỳ vọng quá tải k·q̂, ma sát ½·k·q̂, làm mát 0.
   - Khả năng của phản ứng nhiệt sau các lệnh trước, so với độ dốc dự báo cho từng nguyên nhân.
   - Nền điện áp được neo vào **điểm khởi phát**, không trượt theo thời gian. Nếu trượt, giữa sự cố dài sụt áp "biến mất" và chẩn đoán đổi chiều.
4. **Phương án.** Mỗi phương án được mô phỏng 60 lần trong 120 s với nguyên nhân, cường độ, trễ và hiệu quả ngẫu nhiên.
   Tổn thất kỳ vọng = 100 × (½·P(vượt) + ½·tỷ lệ thời gian trên giới hạn + độ vượt trung bình / 5 °C + ½·rủi ro ĐC cặp) + chi phí.
   Thành phần độ vượt cần có vì khi đã ở trên giới hạn, mọi phương án đều có P(vượt) = 1. Thiếu nó, "chờ" sẽ thắng chỉ vì rẻ.
5. **Chấm kết quả** 30 s sau lệnh.
   - Xu hướng nhiệt: ΔT ≥ +1 °C là **tăng**, ≤ −1 °C là **giảm**, còn lại là **giữ**.
   - Phán quyết so với **kịch bản "giữ nguyên"** (bộ tư vấn dự báo lúc ra lệnh) là chính.
     Trong pha nóng dốc, lệnh đúng vẫn có thể để nhiệt tăng ≥ 2 °C trong 30 s, nhưng thấp hơn hẳn so với không làm gì.
   - Xét theo thứ tự:
     1. **Tệ đi** nếu lệnh chuyển tải làm ĐC cặp lên báo động.
     2. **Tốt lên** nếu nhiệt đo được nằm dưới hẳn dải dự báo P10–P90 của "giữ nguyên" (thấp hơn P10 quá 1 °C).
     3. **Tệ đi** nếu nằm trên hẳn dải đó (cao hơn P90 quá 1 °C), hoặc nhiệt vẫn tăng (ΔT ≥ 2, hoặc ΔT ≥ 1 mà tăng nhanh hơn trước lệnh) trong khi thấp hơn trung vị "giữ nguyên" chưa tới 1 °C.
     4. **Tốt lên** nếu ΔT ≤ −1 hoặc xu hướng sau lệnh ≤ −0,02 °C/s.
     5. Còn lại là **giữ nguyên**.
   - Lệnh "Tiếp tục theo dõi" không được so với chính dự báo của nó, vì chênh lệch khi đó chỉ là sai số mô hình.
     Lệnh này chỉ được chấm theo ΔT và xu hướng.
   - Dải dự báo lưu kèm lệnh được đọc tại đúng lúc ra lệnh + 30 s, kể cả khi người điều hành bấm muộn hơn lúc xem khuyến nghị.
   - Nguyên nhân thật chỉ hiện ra (hồi cứu) sau khi lệnh đã được chấm.

## 6. Kiểm chứng

- Trên các ca có sự cố hệ thống (24 động cơ gặp sự cố, 8 seed × 3 nguyên nhân): không bỏ sót ca nào.
  Báo "cần quyết định" (đã qua cổng xác nhận) trước khi vượt giới hạn 40–320 s, trung vị 70 s.
  Trước khi có cổng: 25–320 s, trung vị 55 s. Cổng cắt bớt các lần báo sớm nhưng là báo nhầm.
- Trên động cơ khỏe: 0,026 % thời gian bị báo nhầm "cần quyết định". Trước khi có cổng là 0,86 %, tập trung ở đoạn máy ấm dần sát giới hạn.
- Đánh giá vòng kín 4 chính sách: `python -m src.twin.evaluate --episodes 12` cho ra `reports/twin/policy_*.csv`.
  Kết quả trung bình một ca 900 s, 12 tập × 5 kịch bản:

  | Chính sách | Giây trên giới hạn | °C·s trên giới hạn | Chi phí sản xuất | Lệnh không cần | Tổn thất |
  |---|---|---|---|---|---|
  | Bộ tư vấn (có cổng xác nhận) | 2,0 | 5,2 | 70,6 | 0,42 | 72,3 |
  | Luôn giảm tải | 21,7 | 30,2 | 55,5 | 0,25 | 69,6 |
  | Dừng theo luật cũ | 28,4 | 43,7 | 580,8 | 2,8 | 600,0 |
  | Không can thiệp | 444,5 | 3346,9 | 0 | 0 | 743,0 |

  So với bộ tư vấn trước khi có cổng (cùng 12 tập):
  - Lệnh không cần: 1,00 → 0,42 mỗi ca (−58 %).
  - Số lệnh: 2,75 → 2,08.
  - Ở kịch bản chỉ có nóng thoáng qua, tổn thất giảm 31,3 → 15,3 (Không can thiệp: 1,0).
  - Tổng tổn thất gần như không đổi: 72,4 → 72,3.
  - Thời gian trên giới hạn tăng nhẹ: 1,5 → 2,0 s mỗi ca.

  Lệnh thừa còn lại là chuyển tải khi ĐC4/ĐC5 ấm lên sát giới hạn nhiều phút liền, lúc xu hướng dài cũng dự báo vượt.
  Kịch bản mất làm mát có chi phí 72 → 130 trên 2 tập vì lệnh dừng đến sớm hơn, nên tính phí lâu hơn. Mẫu quá nhỏ để kết luận.
  "Luôn giảm tải" có tổng tổn thất thấp hơn một chút (69,6) nhờ chi phí rẻ.
  Đổi lại, nó để nhiệt trên giới hạn lâu gấp ~11 lần (21,7 s so với 2,0 s).

  Hình: `python -m src.twin.figures` cho ra `reports/twin/figures/`.

## 7. Thay đổi engine trực tiếp

`config/detector.toml` thêm `over_limit_hold_s = 20`. Nằm trên giới hạn liên tục 20 s thì lên **Nguy hiểm**, kể cả khi tăng chậm.
Ngoài ra, một đợt liên tục trên giới hạn chỉ là **một** sự cố: đã lên báo động thì giữ ít nhất mức Cảnh báo cho tới khi xuống dưới giới hạn.

Tác động lên lịch sử đã được kiểm chứng bằng cách build lại kho:
- Không đổi: số báo động (18), báo giả, recall, độ trễ phát hiện, KPI chọn ngưỡng.
- Đổi: 3 báo động kéo dài thêm 0,4–8,3 s vì nhiệt còn trên giới hạn; `alarm_s` tăng 6,4 s.

## 8. Giới hạn đã biết

- Khi nhiệt tăng đều chậm (≈ 1 °C/phút), mỗi bậc 1 °C của cảm biến dài hơn cửa sổ xu hướng 45 s.
  Lúc đó xu hướng ngắn bằng đúng 0 và bộ phân loại thô báo "bình thường" vài giây giữa đợt tăng.
  Cổng xác nhận không bù được khoảng này. Trên dữ liệu có nhiễu thật, cảm biến hiếm khi phẳng tuyệt đối.

- τ là xấp xỉ AR(1) và bị kẹp trong 40–400 s. ĐC3 chạm biên 400 s nên phản ứng chậm hơn có thể có ngoài thực tế.
- Cơ chế sự cố và tác động lệnh là **giả định vật lý hợp lý**, không đo được từ dữ liệu. Dữ liệu chỉ có nhiệt, điện áp và vị trí, không có nhật ký can thiệp.
- Chỉ có 2 hồ sơ tải đạt độ trung thực, nên các ca mô phỏng dùng chung nền vận hành.
