"""Nguồn dữ liệu cho trang trực tiếp.

Hai nguồn có cùng giao diện ``LiveSource``:

* ``ReplaySource`` nối mọi phiên lịch sử (theo thứ tự thời gian, không chia train/test)
  thành một *ca làm việc* liên tục, rồi phát theo đồng hồ thật × tốc độ, lặp lại khi hết.
  Vì engine là nhân quả, ca được phân tích một lần; mỗi nhịp chỉ cắt theo `now`.
* ``FolderSource`` đọc đuôi các tệp ``data_motor_<k>.csv`` mà bộ ghi của robot đang ghi
  (cùng định dạng với dữ liệu gốc). Mỗi nhịp phân tích lại cửa sổ gần nhất.
"""

from __future__ import annotations

import io
import time as _time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np
import pandas as pd

from src.live import engine
from src.live.settings import N_MOTORS, SEVERITY, SeveritySettings
from src.paths import DATA_DIR

LIVE_DIR = DATA_DIR / "live"
SESSION_GAP_S = 2.0      # nghỉ giữa hai phiên trong ca (< stale_s nên không báo mất tín hiệu)
WARMUP_S = 120.0         # FolderSource: phân tích lại bấy nhiêu giây gần nhất mỗi nhịp
TRACE_COLUMNS = ["motor_id", "t", "temperature", "voltage", "position", "valid", "rise", "eta_s",
                 "rule_alert", "level_raw", "level", "session_id", "label"]


class LiveSource(Protocol):
    name: str

    def now(self) -> float:
        """Thời điểm hiện tại theo trục thời gian của nguồn (giây)."""

    def traces(self, now: float, span_s: float) -> pd.DataFrame:
        """Dấu vết đã phân tích của 6 động cơ trong (now − span_s, now]."""

    def events(self, now: float) -> pd.DataFrame:
        """Sự kiện báo động đã bắt đầu tới `now` (trong vòng phát hiện tại)."""


