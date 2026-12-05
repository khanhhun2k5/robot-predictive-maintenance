"""Chất lượng dữ liệu cảm biến: quy tắc vi phạm và vị trí tập trung lỗi."""

import streamlit as st

from src.dashboard import cache, charts

st.title("Chất lượng dữ liệu")
cache.stale_warning()
st.caption("Mẫu ngoài khoảng hợp lệ hoặc là gai bị loại khỏi phép tính tăng nhiệt "
           "(nhiệt độ ngoài [0, 100] bị bỏ qua trong replay).")

try:
    rules = cache.quality_rules()
    heat = cache.quality_heatmap()
except FileNotFoundError as exc:
    cache.missing_data_stop(exc)

st.plotly_chart(charts.quality_pareto(rules), width="stretch")
split = st.radio("Tập", ["train", "test"], horizontal=True)
st.plotly_chart(charts.quality_heatmap(heat, split), width="stretch")
with st.expander("Bảng quy tắc"):
    st.dataframe(rules, hide_index=True, width="stretch")
