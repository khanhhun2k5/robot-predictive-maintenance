"""Kiểm thử động cơ phân mức cảnh báo sớm (src/live/engine.py) trên chuỗi tổng hợp."""

import numpy as np
import pandas as pd
import pytest

from src.alerts.detector_config import DetectorConfigError
from src.live import engine
from src.live.settings import FORECAST, SEVERITY, SeveritySettings

HZ = 10


def _ramp(flat_s: float = 60, ramp_s: float = 20, slope: float = 1.5, tail_s: float = 60,
          start: float = 30.0) -> tuple[np.ndarray, np.ndarray]:
    """Phẳng → tăng đều `slope` °C/s trong `ramp_s` → phẳng; lấy mẫu 10 Hz."""
    t = np.arange(0, flat_s + ramp_s + tail_s, 1 / HZ)
    y = start + slope * np.clip(t - flat_s, 0, ramp_s)
    return t, y


def _sev(**kw) -> SeveritySettings:
    base = dict(temp_limit=(66, 41, 47, 51, 55, 40), watch_rise=2.5, watch_hold_s=2, eta_show_s=120,
                clear_s=5, stale_s=3, threshold=5.0, lookback_s=5.0)
    return SeveritySettings(**{**base, **kw})


# --------------------------------------------------------------------------- #
# Phân mức
# --------------------------------------------------------------------------- #
def test_ramp_escalates_then_clears_with_hysteresis() -> None:
    t, y = _ramp()
    tr = engine.analyze_motor(t, y, motor_id=1, sev=_sev())   # giới hạn 66 °C: không chạm (30 → 60)
    before = tr[tr.t < 55]
    assert (before.level == engine.NORMAL).all(), "phẳng thì phải bình thường"
    during = tr[(tr.t > 70) & (tr.t < 80)]
    assert (during.level == engine.ALERT).all(), "tăng 7,5 °C/5 s > ngưỡng 5 → Cảnh báo"
    assert (tr.level == engine.CRITICAL).sum() == 0
    # Trễ hồi: mức không bao giờ thấp hơn mức thô, và về bình thường sau khi hết tăng + clear_s.
    assert (tr.level >= tr.level_raw).all()
    assert (tr[tr.t > 80 + 5 + 5 + 1].level == engine.NORMAL).all()


def test_watch_needs_sustained_rise() -> None:
    sev = _sev()
    t = np.arange(0, 60, 1 / HZ)
    # Tăng 0,6 °C/s → mức tăng 5 s = 3 °C: trên Theo dõi (2,5), dưới Cảnh báo (5).
    y = 30 + 0.6 * np.clip(t - 20, 0, 15)
    tr = engine.analyze_motor(t, y, 1, sev)
    assert tr.level.max() == engine.WATCH
    first_rising = tr.t[tr.rise >= sev.watch_rise].min()
    first_watch = tr.t[tr.level_raw == engine.WATCH].min()
    assert first_watch - first_rising == pytest.approx(sev.watch_hold_s, abs=0.15)


def test_critical_when_over_limit_and_still_rising() -> None:
    t, y = _ramp()
    tr = engine.analyze_motor(t, y, motor_id=6, sev=_sev())   # giới hạn 40 °C
    crit = tr[tr.level_raw == engine.CRITICAL]
    assert len(crit) > 0
    assert (crit.temperature >= 40).all()
    # Hết tăng nhưng vẫn trên giới hạn: không hạ về bình thường (một đợt trên giới hạn = một sự cố),
    # và lên Nguy hiểm khi đã ở trên giới hạn liên tục over_limit_hold_s.
    plateau = tr[tr.t > 100]
    assert (plateau.level_raw >= engine.ALERT).all()
    assert len(engine.alarm_events(tr)) == 1


def test_slow_systemic_heating_becomes_critical_after_hold() -> None:
    """Nóng do hệ thống tăng chậm (0,1 °C/s): luật mức tăng 5 s không bật, luật "trên giới hạn" phải bật."""
    sev = _sev()
    t = np.arange(0, 300, 1 / HZ)
    y = np.round(30 + 0.1 * t)                       # cảm biến số nguyên; vượt 40 °C ở t ≈ 100 s
    tr = engine.analyze_motor(t, y, motor_id=6, sev=sev)
    assert not tr.rule_alert.any()
    first_over = tr.t[tr.temperature > 40].min()
    first_crit = tr.t[tr.level_raw == engine.CRITICAL].min()
    assert first_crit - first_over == pytest.approx(sev.over_limit_hold_s, abs=0.2)
    assert (tr[tr.t < first_over].level < engine.ALERT).all()


