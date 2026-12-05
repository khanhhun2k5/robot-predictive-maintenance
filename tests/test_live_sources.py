"""Kiểm thử nguồn trực tiếp: ghép ca từ lịch sử, đồng hồ phát lại và thư mục bộ ghi."""

import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.live import engine
from src.live.sources import (
    SESSION_GAP_S,
    FolderSource,
    ReplaySource,
    build_shift,
    read_motor_csv,
)


def _samples() -> pd.DataFrame:
    """Hai phiên × hai động cơ; phiên 2, động cơ 6 có một đoạn tăng nhanh (sinh báo động)."""
    rows = []
    for order, (sid, length) in enumerate([("20240101_100000", 60.0), ("20240102_110000", 90.0)], start=1):
        t = np.arange(0, length, 0.1)
        for motor in (1, 6):
            y = np.full(len(t), 32.0)
            if order == 2 and motor == 6:
                y = 32 + 1.5 * np.clip(t - 30, 0, 15)
            rows.append(pd.DataFrame({"session_id": sid, "session_order": order, "motor_id": motor,
                                      "elapsed_s": t, "temperature": y, "voltage": 7200, "position": 500,
                                      "label": np.nan}))
    return pd.concat(rows, ignore_index=True)


def test_build_shift_offsets_sessions_and_numbers_events() -> None:
    trace, events = build_shift(_samples())
    first = trace[trace.session_id == "20240101_100000"]
    second = trace[trace.session_id == "20240102_110000"]
    assert second.t.min() == pytest.approx(first.t.max() + SESSION_GAP_S, abs=1e-9)
    assert trace.t.is_monotonic_increasing
    assert len(events) >= 1 and events.event_id.iloc[0] == "E0001"
    assert set(events.motor_id) == {6} and (events.session_id == "20240102_110000").all()
    # Mốc sự kiện là thời gian ca (đã cộng offset), nằm trong phiên 2.
    assert events.start_s.min() > second.t.min() + 30


def test_replay_clock_seek_speed_pause_and_loop() -> None:
    trace, events = build_shift(_samples())
    src = ReplaySource(trace, events, speed=5.0, wall_start=1000.0)
    assert src.now(wall=1010.0) == pytest.approx(50.0)
    src.set_speed(20, wall=1010.0)                     # đổi tốc độ không làm nhảy đồng hồ
    assert src.now(wall=1010.0) == pytest.approx(50.0)
    assert src.now(wall=1011.0) == pytest.approx(70.0)
    src.seek(src.length + 5, wall=2000.0)              # tua quá cuối ca → quay vòng
    assert src.now(wall=2000.0) == pytest.approx(5.0)
    src.paused_at = 12.0
    assert src.now(wall=9999.0) == 12.0
    window = src.traces(70.0, 10.0)
    assert window.t.between(60.0, 70.0).all() and len(window)
    assert src.events(0.0).empty and len(src.events(src.length)) == len(events)
    assert src.session_at(70.0) == "20240102_110000"


def _write_motor(folder: Path, motor: int, t: np.ndarray, y: np.ndarray) -> Path:
    path = folder / f"data_motor_{motor}.csv"
    body = "\n".join(f"{a:.1f},500,{b:.2f},7200" for a, b in zip(t, y))
    path.write_text("time,position,temperature,voltage\n" + body + "\n12", encoding="utf-8")  # dòng dở
    return path


def test_read_motor_csv_skips_partial_line_and_missing_file(tmp_path: Path) -> None:
    path = _write_motor(tmp_path, 1, np.arange(0, 3, 1.0), np.full(3, 30.0))
    df = read_motor_csv(path)
    assert len(df) == 3 and df.temperature.notna().all()
    assert read_motor_csv(tmp_path / "missing.csv").empty


def test_folder_source_reads_live_files_and_goes_offline(tmp_path: Path) -> None:
    t = np.arange(0, 120, 0.1)
    p1 = _write_motor(tmp_path, 1, t, np.full(len(t), 33.0))
    _write_motor(tmp_path, 6, t, 32 + 1.5 * np.clip(t - 60, 0, 20))
    now_wall = time.time()
    for p in tmp_path.glob("*.csv"):
        os.utime(p, (now_wall, now_wall))
    src = FolderSource(tmp_path)
    now = src.now()
    assert now == pytest.approx(t[-1], abs=1.0)
    tr = src.traces(now, 60.0)
    assert set(tr.motor_id) == {1, 6} and (tr.t > now - 60).all()
    assert (tr.session_id == tmp_path.name).all()
    ev = src.events(now)
    assert len(ev) == 1 and ev.motor_id.iloc[0] == 6
    # Bộ ghi dừng 10 s → tuổi mẫu tăng → Mất tín hiệu.
    old = now_wall - 10
    os.utime(p1, (old, old))
    for p in tmp_path.glob("*.csv"):
        os.utime(p, (old, old))
    later = src.now()
    snap = engine.snapshot(src.traces(later, 60.0).query("motor_id == 1"), 1, later)
    assert snap.level == engine.OFFLINE


def test_folder_source_empty_folder(tmp_path: Path) -> None:
    src = FolderSource(tmp_path)
    assert src.now() == 0.0
    assert src.traces(0.0, 60.0).empty and src.events(0.0).empty


def test_replay_events_do_not_leak_future_values() -> None:
    trace, events = build_shift(_samples())
    src = ReplaySource(trace, events)
    ev = events.iloc[0]
    mid = float(ev.start_s + 1.0)
    assert ev.end_s > mid, "cần một sự kiện còn kéo dài sau thời điểm giữa"
    seen = src.events(mid).iloc[0]
    past = trace[(trace.motor_id == ev.motor_id) & (trace.t >= ev.start_s) & (trace.t <= mid)]
    assert bool(seen.ongoing)
    assert seen.end_s <= mid and seen.duration_s <= 1.0 + 1e-9
    assert seen.peak_level == past.level.max()
    assert seen.peak_temp == pytest.approx(past.temperature.max())
    done = src.events(float(ev.end_s) + 1).iloc[0]
    assert not bool(done.ongoing) and done.peak_temp == pytest.approx(ev.peak_temp)


def test_read_motor_csv_tail_and_cache(tmp_path: Path) -> None:
    t = np.arange(0, 2000, 0.1)
    path = _write_motor(tmp_path, 1, t, np.full(len(t), 31.0))
    tail = read_motor_csv(path, tail_bytes=10_000)
    assert 0 < len(tail) < len(t) and tail.time.iloc[-1] == pytest.approx(t[-1])
    assert list(tail.columns[:4]) == ["time", "position", "temperature", "voltage"]
    assert tail.temperature.notna().all()             # không có dòng bị cắt nửa ở đầu đoạn đuôi
    assert read_motor_csv(path, tail_bytes=10_000) is tail   # cùng mtime/kích thước → dùng lại


def test_folder_window_matches_full_analysis(tmp_path: Path) -> None:
    t = np.arange(0, 300, 0.1)
    y = 32 + 1.5 * np.clip(t - 250, 0, 20)
    _write_motor(tmp_path, 6, t, y)
    src = FolderSource(tmp_path)
    now = float(t[-1])
    win = src.traces(now, 60.0)
    full = engine.analyze_motor(t, y, 6)
    full = full[full.t > now - 60].reset_index(drop=True)
    np.testing.assert_array_equal(win.level.to_numpy(), full.level.to_numpy())
