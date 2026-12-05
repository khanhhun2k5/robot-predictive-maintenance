"""Trang 2 — Chi tiết động cơ: nhiệt đang đi về đâu, bao lâu nữa chạm giới hạn?"""

import streamlit as st

from src.dashboard import cache, charts
from src.dashboard import components as ui
from src.dashboard import theme as th
from src.live import engine

SEV, FC = cache.SEVERITY_SETTINGS, cache.FORECAST_SETTINGS
SPANS = {60: "1 phút", 180: "3 phút", 600: "10 phút"}

cache.page_header("Chi tiết động cơ", "Nhiệt đang đi về đâu và còn bao lâu nữa chạm giới hạn?")

c1, c2 = st.columns([3, 2])
motor_id = c1.segmented_control("Động cơ", list(range(1, 7)), key="motor_id", default=1,
                                format_func=lambda m: f"ĐC{m}") or 1
span = c2.segmented_control("Khoảng nhìn", list(SPANS), default=180, format_func=SPANS.get, key="span") or 180
band = cache.q("normal_band").set_index("motor_id").loc[motor_id]


@st.fragment(run_every=th.tokens()["motion"]["refresh_s"])
def live() -> None:
    src = cache.source()
    now = src.now()
    window = src.traces(now, span + FC.history_s)
    trace = window[window.motor_id == motor_id]
    snap = engine.snapshot(trace, motor_id, now, SEV)
    # Holt chỉ trên phiên hiện tại: nối hai phiên khác nhau sẽ cho xu hướng giả ở chỗ chuyển phiên.
    current = trace[trace.session_id == trace.session_id.iloc[-1]] if len(trace) else trace
    states = engine.motor_states(current.t.to_numpy(), current.temperature.to_numpy(), FC)
    forecast = engine.forecast_path(states, FC) if len(states) and snap.level != engine.OFFLINE else None

    m = th.level_meta(snap.level)
    k = st.columns(4)
    k[0].html(ui.kpi_html("Trạng thái", f"{ui.LEVEL_GLYPH[snap.level]} {m['label']}", f"Ca {th.clock(now)}",
                          None if snap.level == engine.NORMAL else m["color"]))
    k[1].html(ui.kpi_html("Nhiệt hiện tại", th.temp(snap.temperature),
                          f"Giới hạn {th.temp(snap.limit)} · còn {th.num(snap.limit - snap.temperature)} °C"))
    k[2].html(ui.kpi_html("Mức tăng 5 s", th.rise(snap.rise),
                          f"Theo dõi ≥ {th.num(SEV.watch_rise, 1)} · Cảnh báo ≥ {th.num(SEV.threshold, 1)}"))
    k[3].html(ui.kpi_html("Dự báo chạm giới hạn", th.eta(snap.eta_s, SEV.eta_show_s),
                          "Tham khảo — không kích hoạt mức"))

    st.markdown('<div class="pm-q">Nhiệt độ, dải thường gặp và dự báo 60 s</div>', unsafe_allow_html=True)
    st.plotly_chart(charts.motor_temperature_chart(trace[trace.t > now - span], band, snap.limit, now, forecast,
                                                   motor_id, span),
                    width="stretch", config={"displayModeBar": False})
    a, b, c = st.columns([2, 1, 1])
    with a:
        st.markdown('<div class="pm-q">Tốc độ tăng nhiệt so với ngưỡng</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.rise_chart(trace[trace.t > now - span], now, SEV.threshold, SEV.watch_rise, span),
                        width="stretch", config={"displayModeBar": False})
    with b:
        st.plotly_chart(charts.small_series_chart(trace[trace.t > now - span], "voltage", now, "Điện áp", "mV", span),
                        width="stretch", config={"displayModeBar": False})
    with c:
        st.plotly_chart(charts.small_series_chart(trace[trace.t > now - span], "position", now, "Vị trí", "", span),
                        width="stretch", config={"displayModeBar": False})


live()
with st.expander("Cách đọc trang này", icon=":material/help:"):
    st.markdown(
        f"- **Nền màu** dưới đường nhiệt = mức cảnh báo tại thời điểm đó (vàng Theo dõi, cam Cảnh báo, đỏ Nguy hiểm).\n"
        f"- **Dải xám** = 90 % thời gian lịch sử động cơ này nằm trong đó (P5–P95). Ra khỏi dải là bất thường.\n"
        f"- **Nón xanh** = dự báo Holt xu hướng tắt dần, dải 80 %. Trên lịch sử, sai số dự báo "
        f"{FC.eval_horizon_s} s chỉ ngang mốc \"giữ nguyên\" (xem trang Xu thế & dự báo), nên ETA "
        f"chỉ để tham khảo.")
cache.footer()
