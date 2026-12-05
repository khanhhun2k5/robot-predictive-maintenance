"""Trang 4 — Hiệu quả cảnh báo: luật bắt kịp bao nhiêu sự cố, và cái giá là bao nhiêu báo giả?"""

import streamlit as st

from src.alerts.detector_config import DETECTOR
from src.dashboard import cache, charts, export
from src.dashboard import components as ui
from src.dashboard import theme as th

cache.page_header("Hiệu quả cảnh báo",
                  "Báo động bắt kịp bao nhiêu sự cố đã ghi nhận, và cái giá là bao nhiêu lần báo giả?")
st.caption("Một **báo động** = chuỗi mức Cảnh báo/Nguy hiểm liên tục sau trễ hồi "
           f"{th.num(cache.SEVERITY_SETTINGS.clear_s)} s — đúng thứ người vận hành thấy. Các lần luật gốc bật sát "
           "nhau được gộp, nên số báo động ít hơn số lần bật của luật trong báo cáo replay.")

kpi = cache.q("detector_kpi")
base = float(DETECTOR.base_threshold)
threshold = st.select_slider(
    "Ngưỡng mức tăng nhiệt 5 s (kéo để thử — cấu hình đang chạy: "
    f"{th.num(base, 1)})", options=[float(t) for t in kpi.threshold], value=base,
    format_func=lambda t: th.num(t, 1), key="whatif_threshold")
row = kpi[kpi.threshold == threshold].iloc[0]
ref = kpi[kpi.threshold == base].iloc[0]


def delta(value: float, ref_value: float, fmt) -> str:
    if threshold == base:
        return "cấu hình đang chạy"
    return f"so với hiện tại: {fmt(ref_value)} → {fmt(value)}"


k = st.columns(4)
k[0].html(ui.kpi_html(
    f"Sự cố cảnh báo kịp ≤ {th.num(DETECTOR.deadline_s)} s", th.pct(row.recall_deadline),
    f"{int(row.detected_within_deadline)}/{int(row.observed_onsets)} sự cố · "
    + delta(row.recall_deadline, ref.recall_deadline, th.pct)))
k[1].html(ui.kpi_html(
    "Báo giả / giờ-động cơ", th.num(row.false_per_motor_hour, 2),
    f"{int(row.false_alerts)} lần / {th.num(row.normal_motor_hours, 1)} giờ · "
    + delta(row.false_per_motor_hour, ref.false_per_motor_hour, lambda v: th.num(v, 2)),
    th.color("status.alert") if row.false_per_motor_hour > 1 else None))
k[2].html(ui.kpi_html("Độ trễ trung vị", th.duration(row.median_lag_s),
                      f"P90 {th.duration(row.p90_lag_s)} · từ khởi phát đến báo động"))
k[3].html(ui.kpi_html("Thời gian ở mức Theo dõi", th.pct(row.watch_share),
                      "Càng thấp càng ít làm phiền người vận hành"))
st.caption("Không chia train/test: chỉ số tính trên **mọi** phiên có sổ sự cố (cấu hình cố định, không học từ "
           "nhãn). Đây là đối chiếu vận hành, không phải ước lượng trên dữ liệu chưa thấy.")

left, right = st.columns([1, 1], gap="medium")
with left:
    st.markdown('<div class="pm-q">Đánh đổi: hạ ngưỡng bắt thêm sự cố nhưng báo giả tăng</div>',
                unsafe_allow_html=True)
    st.plotly_chart(cache.fig("tradeoff_chart", "detector_kpi", threshold), width="stretch")
with right:
    eps = cache.q("episodes", threshold)
    counts = eps.outcome.value_counts()
    st.markdown('<div class="pm-q">Từng sự cố: khởi phát → lần báo động đầu</div>', unsafe_allow_html=True)
    st.caption(" · ".join(f"{k} {counts.get(k, 0)}" for k in charts.OUTCOME_COLORS))
    st.plotly_chart(cache.fig("dumbbell_chart", "episodes", DETECTOR.deadline_s, qargs=(threshold,)),
                    width="stretch")

by_motor = cache.q("detector_by_motor", threshold)
a, b = st.columns(2)
a.plotly_chart(charts.motor_meter_chart(by_motor, "recall_deadline", "Cảnh báo kịp theo động cơ", th.pct,
                                        th.color("status.good")), width="stretch")
b.plotly_chart(charts.motor_meter_chart(by_motor, "false_per_motor_hour", "Báo giả / giờ theo động cơ",
                                        lambda v: th.num(v, 2),
                                        th.color("status.alert")), width="stretch")

with st.expander("Xuất hình cho báo cáo (PNG 300 dpi + PDF)", icon=":material/download:"):
    st.download_button(
        "Tải hình trang này (.zip)",
        data=lambda: export.figures_zip({
            f"hieu_qua_tradeoff_nguong_{threshold:g}": lambda: export.tradeoff_figure(kpi, threshold),
            f"hieu_qua_do_tre_nguong_{threshold:g}": lambda: export.lag_figure(eps, DETECTOR.deadline_s),
        }),
        file_name=f"hinh_hieu_qua_canh_bao_{threshold:g}.zip", mime="application/zip", on_click="ignore")
cache.footer()
