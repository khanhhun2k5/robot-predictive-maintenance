"""Nhà máy mô phỏng: 6 động cơ, mô hình nhiệt hai nút, sự cố ẩn và tác động của người điều hành.

Mô hình (mỗi động cơ, bước dt = 0,1 s):

    dT/dt = p(t)·L + q_lỗi(L) − g·(T − T_amb) / (τ·κ)        thân động cơ
    dS/dt = h(t) − S / τ_hot                                   điểm nóng cuộn dây / cảm biến
    đọc   = làm_tròn(T + S + nhiễu)                            cảm biến số nguyên °C như dữ liệu gốc

p(t) là nhiệt nạp danh định suy ngược từ phiên thật, L là hệ số tải, g hệ số tản nhiệt
(tăng làm mát), κ độ suy giảm làm mát (lỗi), q_lỗi nhiệt dư của lỗi:
quá tải ∝ L² (tổn hao I²R), ma sát ∝ L·hoạt động, mất làm mát → κ > 1.
Sự cố *thoáng qua* chỉ nạp vào S nên tự tắt trong vài giây; sự cố *hệ thống* nạp vào T nên kéo dài.

Bộ tư vấn KHÔNG đọc trạng thái ẩn của lớp này — chỉ đọc mẫu cảm biến (`samples`) và nhật ký hành động.
"""

from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.live.settings import N_MOTORS
from src.twin.calibrate import BaseProfile, Calibration
from src.twin.config import ACTIONS, CAUSES, TWIN, TwinConfig


@dataclass
class Incident:
    motor_id: int
    kind: str                  # transient | overload | cooling | friction
    start_s: float
    ramp_s: float = 1.0        # transient: thời lượng xung (s)
    q: float = 0.0             # °C/s ở tải 1 (quá tải, ma sát); transient: cường độ nạp điểm nóng
    kappa: float = 1.0         # mất làm mát
    cleared_s: float | None = None
    cleared_by: str | None = None

    @property
    def systemic(self) -> bool:
        return self.kind in CAUSES

    def active(self, t: float) -> bool:
        return t >= self.start_s and (self.cleared_s is None or t < self.cleared_s)

    def strength(self, t: float) -> float:
        if not self.active(t):
            return 0.0
        return float(min(1.0, (t - self.start_s) / max(self.ramp_s, 1e-9)))


@dataclass
class ActionRecord:
    action_id: int
    motor_id: int
    action: str
    t_cmd: float
    t_effect: float
    effect: float                 # hệ số hiệu quả thực tế (ẩn với người điều hành)
    advice: dict = field(default_factory=dict)   # dự báo của bộ tư vấn lúc ra quyết định
    outcome: dict = field(default_factory=dict)  # điền khi chấm kết quả


class _Buffer:
    """Mảng (n, 6) lớn dần, cấp phát gấp đôi."""

    def __init__(self, width: int = N_MOTORS) -> None:
        self.data = np.empty((1024, width))
        self.n = 0

    def append(self, row: np.ndarray) -> None:
        if self.n == len(self.data):
            self.data = np.vstack([self.data, np.empty_like(self.data)])
        self.data[self.n] = row
        self.n += 1

    def view(self) -> np.ndarray:
        return self.data[: self.n]

    def drop_first(self, k: int) -> None:
        """Bỏ `k` dòng đầu (cũ nhất); giữ dung lượng vừa đủ để không phình mãi."""
        k = min(max(int(k), 0), self.n)
        if k == 0:
            return
        keep = self.data[k: self.n]
        self.data = np.empty((max(1024, 2 * len(keep)), self.data.shape[1]))
        self.data[: len(keep)] = keep
        self.n = len(keep)


