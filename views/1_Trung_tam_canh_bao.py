"""Trang 1 — Trung tâm cảnh báo: động cơ nào cần xử lý NGAY? (cập nhật mỗi giây)"""

import time

import numpy as np
import streamlit as st

from src.dashboard import cache, charts
from src.dashboard import components as ui
from src.dashboard import theme as th
from src.live import engine

SEV = cache.SEVERITY_SETTINGS
SPAN_S = 120.0
NEW_BADGE_S = th.tokens()["motion"]["new_badge_s"]

cache.page_header("Trung tâm cảnh báo", "Động cơ nào cần xử lý ngay? Màn hình xám = mọi thứ ổn.")


def _remember_changes(snaps: list[engine.MotorSnapshot]) -> set[int]:
    """Nhớ lần đổi mức gần nhất; trả về động cơ vừa *tăng* mức trong NEW_BADGE_S giây (mù thay đổi)."""
    prev: dict[int, int] = st.session_state.setdefault("prev_levels", {})
    changed: dict[int, float] = st.session_state.setdefault("changed_at", {})
    wall = time.time()
    for s in snaps:
        old = prev.get(s.motor_id)
        if old is not None and engine.priority(s.level) < engine.priority(old):
            changed[s.motor_id] = wall
            if s.level in engine.ALARM_LEVELS:
                m = th.level_meta(s.level)
                st.toast(f"Động cơ {s.motor_id}: {m['label']} · {th.temp(s.temperature)}", icon=m["icon"])
        prev[s.motor_id] = s.level
    return {m for m, w in changed.items() if wall - w <= NEW_BADGE_S}


@st.fragment(run_every=th.tokens()["motion"]["refresh_s"])
def live() -> None:
    src = cache.source()
    now = src.now()
    acked = cache.acked_events(now)
    window = src.traces(now, SPAN_S + 30)
    snaps = [engine.snapshot(window[window.motor_id == m], m, now, SEV) for m in range(1, 7)]
    fresh = _remember_changes(snaps)

    session = window.session_id.iloc[-1] if len(window) else "—"
    info = cache.q("session_info").set_index("session_id")
    mode = info.operating_mode.get(session, "") if session in info.index else ""
    st.html(ui.banner_html(snaps, th.clock(now), f"Phiên {session} · {mode}"))

    cols = st.columns(6, gap="small")
    for col, s in zip(cols, snaps):
        hist = window[(window.motor_id == s.motor_id) & window.valid & (window.t > now - 60)]
        hist = hist.groupby(np.floor(hist.t)).temperature.median().to_numpy()
        with col:
            st.html(ui.tile_html(s, hist, SEV.eta_show_s,
                                 is_new=s.motor_id in fresh and s.level != engine.NORMAL))
            if st.button("Chi tiết", key=f"go{s.motor_id}", icon=":material/monitor_heart:", width="stretch",
                         type="primary" if s.level in engine.ALARM_LEVELS else "secondary"):
                st.session_state["motor_id"] = s.motor_id
                st.switch_page("views/2_Chi_tiet_dong_co.py")

    left, right = st.columns([3, 2], gap="medium")
    with left:
        st.markdown('<div class="pm-q">Ai đang tiến gần giới hạn? (2 phút gần nhất)</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.headroom_chart(window, {s.motor_id: s.level for s in snaps},
                                              {m: SEV.limit(m) for m in range(1, 7)}, now, SPAN_S),
                        width="stretch", config={"displayModeBar": False})
    with right:
        events = src.events(now)
        open_n = sum(1 for e in events.event_id if e not in acked)
        st.markdown(f'<div class="pm-q">Báo động trong ca · {open_n} chưa xác nhận</div>', unsafe_allow_html=True)
        if events.empty:
            st.caption("Chưa có báo động nào trong ca.")
        rows = []
        for e in events.iloc[::-1].head(7).itertuples(index=False):
            ago = th.duration(now - e.start_s)
            lead = "đang diễn ra · " if getattr(e, "ongoing", False) else ""
            rows.append(ui.feed_row_html(int(e.peak_level), int(e.motor_id),
                                         f"{lead}đỉnh {th.temp(e.peak_temp)}, {th.rise(e.peak_rise)}",
                                         f"{ago} trước", e.event_id in acked))
        if rows:
            st.html("".join(rows))
        pending = [e for e in events.event_id if e not in acked]
        if pending and st.button(f"Xác nhận {len(pending)} báo động", icon=":material/task_alt:", width="stretch"):
            acked.update(pending)
            st.rerun(scope="fragment")


live()
cache.footer()
