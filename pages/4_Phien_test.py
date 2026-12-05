"""Phiên test chưa có nhãn: chỉ nhật ký cảnh báo, không có chỉ số độ chính xác."""

import streamlit as st

from src.dashboard import cache, charts, data

st.title("Phiên test (chưa có nhãn)")
st.warning("Tập test chưa có nhãn, vì vậy trang này **không** báo recall hay cảnh báo giả. "
           "Mỗi cảnh báo dưới đây cần được kiểm tra thủ công.")

try:
    unlabeled = cache.report("unlabeled_replay")
except FileNotFoundError as exc:
    cache.missing_data_stop(exc)
if unlabeled.empty:
    st.info("Chưa có nhật ký phát lại cho phiên test.")
    st.stop()

threshold, lookback = unlabeled.threshold.iloc[0], unlabeled.lookback_s.iloc[0]
c1, c2, c3 = st.columns(3)
c1.metric("Phiên", unlabeled.session_id.nunique())
c2.metric("Cặp phiên–động cơ có cảnh báo", f"{(unlabeled.alerts > 0).sum()}/{len(unlabeled)}")
c3.metric("Tổng số lần bật", int(unlabeled.alerts.sum()), help=f"Ngưỡng {threshold:g}, cửa sổ {lookback} s")

matrix = data.status_matrix(None, None, unlabeled, "include_heavy", int(lookback))
st.plotly_chart(charts.status_heatmap(matrix, int(lookback)), width="stretch")

st.subheader("Nhật ký cảnh báo")
log = data.unlabeled_alert_times(unlabeled)
st.dataframe(log[["session_id", "motor_id", "alert_s"]], hide_index=True, width="stretch",
             column_config={"session_id": "Phiên", "motor_id": "Động cơ",
                            "alert_s": st.column_config.NumberColumn("Bật lúc (s)", format="%.1f")})
st.caption("Mở trang **Giám sát phiên**, chọn tập `test` để xem chuỗi đo quanh từng mốc.")
