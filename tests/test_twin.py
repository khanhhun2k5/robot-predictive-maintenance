"""Kiểm thử bản sao số và bộ tư vấn: tính chất vật lý, tính nhân quả, không rò rỉ trạng thái ẩn."""

import itertools
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from src.live import engine
from src.live.sources import TRACE_COLUMNS
from src.twin import advisor as adv
from src.twin.calibrate import Calibration, calibrate, profile_fidelity
from src.twin.config import TWIN
from src.twin.plant import ActionRecord, Incident, Plant
from src.twin.scenarios import (
    SCENARIOS,
    build_plant,
    systemic_incident,
    transient_incident,
)
from src.twin.source import TwinSource

HZ = 10
LIMITS = (66, 41, 47, 51, 55, 40)     # khớp config/detector.toml
BASE = (45, 30, 30, 42, 48, 28)


def _samples(length_s: float = 400.0) -> pd.DataFrame:
    """Một phiên khỏe 400 s: máy ấm dần từ môi trường ~25 °C lên mức nền (bậc nhất), cảm biến số nguyên."""
    rng = np.random.default_rng(0)
    t = np.arange(0, length_s, 1 / HZ)
    rows = []
    for m in range(1, 7):
        y = 25 + (BASE[m - 1] - 25) * (1 - 0.8 * np.exp(-t / 60)) + rng.normal(0, 0.2, len(t))
        rows.append(pd.DataFrame({"session_id": "20240101_100000", "motor_id": m, "elapsed_s": t,
                                  "temperature": np.round(y), "voltage": 7200 + rng.normal(0, 20, len(t)),
                                  "position": 500 + 100 * np.sin(t / 5 + m), "label": 0}))
    return pd.concat(rows, ignore_index=True)


@pytest.fixture(scope="module")
def cal() -> Calibration:
    return calibrate(_samples())


def _plant(cal: Calibration, incidents: list[Incident], seed: int = 3) -> Plant:
    return Plant(cal, next(iter(cal.profiles.values())), incidents, seed=seed)


def _temps(plant: Plant, motor: int, t0: float = -np.inf, t1: float = np.inf) -> pd.Series:
    s = plant.samples(t0, t1)
    s = s[s.motor_id == motor]
    return s.set_index("t").temperature


def _overload(cal: Calibration, motor: int = 1, start: float = 60.0, over: float = 8.0) -> Incident:
    p = cal.motor(motor)
    return Incident(motor, "overload", start, ramp_s=5.0, q=(p.limit + over - BASE[motor - 1]) / p.tau_s)


# --------------------------------------------------------------------------- #
# Hiệu chỉnh & vật lý
# --------------------------------------------------------------------------- #
def test_calibration_estimates_physical_parameters(cal: Calibration) -> None:
    for p in cal.params:
        assert TWIN.physics.tau_min_s <= p.tau_s <= TWIN.physics.tau_max_s
        assert p.t_amb < p.t_typical < p.limit
        assert 0.1 <= p.noise_sd <= 2.0
    prof = next(iter(cal.profiles.values()))
    assert (prof.heat >= 0).all()
    assert profile_fidelity(prof, cal.params).max() < 1.0


def test_no_incident_reproduces_real_profile(cal: Calibration) -> None:
    plant = _plant(cal, [])
    plant.advance_to(300)
    prof = next(iter(cal.profiles.values()))
    for m in range(1, 7):
        sim = _temps(plant, m).rolling(50, min_periods=1).mean().to_numpy()
        ref = prof.temp[1:len(sim) + 1, m - 1]
        assert np.abs(sim - ref)[100:].mean() < 1.0


def test_profile_ping_pong_is_continuous(cal: Calibration) -> None:
    prof = next(iter(cal.profiles.values()))
    idx = [prof.index(k) for k in range(3 * prof.n)]
    assert max(abs(a - b) for a, b in itertools.pairwise(idx)) <= 1


