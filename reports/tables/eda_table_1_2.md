**Bảng 1.2 – Phân loại cột**

| Cột                               | Loại                       | Ý nghĩa                                                   |
|:----------------------------------|:---------------------------|:----------------------------------------------------------|
| split                             | Định danh / chiều          | Tập train/test (từ thư mục)                               |
| session_id                        | Định danh                  | Mã phiên YYYYMMDD_xxxxxx → suy ra ngày thử nghiệm         |
| motor_id                          | Chiều (rời rạc, 6 giá trị) | Động cơ 1–6 (từ tên tệp)                                  |
| sample_index / time_s / elapsed_s | Thời gian                  | Thứ tự mẫu, mốc gốc, giây kể từ đầu phiên                 |
| position                          | Chỉ số (số nguyên)         | Vị trí servo, thang 0–1000                                |
| temperature                       | Chỉ số (số nguyên, bước 1) | Nhiệt độ servo — biến mục tiêu giám sát                   |
| voltage                           | Chỉ số (số nguyên)         | Điện áp, thang gốc (~mV)                                  |
| label                             | Nhị phân (rời rạc)         | 0 = bình thường, 1 = tăng nhiệt bất thường; test để trống |
| description → operating_mode      | Chiều (rời rạc, 3 nhóm)    | Chế độ vận hành của phiên                                 |
