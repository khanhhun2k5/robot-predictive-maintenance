"""Nguồn trực tiếp từ bản sao số — cùng giao diện `LiveSource` với phát lại và thư mục bộ ghi,
nên trang Trung tâm cảnh báo / Chi tiết / Nhật ký chạy được nguyên vẹn trên mô phỏng; thêm
`act()` và `assess()` cho trang Điều hành.

Nhà máy được tích phân *lười*: chỉ chạy tới `now` khi có người đọc. Vì mô phỏng nhân quả,
kết quả y hệt chạy đều từng bước; lệnh của người điều hành luôn được áp tại `now` hiện hành.
"""

from __future__ import annotations

import threading
import time as _time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.live import engine
from src.live.settings import N_MOTORS, SEVERITY, SeveritySettings
from src.live.sources import TRACE_COLUMNS
from src.twin import advisor as adv
from src.twin.calibrate import Calibration
from src.twin.config import TWIN, TwinConfig
from src.twin.plant import ActionRecord, Plant
from src.twin.scenarios import build_plant

WARMUP_S = 120.0        # phân tích thêm bấy nhiêu giây trước cửa sổ (mức tăng 5 s, trễ hồi, Holt)
HISTORY_S = 1800.0      # nhật ký báo động: 30 phút gần nhất
OBS_S = 800.0           # dữ liệu cho bộ tư vấn (tìm khởi phát 600 s + cửa sổ nền)
KEEP_S = HISTORY_S + WARMUP_S + 200.0   # bộ đệm mẫu giữ bấy nhiêu giây gần nhất (≥ mọi cửa sổ đọc)
MEMO_SIZE = 32         # số kết quả assess/traces gần nhất được nhớ (cùng thời điểm mô phỏng → dùng lại)
EVENT_COLUMNS = ["event_id", "motor_id", "session_id", "start_s", "end_s", "duration_s", "peak_level",
                 "peak_temp", "peak_rise", "ongoing"]


