"""Lớp bọc cache Streamlit quanh `src.dashboard.data`. Chỉ các trang mới import module này."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

import duckdb
import numpy as np
import pandas as pd
import streamlit as st

from src.dashboard import data
from src.dashboard.config import DashboardConfig, load_config
from src.ingestion.warehouse import DEFAULT_DB_PATH, SQL_DIR, MotorWarehouse, QueryLibrary, is_stale
from src.paths import RAW_DATA_DIR

T = TypeVar("T")


@st.cache_resource
def config() -> DashboardConfig:
    return load_config()


@st.cache_resource
def _connection() -> duckdb.DuckDBPyConnection:
    """Kết nối chỉ-đọc dùng chung. Dashboard không bao giờ dựng lại kho."""
    if not DEFAULT_DB_PATH.exists():
        raise FileNotFoundError(f"Chưa có {DEFAULT_DB_PATH}. Dựng kho bằng build_warehouse() trước "
                                "(xem README).")
    return duckdb.connect(str(DEFAULT_DB_PATH), read_only=True)


def _with_warehouse(fn: Callable[[MotorWarehouse], T]) -> T:
    """Chạy `fn` trên một cursor riêng: kết nối DuckDB không an toàn khi các phiên
    Streamlit (mỗi phiên một luồng) dùng chung đồng thời."""
    cursor = _connection().cursor()
    try:
        return fn(MotorWarehouse(cursor, QueryLibrary(SQL_DIR)))
    finally:
        cursor.close()


def warehouse_is_stale() -> bool:
    """Kho cũ hơn dữ liệu gốc hoặc SQL dựng bảng (False nếu máy không có data/raw)."""
    try:
        return is_stale(DEFAULT_DB_PATH, RAW_DATA_DIR)
    except FileNotFoundError:
        return False


def stale_warning() -> None:
    if DEFAULT_DB_PATH.exists() and warehouse_is_stale():
        st.warning("Kho DuckDB cũ hơn dữ liệu gốc. Dựng lại kho và chạy lại pipeline báo cáo "
                   "để số liệu cập nhật (dashboard chỉ đọc, không tự dựng lại).")


def report(name: str) -> pd.DataFrame:
    """Bảng báo cáo; cache theo thời điểm sửa tệp nên chạy lại pipeline là thấy số mới."""
    path = data.REPORTS_DIR / data.REPORT_FILES[name]
    return _report(name, path.stat().st_mtime if path.exists() else 0.0)


@st.cache_data(show_spinner=False)
def _report(name: str, mtime: float) -> pd.DataFrame:
    return data.load_report(name)


def _db_version() -> float:
    return DEFAULT_DB_PATH.stat().st_mtime if DEFAULT_DB_PATH.exists() else 0.0


def session_catalog() -> pd.DataFrame:
    return _session_catalog(_db_version())


@st.cache_data(show_spinner=False)
def _session_catalog(version: float) -> pd.DataFrame:
    return _with_warehouse(data.session_catalog)


def session_samples(split: str, session_id: str) -> pd.DataFrame:
    return _session_samples(split, session_id, _db_version())


@st.cache_data(show_spinner="Đang đọc chuỗi đo…")
def _session_samples(split: str, session_id: str, version: float) -> pd.DataFrame:
    return _with_warehouse(lambda wh: data.session_samples(wh, split, session_id))


def motor_rise(split: str, session_id: str, motor_id: int, lookback_s: int) -> np.ndarray:
    return _motor_rise(split, session_id, motor_id, lookback_s, _db_version())


@st.cache_data(show_spinner=False)
def _motor_rise(split: str, session_id: str, motor_id: int, lookback_s: int, version: float) -> np.ndarray:
    s = session_samples(split, session_id)
    m = s[s.motor_id == motor_id]
    return data.motor_rise(m.elapsed_s.to_numpy(), m.temperature.to_numpy(), lookback_s)


def quality_rules() -> pd.DataFrame:
    return _quality(_db_version())[0]


def quality_heatmap() -> pd.DataFrame:
    return _quality(_db_version())[1]


@st.cache_data(show_spinner=False)
def _quality(version: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    return _with_warehouse(lambda wh: (data.quality_rules(wh), data.quality_heatmap(wh)))


def missing_data_stop(exc: Exception) -> None:
    """Báo lỗi thiếu dữ liệu thân thiện rồi dừng trang."""
    st.error(f"Không nạp được dữ liệu: {exc}")
    st.stop()