def test_transient_spikes_then_clears_by_itself(cal: Calibration) -> None:
    rng = np.random.default_rng(1)
    inc = transient_incident(2, 100.0, rng)
    plant = _plant(cal, [inc])
    plant.advance_to(160)
    y = _temps(plant, 2)
    before = y[(y.index > 80) & (y.index < 100)].median()
    peak = y[(y.index >= 100) & (y.index < 110)].max()
    after = y[y.index > 130].median()
    amp = TWIN.incidents.transient_amp
    assert peak - before >= amp[0] - 2
    assert abs(after - before) <= 1
    tr = engine.analyze_motor(y.index.to_numpy(), y.to_numpy(), 2)
    assert tr[tr.t > 130].level.max() < engine.ALERT


def test_overload_heats_past_limit_and_sags_voltage(cal: Calibration) -> None:
    plant = _plant(cal, [_overload(cal, 6)])
    plant.advance_to(600)
    y = _temps(plant, 6)
    assert y[y.index > 500].median() > LIMITS[5]
    v = plant.samples(0, 600)
    v = v[v.motor_id == 6].set_index("t").voltage
    assert v[v.index < 50].median() - v[v.index > 400].median() > 100


def test_lazy_integration_is_causal(cal: Calibration) -> None:
    a, b = _plant(cal, [_overload(cal)], seed=9), _plant(cal, [_overload(cal)], seed=9)
    for t in (37.3, 80, 151.2, 200):
        a.advance_to(t)
    b.advance_to(200)
    pd.testing.assert_frame_equal(a.samples(), b.samples())


# --------------------------------------------------------------------------- #
# Hành động
# --------------------------------------------------------------------------- #
def _after_action(cal: Calibration, incident: Incident, action: str | None, motor: int = 1,
                  t_act: float = 200.0, t_end: float = 400.0, seed: int = 4) -> Plant:
    plant = _plant(cal, [incident], seed=seed)
    plant.advance_to(t_act)
    if action:
        plant.act(motor, action)
    plant.advance_to(t_end)
    return plant


def test_reduce_load_cools_an_overloaded_motor(cal: Calibration) -> None:
    inc = lambda: _overload(cal)
    wait = _temps(_after_action(cal, inc(), None), 1)
    reduce = _temps(_after_action(cal, inc(), "reduce_load"), 1)
    assert reduce[reduce.index > 350].median() < wait[wait.index > 350].median() - 2


def test_boosting_a_broken_cooling_system_barely_helps(cal: Calibration) -> None:
    rng = np.random.default_rng(0)
    prof = next(iter(cal.profiles.values()))
    cool = systemic_incident("cooling", 5, 150.0, rng, cal, prof)     # sau khi máy đã ấm
    assert cool is not None
    run = lambda inc, act: _temps(_after_action(cal, inc, act, motor=5, t_act=250, t_end=450), 5)
    late = lambda y: y[y.index > 400].median()
    gain_broken = late(run(replace(cool), None)) - late(run(replace(cool), "boost_cooling"))
    gain_ok = late(run(_overload(cal, 5, start=150), None)) - late(run(_overload(cal, 5, start=150), "boost_cooling"))
    assert gain_ok > 2 * max(gain_broken, 0.5)


def test_shift_load_heats_the_neighbor(cal: Calibration) -> None:
    nb = TWIN.actions.neighbor(3)       # ĐC4: nhiệt nền cao nên phần tải dồn sang thấy rõ
    wait = _temps(_after_action(cal, _overload(cal, 3), None, motor=3), nb)
    shift = _temps(_after_action(cal, _overload(cal, 3), "shift_load", motor=3), nb)
    assert shift[shift.index > 350].median() > wait[wait.index > 350].median() + 2


def test_maintenance_clears_the_fault(cal: Calibration) -> None:
    plant = _after_action(cal, _overload(cal), "maintenance", t_end=200 + TWIN.actions.repair_s + 10)
    assert plant.active_fault(1) is None
    assert plant.incidents[0].cleared_by == "maintenance"


def test_second_fault_on_a_faulty_motor_is_dropped_not_hidden(cal: Calibration) -> None:
    """Lỗi mới không được nằm ẩn sau lỗi cũ rồi bật lên đủ cường độ ngay khi lỗi cũ vừa được sửa."""
    first, second = _overload(cal, start=60.0), _overload(cal, start=150.0)
    plant = _plant(cal, [first, second])
    plant.advance_to(200)
    assert plant.active_fault(1) is first
    assert second.cleared_by == "superseded" and not second.active(200)
    plant.act(1, "maintenance")
    plant.advance_to(200 + TWIN.actions.repair_s + 10)
    assert plant.active_fault(1) is None


