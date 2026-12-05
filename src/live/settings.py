"""Tham số phân mức và dự báo: mục [severity], [forecast] của config/detector.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from src.alerts.detector_config import (
    DETECTOR,
    DETECTOR_CONFIG_FILE,
    DetectorConfigError,
)

N_MOTORS = 6


@dataclass(frozen=True)
class SeveritySettings:
    temp_limit: tuple[float, ...]   # giới hạn nhiệt động cơ 1..6 (°C)
    watch_rise: float
    watch_hold_s: float
    eta_show_s: float
    clear_s: float
    stale_s: float
    # Luật cảnh báo đã kiểm chứng (mục [detector]).
    threshold: float
    lookback_s: float
    over_limit_hold_s: float = 20.0

    def __post_init__(self) -> None:
        if len(self.temp_limit) != N_MOTORS or any(not 0 < v <= 100 for v in self.temp_limit):
            raise DetectorConfigError(f"temp_limit cần {N_MOTORS} giá trị trong (0, 100]")
        for name in ("watch_rise", "watch_hold_s", "eta_show_s", "clear_s", "stale_s",
                     "threshold", "lookback_s", "over_limit_hold_s"):
            if getattr(self, name) <= 0:
                raise DetectorConfigError(f"{name} phải dương")
        if self.watch_rise >= self.threshold:
            raise DetectorConfigError("watch_rise phải nhỏ hơn ngưỡng cảnh báo")

    def limit(self, motor_id: int) -> float:
        return float(self.temp_limit[int(motor_id) - 1])

    def with_threshold(self, threshold: float) -> SeveritySettings:
        """Bản sao với ngưỡng khác (trang what-if); watch_rise giữ nguyên nếu vẫn hợp lệ."""
        watch = min(self.watch_rise, threshold / 2)
        return SeveritySettings(self.temp_limit, watch, self.watch_hold_s, self.eta_show_s,
                                self.clear_s, self.stale_s, float(threshold), self.lookback_s,
                                self.over_limit_hold_s)


@dataclass(frozen=True)
class ForecastSettings:
    history_s: float
    horizon_s: float
    alpha: float
    beta: float
    phi: float
    z: float
    eval_horizon_s: int

    def __post_init__(self) -> None:
        if not (0 < self.alpha < 1 and 0 < self.beta < 1 and 0 < self.phi <= 1):
            raise DetectorConfigError("alpha, beta phải trong (0, 1); phi trong (0, 1]")
        if min(self.history_s, self.horizon_s, self.z, self.eval_horizon_s) <= 0:
            raise DetectorConfigError("history_s, horizon_s, z, eval_horizon_s phải dương")


def load_settings(path: Path = DETECTOR_CONFIG_FILE) -> tuple[SeveritySettings, ForecastSettings]:
    with Path(path).open("rb") as f:
        raw = tomllib.load(f)
    try:
        sev, fc = raw["severity"], raw["forecast"]
        severity = SeveritySettings(
            temp_limit=tuple(float(v) for v in sev["temp_limit"]),
            watch_rise=float(sev["watch_rise"]), watch_hold_s=float(sev["watch_hold_s"]),
            eta_show_s=float(sev["eta_show_s"]), clear_s=float(sev["clear_s"]),
            stale_s=float(sev["stale_s"]),
            threshold=float(DETECTOR.base_threshold), lookback_s=float(DETECTOR.lookback_s),
            over_limit_hold_s=float(sev.get("over_limit_hold_s", SeveritySettings.over_limit_hold_s)),
        )
        forecast = ForecastSettings(
            history_s=float(fc["history_s"]), horizon_s=float(fc["horizon_s"]),
            alpha=float(fc["alpha"]), beta=float(fc["beta"]), phi=float(fc["phi"]), z=float(fc["z"]),
            eval_horizon_s=int(fc["eval_horizon_s"]),
        )
    except KeyError as exc:
        raise DetectorConfigError(f"Thiếu khóa cấu hình {exc} trong {path}") from exc
    return severity, forecast


SEVERITY, FORECAST = load_settings()