class Plant:
    def __init__(self, cal: Calibration, profile: BaseProfile, incidents: list[Incident], seed: int = 0,
                 cfg: TwinConfig = TWIN) -> None:
        self.cfg = cfg
        self.cal = cal
        self.profile = profile
        self.incidents = sorted(incidents, key=lambda i: i.start_s)
        self.rng = np.random.default_rng(seed)
        self.tau = cal.tau
        self.t_amb = cal.t_amb
        self.noise = np.array([p.noise_sd for p in cal.params])
        self.T = profile.temp0.astype(float).copy()
        self.S = np.zeros(N_MOTORS)
        self.load_cmd = np.ones(N_MOTORS)     # tải do người điều hành đặt
        self.off_until = np.full(N_MOTORS, -np.inf)   # khởi động lại / bảo trì
        self.stopped = np.zeros(N_MOTORS, bool)
        self.extra = np.zeros((N_MOTORS, N_MOTORS))   # extra[nguồn, đích]: tải dồn từ nguồn sang đích
        self.g = np.ones(N_MOTORS)
        self.hot_pulses: list[tuple[int, float, float, float]] = []   # (motor, start, end, h)
        self.held_pos = np.full(N_MOTORS, np.nan)
        self.step = 0
        self.t = 0.0
        self.actions: list[ActionRecord] = []
        self._queue: list[tuple[float, int, str, int, float]] = []   # (t, seq, kind, motor, value)
        self._seq = itertools.count()
        self._time = _Buffer(1)
        self._temp, self._volt, self._pos = _Buffer(), _Buffer(), _Buffer()
        for inc in self.incidents:
            if inc.kind == "transient":
                h = inc.q
                self.hot_pulses.append((inc.motor_id - 1, inc.start_s, inc.start_s + inc.ramp_s, h))

    # ------------------------------------------------------------------ #
    # Trạng thái ẩn (chỉ cho chấm điểm / hồi cứu, không cho bộ tư vấn)
    # ------------------------------------------------------------------ #
    def active_fault(self, motor_id: int, t: float | None = None) -> Incident | None:
        t = self.t if t is None else t
        for inc in self.incidents:
            if inc.motor_id == motor_id and inc.systemic and inc.active(t):
                return inc
        return None

    def _drop_overlapping_faults(self) -> None:
        """Mỗi động cơ chỉ mang một lỗi hệ thống tại một thời điểm.

        Lỗi mới khởi phát khi lỗi cũ chưa được xử lý sẽ bị bỏ (đánh dấu `superseded`). Nếu không bỏ,
        nó nằm ẩn sau lỗi cũ rồi bật lên ngay với cường độ đầy đủ khi lỗi cũ vừa được sửa.
        """
        for m in range(1, N_MOTORS + 1):
            live = [i for i in self.incidents if i.motor_id == m and i.systemic and i.active(self.t)]
            for later in live[1:]:
                later.cleared_s, later.cleared_by = later.start_s, "superseded"

    def load(self, t: float | None = None) -> np.ndarray:
        """Hệ số tải hiệu dụng của 6 động cơ."""
        t = self.t if t is None else t
        on = ~self.stopped & (t >= self.off_until)
        return np.where(on, self.load_cmd, 0.0) + self.extra.sum(axis=0) * on

    # ------------------------------------------------------------------ #
    # Tích phân
    # ------------------------------------------------------------------ #
    def advance_to(self, t_end: float) -> None:
        dt = self.cfg.physics.dt_s
        ph = self.cfg.physics
        while self.t + dt <= t_end + 1e-9:
            self._process_queue()
            self._drop_overlapping_faults()
            k = self.profile.index(self.step)
            p_nom = self.profile.heat[k]
            act = self.profile.activity[k]
            L = self.load()
            q = np.zeros(N_MOTORS)
            kappa = np.ones(N_MOTORS)
            q_elec = np.zeros(N_MOTORS)
            for m in range(N_MOTORS):
                inc = self.active_fault(m + 1)
                if inc is None:
                    continue
                s = inc.strength(self.t)
                if inc.kind == "overload":
                    q[m] = s * inc.q * L[m] ** 2
                    q_elec[m] = q[m]
                elif inc.kind == "friction":
                    q[m] = s * inc.q * L[m] * (0.5 + 0.5 * act[m])
                    q_elec[m] = 0.5 * q[m]
                else:
                    kappa[m] = 1 + s * (inc.kappa - 1)
            h = np.zeros(N_MOTORS)
            for m, a, b, hv in self.hot_pulses:
                if a <= self.t < b:
                    h[m] += hv
            dT = p_nom * L + q - self.g * (self.T - self.t_amb) / (self.tau * kappa)
            dS = h - self.S / ph.tau_hot_s
            self.T += dt * dT
            self.S += dt * dS
            self.t = round(self.t + dt, 6)
            self.step += 1
            reading = self.T + self.S + self.rng.normal(0, self.noise)
            if ph.sensor_step > 0:
                reading = np.round(reading / ph.sensor_step) * ph.sensor_step
            moving = L > 0.05
            self.held_pos = np.where(moving | np.isnan(self.held_pos), self.profile.position[k], self.held_pos)
            volt = self.profile.voltage[k] - ph.sag_mv_per_cps * q_elec
            self._time.append(np.array([self.t]))
            self._temp.append(reading)
            self._volt.append(volt)
            self._pos.append(self.held_pos.copy())

    def trim(self, before_t: float) -> None:
        """Quên mẫu có t ≤ `before_t` (phiên mô phỏng chạy lâu trên dashboard không chiếm RAM mãi).

        Không ảnh hưởng vật lý hay lệnh: chỉ bộ đệm mẫu cảm biến bị cắt.
        """
        k = int(np.searchsorted(self._time.view()[:, 0], before_t, side="right"))
        for buf in (self._time, self._temp, self._volt, self._pos):
            buf.drop_first(k)

    def samples(self, t_from: float = -np.inf, t_to: float = np.inf) -> pd.DataFrame:
        """Mẫu cảm biến dạng dài (motor_id, t, temperature, voltage, position) trong (t_from, t_to]."""
        t = self._time.view()[:, 0]
        lo, hi = np.searchsorted(t, [t_from, t_to], side="right")
        n = hi - lo
        return pd.DataFrame({
            "motor_id": np.tile(np.arange(1, N_MOTORS + 1), n),
            "t": np.repeat(t[lo:hi], N_MOTORS),
            "temperature": self._temp.view()[lo:hi].ravel(),
            "voltage": self._volt.view()[lo:hi].ravel(),
            "position": self._pos.view()[lo:hi].ravel(),
        })

    # ------------------------------------------------------------------ #
    # Hành động của người điều hành
    # ------------------------------------------------------------------ #
    def _schedule(self, t: float, kind: str, motor: int, value: float = 0.0) -> None:
        heapq.heappush(self._queue, (t, next(self._seq), kind, motor, value))

    def _process_queue(self) -> None:
        while self._queue and self._queue[0][0] <= self.t + 1e-9:
            t, _, kind, m, value = heapq.heappop(self._queue)
            if kind == "load":
                self.load_cmd[m] = value
            elif kind == "g":
                self.g[m] = value
            elif kind == "stop":
                self.stopped[m] = bool(value)
            elif kind == "off":
                self.off_until[m] = value
            elif kind == "shift":
                nb = self.cfg.actions.neighbor(m + 1) - 1
                self.extra[m, nb] = value
            elif kind == "inrush":
                tau_h = self.cfg.physics.tau_hot_s
                dur = 1.0
                h = value / (tau_h * (1 - np.exp(-dur / tau_h)))
                self.hot_pulses.append((m, t, t + dur, h))
            elif kind == "clear":
                inc = self.active_fault(m + 1, t)
                if inc is not None:
                    inc.cleared_s, inc.cleared_by = t, "reset" if value == 1 else "maintenance"

    def act(self, motor_id: int, action: str, advice: dict | None = None) -> ActionRecord:
        """Ra lệnh tại `self.t` (gọi `advance_to(now)` trước). Hiệu lực sau trễ chấp hành ngẫu nhiên."""
        if action not in ACTIONS:
            raise ValueError(f"Hành động không hợp lệ: {action}")
        if not 1 <= motor_id <= N_MOTORS:
            raise ValueError(f"Động cơ không hợp lệ: {motor_id}")
        a = self.cfg.actions
        m = motor_id - 1
        delay = float(self.rng.uniform(*a.delay_s)) if action != "wait" else 0.0
        eff = float(self.rng.uniform(*a.effect_spread))
        te = self.t + delay
        fault = self.active_fault(motor_id)
        if action == "boost_cooling":
            boost = a.cooling_boost_broken if fault is not None and fault.kind == "cooling" else a.cooling_boost
            self._schedule(te, "g", m, 1 + (boost - 1) * eff)
        elif action == "reduce_load":
            self._schedule(te, "load", m, 1 - (1 - a.reduce_to) * eff)
        elif action == "shift_load":
            self._schedule(te, "load", m, 1 - (1 - a.shift_to) * eff)
            self._schedule(te, "shift", m, a.shift_extra * eff)
        elif action == "reset":
            self._schedule(te, "off", m, te + a.reset_off_s)
            self._schedule(te + a.reset_off_s, "stop", m, 0)      # khởi động lại = chạy lại, kể cả sau "Dừng"
            self._schedule(te + a.reset_off_s, "inrush", m, float(self.rng.uniform(*a.reset_inrush_c)))
            if fault is not None and self.rng.random() < self.cfg.incidents.reset_clears[fault.kind]:
                self._schedule(te + a.reset_off_s, "clear", m, 1)
        elif action == "stop":
            self._schedule(te, "stop", m, 1)
        elif action == "maintenance":
            self._schedule(te, "stop", m, 1)
            self._schedule(te + a.repair_s, "clear", m, 2)
            self._schedule(te + a.repair_s, "stop", m, 0)
            self._schedule(te + a.repair_s, "load", m, 1.0)
            self._schedule(te + a.repair_s, "g", m, 1.0)
            self._schedule(te + a.repair_s, "shift", m, 0.0)
        elif action == "restore":
            for kind, value in (("stop", 0), ("load", 1.0), ("g", 1.0), ("shift", 0.0)):
                self._schedule(te, kind, m, value)
        rec = ActionRecord(len(self.actions) + 1, motor_id, action, self.t, te, eff, dict(advice or {}))
        self.actions.append(rec)
        return rec
