"""Trang 5 — Xu thế & dự báo: nhiệt thay đổi theo ngày, giờ, chế độ chạy ra sao; dự báo tin được đến đâu?"""

import streamlit as st

from src.dashboard import cache, charts, export
from src.dashboard import components as ui
from src.dashboard import theme as th

cache.page_header("Xu thế & dự báo",
                  "Nhiệt thay đổi theo ngày, giờ và chế độ chạy thế nào? Dự báo tin được đến đâu?")

frames = cache.q("session_frames")
st.markdown('<div class="pm-q">Phát lại lịch sử: nhiệt cao nhất mỗi phiên so với giới hạn</div>',
            unsafe_allow_html=True)
st.caption(f"Bấm ▶ để xem {frames.session_id.nunique()} phiên theo thứ tự thời gian. Màu = mức cao nhất trong phiên; xám = bình thường.")
st.plotly_chart(cache.fig("animated_session_chart", "session_frames"), width="stretch")

daily = cache.q("daily_motor")
a, b = st.columns(2)
a.plotly_chart(charts.daily_heatmap(daily, "headroom", "Ngày nào động cơ nào sát giới hạn? (°C, đỉnh − giới hạn)",
                                    "{:+.0f}", [[0, "#1757ac"], [0.5, "#383838"], [1, "#dc3c3d"]], zmid=0),
               width="stretch")
a2 = daily.assign(attention=daily.alarm_share + daily.watch_share)
b.plotly_chart(charts.daily_heatmap(a2, "attention", "Tỷ lệ thời gian cần chú ý (Theo dõi + báo động)",
                                    th.pct, [[i / 4, c] for i, c in enumerate(th.color("heat"))],
                                    colorbar_fmt=".0%"),
               width="stretch")

c1, c2 = st.columns([1, 1])
with c1:
    m = st.segmented_control("Xu thế dài hạn — động cơ", list(range(1, 7)), default=4,
                             format_func=lambda x: f"ĐC{x}", key="trend_motor") or 4
    st.plotly_chart(charts.daily_trend_chart(daily, m), width="stretch")
    st.caption(f"Chỉ có {daily.day.nunique()} ngày đo: đường xu thế là mô tả, chưa đủ để kết luận lão hóa.")
with c2:
    st.markdown('<div class="pm-q">Chế độ vận hành nào làm nóng nhất?</div>', unsafe_allow_html=True)
    st.plotly_chart(cache.fig("mode_box_chart", "mode_temperature"), width="stretch")

st.markdown('<div class="pm-q">Theo giờ trong ngày (giờ bắt đầu phiên)</div>', unsafe_allow_html=True)
st.plotly_chart(cache.fig("hourly_chart", "hourly_motor", (1, 4, 5)), width="stretch")
st.caption("Hiển thị 3 động cơ nóng nhất (1, 4, 5) để không quá 3 đường cùng lúc.")

st.divider()
fq = cache.q("forecast_quality")
total = fq[fq.motor_id.isna()].iloc[0]
skill = 1 - total.mae / total.mae_naive
st.markdown(f'<div class="pm-q">Dự báo {int(total.horizon_s)} s tới đáng tin đến đâu? (rolling-origin, '
            f'{th.count(total.n_forecast)} lần dự báo)</div>', unsafe_allow_html=True)
k = st.columns(3)
k[0].html(ui.kpi_html("Sai số tuyệt đối TB", f"{th.num(total.mae, 2)} °C",
                      f"Mốc giữ nguyên: {th.num(total.mae_naive, 2)} °C"))
k[1].html(ui.kpi_html("Kỹ năng so với mốc", th.pct(skill), "1 − MAE / MAE mốc · > 0 là tốt hơn",
                      th.color("status.watch") if skill < 0.05 else th.color("status.good")))
k[2].html(ui.kpi_html("Độ phủ dải 80 %", th.pct(total.coverage), "Gần 80 % = dải tin cậy đúng cỡ"))
st.plotly_chart(cache.fig("forecast_quality_chart", "forecast_quality"), width="stretch")
st.caption("Kết luận trung thực: nhiệt servo tăng theo bậc rồi chững lại, nên dự báo gần như ngang mốc "
           "\"giữ nguyên\". Vì vậy dự báo chỉ hiển thị (nón, ETA) và **không** kích hoạt cảnh báo.")

with st.expander("Xuất hình cho báo cáo (PNG 300 dpi + PDF)", icon=":material/download:"):
    st.download_button("Tải hình trang này (.zip)", data=lambda: export.figures_zip({
        "xu_the_headroom_theo_ngay": lambda: export.daily_heatmap_figure(daily, "headroom", "Đỉnh − giới hạn (°C)", "RdBu_r"),
        "xu_the_ty_le_chu_y": lambda: export.daily_heatmap_figure(a2, "attention", "Tỷ lệ thời gian cần chú ý"),
    }), file_name="hinh_xu_the.zip", mime="application/zip", on_click="ignore")
cache.footer()
