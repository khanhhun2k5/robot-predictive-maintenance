"""Kiểm thử tính nhân quả và cách tính chỉ số khi phát lại cảnh báo."""

import numpy as np
import pandas as pd
import pytest

from src.alerts.replay import HEAVY_SESSION, alert_state, evaluate, out_of_session, temperature_rise


def test_replay_prefix_is_independent_of_future_temperatures():
    time = np.arange(0, 17, 0.25)
    temperature = np.where(time < 10, 30.0, 36.0)
    temperature[time == 12] = 255
    rise = temperature_rise(time, temperature)
    active = alert_state(time, rise, 5)

    assert time[active][0] == 11
    assert np.isnan(rise[time == 12]).all()
    for stop in (1, 40, 41, 44, 45, 49):
        partial = temperature_rise(time[:stop], temperature[:stop])
        np.testing.assert_allclose(partial, rise[:stop], equal_nan=True)
        np.testing.assert_array_equal(alert_state(time[:stop], partial, 5), active[:stop])


def test_alert_hold_restarts_after_gap_or_below_threshold_sample():
    time = np.array([0, 0.25, 0.5, 3, 3.25, 3.5, 3.75, 4, 4.25])
    rise = np.array([3, 3, 3, 3, 3, 3, 0, 3, 3], dtype=float)
    active = alert_state(time, rise, 3)
    np.testing.assert_array_equal(time[active], [0.5, 3.5])

    early = np.arange(0, 9, 0.25)
    late = np.arange(11, 17, 0.25)
    time = np.concatenate([early, late])
    temperature = np.where(time < 11, 30.0, 40.0)
    rise = temperature_rise(time, temperature)
    assert np.isnan(rise[(time >= 11) & (time < 16.5)]).all()
    assert rise[time == 16.5].item() == 0


def test_episode_detection_requires_new_alert_and_observed_onset():
    time = np.arange(11) / 2
    label = np.array([1, 1, 0, 0, 1, 1, 0, 1, 1, 1, 0])
    active = np.array([0, 1, 0, 1, 1, 1, 0, 0, 1, 1, 1], dtype=bool)
    metrics, episodes = evaluate(time, label, active)

    assert metrics["fault_episodes"] == 3
    assert metrics["observed_onsets"] == 2
    assert metrics["detected_observed"] == 1
    assert metrics["episodes_with_active"] == 3
    assert metrics["alerts"] == 3
    assert metrics["false_alerts"] == 1
    assert metrics["motor_hours"] == pytest.approx(5 / 3600)
    assert metrics["fault_s"] == 3.5
    assert metrics["active_fault_s"] == 2.5
    assert [e["onset_observed"] for e in episodes] == [False, True, True]
    assert np.isnan(episodes[0]["delay_s"])
    assert episodes[0]["first_active_in_episode_s"] == 0.5
    assert episodes[1]["active_at_onset"]
    assert np.isnan(episodes[1]["first_alert_in_episode_s"])
    assert episodes[2]["first_alert_in_episode_s"] == 4.0
    assert episodes[2]["delay_s"] == 0.5


def test_calibration_excludes_every_motor_of_held_out_session():
    rows = []
    for session, onsets, preferred in [
        ("held_out", 50, 2), ("other", 2, 2), (HEAVY_SESSION, 10, 4),
    ]:
        for motor in (1, 2):
            for threshold in (2, 4):
                rows.append(dict(
                    session_id=session, motor_id=motor, threshold=threshold,
                    observed_onsets=onsets,
                    detected_observed=onsets if threshold == preferred else 0,
                    false_alerts=0, motor_hours=1,
                ))
    metrics = pd.DataFrame(rows)
    episodes = metrics[["session_id", "motor_id", "threshold"]]
    results, _, selected = out_of_session(metrics, episodes)
    scores = selected.set_index(["session_id", "scenario"])

    assert scores.loc[("held_out", "include_heavy"), "threshold"] == 4
    assert scores.loc[("held_out", "exclude_heavy"), "threshold"] == 2
    assert scores.loc[("held_out", "exclude_heavy"), "calibration_sessions"] == 1
    assert not scores.loc[(HEAVY_SESSION, "include_heavy"), "heavy_in_calibration"]
    assert scores.loc[(HEAVY_SESSION, "include_heavy"), "threshold"] == 2
    assert scores.loc[(HEAVY_SESSION, "exclude_heavy"), "threshold"] == 2
    assert (results.groupby(["session_id", "scenario"]).threshold.nunique() == 1).all()
