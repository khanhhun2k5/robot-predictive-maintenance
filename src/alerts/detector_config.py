"""Đọc và kiểm tra `config/detector.toml` — tham số dùng chung của bộ phát hiện."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from src.paths import CONFIG_DIR

DETECTOR_CONFIG_FILE = CONFIG_DIR / "detector.toml"
KNOWN_SCENARIOS = ("include_heavy", "exclude_heavy")
# Khóa cố định của dim_calibration_scenario: bỏ bớt kịch bản không làm khóa còn lại trôi.
SCENARIO_KEYS = {"include_heavy": 1, "exclude_heavy": 2}
SCENARIO_LABELS = {"include_heavy": "Có phiên lớn", "exclude_heavy": "Loại phiên lớn"}


class DetectorConfigError(ValueError):
    """Tệp cấu hình bộ phát hiện thiếu khóa hoặc có giá trị không hợp lệ."""


@dataclass(frozen=True)
class DetectorConfig:
    thresholds: tuple[float, ...]
    lookback_s: float
    windows: tuple[float, ...]
    smooth_s: float
    hold_s: float
    max_gap_s: float
    base_threshold: float
    deadline_s: float
    heavy_session: str
    scenarios: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.thresholds or any(t <= 0 for t in self.thresholds):
            raise DetectorConfigError("thresholds phải là danh sách số dương, không rỗng")
        if list(self.thresholds) != sorted(set(self.thresholds)):
            raise DetectorConfigError("thresholds phải tăng dần và không trùng")
        if self.base_threshold not in self.thresholds:
            raise DetectorConfigError("base_threshold phải thuộc thresholds")
        if not self.windows or any(w <= 0 for w in self.windows):
            raise DetectorConfigError("windows phải là danh sách số giây dương")
        if list(self.windows) != sorted(set(self.windows)):
            raise DetectorConfigError("windows phải tăng dần và không trùng")
        if self.lookback_s not in self.windows:
            raise DetectorConfigError("lookback_s phải thuộc windows")
        for name in ("smooth_s", "hold_s", "max_gap_s", "deadline_s"):
            if getattr(self, name) <= 0:
                raise DetectorConfigError(f"{name} phải dương")
        if not re.fullmatch(r"\d{8}_\d{6}", self.heavy_session):
            raise DetectorConfigError("heavy_session phải có dạng mã phiên YYYYMMDD_HHMMSS")
        unknown = set(self.scenarios) - set(KNOWN_SCENARIOS)
        if not self.scenarios or unknown:
            raise DetectorConfigError(f"scenarios phải là tập con của {KNOWN_SCENARIOS}")

    def grid(self) -> list[tuple[float, float]]:
        """Mọi cặp (ngưỡng, lookback) — hàng của dim_detector_config."""
        return [(t, w) for w in self.windows for t in self.thresholds]


def _number(value: object, key: str) -> float:
    # bool là con của int trong Python → loại riêng.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DetectorConfigError(f"'{key}' phải là số, nhận {value!r}")
    return value


def load_detector_config(path: Path = DETECTOR_CONFIG_FILE) -> DetectorConfig:
    with Path(path).open("rb") as f:
        raw = tomllib.load(f)
    try:
        det, cal = raw["detector"], raw["calibration"]
        return DetectorConfig(
            thresholds=tuple(_number(v, "thresholds") for v in det["thresholds"]),
            lookback_s=_number(det["lookback_s"], "lookback_s"),
            windows=tuple(_number(v, "windows") for v in det["windows"]),
            smooth_s=_number(det["smooth_s"], "smooth_s"),
            hold_s=_number(det["hold_s"], "hold_s"),
            max_gap_s=_number(det["max_gap_s"], "max_gap_s"),
            base_threshold=_number(det["base_threshold"], "base_threshold"),
            deadline_s=_number(det["deadline_s"], "deadline_s"),
            heavy_session=str(cal["heavy_session"]),
            scenarios=tuple(str(s) for s in cal["scenarios"]),
        )
    except KeyError as exc:
        raise DetectorConfigError(f"Thiếu khóa cấu hình {exc} trong {path}") from exc


DETECTOR = load_detector_config()
