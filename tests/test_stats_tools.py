"""Kiểm thử thuật toán thống kê trên dữ liệu tổng hợp có đáp án biết trước."""

import numpy as np
import pandas as pd
import pytest

from src.monitoring.stats_tools import (
    binary_segmentation,
    correlation_ratio,
    cramers_v,
    dominant_period,
    mann_kendall,
    sen_slope,
    stl_strength,
)

RNG = np.random.default_rng(0)


def test_mann_kendall_detects_direction() -> None:
    t = np.arange(100)
    assert mann_kendall(0.5 * t + RNG.normal(0, 1, 100)).trend == "tăng"
    assert mann_kendall(-0.5 * t + RNG.normal(0, 1, 100)).trend == "giảm"
    assert mann_kendall(RNG.normal(0, 1, 100)).trend == "không rõ"


def test_mann_kendall_edge_cases() -> None:
    assert mann_kendall(np.ones(50)).trend == "không rõ"      # toàn giá trị trùng
    assert mann_kendall(np.array([1.0, 2.0])).trend == "không rõ"  # quá ngắn
    assert mann_kendall(np.array([1, np.nan, 2, 3, 4, 5, 6, 7, 8, 9.0])).trend == "tăng"


def test_sen_slope_exact_on_line() -> None:
    assert sen_slope(3.0 * np.arange(20) + 7) == pytest.approx(3.0)
    # Bền với ngoại lai: 1 điểm gai không đổi độ dốc
    y = 2.0 * np.arange(30)
    y[10] = 1000
    assert sen_slope(y) == pytest.approx(2.0)


def test_dominant_period_finds_sine() -> None:
    t = np.arange(600)
    x = np.sin(2 * np.pi * t / 40) + 0.01 * t + RNG.normal(0, 0.2, 600)
    res = dominant_period(x, fs=1.0, min_period=5)
    assert res.period == pytest.approx(40, rel=0.05)
    assert res.p_value < 0.01


def test_dominant_period_white_noise_not_significant() -> None:
    assert dominant_period(RNG.normal(0, 1, 600), fs=1.0, min_period=5).p_value > 0.01
    assert np.isnan(dominant_period(np.zeros(100)).period)


def test_stl_strength_seasonal_vs_noise() -> None:
    t = np.arange(400)
    seasonal = np.sin(2 * np.pi * t / 20) * 5 + RNG.normal(0, 0.3, 400)
    strong, _ = stl_strength(seasonal, period=20)
    weak, _ = stl_strength(RNG.normal(0, 1, 400), period=20)
    assert strong.seasonal_strength > 0.9
    assert weak.seasonal_strength < 0.5
    with pytest.raises(ValueError):
        stl_strength(np.arange(10.0), period=20)


def test_binary_segmentation_finds_shift() -> None:
    x = np.concatenate([np.full(100, 30.0), np.full(100, 40.0)]) + RNG.normal(0, 0.5, 200)
    cps = binary_segmentation(x)
    assert len(cps) >= 1 and abs(cps[0] - 100) <= 3
    assert binary_segmentation(np.full(200, 30.0)) == []
    assert binary_segmentation(np.arange(5.0)) == []


def test_cramers_v_and_eta() -> None:
    a = pd.Series(["x"] * 500 + ["y"] * 500)
    assert cramers_v(a, a).statistic == pytest.approx(1.0, abs=0.01)
    independent = pd.Series(RNG.integers(0, 2, 1000))
    assert cramers_v(a, independent).statistic < 0.1
    assert cramers_v(a, pd.Series(["k"] * 1000)).statistic == 0.0

    values = pd.Series(np.where(a == "x", 0.0, 10.0))
    assert correlation_ratio(a, values) == pytest.approx(1.0)
    assert correlation_ratio(a, pd.Series(np.ones(1000))) == 0.0
