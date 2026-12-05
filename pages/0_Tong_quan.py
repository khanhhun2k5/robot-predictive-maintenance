"""Trang Tổng quan: chỉ số chính và trạng thái cảnh báo mọi phiên."""

import math

import streamlit as st

from src.dashboard import cache, charts, data

cfg = cache.config()
st.title("Giám sát nhiệt động cơ robot")
cache.stale_warning()

scenario_labels = {"include_heavy": "Có phiên lớn", "exclude_heavy": "Loại phiên lớn"}
left, right = st.columns(2)
scenario = left.segmented_control(
    "Cách hiệu chỉnh ngưỡng", list(scenario_labels), format_func=scenario_labels.get,
    default=cfg.default_scenario, key="scenario",
) or cfg.default_scenario
lookback = right.segmented_control(
    "Cửa sổ lookback (s) – áp cho cả trang", list(cfg.lookback_options),
    default=cfg.default_lookback, key="lookback",
) or cfg.default_lookback

try:
    window = cache.report("window_comparison")
    pairs = cache.report("by_session_motor")
    episodes = cache.report("comparison_episodes")
    unlabeled = cache.report("unlabeled_replay")
except FileNotFoundError as exc:
    cache.missing_data_stop(exc)

kpi = data.headline_kpis(window, scenario, lookback)
st.caption(f"Chỉ số đánh giá: leave-one-session-out trên {kpi.sessions} phiên train "
           f"({kpi.motor_hours:.2f} giờ-động cơ). Phiên test chưa có nhãn nên chỉ hiển thị "
           "cảnh báo, không chấm điểm.")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Phiên train được chấm", kpi.sessions)
c2.metric(f"Phát hiện trong {data.DEADLINE_S} s", f"{kpi.detected_within_deadline}/{kpi.observed_onsets}",
          help="Số khởi phát quan sát được có cảnh báo bật trong hạn. Đoạn lỗi có từ đầu phiên "
               "không tính vào mẫu số.")
c3.metric("Cảnh báo giả / giờ-động cơ", f"{kpi.false_per_motor_hour:.2f}",
          help=f"{kpi.false_alerts} lần cảnh báo giả")
c4.metric("Độ trễ trung vị",
          "—" if math.isnan(kpi.median_delay_s) else f"{kpi.median_delay_s:.1f} s")

outcomes = data.episode_outcomes(episodes, scenario, lookback)
matrix = data.status_matrix(pairs, outcomes, unlabeled, scenario, lookback)
col_map, col_bar = st.columns([3, 2])
with col_map:
    st.plotly_chart(charts.status_heatmap(matrix, lookback), width="stretch")
    if lookback != data.PAIR_LOOKBACK_S:
        st.caption(f"Ở cửa sổ {lookback} s báo cáo chỉ lưu số cảnh báo giả tổng (thẻ phía trên), "
                   f"chưa có theo từng cặp, nên ô cảnh báo giả chỉ tô ở cửa sổ {data.PAIR_LOOKBACK_S} s. "
                   f"Phiên test luôn dùng cửa sổ {int(unlabeled.lookback_s.iloc[0])} s.")
with col_bar:
    st.plotly_chart(charts.faults_by_motor(outcomes, lookback), width="stretch")
    st.markdown("**Mở chi tiết một phiên**")
    sessions = matrix[["split", "session_id"]].drop_duplicates()
    options = list(sessions.itertuples(index=False, name=None))
    choice = st.selectbox("Phiên", options, format_func=lambda o: f"{o[0]} · {o[1]}",
                          label_visibility="collapsed")
    if st.button("Xem trong Giám sát phiên →", type="primary"):
        st.session_state["split"], st.session_state["session_id"] = choice
        st.switch_page("pages/1_Giam_sat_phien.py")

st.subheader(f"Các đoạn lỗi (train, cửa sổ {lookback} s)")
st.dataframe(
    outcomes[["session_id", "motor_id", "threshold", "first_label_1_s", "fault_s", "outcome", "delay_s"]],
    hide_index=True, width="stretch",
    column_config={
        "session_id": "Phiên", "motor_id": "Động cơ", "threshold": "Ngưỡng",
        "first_label_1_s": st.column_config.NumberColumn("Khởi phát (s)", format="%.1f"),
        "fault_s": st.column_config.NumberColumn("Thời lượng lỗi (s)", format="%.1f"),
        "outcome": "Kết luận",
        "delay_s": st.column_config.NumberColumn("Độ trễ (s)", format="%.1f"),
    },
)
