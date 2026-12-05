"""Trang 3 — Nhật ký sự cố: đã có những báo động nào, đã xác nhận chưa, diễn biến ra sao?"""

import html

import streamlit as st

from src.dashboard import cache, charts
from src.dashboard import components as ui
from src.dashboard import theme as th

SEV = cache.SEVERITY_SETTINGS
cache.page_header("Nhật ký sự cố", "Đã có những báo động nào, đã xác nhận chưa và diễn biến ra sao?")

tab_shift, tab_hist = st.tabs([":material/schedule: Ca hiện tại", ":material/history: Toàn bộ lịch sử"])

with tab_shift:
    src = cache.source()
    now = src.now()
    acked = cache.acked_events(now)
    ev = src.events(now).copy()
    if ev.empty:
        st.info("Chưa có báo động nào trong ca. Dùng nút **Sự cố kế** ở thanh bên để tua tới.",
                icon=":material/check_circle:")
    else:
        ev["Trạng thái"] = ev.peak_level.map(th.level_text)
        ev["Xác nhận"] = ev.event_id.isin(acked)
        ev["Lúc"] = ev.start_s.map(th.clock)
        view = ev.iloc[::-1][["event_id", "Lúc", "Trạng thái", "motor_id", "session_id", "duration_s",
                              "peak_temp", "peak_rise", "Xác nhận"]]
        edited = st.data_editor(
            view, hide_index=True, width="stretch", disabled=[c for c in view.columns if c != "Xác nhận"],
            column_config={
                "event_id": "Mã", "motor_id": st.column_config.NumberColumn("Động cơ", format="ĐC%d"),
                "session_id": "Phiên", "duration_s": st.column_config.NumberColumn("Kéo dài (s)", format="%.1f"),
                "peak_temp": st.column_config.NumberColumn("Nhiệt đỉnh (°C)", format="%.0f"),
                "peak_rise": st.column_config.NumberColumn("Tăng đỉnh (°C/5 s)", format="%+.1f"),
                "Xác nhận": st.column_config.CheckboxColumn("Đã xác nhận", help="Đánh dấu khi đã xử lý"),
            }, key="shift_editor")
        acked.clear()
        acked.update(edited.loc[edited["Xác nhận"], "event_id"])
        k = st.columns(3)
        k[0].html(ui.kpi_html("Báo động trong ca", th.count(len(ev))))
        k[1].html(ui.kpi_html("Chưa xác nhận", th.count((~edited["Xác nhận"]).sum()),
                              accent=th.color("status.alert") if (~edited["Xác nhận"]).any() else None))
        k[2].html(ui.kpi_html("Tổng thời gian báo động", th.duration(ev.duration_s.sum())))

with tab_hist:
    hist = cache.q("alert_history")
    f1, f2 = st.columns(2)
    levels = f1.pills("Mức", [2, 3], default=[2, 3], selection_mode="multi", format_func=th.level_text)
    motors = f2.pills("Động cơ", list(range(1, 7)), default=list(range(1, 7)), selection_mode="multi",
                      format_func=lambda m: f"ĐC{m}")
    h = hist[hist.peak_level.isin(levels or []) & hist.motor_id.isin(motors or [])].copy()
    h["Trạng thái"] = h.peak_level.map(th.level_text)
    h["Đối chiếu"] = h.is_false_alert.map({0: "✔ Đúng sự cố", 1: "✗ Báo giả"}).fillna("Chưa có sổ sự cố")
    st.caption(f"{th.count(len(h))} lần báo động trên {th.count(hist.session_id.nunique())} phiên có báo động. "
               "Chọn một dòng để xem diễn biến.")
    sel = st.dataframe(
        h[["session_date", "session_id", "motor_id", "Trạng thái", "start_s", "duration_s", "peak_temp",
           "peak_rise", "operating_mode", "Đối chiếu"]],
        hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row", key="hist_table",
        column_config={
            "session_date": st.column_config.DateColumn("Ngày", format="DD/MM/YYYY"), "session_id": "Phiên",
            "motor_id": st.column_config.NumberColumn("Động cơ", format="ĐC%d"),
            "start_s": st.column_config.NumberColumn("Bật lúc (s)", format="%.1f"),
            "duration_s": st.column_config.NumberColumn("Kéo dài (s)", format="%.1f"),
            "peak_temp": st.column_config.NumberColumn("Nhiệt đỉnh (°C)", format="%.0f"),
            "peak_rise": st.column_config.NumberColumn("Tăng đỉnh", format="%+.1f"),
            "operating_mode": "Chế độ",
        })
    rows = sel.selection.rows if sel and sel.selection else []
    if rows:
        r = h.iloc[rows[0]]
        trace = cache.q("pair_trace", r.session_id, int(r.motor_id))
        st.markdown(f'<div class="pm-q">Diễn biến: phiên {html.escape(str(r.session_id))}, '
                    f'động cơ {int(r.motor_id)}</div>',
                    unsafe_allow_html=True)
        st.plotly_chart(charts.event_chart(trace, float(r.start_s), float(r.end_s), SEV.limit(int(r.motor_id)),
                                           int(r.motor_id)), width="stretch")
    st.download_button("Tải nhật ký (CSV)", h.drop(columns=["peak_level"]).to_csv(index=False).encode("utf-8-sig"),
                       "nhat_ky_bao_dong.csv", "text/csv", icon=":material/download:")
cache.footer()
