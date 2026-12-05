"""Trang 7 — Chất lượng dữ liệu: số liệu có tin được không, lỗi nằm ở đâu?"""

import streamlit as st

from src.dashboard import cache, charts, export
from src.dashboard import components as ui
from src.dashboard import theme as th

cache.page_header("Chất lượng dữ liệu", "Số liệu có tin được không, và lỗi nằm ở đâu?")

kq = cache.q("quality_kpis")
valid_share = 1 - kq.rows_flagged / kq.rows_total
k = st.columns(4)
k[0].html(ui.kpi_html("Mẫu hợp lệ", th.pct(valid_share), f"{th.count(kq.rows_total)} mẫu",
                      th.color("status.good") if valid_share >= 0.99 else th.color("status.watch")))
k[1].html(ui.kpi_html("Lần vi phạm luật", th.count(kq.violations), f"{th.count(kq.rows_flagged)} mẫu bị gắn cờ"))
k[2].html(ui.kpi_html("Cặp phiên–động cơ thiếu tệp", f"{th.count(kq.missing_pairs)}/{th.count(kq.expected_pairs)}",
                      "Từ fact_coverage (factless)"))
k[3].html(ui.kpi_html("Khóa trùng", th.count(kq.duplicate_keys), "Phiên × động cơ × thời điểm"))

pareto = cache.q("quality_pareto")
a, b = st.columns([1, 1])
a.plotly_chart(charts.pareto_chart(list(pareto.rule_name), pareto.violations.to_numpy(),
                                   "Luật nào vi phạm nhiều nhất?", th.color("status.watch")), width="stretch")
with b:
    st.markdown('<div class="pm-q">Trước / sau làm sạch — cặp có nhiều lỗi nhiệt nhất</div>', unsafe_allow_html=True)
    worst = cache.q("worst_spike_pair")
    st.caption(f"Phiên {worst.session_id}, động cơ {int(worst.motor_id)}: {int(worst.n)} vi phạm nhiệt. "
               "Giá trị ngoài khoảng đo [0, 100] bị loại khỏi phép tính cảnh báo; gai nhiệt được làm mịn "
               "bằng trung vị 1 s (không sửa số đo gốc).")
    st.plotly_chart(charts.before_after_chart(cache.q("before_after", worst.session_id, int(worst.motor_id))),
                    width="stretch")

hm = cache.q("quality_heatmap")
st.plotly_chart(charts.session_motor_heatmap(hm, "violations", "Phiên × động cơ: số vi phạm",
                                             [[i / 4, c] for i, c in enumerate(th.color("heat"))], "{:.0f}"),
                width="stretch")
missing = cache.q("missing_pairs")
if len(missing):
    st.dataframe(missing, hide_index=True)

with st.expander("Định nghĩa 7 luật chất lượng", icon=":material/rule:"):
    st.markdown(
        "| Luật | Loại | Ngưỡng |\n|---|---|---|\n"
        "| Vị trí ngoài khoảng | range | [0, 1000] |\n| Nhiệt độ ngoài khoảng | range | [0, 100] °C |\n"
        "| Điện áp ngoài khoảng | range | [6000, 9000] mV |\n| Gai vị trí | spike | lệch trung vị 5 mẫu > 300 |\n"
        "| Gai nhiệt độ | spike | > 10 °C |\n| Gai điện áp | spike | > 500 mV |\n"
        "| Khoảng hở lấy mẫu | gap | > 0,3 s |")

with st.expander("Xuất hình cho báo cáo (PNG 300 dpi + PDF)", icon=":material/download:"):
    st.download_button("Tải hình trang này (.zip)", data=lambda: export.figures_zip({
        "chat_luong_pareto_luat": lambda: export.pareto_figure(list(pareto.rule_name), pareto.violations.to_numpy(),
                                                               "Vi phạm theo luật chất lượng"),
    }), file_name="hinh_chat_luong.zip", mime="application/zip", on_click="ignore")
cache.footer()
