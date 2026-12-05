"""Lớp bọc Streamlit: cache dữ liệu kho, nguồn trực tiếp theo phiên người dùng, khung trang chung."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import duckdb
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard import charts, data
from src.dashboard import components as ui
from src.ingestion.warehouse import (
    DEFAULT_DB_PATH,
    SQL_DIR,
    MotorWarehouse,
    QueryLibrary,
    is_stale,
)
from src.live.settings import FORECAST, SEVERITY
from src.live.sources import LIVE_DIR, FolderSource, ReplaySource, build_shift
from src.paths import RAW_DATA_DIR
from src.twin.calibrate import Calibration, calibrate
from src.twin.scenarios import SCENARIOS
from src.twin.source import TwinSource

T = TypeVar("T")
SOURCE_REPLAY, SOURCE_FOLDER, SOURCE_TWIN = "replay", "folder", "twin"
SOURCE_LABELS = {SOURCE_REPLAY: "Phát lại", SOURCE_FOLDER: "Thư mục", SOURCE_TWIN: "Mô phỏng"}
SPEEDS = (1, 5, 20, 60)


# --------------------------------------------------------------------------- #
# Kho DuckDB (chỉ đọc)
# --------------------------------------------------------------------------- #
@st.cache_resource
def _connection(version: float) -> duckdb.DuckDBPyConnection:
    """Kết nối chỉ-đọc; `version` (mtime) đổi khi kho được build lại → mở kết nối mới."""
    return duckdb.connect(str(DEFAULT_DB_PATH), read_only=True)


def _db_version() -> float:
    return DEFAULT_DB_PATH.stat().st_mtime if DEFAULT_DB_PATH.exists() else 0.0


def _with_warehouse(fn: Callable[[MotorWarehouse], T]) -> T:
    # Mỗi lần dùng một cursor riêng: kết nối DuckDB không an toàn khi nhiều phiên Streamlit dùng chung.
    cursor = _connection(_db_version()).cursor()
    try:
        return fn(MotorWarehouse(cursor, QueryLibrary(SQL_DIR)))
    finally:
        cursor.close()


@st.cache_data(show_spinner=False, max_entries=256)
def _query(name: str, args: tuple, version: float) -> Any:
    return _with_warehouse(lambda wh: getattr(data, name)(wh, *args))


def q(name: str, *args: Any) -> Any:
    """Gọi `src.dashboard.data.<name>(wh, *args)`, cache theo phiên bản kho."""
    return _query(name, args, _db_version())


@st.cache_resource(show_spinner=False, max_entries=128)
def _figure(name: str, query: str, qargs: tuple, args: tuple, version: float) -> go.Figure:
    return getattr(charts, name)(_query(query, qargs, version), *args)


def fig(name: str, query: str, *args: Any, qargs: tuple = ()) -> go.Figure:
    """`charts.<name>(q(query, *qargs), *args)` dựng một lần mỗi phiên bản kho, dùng chung mọi người xem.

    Dành cho biểu đồ lịch sử nặng (hoạt ảnh 31 khung, box plot): dữ liệu không đổi giữa các lần chạy lại
    nên không dựng lại Plotly mỗi lần người dùng bấm. `st.plotly_chart` chỉ đọc hình, không sửa.
    """
    return _figure(name, query, tuple(qargs), tuple(args), _db_version())


def require_warehouse() -> None:
    if not DEFAULT_DB_PATH.exists():
        st.error("Chưa có kho dữ liệu. Chạy: `python -c \"from src.ingestion.warehouse import "
                 "build_warehouse; build_warehouse()\"`", icon=":material/database:")
        st.stop()
    try:
        stale = is_stale(DEFAULT_DB_PATH, RAW_DATA_DIR)
    except FileNotFoundError:
        stale = False
    if stale:
        st.warning("Kho cũ hơn dữ liệu gốc hoặc cấu hình. Dừng dashboard, build lại kho rồi mở lại.",
                   icon=":material/update:")


# --------------------------------------------------------------------------- #
# Nguồn trực tiếp
# --------------------------------------------------------------------------- #
@st.cache_resource(show_spinner=False)
def _shift(version: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    # Đọc thẳng (không qua cache_data): tránh pickle 320 nghìn dòng; chỉ chạy 1 lần mỗi phiên bản kho.
    return build_shift(_with_warehouse(data.playlist_samples))


@st.cache_resource(show_spinner=False)
def _calibration(version: float) -> Calibration:
    """Tham số bản sao số ước lượng từ kho (τ, nhiệt môi trường, nhiễu, hồ sơ tải) — 1 lần mỗi phiên bản kho."""
    return calibrate(_with_warehouse(data.playlist_samples))


def twin_calibration() -> Calibration:
    return _calibration(_db_version())


def new_twin(scenario: str = "random", seed: int | None = None, speed: float = 5.0) -> TwinSource:
    seed = int(np.random.default_rng().integers(1, 10_000)) if seed is None else int(seed)
    src = TwinSource(twin_calibration(), scenario=scenario, seed=seed, speed=speed)
    st.session_state["twin"] = src
    return src


def use_twin() -> None:
    """Callback: chuyển nguồn sang mô phỏng (đặt trước khi widget thanh bên được vẽ lại)."""
    st.session_state["source_kind"] = SOURCE_TWIN


def warm_up() -> None:
    """Dựng ca phát lại lần đầu, có spinner ở vùng chính (người dùng không thấy trang trống)."""
    if DEFAULT_DB_PATH.exists():
        with st.spinner("Đang dựng ca làm việc từ các phiên lịch sử (chỉ lần đầu)…"):
            _shift(_db_version())


def live_folders() -> list[Path]:
    return sorted(p for p in LIVE_DIR.glob("*") if p.is_dir()) if LIVE_DIR.exists() else []


def source() -> ReplaySource | FolderSource | TwinSource:
    """Nguồn của phiên người dùng hiện tại (mỗi người một đồng hồ phát lại / một nhà máy mô phỏng riêng)."""
    kind = st.session_state.get("source_kind", SOURCE_REPLAY)
    if kind == SOURCE_FOLDER and st.session_state.get("live_folder"):
        return FolderSource(Path(st.session_state["live_folder"]))
    if kind == SOURCE_TWIN:
        twin = st.session_state.get("twin")
        if twin is None or twin.cal is not twin_calibration():
            twin = new_twin()
        return twin
    trace, events = _shift(_db_version())
    src = st.session_state.get("replay")
    if src is None or src.trace is not trace:
        src = ReplaySource(trace, events, speed=5.0)
        # Mở ở đoạn có diễn biến thay vì phút đầu ca yên lặng (người xem thấy ngay hệ thống làm gì).
        if len(events):
            src.seek(max(0.0, float(events.start_s.iloc[0]) - 25))
        st.session_state["replay"] = src
    return src


def sidebar_controls() -> None:
    """Điều khiển nguồn ở thanh bên — dùng chung mọi trang (≤ 3 điều khiển, định luật Hick)."""
    with st.sidebar:
        st.markdown("**Nguồn dữ liệu**")
        folders = live_folders()
        kind = st.segmented_control(
            "Nguồn", [SOURCE_REPLAY, SOURCE_TWIN, SOURCE_FOLDER], key="source_kind", default=SOURCE_REPLAY,
            format_func=SOURCE_LABELS.get, label_visibility="collapsed",
        ) or SOURCE_REPLAY
        if kind == SOURCE_TWIN:
            _twin_controls()
            return
        if kind == SOURCE_FOLDER:
            if not folders:
                st.caption("Chưa có thư mục trong `data/live/`. Chạy `python -m src.live.simulator` "
                           "hoặc trỏ bộ ghi của robot vào đó.")
                st.session_state["live_folder"] = None
            else:
                choice = st.selectbox("Robot", folders, format_func=lambda p: p.name)
                st.session_state["live_folder"] = str(choice)
            return
        src = source()
        assert isinstance(src, ReplaySource)
        speed = st.segmented_control("Tốc độ", SPEEDS, default=int(src.speed) if int(src.speed) in SPEEDS else 5,
                                     format_func=lambda s: f"{s}×", key="speed")
        if speed and speed != src.speed:
            src.set_speed(speed)
        c1, c2 = st.columns(2)
        if src.paused_at is None:
            c1.button("Dừng", icon=":material/pause:", on_click=src.pause, width="stretch")
        else:
            c1.button("Phát", icon=":material/play_arrow:", on_click=src.resume, width="stretch")
        c2.button("Sự cố kế", icon=":material/skip_next:", on_click=_jump_next_event, args=(src,),
                  width="stretch", help="Tua đến 20 s trước lần báo động kế tiếp trong ca")
        st.caption(f"Ca ghép {len(src.trace.session_id.unique())} phiên lịch sử · "
                   f"{src.length / 3600:.1f} giờ · lặp lại khi hết")


def _twin_controls() -> None:
    src = source()
    assert isinstance(src, TwinSource)
    names = list(SCENARIOS)
    scenario = st.selectbox("Kịch bản", names, index=names.index(src.scenario), format_func=SCENARIOS.get,
                            key="twin_scenario")
    speed = st.segmented_control("Tốc độ", SPEEDS, default=int(src.speed) if int(src.speed) in SPEEDS else 5,
                                 format_func=lambda s: f"{s}×", key="twin_speed")
    if speed and speed != src.speed:
        src.set_speed(speed)
    c1, c2 = st.columns(2)
    if src.paused_at is None:
        c1.button("Dừng", icon=":material/pause:", on_click=src.pause, width="stretch", key="twin_toggle")
    else:
        c1.button("Chạy", icon=":material/play_arrow:", on_click=src.resume, width="stretch", key="twin_toggle")
    if c2.button("Ca mới", icon=":material/restart_alt:", width="stretch", key="twin_new",
                 help="Sinh ca mô phỏng mới với kịch bản đã chọn (sự cố ẩn ngẫu nhiên)") or scenario != src.scenario:
        new_twin(scenario, speed=float(speed or src.speed))
        st.session_state.pop("acked", None)
        st.rerun()
    st.caption(f"Bản sao số 6 động cơ hiệu chỉnh từ {len(src.cal.profiles)} phiên thật · hồ sơ tải "
               f"{src.plant.profile.session_id} · ca #{src.seed}. Nguyên nhân sự cố bị ẩn đến khi chấm kết quả.")


def _jump_next_event(src: ReplaySource) -> None:
    if src.all_events.empty:
        st.toast("Ca này không có báo động nào.", icon=":material/info:")
        return
    now = src.now()
    upcoming = src.all_events[src.all_events.start_s > now + 1]
    target = upcoming.start_s.iloc[0] if len(upcoming) else src.all_events.start_s.iloc[0]
    src.seek(max(0.0, float(target) - 20))


# --------------------------------------------------------------------------- #
# Khung trang
# --------------------------------------------------------------------------- #
def page_header(title: str, question: str) -> None:
    """Tiêu đề trang = câu hỏi nghiệp vụ mà trang trả lời."""
    st.html(ui.css())
    require_warehouse()
    st.markdown(f"### {title}")
    st.caption(question)


def acked_events(now: float) -> set[str]:
    """Mã báo động đã xác nhận của người dùng này; xóa khi đồng hồ ca lùi (quay vòng hoặc tua lại),
    vì mã E0001… được dùng lại ở vòng sau."""
    acked: set[str] = st.session_state.setdefault("acked", set())
    last = st.session_state.get("acked_clock")
    if last is not None and now < last - 1:
        acked.clear()
    st.session_state["acked_clock"] = now
    return acked


def footer() -> None:
    src = source()
    st.html(ui.footer_html(q("audit").to_dict(), src.name))


SEVERITY_SETTINGS = SEVERITY
FORECAST_SETTINGS = FORECAST
