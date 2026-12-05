"""Giám sát một phiên: chuỗi nhiệt độ, mức tăng nhiệt và cảnh báo phát lại tại chỗ."""

import pandas as pd
import streamlit as st

from src.dashboard import cache, charts, data

cfg = cache.config()
st.title("Giám sát phiên")
cache.stale_warning()

try:
    catalog = cache.session_catalog()
except FileNotFoundError as exc:
    cache.missing_data_stop(exc)

with st.sidebar:
    st.header("Bộ lọc")
    splits = ["train", "test"]
    split = st.radio("Tập", splits, horizontal=True,
                     index=splits.index(st.session_state.get("split", cfg.default_split)))
    sessions = catalog[catalog.split == split]
    ids = sessions.session_id.tolist()
    if not ids:
        st.warning(f"Tập {split} không có phiên nào trong kho.")
        st.stop()
    preset = st.session_state.get("session_id")
    session_id = st.selectbox("Phiên", ids, index=ids.index(preset) if preset in ids else 0)
    st.session_state["split"], st.session_state["session_id"] = split, session_id
    motors = st.multiselect("Động cơ", list(range(1, 7)), default=list(range(1, 7)),
                            format_func=lambda m: f"Động cơ {m}")
    threshold = st.slider("Ngưỡng tăng nhiệt", cfg.threshold_min, cfg.threshold_max,
                          cfg.default_threshold, cfg.threshold_step)
    lookback = st.radio("Cửa sổ lookback (s)", cfg.lookback_options, horizontal=True,
                        index=cfg.lookback_options.index(cfg.default_lookback))

if not motors:
    st.info("Chọn ít nhất một động cơ ở thanh bên để xem chuỗi đo và cảnh báo.")
    st.stop()

info = sessions[sessions.session_id == session_id].iloc[0]
c1, c2, c3, c4 = st.columns(4)
c1.metric("Chế độ vận hành", info.operating_mode if pd.notna(info.operating_mode) else "—",
          help=info.description if pd.notna(info.description) else None)
c2.metric("Thời lượng", f"{info.duration_s:,.0f} s")
c3.metric("Số mẫu (6 động cơ)", f"{info.samples:,}")
c4.metric("Động cơ có nhãn lỗi", "Chưa có nhãn" if split == "test" else int(info.faulty_motors))

samples = cache.session_samples(split, session_id)
logs = []
for motor in motors:
    m = samples[samples.motor_id == motor]
    time = m.elapsed_s.to_numpy()
    label = None if split == "test" else m.label.to_numpy()
    rise = cache.motor_rise(split, session_id, motor, lookback)
    active = data.replay_motor(time, rise, threshold)
    with st.container(border=True):
        st.plotly_chart(
            charts.motor_timeseries(time, m.temperature.to_numpy(), rise, active, label, threshold, motor),
            width="stretch",
        )
    logs.append(data.alert_log(time, active, label).assign(motor_id=motor))

st.subheader("Nhật ký cảnh báo")
log = pd.concat(logs, ignore_index=True) if logs else pd.DataFrame()
if log.empty:
    st.info("Không có cảnh báo nào với ngưỡng và cửa sổ đang chọn.")
else:
    st.dataframe(
        log[["motor_id", "start_s", "stop_s", "duration_s", "verdict", "delay_s"]],
        hide_index=True, width="stretch",
        column_config={
            "motor_id": "Động cơ",
            "start_s": st.column_config.NumberColumn("Bật (s)", format="%.1f"),
            "stop_s": st.column_config.NumberColumn("Tắt (s)", format="%.1f"),
            "duration_s": st.column_config.NumberColumn("Kéo dài (s)", format="%.1f"),
            "verdict": "Kết luận",
            "delay_s": st.column_config.NumberColumn("Trễ so với khởi phát (s)", format="%.1f"),
        },
    )

with st.expander("Điện áp và vị trí của cả 6 động cơ"):
    st.plotly_chart(charts.session_overview(samples, "voltage", "Điện áp", "Điện áp (thang gốc)"),
                    width="stretch")
    st.plotly_chart(charts.session_overview(samples, "position", "Vị trí", "Vị trí (thang gốc)"),
                    width="stretch")