def test_reset_after_stop_restarts_the_motor_and_matches_the_log(cal: Calibration) -> None:
    plant = _plant(cal, [])
    plant.advance_to(100)
    plant.act(1, "stop")
    plant.advance_to(110)
    plant.act(1, "reset")
    t = 110 + max(TWIN.actions.delay_s) + TWIN.actions.reset_off_s + 2
    plant.advance_to(t)
    assert plant.load()[0] > 0.5
    ctl = adv.commanded_controls(plant.actions, 1, t)
    assert not ctl.stopped and ctl.load == pytest.approx(1.0)


def test_repeated_cooling_boost_is_not_compounded_in_the_forecast(cal: Calibration) -> None:
    """Nhà máy đặt g tuyệt đối; mô phỏng phương án không được nhân dồn khi đã tăng làm mát rồi."""
    p = cal.motor(1)
    f = adv.Features(0, p.limit + 3, p.limit + 3, p.t_typical, 0.05, 0.005, 0.08, 240.0, False,
                     p.limit + 10, p.limit + 8, 45, 300)
    belief = {"overload": 1.0, "cooling": 0.0, "friction": 0.0}
    end = lambda act, ctl: np.median(adv._simulate(act, f, p, ctl, belief, np.random.default_rng(1), TWIN)[0][:, -1])
    gain = lambda ctl: end("wait", ctl) - end("boost_cooling", ctl)
    assert gain(adv.Controls()) > 1.0                                            # lần đầu: mát hơn rõ
    assert gain(adv.Controls(load=1.0, g=TWIN.actions.cooling_boost)) < 0.5     # lặp lại: không thêm lợi


def test_forecast_after_reset_keeps_the_reduced_load(cal: Calibration) -> None:
    p = cal.motor(1)
    rec = lambda i, act, t: ActionRecord(i, 1, act, t, t, 1.0)
    ctl = adv.commanded_controls([rec(1, "reduce_load", 10.0)], 1, 20.0)
    assert ctl.run_load == pytest.approx(TWIN.actions.reduce_to)
    f = adv.Features(0, p.limit, p.limit, p.t_typical, 0.0, 0.005, 0.0, 0.0, False, p.limit, p.limit, 45, 300)
    belief = {"overload": 1.0, "cooling": 0.0, "friction": 0.0}
    sim = lambda c: np.median(adv._simulate("reset", f, p, c, belief, np.random.default_rng(1), TWIN)[0][:, -1])
    assert sim(ctl) < sim(adv.Controls()) - 0.5


def test_invalid_commands_are_rejected(cal: Calibration) -> None:
    plant = _plant(cal, [])
    with pytest.raises(ValueError):
        plant.act(1, "turbo")
    with pytest.raises(ValueError):
        plant.act(7, "stop")


def test_commanded_controls_follow_the_action_log() -> None:
    a = TWIN.actions
    rec = lambda i, m, act, t: ActionRecord(i, m, act, t, t, 1.0)
    log = [rec(1, 1, "shift_load", 10), rec(2, 3, "boost_cooling", 20)]
    nb = a.neighbor(1)
    assert adv.commanded_controls(log, 1, 30).load == pytest.approx(a.shift_to)
    assert adv.commanded_controls(log, nb, 30).load == pytest.approx(1 + a.shift_extra)
    assert adv.commanded_controls(log, 3, 30).g == pytest.approx(a.cooling_boost)
    assert adv.commanded_controls(log, 1, 5).default             # lệnh tương lai chưa tính
    log.append(rec(3, 1, "restore", 40))
    assert adv.commanded_controls(log, nb, 50).load == pytest.approx(1.0)


# --------------------------------------------------------------------------- #
# Bộ tư vấn
# --------------------------------------------------------------------------- #
def test_theil_sen_ignores_a_short_spike() -> None:
    x = np.arange(45.0)
    y = 30 + 0.1 * x
    y[38:44] += 9
    slope, _ = adv.theil_sen(x, y)
    assert slope == pytest.approx(0.1, abs=0.03)


