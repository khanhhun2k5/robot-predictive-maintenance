**Bảng 0.1 – Thời gian cho cùng một phép thống kê nhiệt độ theo động cơ**

| Cách làm                        | Thời gian (s)   |
|:--------------------------------|:----------------|
| pandas: đọc 186 CSV + groupby   | 0.65654         |
| DuckDB: mở kho (dựng nếu cần)   | 0.092762        |
| DuckDB: cùng phép tính trên kho | 0.0207228       |
