"""Kiểm thử cấu hình và lớp dữ liệu dashboard (không cần Streamlit)."""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest
from test_warehouse import FAILURE_COLS, _write_session

from src.alerts.consistency import key_results
from src.alerts.replay import alert_state, evaluate, temperature_rise
from src.dashboard import data
from src.dashboard.config import ConfigError, load_config
from src.ingestion.warehouse import DEFAULT_DB_PATH, SQL_DIR, MotorWarehouse, QueryLibrary, build_warehouse

HAS_REPORTS = all((data.REPORTS_DIR / f).exists() for f in data.REPORT_FILES.values())
HAS_DB = DEFAULT_DB_PATH.exists()


# --------------------------------------------------------------------------- #
# Cấu hình
# --------------------------------------------------------------------------- #
def test_default_config_loads() -> None:
    cfg = load_config()
    assert cfg.default_lookback in cfg.lookback_options
    assert cfg.threshold_min <= cfg.default_threshold <= cfg.threshold_max


CONFIG_TEMPLATE = """
[alerts]
default_threshold = {threshold}
threshold_min = 0.5
threshold_max = 12.0
threshold_step = 0.5
lookback_options = [5, 10]
default_lookback = {lookback}
[display]
default_split = "train"
default_scenario = "include_heavy"
"""