# --------------------------------------------------------------------------- #
# Ca làm việc ghép từ lịch sử
# --------------------------------------------------------------------------- #
def build_shift(samples: pd.DataFrame, sev: SeveritySettings = SEVERITY) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Phân tích từng phiên × động cơ rồi đặt các phiên nối tiếp trên một trục thời gian ca.

    `samples` cần cột session_id, session_order, motor_id, elapsed_s, temperature, voltage,
    position, label (label NULL nếu phiên chưa có sổ sự cố). Trả về (trace, events) với
    `t` là giây tính từ đầu ca.
    """
    traces, events = [], []
    offset = 0.0
    for _order, sess in samples.sort_values("session_order").groupby("session_order", sort=True):
        sid = sess.session_id.iloc[0]
        length = float(sess.elapsed_s.max())
        for motor_id, g in sess.groupby("motor_id", sort=True):
            g = g.sort_values("elapsed_s", kind="stable")
            tr = engine.analyze_motor(g.elapsed_s.to_numpy(), g.temperature.to_numpy(), int(motor_id), sev)
            ev = engine.alarm_events(tr)
            tr["t"] += offset
            tr["motor_id"] = int(motor_id)
            tr["voltage"] = g.voltage.to_numpy()
            tr["position"] = g.position.to_numpy()
            tr["session_id"] = sid
            tr["label"] = g.label.to_numpy()
            traces.append(tr)
            if len(ev):
                ev = ev.assign(motor_id=int(motor_id), session_id=sid,
                               start_s=ev.start_s + offset, end_s=ev.end_s + offset)
                events.append(ev)
        offset += length + SESSION_GAP_S
    trace = pd.concat(traces, ignore_index=True)[TRACE_COLUMNS].sort_values(["t", "motor_id"], kind="stable")
    ev_cols = ["motor_id", "session_id", "start_s", "end_s", "duration_s", "peak_level", "peak_temp", "peak_rise"]
    ev = pd.concat(events, ignore_index=True)[ev_cols] if events else pd.DataFrame(columns=ev_cols)
    ev = ev.sort_values("start_s", kind="stable").reset_index(drop=True)
    ev.insert(0, "event_id", [f"E{i + 1:04d}" for i in range(len(ev))])
    return trace.reset_index(drop=True), ev


@dataclass
class ReplaySource:
    """Phát lại ca lịch sử theo đồng hồ thật × `speed`; lặp lại sau khi hết ca."""

    trace: pd.DataFrame
    all_events: pd.DataFrame
    speed: float = 5.0
    start_at: float = 0.0                  # vị trí trong ca lúc bấm phát (giây)
    wall_start: float = field(default_factory=_time.time)
    paused_at: float | None = None
    name: str = "Phát lại lịch sử"

    @property
    def length(self) -> float:
        return float(self.trace.t.max()) + SESSION_GAP_S

    def now(self, wall: float | None = None) -> float:
        if self.paused_at is not None:
            return self.paused_at
        wall = _time.time() if wall is None else wall
        return (self.start_at + (wall - self.wall_start) * self.speed) % self.length

    def seek(self, position: float, wall: float | None = None) -> None:
        self.start_at = float(position) % self.length
        self.wall_start = _time.time() if wall is None else wall
        if self.paused_at is not None:
            self.paused_at = self.start_at

    def set_speed(self, speed: float, wall: float | None = None) -> None:
        self.seek(self.now(wall), wall)
        self.speed = float(speed)

    def pause(self) -> None:
        self.paused_at = self.now()

    def resume(self) -> None:
        position = self.paused_at if self.paused_at is not None else self.now()
        self.paused_at = None
        self.seek(position)

    def traces(self, now: float, span_s: float) -> pd.DataFrame:
        t = self.trace.t.to_numpy()
        lo, hi = np.searchsorted(t, [now - span_s, now], side="right")
        return self.trace.iloc[lo:hi]

    def events(self, now: float) -> pd.DataFrame:
        """Sự kiện đã bật tính đến `now`; sự kiện đang diễn ra chỉ dùng mẫu đến `now` (không lộ tương lai)."""
        ev = self.all_events[self.all_events.start_s <= now].copy()
        ev["ongoing"] = ev.end_s > now
        if not ev.ongoing.any():
            return ev
        t = self.trace.t.to_numpy()
        for i in ev.index[ev.ongoing]:
            lo = np.searchsorted(t, ev.at[i, "start_s"], side="left")
            hi = np.searchsorted(t, now, side="right")
            part = self.trace.iloc[lo:hi]
            part = part[part.motor_id == ev.at[i, "motor_id"]]
            if part.empty:
                continue
            temps = part.temperature.where(part.valid)
            ev.at[i, "end_s"] = float(part.t.max())
            ev.at[i, "duration_s"] = float(part.t.max() - ev.at[i, "start_s"])
            ev.at[i, "peak_level"] = int(part.level.max())
            ev.at[i, "peak_temp"] = float(temps.max()) if temps.notna().any() else np.nan
            ev.at[i, "peak_rise"] = float(part.rise.max()) if part.rise.notna().any() else np.nan
        return ev

    def session_at(self, now: float) -> str | None:
        upto = self.traces(now, 5.0)
        return None if upto.empty else str(upto.session_id.iloc[-1])


# --------------------------------------------------------------------------- #
# Thư mục do bộ ghi của robot ghi vào
# --------------------------------------------------------------------------- #
TAIL_BYTES = 1_000_000   # ≈ 45 phút ở 10 Hz: đủ cho cửa sổ nhật ký 10 phút + khởi động
_CSV_CACHE: dict[str, tuple[tuple[int, int], pd.DataFrame]] = {}


def read_motor_csv(path: Path, tail_bytes: int = TAIL_BYTES) -> pd.DataFrame:
    """Đọc phần đuôi một tệp bộ ghi (tệp lớn dần suốt ca) và bỏ dòng cuối dở dang.

    Kết quả được nhớ theo (mtime, kích thước): nhiều người xem / nhiều lần gọi trong một nhịp
    không đọc lại đĩa. DataFrame trả về dùng chung — không sửa tại chỗ.
    """
    cols = ["time", "position", "temperature", "voltage"]
    path = Path(path)
    try:
        stat = path.stat()
    except FileNotFoundError:
        return pd.DataFrame(columns=cols)
    key = (stat.st_mtime_ns, stat.st_size)
    hit = _CSV_CACHE.get(str(path))
    if hit is not None and hit[0] == key:
        return hit[1]
    with path.open("rb") as f:
        header = f.readline()
        if stat.st_size > len(header) + tail_bytes:
            f.seek(stat.st_size - tail_bytes)
            body = f.read()
            body = body[body.find(b"\n") + 1:]          # bỏ dòng bị cắt ở đầu đoạn đuôi
        else:
            body = f.read()
    text = (header + body).decode("utf-8", errors="replace")
    # Dòng cuối chưa có ký tự xuống dòng = bộ ghi đang ghi dở → bỏ (tránh mốc thời gian giả).
    if not text.endswith("\n"):
        text = text[: text.rfind("\n") + 1]
    try:
        df = pd.read_csv(io.StringIO(text), usecols=lambda c: c in {*cols, "label"}, on_bad_lines="skip")
    except pd.errors.EmptyDataError:
        df = pd.DataFrame(columns=cols)
    for c in cols:
        df[c] = pd.to_numeric(df.get(c), errors="coerce")
    df = df.dropna(subset=["time"]).sort_values("time", kind="stable")
    _CSV_CACHE[str(path)] = (key, df)
    return df


@dataclass
class FolderSource:
    """Đọc `data/live/<robot_id>/data_motor_<k>.csv` đang được ghi.

    Trục thời gian là cột `time` của bộ ghi. `now` = thời điểm mẫu mới nhất cộng thời gian
    thật đã trôi kể từ lần tệp được ghi cuối, nên bộ ghi dừng → tuổi mẫu tăng → Mất tín hiệu.
    """

    folder: Path
    sev: SeveritySettings = SEVERITY
    name: str = "Thư mục trực tiếp"

    def _files(self) -> dict[int, Path]:
        return {k: Path(self.folder) / f"data_motor_{k}.csv" for k in range(1, N_MOTORS + 1)}

    def _read(self) -> dict[int, pd.DataFrame]:
        return {k: read_motor_csv(p) for k, p in self._files().items()}

    def now(self) -> float:
        latest, wall_lag = -np.inf, 0.0
        for p in self._files().values():
            df = read_motor_csv(p)
            if len(df) and df.time.iloc[-1] > latest:
                latest = float(df.time.iloc[-1])
                wall_lag = max(0.0, _time.time() - p.stat().st_mtime)
        return latest + wall_lag if np.isfinite(latest) else 0.0

    def traces(self, now: float, span_s: float) -> pd.DataFrame:
        parts = []
        for k, df in self._read().items():
            df = df[(df.time > now - span_s - WARMUP_S) & (df.time <= now)]
            if df.empty:
                continue
            tr = engine.analyze_motor(df.time.to_numpy(), df.temperature.to_numpy(), k, self.sev)
            tr["motor_id"] = k
            tr["voltage"] = df.voltage.to_numpy()
            tr["position"] = df.position.to_numpy()
            tr["session_id"] = Path(self.folder).name
            tr["label"] = np.nan
            parts.append(tr[tr.t > now - span_s])
        if not parts:
            return pd.DataFrame(columns=TRACE_COLUMNS)
        return pd.concat(parts, ignore_index=True)[TRACE_COLUMNS].sort_values(["t", "motor_id"], kind="stable")

    def events(self, now: float) -> pd.DataFrame:
        """Báo động trong 10 phút gần nhất (giới hạn đã biết: nguồn thư mục chưa lưu nhật ký cả ca)."""
        tr = self.traces(now, WARMUP_S * 5)
        rows = []
        for k, g in tr.groupby("motor_id"):
            ev = engine.alarm_events(g.reset_index(drop=True))
            if len(ev):
                rows.append(ev.assign(motor_id=k, session_id=Path(self.folder).name))
        if not rows:
            return pd.DataFrame(columns=["event_id", "motor_id", "session_id", "start_s", "end_s",
                                         "duration_s", "peak_level", "peak_temp", "peak_rise"])
        ev = pd.concat(rows, ignore_index=True).sort_values("start_s").reset_index(drop=True)
        ev.insert(0, "event_id", [f"L{int(s * 10):d}-{m}" for s, m in zip(ev.start_s, ev.motor_id)])
        return ev