def test_theil_sen_sees_a_slow_rise_through_integer_quantization() -> None:
    """Bậc thang 1 °C mỗi ~22 s (0,045 °C/s): cặp gần nhau toàn độ dốc 0, nhưng xu hướng thật phải thấy được."""
    x = np.arange(45.0)
    y = np.round(41 + 0.045 * x)
    slope, fit = adv.theil_sen(x, y)
    assert slope == pytest.approx(0.045, abs=0.015)
    assert fit == pytest.approx(41 + 0.045 * 44, abs=0.6)


def test_over_limit_on_quantized_slow_rise_needs_decision(cal: Calibration) -> None:
    t = np.arange(0, 400, 1 / HZ)
    y = np.round(np.minimum(30 + 0.045 * t, 48.4))           # ĐC3, giới hạn 47 °C
    obs = pd.DataFrame({"t": t, "temperature": y, "voltage": 7200.0})
    a = adv.assess(obs, cal.motor(3), 399.9, simulate=False)
    assert a.status == adv.STATUS_DECIDE


def test_transient_is_classified_and_advice_is_to_wait(cal: Calibration) -> None:
    plant = _plant(cal, [transient_incident(4, 250.0, np.random.default_rng(2))])
    plant.advance_to(253)
    obs = plant.samples()
    a = adv.assess(obs[obs.motor_id == 4], cal.motor(4), 253.0)
    assert a.status in (adv.STATUS_TRANSIENT, adv.STATUS_NORMAL)
    assert a.recommended == "wait"
    assert a.options.empty


def test_systemic_fault_needs_decision_before_crossing_limit(cal: Calibration) -> None:
    plant = _plant(cal, [_overload(cal, 1, start=150.0)])
    first_decide = first_over = None
    t = 150.0
    while t < 900 and (first_decide is None or first_over is None):
        t += 10
        plant.advance_to(t)
        obs = plant.samples(t - 800, t)
        o = obs[obs.motor_id == 1]
        a = adv.assess(o, cal.motor(1), t, simulate=False)
        if first_decide is None and a.status == adv.STATUS_DECIDE:
            first_decide = t
            full = adv.assess(o, cal.motor(1), t)
            assert full.recommended != "wait"
            assert full.options.set_index("action").loc[full.recommended, "p_exceed"] <= \
                full.options.set_index("action").loc["wait", "p_exceed"]
        if first_over is None and o[o.t > t - 5].temperature.median() > LIMITS[0]:
            first_over = t
    assert first_decide is not None and first_over is not None
    assert first_decide < first_over


def test_advice_never_reads_hidden_state(cal: Calibration) -> None:
    """Hiệu quả thật của lệnh và nguyên nhân thật là ẩn: đổi chúng không được đổi kết quả tư vấn."""
    plant = _after_action(cal, _overload(cal, 1, start=60.0), "reduce_load", t_act=250, t_end=300)
    obs = plant.samples(-np.inf, 300)
    o = obs[obs.motor_id == 1]
    a1 = adv.assess(o, cal.motor(1), 300.0, plant.actions, seed=5)
    plant.actions[0].effect = 0.01
    plant.incidents[0].kind = "cooling"
    a2 = adv.assess(o, cal.motor(1), 300.0, plant.actions, seed=5)
    assert a1.belief == a2.belief
    pd.testing.assert_frame_equal(a1.options.drop(columns="pred_slope"), a2.options.drop(columns="pred_slope"))


@pytest.mark.parametrize(("sag", "expected"), [(3000 * 0.1, "overload"), (0.0, "cooling")])
def test_voltage_sag_drives_the_diagnosis(sag: float, expected: str) -> None:
    f = adv.Features(0, 50, 50, 45, 0.05, 0.01, 0.1, sag, False, 60, 58, 45, 300)
    belief = adv.posterior(f, adv.Controls(), [], pd.DataFrame(columns=["t", "temperature"]), 0)
    assert max(belief, key=belief.get) == expected
    assert sum(belief.values()) == pytest.approx(1)


