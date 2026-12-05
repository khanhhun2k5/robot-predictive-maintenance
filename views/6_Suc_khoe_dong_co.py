"""Trang 6 — Sức khỏe động cơ: động cơ nào cần ưu tiên bảo trì, vì sao?"""

import streamlit as st

from src.dashboard import cache, charts, export
from src.dashboard import components as ui
from src.dashboard import theme as th

cache.page_header("Sức khỏe động cơ", "Động cơ nào cần ưu tiên bảo trì, và vì sao?")

sm = cache.q("session_motor")
fleet = sm.groupby("motor_id").agg(
    hours=("hours", "sum"), alerts=("alerts", "sum"), critical=("critical_alerts", "sum"),
    n_watch=("n_watch", "sum"), n_alarm=("n_alarm", "sum"), n_samples=("n_samples", "sum"),
    temp_max=("temp_max", "max"), temp_limit=("temp_limit", "first"), fault_episodes=("fault_episodes", "sum"),
    n_issue=("n_issue", "sum"),
).reset_index()
fleet["alerts_per_hour"] = fleet.alerts / fleet.hours
fleet["attention_share"] = (fleet.n_watch + fleet.n_alarm) / fleet.n_samples
fleet["headroom"] = fleet.temp_max - fleet.temp_limit
fleet["issue_share"] = fleet.n_issue / fleet.n_samples
# Ưu tiên = xếp hạng trung bình của 3 tín hiệu độc lập (minh bạch, không trọng số ẩn).
ranks = fleet[["alerts_per_hour", "attention_share", "fault_episodes"]].rank(ascending=False, method="min")
fleet["priority"] = ranks.mean(axis=1).rank(method="first").astype(int)
fleet = fleet.sort_values("priority")

top = fleet.iloc[0]
k = st.columns(4)
k[0].html(ui.kpi_html("Ưu tiên bảo trì số 1", f"Động cơ {int(top.motor_id)}",
                      f"{th.num(top.alerts_per_hour, 2)} báo động/giờ · {int(top.fault_episodes)} sự cố ghi nhận",
                      th.color("status.alert")))
k[1].html(ui.kpi_html("Tổng báo động", th.count(fleet.alerts.sum()),
                      f"{th.count(fleet.critical.sum())} lần ở mức Nguy hiểm"))
k[2].html(ui.kpi_html("Giờ-động cơ đã giám sát", th.num(fleet.hours.sum(), 1),
                      f"{sm.session_id.nunique()} phiên × {len(fleet)} động cơ"))
k[3].html(ui.kpi_html("Sự cố đã ghi nhận", th.count(fleet.fault_episodes.sum()), "Từ sổ sự cố (nhãn)"))

st.markdown('<div class="pm-q">Bảng xếp hạng ưu tiên bảo trì</div>', unsafe_allow_html=True)
# Bảng HTML thay st.dataframe: ProgressColumn không định dạng được dấu phẩy thập phân kiểu VN.
accent = th.color("chart.forecast")
top_aph, top_att = float(fleet.alerts_per_hour.max()), float(fleet.attention_share.max())
rows = [[
    f"#{int(r.priority)}", f"ĐC{int(r.motor_id)}",
    ui.bar_cell_html(r.alerts_per_hour, top_aph, th.num(r.alerts_per_hour, 2), accent),
    ui.bar_cell_html(r.attention_share, top_att, th.pct(r.attention_share), accent),
    th.count(r.fault_episodes), th.temp(r.temp_max), th.temp(r.temp_limit),
    f"{th.num(r.headroom, 0) if r.headroom < 0 else '+' + th.num(r.headroom, 0)} °C".replace("-", "−"),
    th.pct(r.issue_share),
] for r in fleet.itertuples()]
st.html(ui.table_html(
    ["Ưu tiên", "Động cơ", "Báo động / giờ", "Thời gian cần chú ý", "Sự cố ghi nhận", "Nhiệt cao nhất",
     "Giới hạn", "Đỉnh − giới hạn", "Mẫu lỗi dữ liệu"],
    rows, ["left", "left", "left", "left", "right", "right", "right", "right", "right"]))
st.caption("Ưu tiên = trung bình thứ hạng của 3 tín hiệu: báo động/giờ, thời gian cần chú ý, sự cố ghi nhận.")

a, b = st.columns(2)
by_motor = fleet.sort_values("alerts", ascending=False)
a.plotly_chart(charts.pareto_chart([f"ĐC{m}" for m in by_motor.motor_id], by_motor.alerts.to_numpy(),
                                   "Pareto báo động theo động cơ", th.color("status.alert")), width="stretch")
by_mode = sm.groupby("operating_mode").alerts.sum().sort_values(ascending=False)
by_mode = by_mode[by_mode > 0]
b.plotly_chart(charts.pareto_chart(list(by_mode.index), by_mode.to_numpy(), "Pareto báo động theo chế độ vận hành",
                                   th.color("chart.forecast")), width="stretch")

c, d = st.columns([1, 1])
with c:
    st.markdown('<div class="pm-q">Phiên × động cơ: số giây cần chú ý</div>', unsafe_allow_html=True)
    # Số mẫu → giây theo tần số đo thực của từng cặp (không giả định 10 Hz).
    sm2 = sm.assign(attention_s=(sm.n_watch + sm.n_alarm) / sm.n_samples.where(sm.n_samples > 0) * sm.seconds)
    st.plotly_chart(charts.session_motor_heatmap(sm2, "attention_s", "", [[i / 4, col] for i, col in
                                                                          enumerate(th.color("heat"))], "{:.0f}"),
                    width="stretch")
with d:
    st.markdown('<div class="pm-q">Tương quan giữa nhiệt, điện áp và chuyển động</div>', unsafe_allow_html=True)
    st.plotly_chart(charts.correlation_heatmap(cache.q("correlation")), width="stretch")
    st.caption("Nhiệt tăng đi cùng điện áp giảm (r âm ở mọi động cơ): tải nặng kéo sụt áp và làm nóng cuộn dây.")

with st.expander("Xuất hình cho báo cáo (PNG 300 dpi + PDF)", icon=":material/download:"):
    st.download_button("Tải hình trang này (.zip)", data=lambda: export.figures_zip({
        "suc_khoe_pareto_dong_co": lambda: export.pareto_figure(
            [f"ĐC{m}" for m in by_motor.motor_id], by_motor.alerts.to_numpy(), "Báo động theo động cơ"),
    }), file_name="hinh_suc_khoe.zip", mime="application/zip", on_click="ignore")
cache.footer()
