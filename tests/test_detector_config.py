"""Kiểm thử config/detector.toml và việc các module replay đọc hằng từ đó."""

from pathlib import Path

import pytest

from src.alerts import evaluation, followup, replay
from src.alerts.detector_config import (
    DETECTOR,
    DetectorConfigError,
    load_detector_config,
)

VALID = """
[detector]
thresholds = [0.5, 1, 5]
lookback_s = 5
windows = [5, 10]
smooth_s = 1
hold_s = 0.5
max_gap_s = 1
base_threshold = 5
deadline_s = 15

[calibration]
heavy_session = "20240325_155003"
scenarios = ["include_heavy", "exclude_heavy"]
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "cấu hình.toml"   # tên có dấu để bắt lỗi đường dẫn Unicode
    path.write_text(text, encoding="utf-8")
    return path


def test_repo_config_keeps_legacy_values_and_types() -> None:
    # Lưới 12 giá trị cũ, giữ nguyên kiểu int/float để CSV báo cáo không đổi định dạng.
    assert DETECTOR.thresholds == (0.5, 1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12)
    assert [type(t) for t in DETECTOR.thresholds[:2]] == [float, int]
    assert (DETECTOR.lookback_s, DETECTOR.windows) == (5, (5, 10))
    assert (DETECTOR.smooth_s, DETECTOR.hold_s, DETECTOR.max_gap_s) == (1, 0.5, 1)
    assert (DETECTOR.base_threshold, DETECTOR.deadline_s) == (5, 15)
    assert DETECTOR.heavy_session == "20240325_155003"
    assert DETECTOR.scenarios == ("include_heavy", "exclude_heavy")


def test_alert_modules_read_constants_from_config() -> None:
    assert replay.THRESHOLDS is DETECTOR.thresholds
    assert replay.HEAVY_SESSION == DETECTOR.heavy_session
    assert (replay.LOOKBACK_S, replay.SMOOTH_S, replay.HOLD_S, replay.MAX_GAP_S) == (
        DETECTOR.lookback_s, DETECTOR.smooth_s, DETECTOR.hold_s, DETECTOR.max_gap_s)
    assert followup.WINDOWS == DETECTOR.windows
    assert evaluation.BASE_THRESHOLD == DETECTOR.base_threshold
    assert evaluation.DEADLINE_S == DETECTOR.deadline_s


def test_grid_is_thresholds_times_windows(tmp_path: Path) -> None:
    cfg = load_detector_config(_write(tmp_path, VALID))
    assert cfg.grid() == [(0.5, 5), (1, 5), (5, 5), (0.5, 10), (1, 10), (5, 10)]


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("thresholds = [0.5, 1, 5]", "thresholds = []", "không rỗng"),
        ("thresholds = [0.5, 1, 5]", "thresholds = [0, 1, 5]", "số dương"),
        ("thresholds = [0.5, 1, 5]", "thresholds = [1, 0.5, 5]", "tăng dần"),
        ("thresholds = [0.5, 1, 5]", "thresholds = [0.5, 1, 1, 5]", "tăng dần"),
        ("base_threshold = 5", "base_threshold = 7", "base_threshold"),
        ("lookback_s = 5", "lookback_s = 7", "lookback_s"),
        ("windows = [5, 10]", "windows = [5, 5]", "windows"),
        ("windows = [5, 10]", "windows = [10, 5]", "windows"),
        ("deadline_s = 15", "deadline_s = 0", "deadline_s"),
        ("hold_s = 0.5", "hold_s = true", "phải là số"),
        ('heavy_session = "20240325_155003"', 'heavy_session = "  "', "heavy_session"),
        ('heavy_session = "20240325_155003"', "heavy_session = \"2024'; x\"", "heavy_session"),
        ('scenarios = ["include_heavy", "exclude_heavy"]', 'scenarios = ["mọi_phiên"]', "scenarios"),
        ("deadline_s = 15\n", "", "deadline_s"),
    ],
)
def test_invalid_config_is_rejected(tmp_path: Path, old: str, new: str, message: str) -> None:
    assert old in VALID
    with pytest.raises(DetectorConfigError, match=message):
        load_detector_config(_write(tmp_path, VALID.replace(old, new)))