def _record_obs(slope_after: float, wait_eval: float = 51.5, action: str = "reduce_load",
                spread: float = 1.0) -> tuple[ActionRecord, pd.DataFrame]:
    t = np.arange(0, 100, 1 / HZ)
    y = np.where(t < 50, 50 + 0.05 * (t - 50), 50 + slope_after * (t - 50))
    rec = ActionRecord(1, 1, action, 50.0, 52.0, 1.0,
                       {"wait_eval": wait_eval, "wait_band": [wait_eval - spread, wait_eval, wait_eval + spread],
                        "pred_eval": [47, 48, 49]})
    return rec, pd.DataFrame({"t": t, "temperature": np.round(y, 1)})


def test_evaluate_reports_pending_then_verdict() -> None:
    rec, obs = _record_obs(-0.1)
    assert adv.evaluate(rec, obs, 60.0)["verdict"] == "pending"
    out = adv.evaluate(rec, obs, 100.0)
    assert out["verdict"] == "better" and out["trend"] == "down"
    assert out["prediction_hit"]
    rec, obs = _record_obs(0.15)
    worse = adv.evaluate(rec, obs, 100.0)
    assert worse["verdict"] == "worse" and worse["trend"] == "up"
    assert "Tệ đi" in adv.describe_outcome(rec, worse)


def test_action_that_beats_waiting_is_better_even_while_still_heating() -> None:
    """Pha nóng dốc: lệnh đúng vẫn để nhiệt tăng ≥ 2 °C trong 30 s, nhưng thấp hơn hẳn 'giữ nguyên'."""
    rec, obs = _record_obs(0.08, wait_eval=58.0)       # sau 30 s: ~52,4 °C; giữ nguyên dự kiến 58 °C
    out = adv.evaluate(rec, obs, 100.0)
    assert out["trend"] == "up" and out["delta"] >= 2
    assert out["benefit_vs_wait"] >= 2
    assert out["verdict"] == "better"


def test_waiting_is_judged_on_the_temperature_not_on_its_own_forecast() -> None:
    """'Chờ' mà nhiệt tăng 3 °C không thành 'Tốt lên' chỉ vì dự báo 'giữ nguyên' bi quan."""
    rec, obs = _record_obs(0.1, wait_eval=58.0, action="wait")
    out = adv.evaluate(rec, obs, 100.0)
    assert out["trend"] == "up" and out["verdict"] == "worse"


def test_benefit_inside_the_forecast_band_is_not_credited() -> None:
    """Thấp hơn trung vị 'giữ nguyên' nhưng còn trong dải P10–P90: chưa đủ bằng chứng để nói 'Tốt lên'."""
    rec, obs = _record_obs(0.08, wait_eval=55.0, spread=3.0)       # đo ~52,4 °C; dải 52–58 °C
    assert adv.evaluate(rec, obs, 100.0)["verdict"] != "better"


def test_advice_snapshot_is_read_at_the_command_time(cal: Calibration) -> None:
    plant = _plant(cal, [_overload(cal, start=60.0, over=12.0)])
    plant.advance_to(150)
    obs = plant.samples(0, 150)
    a = adv.assess(obs[obs.motor_id == 1], cal.motor(1), 150.0, [], seed=0)
    assert "reduce_load" in a.paths
    early, late = a.advice_for("reduce_load"), a.advice_for("reduce_load", at=170.0)
    assert late["wait_eval"] > early["wait_eval"]          # nhiệt đang lên: mốc chấm muộn hơn thì dự báo cao hơn


def test_action_hotter_than_waiting_is_worse_even_if_flat() -> None:
    rec, obs = _record_obs(0.0, wait_eval=46.0)
    assert adv.evaluate(rec, obs, 100.0)["verdict"] == "worse"


# --------------------------------------------------------------------------- #
# Kịch bản & nguồn trực tiếp
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_scenarios_are_reproducible(cal: Calibration, name: str) -> None:
    a, b = build_plant(name, 11, cal), build_plant(name, 11, cal)
    assert [(i.motor_id, i.kind, i.start_s) for i in a.incidents] == \
           [(i.motor_id, i.kind, i.start_s) for i in b.incidents]
    systemic = [i for i in a.incidents if i.systemic]
    assert (len(systemic) == 0) == (name == "transient")
    if name not in ("random", "transient"):
        assert {i.kind for i in systemic} == {name}


