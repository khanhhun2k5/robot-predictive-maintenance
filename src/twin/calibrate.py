"""Hiệu chỉnh bản sao số từ dữ liệu thật — không dùng nhãn.

* τ thân động cơ: hồi quy AR(1) trên trung vị 5 s mỗi phiên (ΔT = −(Δt/τ)·(T − T̄) + ε),
  kẹp trong [tau_min_s, tau_max_s].
* Nhiệt môi trường T_amb: phân vị 1 % nhiệt hợp lệ của động cơ.
* Nhiễu cảm biến: độ lệch chuẩn của mẫu thô quanh trung vị 1 s.
* Hồ sơ tải danh định: suy ngược từ một phiên thật khỏe mạnh, p(t) = dT̂/dt + (T̂ − T_amb)/τ, với
  T̂ là nhiệt đã làm trơn. Không có sự cố thì mô phỏng tái tạo đúng T̂ của phiên đó; điện áp và
  vị trí được giữ nguyên từ phiên thật.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.live.settings import N_MOTORS, SEVERITY, SeveritySettings
from src.twin.config import TWIN, TwinConfig

VALID = (0, 100)
MIN_PROFILE_S = 300.0    # chỉ phiên đủ dài, liên tục làm hồ sơ nền
MAX_PROFILE_ERR_C = 1.0  # hồ sơ chạy hở (không sự cố) phải bám nhiệt thật trong ngần này (°C, trung bình |sai|)


@dataclass(frozen=True)
class MotorParams:
    motor_id: int
    tau_s: float          # hằng số thời gian thân động cơ (s)
    t_amb: float          # nhiệt môi trường (°C)
    limit: float          # giới hạn nhiệt (°C) — từ config/detector.toml
    noise_sd: float       # nhiễu cảm biến trước lượng tử hóa (°C)
    t_typical: float      # trung vị nhiệt lịch sử (°C)


@dataclass(frozen=True)
class BaseProfile:
    """Hồ sơ nền 10 Hz của 6 động cơ, phát ping-pong (xuôi rồi ngược) nên liên tục khi lặp."""

    session_id: str
    heat: np.ndarray        # (n, 6) nhiệt nạp danh định °C/s
    temp: np.ndarray        # (n, 6) nhiệt thật đã làm trơn (mô phỏng không sự cố tái tạo đường này)
    temp0: np.ndarray       # (6,) nhiệt ban đầu °C
    voltage: np.ndarray     # (n, 6) mV
    position: np.ndarray    # (n, 6)
    activity: np.ndarray    # (n, 6) mức hoạt động chuẩn hóa (trung bình 1)

    @property
    def n(self) -> int:
        return len(self.heat)

    def index(self, step: int) -> int:
        period = 2 * self.n - 2
        k = int(step) % period
        return k if k < self.n else period - k


@dataclass(frozen=True)
class Calibration:
    params: tuple[MotorParams, ...]
    profiles: dict[str, BaseProfile]

    def motor(self, motor_id: int) -> MotorParams:
        return self.params[int(motor_id) - 1]

    @property
    def tau(self) -> np.ndarray:
        return np.array([p.tau_s for p in self.params])

    @property
    def t_amb(self) -> np.ndarray:
        return np.array([p.t_amb for p in self.params])


def _valid(df: pd.DataFrame) -> pd.DataFrame:
    return df[df.temperature.between(*VALID)]


def estimate_tau(samples: pd.DataFrame, motor_id: int, cfg: TwinConfig = TWIN, bin_s: float = 5.0) -> float:
    g = _valid(samples[samples.motor_id == motor_id])
    num = den = 0.0
    for _sid, s in g.groupby("session_id"):
        med = s.groupby(np.floor(s.elapsed_s / bin_s)).temperature.median()
        if len(med) < 20:
            continue
        # chỉ cặp giây liền nhau (khoảng hở cắt chuỗi)
        idx = med.index.to_numpy()
        y = med.to_numpy(float)
        ok = np.diff(idx) == 1
        d = np.diff(y)[ok]
        x = (y[:-1] - y.mean())[ok]
        num += float(d @ x)
        den += float(x @ x)
    a = -num / den if den > 0 else 0.0
    tau = bin_s / a if a > 0 else cfg.physics.tau_max_s
    return float(np.clip(tau, cfg.physics.tau_min_s, cfg.physics.tau_max_s))


def estimate_noise(samples: pd.DataFrame, motor_id: int) -> float:
    g = _valid(samples[samples.motor_id == motor_id])
    if g.empty:
        return 0.3
    med = g.groupby(["session_id", np.floor(g.elapsed_s)]).temperature.transform("median")
    sd = float((g.temperature - med).std())
    return float(np.clip(sd if np.isfinite(sd) else 0.3, 0.1, 2.0))


def motor_params(samples: pd.DataFrame, cfg: TwinConfig = TWIN,
                 sev: SeveritySettings = SEVERITY) -> tuple[MotorParams, ...]:
    out = []
    for m in range(1, N_MOTORS + 1):
        g = _valid(samples[samples.motor_id == m])
        t_amb = float(g.temperature.quantile(0.01)) if len(g) else 25.0
        out.append(MotorParams(m, estimate_tau(samples, m, cfg), t_amb, sev.limit(m), estimate_noise(samples, m),
                               float(g.temperature.median()) if len(g) else t_amb + 5))
    return tuple(out)


def build_profile(samples: pd.DataFrame, session_id: str, params: tuple[MotorParams, ...],
                  cfg: TwinConfig = TWIN) -> BaseProfile:
    s = samples[samples.session_id == session_id]
    length = float(s.elapsed_s.max())
    dt = cfg.physics.dt_s
    grid = np.arange(0.0, length, dt)
    heat, temps, volt, pos, act = [], [], [], [], []
    for p in params:
        g = _valid(s[s.motor_id == p.motor_id]).sort_values("elapsed_s")
        ser = pd.Series(g.temperature.to_numpy(float), index=pd.to_timedelta(g.elapsed_s.to_numpy(), unit="s"))
        smooth = ser.rolling("5s", min_periods=1).median().rolling("5s", min_periods=1).mean()
        # rolling() trễ ~2,5 s: dịch về giữa cửa sổ cho đúng pha
        tt = g.elapsed_s.to_numpy() - 2.5
        T = np.interp(grid, tt, smooth.to_numpy())
        T = np.maximum(T, p.t_amb)
        dT = np.gradient(T, dt)
        heat.append(np.clip(dT + (T - p.t_amb) / p.tau_s, 0.0, None))
        temps.append(T)
        raw = s[s.motor_id == p.motor_id].sort_values("elapsed_s")
        v = raw.voltage.where(raw.voltage.between(5000, 9000)).interpolate(limit_direction="both")
        volt.append(np.interp(grid, raw.elapsed_s.to_numpy(), v.fillna(7200).to_numpy(float)))
        x = np.interp(grid, raw.elapsed_s.to_numpy(), raw.position.ffill().fillna(0).to_numpy(float))
        speed = pd.Series(np.abs(np.r_[0, np.diff(x)])).rolling(50, min_periods=1).mean().to_numpy()
        mean = speed.mean()
        act.append(np.clip(speed / mean, 0, 3) if mean > 1e-6 else np.ones_like(speed))
        pos.append(x)
    temp = np.column_stack(temps)
    return BaseProfile(session_id, np.column_stack(heat), temp, temp[0].copy(), np.column_stack(volt),
                       np.column_stack(pos), np.column_stack(act))


def profile_fidelity(profile: BaseProfile, params: tuple[MotorParams, ...], cfg: TwinConfig = TWIN) -> np.ndarray:
    """Sai số tuyệt đối trung bình (°C) mỗi động cơ khi chạy hở mô hình thân trên hồ sơ, so với nhiệt thật.

    Lớn khi nhiệt thật giảm nhanh hơn τ cho phép (nhiệt nạp bị kẹp về 0) — hồ sơ đó không dùng.
    """
    tau = np.array([p.tau_s for p in params])
    amb = np.array([p.t_amb for p in params])
    dt = cfg.physics.dt_s
    T = profile.temp[0].copy()
    err = np.zeros(len(params))
    for k in range(1, profile.n):
        T = T + dt * (profile.heat[k - 1] - (T - amb) / tau)
        err += np.abs(T - profile.temp[k])
    return err / max(profile.n - 1, 1)


def profile_sessions(samples: pd.DataFrame) -> list[str]:
    """Phiên khỏe mạnh đủ dài: không có nhãn lỗi nào, dài ≥ MIN_PROFILE_S, mọi động cơ có dữ liệu."""
    agg = samples.groupby("session_id").agg(length=("elapsed_s", "max"), faults=("label", lambda x: (x == 1).sum()),
                                            motors=("motor_id", "nunique"))
    ok = agg[(agg.length >= MIN_PROFILE_S) & (agg.faults == 0) & (agg.motors == N_MOTORS)]
    return sorted(ok.index)


def calibrate(samples: pd.DataFrame, cfg: TwinConfig = TWIN, sev: SeveritySettings = SEVERITY) -> Calibration:
    """`samples`: cột session_id, motor_id, elapsed_s, temperature, voltage, position, label."""
    params = motor_params(samples, cfg, sev)
    profiles = {sid: build_profile(samples, sid, params, cfg) for sid in profile_sessions(samples)}
    good = {sid: pr for sid, pr in profiles.items() if profile_fidelity(pr, params, cfg).max() <= MAX_PROFILE_ERR_C}
    if not good:      # dữ liệu ít (test) hoặc không hồ sơ nào đạt: lấy phiên dài nhất
        sid = str(samples.groupby("session_id").elapsed_s.max().idxmax())
        good = {sid: profiles.get(sid) or build_profile(samples, sid, params, cfg)}
    return Calibration(params, good)
