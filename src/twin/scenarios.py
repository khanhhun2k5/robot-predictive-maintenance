"""Kịch bản mô phỏng: sinh sự cố ẩn (thoáng qua / hệ thống) hiệu chỉnh theo dữ liệu thật."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from src.live.settings import N_MOTORS
from src.twin.calibrate import BaseProfile, Calibration
from src.twin.config import CAUSES, TWIN, TwinConfig
from src.twin.plant import Incident, Plant

SCENARIOS = {
    "random": "Ca ngẫu nhiên (thoáng qua + sự cố hệ thống)",
    "transient": "Chỉ nóng thoáng qua",
    "overload": "Sự cố: quá tải cơ khí",
    "cooling": "Sự cố: mất làm mát",
    "friction": "Sự cố: ma sát / ổ bi",
}
LENGTH_S = 3600.0      # các sự cố được sinh trước cho 1 giờ mô phỏng


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    seed: int
    profile_id: str


def nominal_equilibrium(profile: BaseProfile, cal: Calibration, motor_id: int, t: float, dt: float) -> float:
    """Nhiệt danh định quanh thời điểm t: trung bình nhiệt hồ sơ thật trong ±τ/2 (tối thiểu ±30 s)."""
    half = max(30.0, cal.motor(motor_id).tau_s / 2)
    steps = np.arange(int(max(t - half, 0) / dt), int((t + half) / dt))
    return float(profile.temp[[profile.index(s) for s in steps], motor_id - 1].mean())


def systemic_incident(cause: str, motor_id: int, start: float, rng: np.random.Generator,
                      cal: Calibration, profile: BaseProfile, cfg: TwinConfig = TWIN) -> Incident | None:
    """Đặt cường độ lỗi để nhiệt cân bằng mới vượt giới hạn `systemic_over_limit` °C.

    Trả về None nếu lỗi này không thể đẩy động cơ đó vượt giới hạn một cách thực tế
    (ví dụ mất làm mát trên động cơ gần như không sinh nhiệt).
    """
    p = cal.motor(motor_id)
    inc = cfg.incidents
    target = p.limit + rng.uniform(*inc.systemic_over_limit)
    t_eq = nominal_equilibrium(profile, cal, motor_id, start, cfg.physics.dt_s)
    ramp = float(rng.uniform(*inc.ramp_s))
    if cause == "cooling":
        if t_eq - p.t_amb < 1:
            return None
        kappa = (target - p.t_amb) / (t_eq - p.t_amb)
        if kappa > inc.kappa_cooling[1]:
            return None
        return Incident(motor_id, cause, start, ramp, kappa=float(max(kappa, inc.kappa_cooling[0])))
    q = (target - t_eq) / p.tau_s
    if cause == "friction":
        q /= 0.5 + 0.5 * float(profile.activity[:, motor_id - 1].mean())
    return Incident(motor_id, cause, start, ramp, q=float(max(q, 0.03)))


def transient_incident(motor_id: int, start: float, rng: np.random.Generator, cfg: TwinConfig = TWIN) -> Incident:
    inc = cfg.incidents
    amp = float(rng.uniform(*inc.transient_amp))
    dur = float(rng.uniform(*inc.transient_pulse_s))
    tau = cfg.physics.tau_hot_s
    h = amp / (tau * (1 - np.exp(-dur / tau)))    # đỉnh điểm nóng = amp
    return Incident(motor_id, "transient", start, dur, q=h)


def make_incidents(name: str, rng: np.random.Generator, cal: Calibration, profile: BaseProfile,
                   cfg: TwinConfig = TWIN, length_s: float = LENGTH_S) -> list[Incident]:
    if name not in SCENARIOS:
        raise ValueError(f"Kịch bản không hợp lệ: {name}")
    inc = cfg.incidents
    rate = inc.transient_rate_per_min * (3 if name == "transient" else 1) / 60.0
    out: list[Incident] = []
    t = float(rng.exponential(1 / rate)) if rate > 0 else length_s
    while t < length_s:
        out.append(transient_incident(int(rng.integers(1, N_MOTORS + 1)), t, rng, cfg))
        t += float(rng.exponential(1 / rate))
    if name == "transient":
        return out
    t = float(rng.uniform(*inc.first_systemic_s))
    while t < length_s:
        cause = str(rng.choice(CAUSES)) if name == "random" else name
        for motor in rng.permutation(np.arange(1, N_MOTORS + 1)):
            fault = systemic_incident(cause, int(motor), t, rng, cal, profile, cfg)
            if fault is not None:
                out.append(fault)
                break
        if name != "random":
            break
        t += float(inc.mtbf_systemic_s * rng.uniform(0.6, 1.4))
    return sorted(out, key=lambda i: i.start_s)


def build_plant(name: str, seed: int, cal: Calibration, cfg: TwinConfig = TWIN,
                profile_id: str | None = None) -> Plant:
    rng = np.random.default_rng(seed)
    ids = sorted(cal.profiles)
    profile = cal.profiles[profile_id if profile_id in cal.profiles else ids[int(rng.integers(len(ids)))]]
    incidents = make_incidents(name, rng, cal, profile, cfg)
    return Plant(cal, profile, incidents, seed=int(rng.integers(2**31)), cfg=cfg)