@dataclass
class TwinSource:
    cal: Calibration
    scenario: str = "random"
    seed: int = 1
    speed: float = 5.0
    cfg: TwinConfig = TWIN
    sev: SeveritySettings = SEVERITY
    name: str = "Mô phỏng (bản sao số)"
    plant: Plant = field(init=False)
    start_at: float = 0.0
    wall_start: float = field(default_factory=_time.time)
    paused_at: float | None = None

    def __post_init__(self) -> None:
        self.plant = build_plant(self.scenario, self.seed, self.cal, self.cfg)
        self._lock = threading.RLock()
        self._events_cache: tuple[tuple[int, float], pd.DataFrame] | None = None
        # Ghi nhớ theo (thời điểm, bước tích phân, số lệnh): khi tạm dừng hoặc nhiều lần vẽ lại cùng
        # một thời điểm mô phỏng (bấm nút, đổi phương án so sánh) thì không tính lại từ đầu.
        self._memo: dict[tuple, object] = {}
        self._trimmed_at = 0.0

    def _memo_get(self, key: tuple) -> object | None:
        with self._lock:
            return self._memo.get(key)

    def _memo_put(self, key: tuple, value: object) -> None:
        with self._lock:
            self._memo[key] = value
            while len(self._memo) > MEMO_SIZE:
                self._memo.pop(next(iter(self._memo)))

    @property
    def session_id(self) -> str:
        return f"SIM-{self.scenario}-{self.seed}"

    # ------------------------------------------------------------------ #
    # Đồng hồ
    # ------------------------------------------------------------------ #
    def now(self, wall: float | None = None) -> float:
        if self.paused_at is not None:
            return self.paused_at
        wall = _time.time() if wall is None else wall
        return self.start_at + (wall - self.wall_start) * self.speed

    def set_speed(self, speed: float, wall: float | None = None) -> None:
        wall = _time.time() if wall is None else wall
        self.start_at, self.wall_start = self.now(wall), wall
        self.speed = float(speed)

    def pause(self) -> None:
        self.paused_at = self.now()

    def resume(self) -> None:
        position = self.paused_at if self.paused_at is not None else self.now()
        self.paused_at = None
        self.start_at, self.wall_start = position, _time.time()

    def _advance(self, now: float) -> None:
        with self._lock:
            self._advance_locked(now)

    def _advance_locked(self, now: float) -> None:
        """Tiến nhà máy tới `now`; thỉnh thoảng cắt mẫu cũ hơn KEEP_S (gọi khi đang giữ khóa)."""
        self.plant.advance_to(now)
        if self.plant.t - self._trimmed_at > KEEP_S:      # cắt dồn mỗi KEEP_S → bộ đệm ≤ 2·KEEP_S
            self.plant.trim(self.plant.t - KEEP_S)
            self._trimmed_at = self.plant.t

    def _samples(self, t_from: float, t_to: float) -> pd.DataFrame:
        """Tiến nhà máy tới `t_to` rồi đọc mẫu — cả hai trong khóa để không đọc bộ đệm đang ghi dở."""
        with self._lock:
            self._advance_locked(t_to)
            return self.plant.samples(t_from, t_to)

    # ------------------------------------------------------------------ #
    # Giao diện LiveSource
    # ------------------------------------------------------------------ #
    def _analyze(self, raw: pd.DataFrame, t_from: float) -> pd.DataFrame:
        parts = []
        for m, g in raw.groupby("motor_id", sort=True):
            tr = engine.analyze_motor(g.t.to_numpy(), g.temperature.to_numpy(), int(m), self.sev)
            tr["motor_id"] = int(m)
            tr["voltage"] = g.voltage.to_numpy()
            tr["position"] = g.position.to_numpy()
            tr["session_id"] = self.session_id
            tr["label"] = np.nan
            parts.append(tr[tr.t > t_from])
        if not parts:
            return pd.DataFrame(columns=TRACE_COLUMNS)
        return pd.concat(parts, ignore_index=True)[TRACE_COLUMNS].sort_values(["t", "motor_id"], kind="stable")

    def traces(self, now: float, span_s: float) -> pd.DataFrame:
        with self._lock:
            self._advance_locked(now)
            key = ("traces", round(now, 3), float(span_s), self.plant.step)
            hit = self._memo.get(key)
            raw = None if hit is not None else self.plant.samples(now - span_s - WARMUP_S, now)
        if hit is not None:
            return hit.copy()
        out = self._analyze(raw, now - span_s).reset_index(drop=True)
        self._memo_put(key, out)
        return out.copy()

    def events(self, now: float) -> pd.DataFrame:
        """Báo động trong 30 phút gần nhất; sự kiện còn mở tới mẫu cuối được đánh dấu `ongoing`."""
        with self._lock:
            self._advance_locked(now)
            key = (self.plant.step, round(now, 1))
            if self._events_cache is not None and self._events_cache[0] == key:
                return self._events_cache[1]
            raw = self.plant.samples(now - HISTORY_S - WARMUP_S, now)
        tr = self._analyze(raw, now - HISTORY_S)
        rows = []
        for m, g in tr.groupby("motor_id"):
            g = g.reset_index(drop=True)
            ev = engine.alarm_events(g)
            if len(ev):
                last_alarm = bool(engine.alarm_mask(g)[-1])
                ev = ev.assign(motor_id=int(m), session_id=self.session_id, ongoing=False)
                if last_alarm:
                    ev.loc[ev.index[-1], "ongoing"] = True
                rows.append(ev)
        if rows:
            ev = pd.concat(rows, ignore_index=True).sort_values("start_s", kind="stable").reset_index(drop=True)
            ev["event_id"] = [f"S{int(np.rint(s * 10)):d}-{m}" for s, m in zip(ev.start_s, ev.motor_id)]
            ev = ev[EVENT_COLUMNS]
        else:
            ev = pd.DataFrame(columns=EVENT_COLUMNS)
        with self._lock:
            self._events_cache = (key, ev)
        return ev

    # ------------------------------------------------------------------ #
    # Điều hành
    # ------------------------------------------------------------------ #
    def observations(self, now: float, motor_id: int) -> pd.DataFrame:
        obs = self._samples(now - OBS_S, now)
        return obs[obs.motor_id == motor_id]

    def assess(self, motor_id: int, now: float, simulate: bool | None = None) -> adv.Assessment:
        with self._lock:
            self._advance_locked(now)
            key = ("assess", motor_id, round(now, 3), simulate, self.plant.step, len(self.plant.actions))
            hit = self._memo.get(key)
            if hit is not None:
                return hit
            obs = self.plant.samples(now - OBS_S, now)
            records = list(self.plant.actions)
        nb = self.cfg.actions.neighbor(motor_id)
        a = adv.assess(obs[obs.motor_id == motor_id], self.cal.motor(motor_id), now, records,
                       neighbor=(obs[obs.motor_id == nb], self.cal.motor(nb)),
                       seed=int(now) * 7 + motor_id, cfg=self.cfg, simulate=simulate)
        self._memo_put(key, a)
        return a

    def act(self, motor_id: int, action: str, advice: dict | None = None) -> ActionRecord:
        now = self.now()
        with self._lock:
            self._advance_locked(now)
            rec = self.plant.act(motor_id, action, advice)
            self._events_cache = None
        return rec

    def outcomes(self, now: float) -> list[tuple[ActionRecord, dict]]:
        """Chấm mọi lệnh đã ra (lệnh đã chấm xong được nhớ, không chấm lại)."""
        with self._lock:
            return self._outcomes(now)

    def _outcomes(self, now: float) -> list[tuple[ActionRecord, dict]]:
        self._advance_locked(now)
        out = []
        for r in self.plant.actions:
            if r.outcome.get("verdict") not in (None, "pending"):
                out.append((r, r.outcome))
                continue
            t_end = r.t_cmd + self.cfg.advisor.eval_after_s
            obs = self.plant.samples(r.t_cmd - 60, min(now, t_end + 1))
            nb_alarm = False
            if r.action == "shift_load" and now >= t_end:
                nb = self.cfg.actions.neighbor(r.motor_id)
                g = obs[obs.motor_id == nb]
                tr = engine.analyze_motor(g.t.to_numpy(), g.temperature.to_numpy(), nb, self.sev)
                before = tr[tr.t <= r.t_cmd].level.isin(engine.ALARM_LEVELS)
                after = tr[tr.t > r.t_cmd].level.isin(engine.ALARM_LEVELS)
                nb_alarm = bool(after.any() and not (len(before) and before.iloc[-1]))
            r.outcome = adv.evaluate(r, obs[obs.motor_id == r.motor_id], now, nb_alarm, self.cfg)
            out.append((r, r.outcome))
        return out

    def truth(self, motor_id: int, t: float) -> str | None:
        """Nguyên nhân thật tại t — chỉ để hồi cứu sau khi lệnh đã được chấm, không đưa cho bộ tư vấn."""
        inc = self.plant.active_fault(motor_id, t)
        return None if inc is None else inc.kind

    @property
    def motors(self) -> range:
        return range(1, N_MOTORS + 1)
