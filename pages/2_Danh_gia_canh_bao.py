"""Đánh giá quy tắc cảnh báo trên tập train (các bảng do pipeline báo cáo sinh ra)."""

import streamlit as st

from src.alerts.consistency import key_results
from src.dashboard import cache, charts

cfg = cache.config()
st.title("Đánh giá cảnh báo")
st.caption("Ngưỡng của mỗi phiên được chọn trên các phiên train còn lại (leave-one-session-out; "
           "khi loại phiên lớn thì phiên lớn không tham gia hiệu chỉnh). Đường đánh đổi bên dưới "
           "tính trên toàn bộ train, chỉ để thấy hình dạng đánh đổi.")

try:
    tradeoffs = cache.report("threshold_tradeoffs")
    window = cache.report("window_comparison")
    episodes = cache.report("episodes")
    selected = cache.report("selected_thresholds")
except FileNotFoundError as exc:
    cache.missing_data_stop(exc)

scopes = {"all": "Tất cả phiên", "without_heavy": "Bỏ phiên lớn"}
scope = st.radio("Phạm vi", list(scopes), format_func=scopes.get, horizontal=True)

col1, col2 = st.columns(2)
col1.plotly_chart(charts.threshold_tradeoff(tradeoffs, scope, cfg.default_threshold),
                  width="stretch")
col2.plotly_chart(charts.window_comparison(window, scope), width="stretch")

scenario_labels = {"include_heavy": "Có phiên lớn", "exclude_heavy": "Loại phiên lớn"}
scenario = st.radio("Cách hiệu chỉnh", list(scenario_labels), format_func=scenario_labels.get,
                    horizontal=True, index=list(scenario_labels).index(cfg.default_scenario))
col3, col4 = st.columns(2)
col3.plotly_chart(charts.delay_histogram(episodes, scenario), width="stretch")
col4.plotly_chart(charts.selected_thresholds(selected), width="stretch")

st.subheader("Bảng kết quả chính")
st.dataframe(key_results(window), hide_index=True, width="stretch")
