# Robot predictive maintenance

Phân tích dữ liệu cảm biến và phát lại cảnh báo tăng nhiệt trên robot sáu động cơ.

```text
config/            # detector.toml: luật cảnh báo, mức nghiêm trọng, giới hạn nhiệt, dự báo
data/
  raw/
    train/         # Phiên đo huấn luyện và Test conditions.xlsx
    test/          # Phiên đo kiểm thử và Test conditions.xlsx
    sample_submission.csv
    utility.py
  processed/       # Kho DuckDB motors.duckdb (Kimball: dim_*, fact_*, mart_*)
  live/            # data/live/<robot>/data_motor_k.csv do bộ ghi (hoặc simulator) ghi vào
artifacts/
  models/          # Mô hình đã huấn luyện
views/             # 9 trang dashboard (app.py gom thành 3 nhóm)
sql/               # SQL build kho: bảng gốc, dimension, fact, fact cảnh báo
src/
  paths.py         # Đường dẫn dùng chung
  ingestion/       # Đọc, kiểm tra và chuẩn hóa dữ liệu
  monitoring/      # Tính chỉ số và xác định tình trạng động cơ
  alerts/          # Áp dụng quy tắc và tạo cảnh báo
  live/            # Động cơ phân mức trực tiếp, dự báo Holt, nguồn phát lại / thư mục, simulator
  dashboard/       # Tầng dữ liệu, biểu đồ Plotly, thành phần HTML, theme, xuất hình báo cáo
  twin/            # Bản sao số 6 động cơ (hiệu chỉnh từ dữ liệu thật) + bộ tư vấn ra quyết định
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

## Dashboard cảnh báo sớm

```powershell
python -m pip install streamlit plotly duckdb pandas numpy matplotlib
python -c "from src.ingestion.warehouse import build_warehouse; build_warehouse()"   # ~11 s
streamlit run app.py
```

Dashboard **không chia train/test**: mọi phiên lịch sử được ghép thành một ca làm việc và phát
lại theo thời gian thật (×1, ×5, ×20, ×60), cập nhật mỗi giây. Muốn nối robot thật, cho bộ ghi
viết CSV vào `data/live/<robot>/data_motor_<k>.csv` (cột `time,position,temperature,voltage`)
rồi chọn **Thư mục trực tiếp** ở thanh bên. Thử không cần robot:

```powershell
python -m src.live.simulator --robot robot01 --speed 5
```

Ngưỡng, giới hạn nhiệt từng động cơ, thời gian trễ hồi và tham số dự báo nằm ở
`config/detector.toml` (mục `[detector]`, `[severity]`, `[forecast]`). Sửa xong thì build lại kho.

| Nhóm | Trang | Trả lời câu hỏi |
|---|---|---|
| Vận hành · trực tiếp | Trung tâm cảnh báo | Lúc này động cơ nào cần chú ý, ở mức nào? |
| | Chi tiết động cơ | Nhiệt đang đi về đâu, còn bao lâu nữa chạm giới hạn? |
| | Điều hành sự cố (mô phỏng) | Nóng thoáng qua hay do hệ thống? Nên làm gì, và quyết định vừa rồi có hiệu quả không? |
| | Nhật ký sự cố | Đã có những báo động nào, đã xác nhận chưa? (drill-through, tải CSV) |
| Phân tích · lịch sử | Hiệu quả cảnh báo | Luật bắt kịp bao nhiêu sự cố, cái giá là bao nhiêu báo giả? (what-if ngưỡng) |
| | Xu thế & dự báo | Nhiệt thay đổi theo ngày, giờ, chế độ chạy thế nào? Dự báo tin được đến đâu? |
| | Sức khỏe động cơ | Động cơ nào cần ưu tiên bảo trì, vì sao? |
| Dữ liệu | Chất lượng dữ liệu | Số liệu có tin được không, lỗi nằm ở đâu? |
| | Kho & pipeline | Dữ liệu đi qua những bước nào, mỗi bảng bao nhiêu dòng? |

Thiết kế (mô hình mức, nguyên tắc tâm lý học, bố cục) ở
[docs/dashboard_v3_canh_bao_som.md](docs/dashboard_v3_canh_bao_som.md); token màu và typography ở
[docs/design/](docs/design/DESIGN.md). Mã: `src/live/` (động cơ phân mức, không phụ thuộc
Streamlit) và `src/dashboard/` (`data.py`, `charts.py`, `components.py` là hàm thuần, kiểm thử được;
`cache.py` bọc cache Streamlit). Mỗi trang phân tích có nút xuất hình PNG 300 dpi + PDF cho báo cáo.

### Chia sẻ link cho người khác (không cần đăng nhập, không cần chung wifi)

```powershell
winget install --id Cloudflare.cloudflared -e                     # một lần
powershell -ExecutionPolicy Bypass -File chia_se_dashboard.ps1    # in ra https://<...>.trycloudflare.com
```

Script bật dashboard trên máy này rồi mở **Cloudflare Quick Tunnel**: ai có link đều mở được từ mạng bất kỳ,
và mỗi người có đồng hồ phát lại hoặc ca mô phỏng riêng. Máy này phải bật suốt thời gian chia sẻ.
Mỗi lần chạy lại script, link sẽ **đổi**. Quick Tunnel không có cam kết uptime.
Nếu gặp lỗi `429`, chờ vài phút rồi chạy lại. Muốn link cố định thì cần tài khoản Cloudflare (named tunnel)
hoặc deploy lên Streamlit Community Cloud. Dashboard không có đăng nhập, nên chỉ gửi link cho người được phép xem.

Hiệu năng khi nhiều người xem cùng lúc:
- Hình xuất báo cáo chỉ được vẽ khi bấm tải. Trước đây trang phân tích vẽ lại PNG/PDF mỗi lần chạy, mất 1,5–4 s.
- Biểu đồ lịch sử được dựng một lần và dùng chung cho mọi người xem.
- Bộ tư vấn tính trung vị theo giây bằng numpy.
- Đánh giá và vết nhiệt của mô phỏng được ghi nhớ theo thời điểm.
- Trang Điều hành làm mới mỗi 2 s. Bấm nút vẫn phản hồi ngay.

### Mô phỏng & ra quyết định (bản sao số)

Chọn **Mô phỏng** ở thanh bên. Hệ thống dựng 6 động cơ ảo từ dữ liệu thật: hằng số thời gian nhiệt,
nhiệt môi trường, nhiễu cảm biến và hồ sơ tải được ước lượng từ kho. Sau đó nó sinh sự cố **ẩn**:
nóng thoáng qua, quá tải, mất làm mát, ma sát. Trang **Điều hành sự cố** cho người trực ca:

- phân loại *thoáng qua* (tự hết) hoặc *kéo dài, cần quyết định*;
- chẩn đoán nguyên nhân (Bayes, từ sụt áp và phản ứng sau các lệnh trước);
- so sánh 7 phương án bằng mô phỏng Monte Carlo: P(vượt giới hạn), độ vượt, rủi ro ĐC cặp, chi phí;
- sau khi ra lệnh, chấm kết quả sau 30 s: nhiệt **tăng / giữ / giảm**, tình hình **tốt lên / giữ / tệ đi**,
  rồi mới tiết lộ nguyên nhân thật.

Trang 1–3 cũng chạy được trên nguồn mô phỏng. Tham số ở `config/twin.toml`; thiết kế và số liệu
kiểm chứng ở [docs/digital_twin_ra_quyet_dinh.md](docs/digital_twin_ra_quyet_dinh.md).

```powershell
python -m src.twin.evaluate --episodes 25 --out reports/twin   # so sánh chính sách trong vòng kín
python -m src.twin.figures                                     # hình khoa học → reports/twin/figures/
```

## Đồ thị tri thức

Mở [graph.html](graphify-out/graph.html) trong trình duyệt hoặc đọc
[báo cáo đồ thị](graphify-out/GRAPH_REPORT.md). Chạy `graphify update .`
sau khi thay đổi mã.