def test_twin_source_honours_live_source_contract(cal: Calibration) -> None:
    src = TwinSource(cal, scenario="overload", seed=2, speed=1.0)
    src.pause()
    src.paused_at = 400.0
    tr = src.traces(400.0, 60)
    assert list(tr.columns) == TRACE_COLUMNS
    assert tr.t.min() > 340 and tr.t.max() <= 400
    assert set(tr.motor_id) == set(range(1, 7))
    ev = src.events(400.0)
    assert {"event_id", "motor_id", "start_s", "ongoing"} <= set(ev.columns)
    rec = src.act(1, "wait", {"status": "normal"})
    assert rec.t_cmd == pytest.approx(400.0, abs=0.11)
    out = src.outcomes(410.0)
    assert out[-1][1]["verdict"] == "pending"


# --------------------------------------------------------------------------- #
# Cổng xác nhận trước khi khuyến nghị can thiệp
# --------------------------------------------------------------------------- #
def _ramp_obs(rate_c_per_min: float, start: float = 42.0, t0: float = 200.0, length_s: float = 900.0) -> pd.DataFrame:
    """Nhiệt tăng tuyến tính từ `t0`, cảm biến số nguyên (bậc thang 1 °C)."""
    t = np.arange(0, length_s, 1 / HZ)
    y = np.round(np.minimum(start + rate_c_per_min / 60 * np.clip(t - t0, 0, None), 80))
    return pd.DataFrame({"t": t, "temperature": y, "voltage": 7200.0})


def test_gate_blocks_flicker_from_slow_quantized_warmup(cal: Calibration) -> None:
    """Máy khỏe ấm dần 0,6 °C/phút sát giới hạn: bậc 1 °C trong cửa sổ 45 s làm trạng thái thô nhấp nháy
    "cần quyết định", nhưng xu hướng 2 phút thấy đúng tốc độ thật nên không khuyến nghị can thiệp."""
    p = cal.motor(4)
    obs = _ramp_obs(0.6)
    raw_decide = 0
    for now in np.arange(500, 900, 5.0):
        f = adv.features(obs[obs.t <= now], p, now)
        if adv.classify(f, p) != adv.STATUS_DECIDE:
            continue
        raw_decide += 1
        a = adv.assess(obs, p, now, simulate=False)
        assert a.status == adv.STATUS_MONITOR and a.recommended == "wait"
        assert a.confirming and not a.gate["long_ok"]
        assert a.gate["slope_long"] == pytest.approx(0.01, abs=0.003)
        assert "đang xác nhận" in a.status_label
    assert raw_decide > 0, "kịch bản phải tái hiện được nhấp nháy để test có ý nghĩa"


def test_gate_confirms_a_sustained_rise_before_the_limit(cal: Calibration) -> None:
    """Tăng đều 2,4 °C/phút (dưới ngưỡng khẩn) thật sự hướng tới vượt: phải được xác nhận trước khi vượt."""
    p = cal.motor(4)
    obs = _ramp_obs(2.4, start=38.0)
    confirmed_at = None
    for now in np.arange(300, 900, 5.0):
        a = adv.assess(obs, p, now, simulate=False)
        if a.status == adv.STATUS_DECIDE:
            assert a.gate["confirmed"]
            confirmed_at = now
            break
    crossing = float(obs.t[obs.temperature > p.limit].min())
    assert confirmed_at is not None and confirmed_at < crossing
    assert a.gate["held_s"] >= TWIN.advisor.confirm_s or a.gate["urgent"] or a.gate["soon"]


def test_gate_is_bypassed_when_already_over_limit(cal: Calibration) -> None:
    p = cal.motor(3)
    t = np.arange(0, 400, 1 / HZ)
    obs = pd.DataFrame({"t": t, "temperature": np.round(np.minimum(30 + 0.045 * t, p.limit + 1.4)),
                        "voltage": 7200.0})
    a = adv.assess(obs, p, 399.9, simulate=False)
    assert a.status == adv.STATUS_DECIDE and a.gate["urgent"] and a.gate["confirmed"]


