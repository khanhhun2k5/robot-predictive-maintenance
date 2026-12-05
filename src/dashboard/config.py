"""Đọc và kiểm tra `config/dashboard.toml`."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from src.paths import CONFIG_DIR

DEFAULT_CONFIG_FILE = CONFIG_DIR / "dashboard.toml"
SPLITS = ("train", "test")
SCENARIOS = ("include_heavy", "exclude_heavy")


class ConfigError(ValueError):
    """Tệp cấu hình dashboard thiếu khóa hoặc có giá trị không hợp lệ."""


@dataclass(frozen=True)
class DashboardConfig:
    default_threshold: float
    threshold_min: float
    threshold_max: float
    threshold_step: float
    lookback_options: tuple[int, ...]
    default_lookback: int
    default_split: str
    default_scenario: str

    def __post_init__(self) -> None:
        if not 0 < self.threshold_min <= self.default_threshold <= self.threshold_max:
            raise ConfigError("Cần 0 < threshold_min ≤ default_threshold ≤ threshold_max")
        if self.threshold_step <= 0:
            raise ConfigError("threshold_step phải dương")
        if not self.lookback_options or any(v <= 0 for v in self.lookback_options):
            raise ConfigError("lookback_options phải là danh sách số giây dương")
        if self.default_lookback not in self.lookback_options:
            raise ConfigError("default_lookback phải thuộc lookback_options")
        if self.default_split not in SPLITS:
            raise ConfigError(f"default_split phải thuộc {SPLITS}")
        if self.default_scenario not in SCENARIOS:
            raise ConfigError(f"default_scenario phải thuộc {SCENARIOS}")


def load_config(path: Path = DEFAULT_CONFIG_FILE) -> DashboardConfig:
    with Path(path).open("rb") as f:
        raw = tomllib.load(f)
    try:
        alerts, display = raw["alerts"], raw["display"]
        return DashboardConfig(
            default_threshold=float(alerts["default_threshold"]),
            threshold_min=float(alerts["threshold_min"]),
            threshold_max=float(alerts["threshold_max"]),
            threshold_step=float(alerts["threshold_step"]),
            lookback_options=tuple(int(v) for v in alerts["lookback_options"]),
            default_lookback=int(alerts["default_lookback"]),
            default_split=str(display["default_split"]),
            default_scenario=str(display["default_scenario"]),
        )
    except KeyError as exc:
        raise ConfigError(f"Thiếu khóa cấu hình {exc} trong {path}") from exc