@pytest.mark.parametrize("threshold, lookback", [(20, 5), (5, 7)])
def test_invalid_config_rejected(tmp_path: Path, threshold: float, lookback: int) -> None:
    path = tmp_path / "bad.toml"
    path.write_text(CONFIG_TEMPLATE.format(threshold=threshold, lookback=lookback), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_missing_config_key(tmp_path: Path) -> None:
    path = tmp_path / "partial.toml"
    path.write_text("[alerts]\ndefault_threshold = 5\n[display]\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Thiếu khóa"):
        load_config(path)


# --------------------------------------------------------------------------- #
# Báo cáo đã lưu
# --------------------------------------------------------------------------- #
def test_load_report_errors(tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        data.load_report("khong_ton_tai")
    with pytest.raises(FileNotFoundError, match="pipeline"):
        data.load_report("episodes", reports_dir=tmp_path)


def _window_row(**overrides) -> dict:
    row = dict(scenario="include_heavy", evaluation="all", lookback_s=5, sessions=23,
               observed_onsets=17, detected_within_15s=7, false_alerts=3,
               false_per_motor_hour=0.45, median_delay_s=2.0, motor_hours=6.6)
    return row | overrides


def test_headline_kpis_selects_one_row() -> None:
    window = pd.DataFrame([_window_row(), _window_row(lookback_s=10, detected_within_15s=4)])
    kpi = data.headline_kpis(window, "include_heavy", 10)
    assert (kpi.detected_within_deadline, kpi.observed_onsets) == (4, 17)
    assert kpi.detection_rate == pytest.approx(4 / 17)
    with pytest.raises(ValueError):
        data.headline_kpis(window, "exclude_heavy", 5)


@pytest.mark.skipif(not HAS_REPORTS, reason="Chưa chạy pipeline báo cáo")
def test_headline_kpis_match_report_table() -> None:
    """Con số trên dashboard phải trùng bảng kết quả chính của báo cáo."""
    window = data.load_report("window_comparison")
    table = key_results(window)
    for i, row in enumerate(window.itertuples()):
        kpi = data.headline_kpis(window, row.scenario, row.lookback_s, row.evaluation)
        assert f"{kpi.detected_within_deadline}/{kpi.observed_onsets}" == table.loc[i, "Phát hiện trong 15 s"]
        assert kpi.false_alerts == table.loc[i, "Cảnh báo giả"]


@pytest.mark.skipif(not HAS_REPORTS, reason="Chưa chạy pipeline báo cáo")
@pytest.mark.parametrize("scenario", ["include_heavy", "exclude_heavy"])
@pytest.mark.parametrize("lookback", [5, 10])
def test_episode_outcomes_add_up_to_kpi(scenario: str, lookback: int) -> None:
    """Biểu đồ đoạn lỗi và bản đồ nhiệt dùng cùng định nghĩa với thẻ KPI."""
    kpi = data.headline_kpis(data.load_report("window_comparison"), scenario, lookback)
    outcomes = data.episode_outcomes(data.load_report("comparison_episodes"), scenario, lookback)
    counts = outcomes.outcome.value_counts()
    assert counts.get(data.OUTCOME_DETECTED, 0) == kpi.detected_within_deadline
    assert counts.get(data.OUTCOME_DETECTED, 0) + counts.get(data.OUTCOME_MISSED, 0) == kpi.observed_onsets


def _episodes() -> pd.DataFrame:
    # (phiên, động cơ, thấy khởi phát, phát hiện trong 15 s)
    rows = [("s1", 1, True, True),                      # đã cảnh báo
            ("s1", 2, True, False),                     # bỏ sót
            ("s1", 5, True, True), ("s1", 5, True, False),  # 1 phát hiện + 1 sót → bỏ sót
            ("s1", 6, False, False)]                    # lỗi từ đầu phiên
    e = pd.DataFrame(rows, columns=["session_id", "motor_id", "onset_observed", "detected_within_15s"])
    return pd.concat([e.assign(scenario="include_heavy", lookback_s=lb) for lb in (5, 10)]
                     + [e.assign(scenario="exclude_heavy", lookback_s=5)], ignore_index=True)


def test_episode_outcomes() -> None:
    o = data.episode_outcomes(_episodes(), "include_heavy", 10)
    assert o.outcome.tolist() == [data.OUTCOME_DETECTED, data.OUTCOME_MISSED, data.OUTCOME_DETECTED,
                                  data.OUTCOME_MISSED, data.OUTCOME_CENSORED]
    assert o.lookback_s.eq(10).all()


def test_status_matrix_categories() -> None:
    pairs = pd.DataFrame({"scenario": "include_heavy", "session_id": "s1",
                          "motor_id": [1, 2, 3, 4, 5, 6], "false_alerts": [0, 0, 2, 0, 0, 0]})
    unlabeled = pd.DataFrame({"session_id": ["t1", "t1"], "motor_id": [1, 2], "alerts": [0, 3]})
    outcomes = data.episode_outcomes(_episodes(), "include_heavy", 5)
    m = data.status_matrix(pairs, outcomes, unlabeled, "include_heavy", 5)
    assert m.status.tolist() == [data.STATUS_DETECTED, data.STATUS_MISSED, data.STATUS_FALSE,
                                 data.STATUS_NORMAL, data.STATUS_MISSED, data.STATUS_CENSORED,
                                 data.STATUS_UNLABELED_QUIET, data.STATUS_UNLABELED_ALERT]
    assert m.split.tolist() == ["train"] * 6 + ["test"] * 2
    assert m.detail.iloc[4].startswith("1/2 khởi phát")
    # Ở 10 s không có cảnh báo giả theo cặp → không tô ô cảnh báo giả.
    m10 = data.status_matrix(pairs, data.episode_outcomes(_episodes(), "include_heavy", 10),
                             None, "include_heavy", 10)
    assert m10.status.iloc[2] == data.STATUS_NORMAL and "chỉ có ở 5 s" in m10.detail.iloc[2]
    assert data.status_matrix(None, None, unlabeled, "include_heavy", 5).split.eq("test").all()
    assert data.status_matrix(None, None, None, "include_heavy", 5).empty


def test_unlabeled_alert_times_handles_one_and_many() -> None:
    unlabeled = pd.DataFrame({"session_id": ["t1", "t1", "t2"], "motor_id": [1, 2, 3],
                              "alerts": [1, 0, 2],
                              "alert_times_s": [12.5, None, "3.0 | 40.25"]})
    out = data.unlabeled_alert_times(unlabeled)
    assert out.values.tolist() == [["t1", 1, 12.5], ["t2", 3, 3.0], ["t2", 3, 40.25]]


@pytest.mark.skipif(not HAS_REPORTS, reason="Chưa chạy pipeline báo cáo")
def test_unlabeled_alert_times_count_matches_log() -> None:
    log = data.load_report("unlabeled_replay")
    assert len(data.unlabeled_alert_times(log)) == log.alerts.sum()


# --------------------------------------------------------------------------- #
# Phát lại và nhật ký cảnh báo
# --------------------------------------------------------------------------- #
def test_runs() -> None:
    time = np.arange(8) * 0.5
    r = data.runs(time, np.array([0, 1, 1, 0, 0, 1, 1, 1], bool))
    assert r.values.tolist() == [[0.5, 1.0], [2.5, 3.5]]
    assert data.runs(time, np.zeros(8, bool)).empty


def test_alert_log_verdicts() -> None:
    time = np.arange(100) * 1.0
    label = np.zeros(100, int)
    label[10:40] = 1          # khởi phát ở 10 s
    label[60:65] = 1          # khởi phát ở 60 s
    active = np.zeros(100, bool)
    active[3:5] = True        # bật khi nhãn 0 → giả
    active[12:20] = True      # trễ 2 s → đúng
    active[36:39] = True      # cùng đoạn → bật lại, không chấm lần nữa
    active[62:64] = True      # đoạn 2, bật đầu tiên ở 62 s → đúng
    log = data.alert_log(time, active, label, deadline_s=15)
    assert log.verdict.tolist() == ["Giả", "Đúng", "Bật lại trong lỗi", "Đúng"]
    assert log.delay_s.iloc[1] == pytest.approx(2.0)
    assert np.isnan(log.delay_s.iloc[2])
    assert log.duration_s.tolist() == [1.0, 7.0, 2.0, 1.0]
    late = np.zeros(100, bool)
    late[30:33] = True        # bật đầu tiên trễ 20 s
    assert data.alert_log(time, late, label, deadline_s=15).verdict.tolist() == ["Đúng nhưng trễ"]


@pytest.mark.parametrize("seed", range(20))
def test_alert_log_agrees_with_replay_evaluate(seed: int) -> None:
    """Đếm theo nhật ký phải khớp `src.alerts.replay.evaluate` trên dữ liệu ngẫu nhiên."""
    rng = np.random.default_rng(seed)
    n = 400
    time = np.cumsum(rng.uniform(0.05, 0.15, n))
    label = np.zeros(n, int)
    for start in rng.choice(n - 30, 3, replace=False):
        label[start:start + rng.integers(5, 30)] = 1
    active = rng.random(n) < 0.08
    active = active | np.r_[False, active[:-1]]  # có đoạn dài hơn 1 mẫu
    metrics, episodes = evaluate(time, label, active)
    log = data.alert_log(time, active, label, deadline_s=1e9)
    assert (log.verdict == "Giả").sum() == metrics["false_alerts"]
    assert log.verdict.isin(["Đúng", "Đúng nhưng trễ"]).sum() == metrics["detected_observed"]
    assert len(log) == metrics["alerts"]
    expected = sorted(e["delay_s"] for e in episodes if np.isfinite(e["delay_s"]))
    np.testing.assert_allclose(sorted(log.delay_s.dropna()), expected)


def test_alert_log_fault_from_start_and_unlabeled() -> None:
    time = np.arange(10) * 1.0
    label = np.r_[np.ones(5, int), np.zeros(5, int)]
    active = np.r_[False, True, True, np.zeros(7, bool)]
    assert data.alert_log(time, active, label).verdict.tolist() == ["Trong lỗi (không rõ khởi phát)"]
    unlabeled = data.alert_log(time, active, None)
    assert unlabeled.verdict.tolist() == ["Chưa có nhãn"]
    assert unlabeled.delay_s.isna().all()


def test_replay_matches_pipeline_rule() -> None:
    rng = np.random.default_rng(0)
    time = np.arange(600) * 0.1
    temperature = 40 + np.r_[np.zeros(300), np.linspace(0, 12, 300)] + rng.integers(-1, 2, 600)
    rise = data.motor_rise(time, temperature, 5)
    np.testing.assert_array_equal(rise, temperature_rise(time, temperature.astype(float), 5))
    np.testing.assert_array_equal(data.replay_motor(time, rise, 3), alert_state(time, rise, 3))
    assert data.replay_motor(time, rise, 3).any()


@pytest.mark.skipif(not (HAS_DB and HAS_REPORTS), reason="Cần kho DuckDB thật và báo cáo")
def test_live_replay_reproduces_unlabeled_log() -> None:
    """Replay trên dashboard cho cùng số lần bật như nhật ký phiên test đã lưu."""
    log = data.load_report("unlabeled_replay")
    con = duckdb.connect(str(DEFAULT_DB_PATH), read_only=True)  # không dựng lại kho trong test
    with MotorWarehouse(con, QueryLibrary(SQL_DIR)) as wh:
        for row in log.itertuples():
            m = data.session_samples(wh, "test", row.session_id)
            m = m[m.motor_id == row.motor_id]
            time = m.elapsed_s.to_numpy()
            rise = data.motor_rise(time, m.temperature.to_numpy(), int(row.lookback_s))
            active = data.replay_motor(time, rise, float(row.threshold))
            assert len(data.runs(time, active)) == row.alerts, (row.session_id, row.motor_id)


# --------------------------------------------------------------------------- #
# Truy vấn kho (dữ liệu giả)
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def fake_warehouse(tmp_path_factory: pytest.TempPathFactory) -> MotorWarehouse:
    root = tmp_path_factory.mktemp("kho giả dashboard")
    _write_session(root, "train", "20240101_000001", glitch=True, labelled=True)
    _write_session(root, "test", "20240601_000002", glitch=False, labelled=False)
    conditions = pd.DataFrame({
        "split": ["train", "test"], "session_id": ["20240101_000001", "20240601_000002"],
        "description": ["Pick up and place", "Not moving"],
        **{c: [1 if c == "motor_6_failure" else pd.NA, pd.NA] for c in FAILURE_COLS},
    })
    conditions[FAILURE_COLS] = conditions[FAILURE_COLS].astype("Int8")
    db_path = root / "processed" / "motors.duckdb"
    build_warehouse(db_path, raw_dir=root, conditions=conditions)
    wh = MotorWarehouse.open(db_path, raw_dir=root)
    yield wh
    wh.close()


def test_session_catalog(fake_warehouse: MotorWarehouse) -> None:
    cat = data.session_catalog(fake_warehouse)
    assert cat.split.tolist() == ["train", "test"]
    train = cat.iloc[0]
    assert (train.samples, train.faulty_motors, train.operating_mode) == (120, 1, "Gắp & đặt")
    assert cat.iloc[1].faulty_motors == 0


def test_session_samples_sorted(fake_warehouse: MotorWarehouse) -> None:
    s = data.session_samples(fake_warehouse, "train", "20240101_000001")
    assert len(s) == 120 and sorted(s.motor_id.unique()) == list(range(1, 7))
    for _, g in s.groupby("motor_id"):
        assert g.elapsed_s.is_monotonic_increasing
    assert data.session_samples(fake_warehouse, "test", "20240601_000002").label.isna().all()


def test_quality_queries(fake_warehouse: MotorWarehouse) -> None:
    rules = data.quality_rules(fake_warehouse)
    assert {"rule", "n_violations", "pct_of_rows"} <= set(rules.columns)
    heat = data.quality_heatmap(fake_warehouse)
    assert len(heat) == 12