def test_gate_config_is_validated(tmp_path) -> None:
    from src.alerts.detector_config import DetectorConfigError
    from src.twin.config import TWIN_CONFIG_FILE, load_twin_config

    text = TWIN_CONFIG_FILE.read_text(encoding="utf-8")
    bad = tmp_path / "twin.toml"
    bad.write_text(text.replace("confirm_window_s = 120", "confirm_window_s = 10"), encoding="utf-8")
    with pytest.raises(DetectorConfigError):
        load_twin_config(bad)
    old = tmp_path / "old.toml"          # tệp cấu hình cũ chưa có khóa cổng xác nhận → dùng mặc định
    old.write_text("\n".join(line for line in text.splitlines()
                             if not line.startswith(("confirm_", "urgent_rate"))), encoding="utf-8")
    assert load_twin_config(old).advisor.confirm_s == 30.0


def test_per_second_matches_pandas_median() -> None:
    rng = np.random.default_rng(5)
    t = np.sort(rng.uniform(0, 60, 700))
    temp = np.round(rng.normal(40, 3, len(t)))
    temp[rng.choice(len(t), 30, replace=False)] = 150            # ngoài 0…100 → bỏ
    volt = rng.normal(7200, 50, len(t))
    volt[rng.choice(len(t), 40, replace=False)] = np.nan
    obs = pd.DataFrame({"t": t, "temperature": temp, "voltage": volt})
    for col in ("temperature", "voltage"):
        ok = obs.temperature.between(0, 100) & obs[col].notna()
        expected = obs[ok].groupby(np.floor(obs[ok].t.to_numpy()))[col].median()
        got = adv.per_second(obs, col)
        np.testing.assert_allclose(got.to_numpy(), expected.to_numpy())
        np.testing.assert_allclose(got.index.to_numpy(), expected.index.to_numpy())
        np.testing.assert_allclose(adv.window(got, 10, 20.5).to_numpy(),
                                   expected[(expected.index > 10) & (expected.index <= 20.5)].to_numpy())
    assert adv.per_second(obs.iloc[:0]).empty


def test_twin_source_memoizes_until_time_or_commands_change(cal: Calibration) -> None:
    src = TwinSource(cal, scenario="transient", seed=4)
    src.pause()
    src.paused_at = 300.0
    a1 = src.assess(1, 300.0)
    assert src.assess(1, 300.0) is a1
    tr = src.traces(300.0, 60)
    tr.loc[:, "temperature"] = -1                                # bản sao: sửa không làm hỏng bộ nhớ
    assert (src.traces(300.0, 60).temperature != -1).any()
    src.act(1, "reduce_load", {})
    assert src.assess(1, 300.0) is not a1


def test_gate_opens_when_confirm_s_is_not_a_multiple_of_the_step(cal: Calibration) -> None:
    cfg = replace(TWIN, advisor=replace(TWIN.advisor, confirm_s=32.0, confirm_eta_s=0.0))
    p = cal.motor(4)
    obs = _ramp_obs(2.4, start=38.0)
    gates = [adv.assess(obs, p, now, simulate=False, cfg=cfg).gate for now in np.arange(300, 900, 5.0)]
    assert any(g.get("confirmed") and not g["urgent"] and not g["soon"] for g in gates)


def test_restore_is_recommended_once_the_motor_is_calm_again(cal: Calibration) -> None:
    """Đã giảm tải, nhiệt về bình thường: phải gợi ý trở lại vận hành thường thay vì tốn sản lượng mãi."""
    plant = _plant(cal, [])
    plant.advance_to(200)
    plant.act(2, "reduce_load", {})
    plant.advance_to(700)
    obs = plant.samples(-100, 700)
    a = adv.assess(obs[obs.motor_id == 2], cal.motor(2), 700.0, plant.actions)
    assert a.status in (adv.STATUS_NORMAL, adv.STATUS_TRANSIENT)
    assert a.recommended == "restore"


def test_plant_trim_keeps_recent_samples_only(cal: Calibration) -> None:
    plant = _plant(cal, [])
    plant.advance_to(300)
    before = plant.samples(200, 300)
    plant.trim(150)
    assert plant.samples().t.min() > 150
    pd.testing.assert_frame_equal(plant.samples(200, 300).reset_index(drop=True), before.reset_index(drop=True))
    plant.advance_to(310)
    assert plant.samples().t.max() == pytest.approx(310)