def test_offline_only_for_sustained_invalid_values() -> None:
    t = np.arange(0, 30, 1 / HZ)
    y = np.full(len(t), 35.0)
    y[50] = 255                           # một gai lẻ: không mất tín hiệu
    y[(t >= 10) & (t < 16)] = np.nan      # 6 s không hợp lệ ≥ stale_s = 3
    tr = engine.analyze_motor(t, y, 1, _sev())
    assert tr.level.iloc[50] != engine.OFFLINE
    off = tr[tr.level == engine.OFFLINE]
    assert off.t.min() == pytest.approx(13.0, abs=0.15)
    assert off.t.max() < 16


def test_empty_input_returns_empty_frame() -> None:
    out = engine.analyze_motor(np.array([]), np.array([]), 1)
    assert out.empty and "level" in out.columns


def test_held_resets_on_gap() -> None:
    t = np.array([0, 1, 2, 3, 10, 11, 12, 13], float)
    cond = np.ones(len(t), bool)
    out = engine.held(t, cond, 2)
    assert out.tolist() == [False, False, True, True, False, False, True, True]


def test_alarm_events_and_priority() -> None:
    t, y = _ramp()
    tr = engine.analyze_motor(t, y, 6, _sev())
    ev = engine.alarm_events(tr)
    assert len(ev) == 1
    row = ev.iloc[0]
    assert row.peak_level == engine.CRITICAL and row.duration_s > 10
    assert engine.priority(engine.CRITICAL) < engine.priority(engine.ALERT) \
        < engine.priority(engine.OFFLINE) < engine.priority(engine.WATCH) < engine.priority(engine.NORMAL)


def test_with_threshold_keeps_watch_below_alert() -> None:
    sev = _sev().with_threshold(2.0)
    assert sev.threshold == 2.0 and sev.watch_rise == 1.0
    with pytest.raises(DetectorConfigError):
        _sev(watch_rise=6.0)


# --------------------------------------------------------------------------- #
# Dự báo
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("phi", [1.0, 0.95])
def test_eta_closed_form_hits_limit(phi: float) -> None:
    level, trend, age, limit = np.array([40.0]), np.array([0.5]), np.array([30.0]), 50.0
    eta = engine.eta_to_limit(level, trend, age, limit, phi)[0]
    if phi < 1 and 0.5 * phi / (1 - phi) < 10:
        assert np.isinf(eta)
    else:
        assert np.isfinite(eta)
        assert level[0] + engine.damped_sum(phi, eta) * trend[0] == pytest.approx(limit, abs=1e-6)


def test_eta_edge_cases() -> None:
    eta = engine.eta_to_limit(np.array([60.0, 40.0, 40.0, 40.0]), np.array([0.1, 0.5, -0.5, 0.5]),
                              np.array([30.0, 30.0, 30.0, 2.0]), 50.0, 1.0)
    assert eta[0] == 0.0                 # đã vượt
    assert eta[1] == pytest.approx(20.0)  # (50 − 40) / 0,5
    assert np.isinf(eta[2])              # đang giảm
    assert np.isinf(eta[3])              # Holt chưa qua khởi động


def test_damped_eta_unreachable_when_asymptote_below_limit() -> None:
    # Tiệm cận L + T·φ/(1 − φ) = 40 + 0,1·19 = 41,9 < 50 → không bao giờ chạm.
    eta = engine.eta_to_limit(np.array([40.0]), np.array([0.1]), np.array([30.0]), 50.0, 0.95)
    assert np.isinf(eta[0])


def test_holt_restarts_after_gap_and_tracks_linear_trend() -> None:
    sec = np.r_[np.arange(0, 60), np.arange(70, 100)].astype(float)
    y = 30 + 0.2 * sec
    st = engine.holt(sec, y, FORECAST.alpha, FORECAST.beta, phi=1.0)
    assert st.age.iloc[60] == 0 and st.trend.iloc[60] == 0
    assert st.trend.iloc[59] == pytest.approx(0.2, abs=0.03)


