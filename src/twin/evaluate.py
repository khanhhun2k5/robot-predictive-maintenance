"""Đánh giá vòng kín: chạy nhiều ca mô phỏng, một "người điều hành" theo chính sách ra lệnh,
đo thời gian vượt giới hạn, chi phí sản xuất, can thiệp thừa và kết quả từng lệnh.

    python -m src.twin.evaluate --episodes 40 --out reports/twin

Chính sách so sánh:
* ``advisor``  — làm theo khuyến nghị khi bộ tư vấn báo "cần quyết định".
* ``wait``     — không bao giờ can thiệp.
* ``reduce``   — giảm tải khi bộ tư vấn báo "cần quyết định" (luật cố định).
* ``alarm_stop`` — dừng động cơ mỗi khi luật cảnh báo cũ bật (phản ứng với mọi báo động, kể cả thoáng qua).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from src.live import engine
from src.live.settings import N_MOTORS
from src.twin import advisor as adv
from src.twin.calibrate import Calibration
from src.twin.config import TWIN, TwinConfig
from src.twin.plant import Plant
from src.twin.scenarios import build_plant

POLICIES = ("advisor", "wait", "reduce", "alarm_stop")
CHECK_EVERY_S = 5.0
MIN_GAP_S = 30.0         # không ra lệnh mới cho cùng động cơ trước khi lệnh trước được chấm
OBS_S = 800.0


def _decide(policy: str, a: adv.Assessment, alarm: bool, last: str | None = None) -> str | None:
    if policy == "wait":
        return None
    if policy == "alarm_stop":
        return "stop" if alarm and not a.controls.stopped else None
    if a.status != adv.STATUS_DECIDE:
        return None
    if policy == "reduce":
        return "reduce_load" if a.controls.load > TWIN.actions.reduce_to + 1e-9 else None
    return None if a.recommended in ("wait", last) else a.recommended


def run_episode(cal: Calibration, scenario: str, seed: int, policy: str, duration_s: float = 900.0,
                cfg: TwinConfig = TWIN, on_check: Callable[[Plant, float], None] | None = None) -> dict:
    """Một ca. Trả về dict gồm tổng hợp (`summary`) và các lệnh đã ra (`actions`)."""
    plant = build_plant(scenario, seed, cal, cfg)
    last_cmd = np.full(N_MOTORS + 1, -np.inf)
    t = 0.0
    while t < duration_s:
        t = min(t + CHECK_EVERY_S, duration_s)
        plant.advance_to(t)
        obs = plant.samples(t - OBS_S, t)
        for m in range(1, N_MOTORS + 1):
            o = obs[obs.motor_id == m]
            simulate = policy == "advisor"
            a = adv.assess(o, cal.motor(m), t, plant.actions, seed=seed * 1000 + int(t), cfg=cfg,
                           simulate=None if simulate else False)
            alarm = False
            if policy == "alarm_stop":
                tr = engine.analyze_motor(o.t.to_numpy(), o.temperature.to_numpy(), m)
                alarm = bool(len(tr) and tr.level.iloc[-1] in engine.ALARM_LEVELS)
            if t - last_cmd[m] < MIN_GAP_S:
                continue
            mine = [r.action for r in plant.actions if r.motor_id == m]
            action = _decide(policy, a, alarm, mine[-1] if mine else None)
            if action is not None:
                if action in a.paths:
                    advice = a.advice_for(action)
                else:
                    advice = {"status": a.status}
                plant.act(m, action, advice)
                last_cmd[m] = t
        if on_check is not None:
            on_check(plant, t)
    plant.advance_to(duration_s + cfg.advisor.eval_after_s)
    return summarize(plant, cal, scenario, seed, policy, duration_s, cfg)


def _truth(plant: Plant, record) -> str | None:
    """Nguyên nhân thật lúc ra lệnh — chỉ hồi cứu sau khi chạy xong, không bao giờ đi vào `advice`."""
    return getattr(plant.active_fault(record.motor_id, record.t_cmd), "kind", None)


def summarize(plant: Plant, cal: Calibration, scenario: str, seed: int, policy: str, duration_s: float,
              cfg: TwinConfig = TWIN) -> dict:
    df = plant.samples(0, duration_s)
    dt = cfg.physics.dt_s
    above = sum(float((df[df.motor_id == m].temperature > cal.motor(m).limit).sum() * dt)
                for m in range(1, N_MOTORS + 1))
    degree_s = sum(float((df[df.motor_id == m].temperature - cal.motor(m).limit).clip(lower=0).sum() * dt)
                   for m in range(1, N_MOTORS + 1))
    end = plant.t
    cost = 0.0
    rows = []
    for r in plant.actions:
        nxt = [x.t_cmd for x in plant.actions if x.motor_id == r.motor_id and x.t_cmd > r.t_cmd]
        held_s = min(min(nxt) if nxt else end, duration_s) - r.t_cmd
        cost += cfg.actions.cost[r.action] * held_s / cfg.advisor.horizon_s
        o = plant.samples(r.t_cmd - 60, r.t_cmd + cfg.advisor.eval_after_s + 1)
        nb = cfg.actions.neighbor(r.motor_id)
        nb_tr = o[o.motor_id == nb]
        nb_alarm = False
        if r.action == "shift_load" and len(nb_tr):
            tr = engine.analyze_motor(nb_tr.t.to_numpy(), nb_tr.temperature.to_numpy(), nb)
            before = tr[tr.t <= r.t_cmd].level.isin(engine.ALARM_LEVELS)
            after = tr[(tr.t > r.t_cmd)].level.isin(engine.ALARM_LEVELS)
            nb_alarm = bool(after.any() and not (len(before) and before.iloc[-1]))
        out = adv.evaluate(r, o[o.motor_id == r.motor_id], plant.t, nb_alarm, cfg)
        r.outcome = out
        rows.append(dict(scenario=scenario, seed=seed, policy=policy, motor_id=r.motor_id, action=r.action,
                         t_cmd=r.t_cmd, true_fault=_truth(plant, r), status=r.advice.get("status"),
                         verdict=out.get("verdict"), trend=out.get("trend"), delta=out.get("delta"),
                         prediction_hit=out.get("prediction_hit")))
    unneeded = sum(1 for r in plant.actions if _truth(plant, r) is None)
    h, a = cfg.advisor.horizon_s, cfg.advisor
    summary = dict(scenario=scenario, seed=seed, policy=policy, seconds_above_limit=above,
                   degree_seconds_above=degree_s, production_cost=cost,
                   n_actions=len(plant.actions), unneeded_actions=unneeded,
                   # cùng thang với tổn thất của bộ tư vấn: mỗi tầm 120 s trên giới hạn = ½·exceed_cost,
                   # mỗi excess_ref_c °C·tầm = 1·exceed_cost
                   total_loss=a.exceed_cost * (0.5 * above / h + degree_s / (a.excess_ref_c * h)) + cost)
    return {"summary": summary, "actions": rows}


def run(cal: Calibration, episodes: int, scenarios: tuple[str, ...] = ("random", "transient", "overload",
                                                                      "cooling", "friction"),
        policies: tuple[str, ...] = POLICIES, duration_s: float = 900.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    summaries, actions = [], []
    for i in range(episodes):
        scenario = scenarios[i % len(scenarios)]
        for policy in policies:
            res = run_episode(cal, scenario, 1000 + i, policy, duration_s)
            summaries.append(res["summary"])
            actions.extend(res["actions"])
            print(f"[{i + 1}/{episodes}] {scenario:9s} {policy:10s} "
                  f"trên giới hạn {res['summary']['seconds_above_limit']:6.0f} s · "
                  f"chi phí {res['summary']['production_cost']:5.1f} · lệnh {res['summary']['n_actions']}",
                  flush=True)
    return pd.DataFrame(summaries), pd.DataFrame(actions)


def load_calibration() -> Calibration:
    import duckdb

    from src.ingestion.warehouse import DEFAULT_DB_PATH
    from src.twin.calibrate import calibrate
    con = duckdb.connect(str(DEFAULT_DB_PATH), read_only=True)
    try:
        samples = con.sql("SELECT session_id, motor_id, elapsed_s, temperature, voltage, position, label "
                          "FROM samples ORDER BY session_id, motor_id, time_s, sample_index").df()
    finally:
        con.close()
    return calibrate(samples)


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--episodes", type=int, default=20)
    ap.add_argument("--duration", type=float, default=900.0)
    ap.add_argument("--out", type=Path, default=Path("reports/twin"))
    args = ap.parse_args(argv)
    cal = load_calibration()
    summary, actions = run(cal, args.episodes, duration_s=args.duration)
    args.out.mkdir(parents=True, exist_ok=True)
    summary.to_csv(args.out / "policy_episodes.csv", index=False)
    actions.to_csv(args.out / "policy_actions.csv", index=False)
    print(summary.groupby("policy")[["seconds_above_limit", "degree_seconds_above", "production_cost",
                                     "unneeded_actions", "total_loss"]].mean().round(1).to_string())


if __name__ == "__main__":
    main()
