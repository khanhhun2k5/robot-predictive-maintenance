"""Kiểm thử nguồn và bảng fact cảnh báo (src/ingestion/alert_facts.py, sql/04_alert_facts.sql)."""

import numpy as np
import pandas as pd
import pytest
from conftest import profile_series as _profile

from src.alerts.detector_config import DETECTOR
from src.ingestion.alert_facts import compute_sources
from src.ingestion.warehouse import MotorWarehouse
from src.live import engine
from src.live.settings import SEVERITY


def _samples() -> pd.DataFrame:
    parts = []
    plan = {("20240301_090000", 1): "fault", ("20240301_090000", 2): "false",
            ("20240302_140000", 1): "flat", ("20240302_140000", 2): "fault"}
    for (sid, motor), kind in plan.items():
        t, y, label = _profile(motor, kind)
        parts.append(pd.DataFrame({"split": "train", "session_id": sid, "motor_id": motor,
                                   "sample_index": np.arange(len(t)), "elapsed_s": t,
                                   "temperature": y, "label": label}))
    return pd.concat(parts, ignore_index=True)


def test_compute_sources_shapes_and_base_events_match_engine() -> None:
    samples = _samples()
    src = compute_sources(samples)
    assert len(src.trace) == len(samples)
    n_pairs = samples.groupby(["session_id", "motor_id"]).ngroups
    assert len(src.evals) == n_pairs * len(DETECTOR.thresholds)
    assert len(src.forecast) == n_pairs
    # Sự kiện ở cấu hình gốc = alarm_events của engine trên từng cặp.
    expected = sum(len(engine.alarm_events(engine.analyze_motor(g.elapsed_s.to_numpy(), g.temperature.to_numpy(),
                                                                int(m))))
                   for (_, m), g in samples.groupby(["session_id", "motor_id"]))
    assert len(src.events) == expected == 3
    # Số báo động trong bảng đánh giá ở ngưỡng gốc khớp số sự kiện.
    base = src.evals[src.evals.threshold == SEVERITY.threshold]
    assert int(base.alerts.sum()) == len(src.events)
    # Báo động trên cặp nhãn 0 là báo giả; trên cặp có nhãn lỗi thì không.
    false_pair = src.events[(src.events.session_id == "20240301_090000") & (src.events.motor_id == 2)]
    assert (false_pair.is_false_alert == 1).all()
    assert (src.events[src.events.motor_id == 1].is_false_alert == 0).all()


def test_lower_threshold_never_shortens_alarm_time() -> None:
    # Mask ở ngưỡng thấp là tập cha của mask ở ngưỡng cao → tổng thời gian báo động không giảm khi hạ
    # ngưỡng. (Số *lần* báo động thì không đơn điệu: trễ hồi có thể gộp hai lần thành một.)
    alarm = compute_sources(_samples()).evals.groupby("threshold").alarm_s.sum().sort_index()
    assert alarm.is_monotonic_decreasing


def test_base_threshold_must_be_in_grid() -> None:
    with pytest.raises(ValueError):
        compute_sources(_samples(), thresholds=(1.0, 2.0))


# --------------------------------------------------------------------------- #
# Bảng trong kho
# --------------------------------------------------------------------------- #
def _one(wh: MotorWarehouse, sql: str):
    return wh.con.execute(sql).fetchall()[0][0]


def test_alert_fact_tables_are_populated_and_keyed(alert_warehouse: MotorWarehouse) -> None:
    n_pairs = 2 * 6
    assert _one(alert_warehouse, "SELECT count(*) FROM fact_detector_eval") == n_pairs * len(DETECTOR.thresholds)
    assert _one(alert_warehouse, "SELECT count(*) FROM fact_forecast_eval") == n_pairs
    assert _one(alert_warehouse, "SELECT count(*) FROM dim_motor_limit") == 6
    assert _one(alert_warehouse, "SELECT count(*) FROM fact_alert_event") == 3
    for table in ("fact_alert_event", "fact_detector_eval", "fact_motor_second", "fact_fault_episode"):
        assert _one(alert_warehouse, f"SELECT count(*) FROM {table} WHERE session_key < 0 OR motor_key < 0") == 0, table


def test_fact_events_match_eval_at_base_config(alert_warehouse: MotorWarehouse) -> None:
    alerts_eval = _one(alert_warehouse, """SELECT sum(alerts) FROM fact_detector_eval f
                               JOIN dim_detector_config dc USING (config_key) WHERE dc.is_base_config""")
    assert alerts_eval == _one(alert_warehouse, "SELECT sum(alert_count) FROM fact_alert_event")
    assert _one(alert_warehouse, "SELECT sum(is_false_alert) FROM fact_alert_event") == 1


def test_mart_detector_kpi_one_row_per_threshold(alert_warehouse: MotorWarehouse) -> None:
    kpi = alert_warehouse.con.execute("SELECT * FROM mart_detector_kpi").df()
    assert sorted(kpi.threshold) == sorted(DETECTOR.thresholds)
    assert kpi.recall_deadline.dropna().between(0, 1).all()
    assert (kpi.false_per_motor_hour.dropna() >= 0).all()
    base = kpi[kpi.is_base_config].iloc[0]
    assert base.observed_onsets == 2 and base.detected_within_deadline == 2


def test_mart_session_motor_covers_every_pair(alert_warehouse: MotorWarehouse) -> None:
    sm = alert_warehouse.con.execute("SELECT * FROM mart_session_motor").df()
    assert len(sm) == 12
    assert int(sm.alerts.sum()) == 3