def test_forecast_errors_respect_segments() -> None:
    sec = np.r_[np.arange(0, 120), np.arange(130, 250)].astype(float)
    y = 30 + np.sin(sec / 10)
    st = engine.holt(sec, y, FORECAST.alpha, FORECAST.beta, FORECAST.phi)
    err = engine.forecast_errors(st, horizon_s=30)
    assert list(err.columns) == ["sec", "abs_err", "naive_abs_err", "covered"]
    # Không có gốc nào mà đích (gốc + 30 s) rơi sang đoạn sau khoảng hở.
    assert not ((err.sec < 120) & (err.sec + 30 >= 120)).any()
    assert (err.sec >= engine.ETA_WARMUP_S).all()
    assert err.covered.dtype == bool


def test_forecast_path_shape() -> None:
    st = engine.motor_states(*_ramp(ramp_s=30))
    path = engine.forecast_path(st)
    assert len(path) == int(FORECAST.horizon_s)
    assert (path.hi >= path.yhat).all() and (path.lo <= path.yhat).all()


# --------------------------------------------------------------------------- #
# Ảnh chụp trạng thái
# --------------------------------------------------------------------------- #
def test_snapshot_offline_when_stale_and_cooling_flag() -> None:
    t, y = _ramp()
    tr = engine.analyze_motor(t, y, 1, _sev())
    end_rise = 80.0
    # Ngay sau khi hết tăng: mức thô hạ nhưng mức hiển thị còn giữ → "đang hạ mức".
    cooling = [engine.snapshot(tr, 1, now, _sev()) for now in np.arange(end_rise, end_rise + 12, 0.5)]
    assert any(s.cooling for s in cooling)
    last = float(tr.t.iloc[-1])
    assert engine.snapshot(tr, 1, last, _sev()).level == engine.NORMAL
    stale = engine.snapshot(tr, 1, last + SEVERITY.stale_s + 1, _sev())
    assert stale.level == engine.OFFLINE and stale.code == "offline" and not stale.cooling
    assert engine.snapshot(tr, 1, -1.0, _sev()).level == engine.OFFLINE


def test_trailing_max_window() -> None:
    t = np.arange(0, 10, 1.0)
    v = np.array([0, 2, 0, 0, 0, 0, 0, 0, 3, 0])
    out = engine._trailing_max(t, v, 3)
    assert out.tolist() == [0, 2, 2, 2, 0, 0, 0, 0, 3, 3]


def test_per_second_drops_invalid() -> None:
    sec, ys = engine.per_second(np.array([0.1, 0.5, 0.9, 1.2]), np.array([30, 255, 32, 40]))
    assert sec.tolist() == [0.0, 1.0] and ys.tolist() == [31.0, 40.0]
    assert pd.isna(engine.per_second(np.array([0.0]), np.array([np.nan]))[0]).size == 0


def test_engine_is_causal_prefix_equals_full_run() -> None:
    """Kết quả tại mỗi mẫu chỉ phụ thuộc quá khứ: chạy trên tiền tố = chạy trên cả chuỗi (cắt tại đó)."""
    t, y = _ramp(flat_s=30, ramp_s=25, tail_s=30)
    y = y.copy()
    y[(t >= 70) & (t < 75)] = np.nan          # thêm một đoạn mất tín hiệu
    full = engine.analyze_motor(t, y, 6, _sev())
    cols = ["level", "level_raw", "rise", "eta_s", "rule_alert"]
    for cut in range(50, len(t), 37):
        part = engine.analyze_motor(t[:cut], y[:cut], 6, _sev())
        pd.testing.assert_frame_equal(part[cols], full[cols].iloc[:cut], check_dtype=False)


def test_run_cummax_holds_within_a_run_and_resets_between_runs() -> None:
    t = np.arange(12) * 0.1
    cond = np.array([0, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 1], bool)
    flag = np.array([0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0], bool)
    got = engine._run_cummax(t, cond, flag)
    # bật từ mẫu cờ tới hết đợt; đợt sau (sau một mẫu ngoài điều kiện) không thừa hưởng
    assert got.tolist() == [False, False, True, True, True] + [False] * 7


def test_run_cummax_splits_a_run_at_a_large_time_gap() -> None:
    t = np.r_[np.arange(5) * 0.1, 0.4 + engine.MAX_GAP_S + 1 + np.arange(3) * 0.1]
    cond = np.ones(8, bool)
    flag = np.r_[True, np.zeros(7, bool)]
    got = engine._run_cummax(t, cond, flag)
    assert got[:5].all() and not got[5:].any()
    assert not engine._run_cummax(t[:0], cond[:0], flag[:0]).any()
