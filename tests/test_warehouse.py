"""Kiểm thử kho DuckDB trên bộ dữ liệu giả nhỏ (không phụ thuộc data/raw thật)."""

from pathlib import Path

import pandas as pd
import pytest

from src.ingestion.warehouse import (
    MotorWarehouse,
    QueryLibrary,
    build_warehouse,
    is_stale,
    parse_sql_file,
    render_sql,
)

N_ROWS = 20
FAILURE_COLS = [f"motor_{i}_failure" for i in range(1, 7)]


def _write_session(root: Path, split: str, session_id: str, glitch: bool, labelled: bool) -> None:
    folder = root / split / session_id
    folder.mkdir(parents=True)
    for motor in range(1, 7):
        rows = []
        for i in range(N_ROWS):
            temperature = 30 + i // 5
            position = 500
            if glitch and motor == 2 and i == 10:
                temperature = 255          # ngoài khoảng & là gai
            if glitch and motor == 3 and i == 4:
                position = -32000          # vị trí âm
            label = (1 if (motor == 6 and i >= 15) else 0) if labelled else ""
            rows.append(f"{100 + i * 0.1:.3f},{position},{temperature},7200,{label}")
        # khoảng hở 1 giây ở mẫu cuối
        if glitch:
            last = rows[-1].split(",")
            last[0] = f"{100 + (N_ROWS - 1) * 0.1 + 1:.3f}"
            rows[-1] = ",".join(last)
        (folder / f"data_motor_{motor}.csv").write_text(
            "time,position,temperature,voltage,label\n" + "\n".join(rows) + "\n", encoding="utf-8"
        )


@pytest.fixture(scope="module")
def warehouse(tmp_path_factory: pytest.TempPathFactory) -> MotorWarehouse:
    # Thư mục có dấu tiếng Việt để bắt lỗi đường dẫn Unicode.
    root = tmp_path_factory.mktemp("dữ liệu thô")
    _write_session(root, "train", "20240101_000001", glitch=True, labelled=True)
    _write_session(root, "test", "20240601_000002", glitch=False, labelled=False)

    conditions = pd.DataFrame(
        {
            "split": ["train", "test"],
            "session_id": ["20240101_000001", "20240601_000002"],
            "description": ["Pick up and place", " Not moving "],
            **{c: [1 if c == "motor_6_failure" else pd.NA, pd.NA] for c in FAILURE_COLS},
        }
    )
    conditions[FAILURE_COLS] = conditions[FAILURE_COLS].astype("Int8")

    db_path = root / "processed" / "motors.duckdb"
    build_warehouse(db_path, raw_dir=root, conditions=conditions)
    wh = MotorWarehouse.open(db_path, raw_dir=root)
    yield wh
    wh.close()


def test_samples_shape_and_keys(warehouse: MotorWarehouse) -> None:
    df = warehouse.sql("SELECT split, session_id, motor_id, sample_index FROM samples")
    assert len(df) == 2 * 6 * N_ROWS
    assert set(df["split"]) == {"train", "test"}
    assert set(df["motor_id"]) == set(range(1, 7))
    assert df.groupby(["split", "motor_id"])["sample_index"].agg(["min", "max"]).eq([0, N_ROWS - 1]).all().all()


def test_quality_flags(warehouse: MotorWarehouse) -> None:
    v = warehouse.query("validity_by_motor").set_index(["split", "motor_id"])
    assert v.loc[("train", 2), "temp_out_of_range"] == 1
    assert v.loc[("train", 2), "temp_spike"] == 1
    assert v.loc[("train", 3), "pos_out_of_range"] == 1
    assert v.loc[("test", 1), "any_value_issue"] == 0

    gaps = warehouse.query("sampling_interval").set_index("split")
    assert gaps.loc["train", "n_gaps"] == 6       # 1 khoảng hở × 6 động cơ
    assert gaps.loc["test", "n_gaps"] == 0


def test_completeness_keeps_test_labels_empty(warehouse: MotorWarehouse) -> None:
    c = warehouse.query("completeness").set_index("split")
    assert c.loc["test", "pct_null_label"] == 100.0
    assert c.loc["train", "null_label"] == 0


def test_conditions_and_label_consistency(warehouse: MotorWarehouse) -> None:
    cond = warehouse.sql("SELECT * FROM conditions ORDER BY split").set_index("split")
    assert cond.loc["test", "description"] == "Not moving"          # đã trim
    assert cond.loc["test", "operating_mode"] == "Đứng yên"
    assert str(cond.loc["train", "session_date"])[:10] == "2024-01-01"

    failures = warehouse.sql("SELECT * FROM condition_failures")
    assert len(failures) == 12 and failures["declared_failure"].sum() == 1

    lc = warehouse.query("label_consistency")
    assert set(map(tuple, lc[["declared_failure", "has_label_1"]].to_numpy())) == {(0, 0), (1, 1)}


def test_parametrised_queries(warehouse: MotorWarehouse) -> None:
    hist = warehouse.query("histogram", column="temperature", bin_width=2, split="train")
    assert hist["n"].sum() == warehouse.sql(
        "SELECT count(*) AS n FROM samples WHERE split='train' AND NOT any_value_issue"
    )["n"].iloc[0]
    acf = warehouse.query(
        "autocorrelation", column="temperature", split="train",
        session_id="20240101_000001", motor_id=1, max_lag=3,
    )
    assert list(acf["lag"]) == [1, 2, 3]


def test_every_named_query_runs(warehouse: MotorWarehouse) -> None:
    params = dict(
        limit=5, column="temperature", flag="temp_spike", bin_width=1, split="train", n=10,
        row_expr="label", col_expr="motor_id", group_expr="operating_mode", bucket_s=1,
        session_id="20240101_000001", window=5, motor_id=1, max_lag=3,
    )
    lib = warehouse.library
    for name in lib.names():
        if lib.source_of(name) in ("00_settings.sql", "01_build_tables.sql", "02_dimensions.sql",
                                  "03_facts.sql", "04_alert_facts.sql"):
            continue
        assert isinstance(warehouse.query(name, **params), pd.DataFrame), name


def test_render_sql_rejects_injection_and_missing() -> None:
    assert render_sql("SELECT ${a}", {"a": 1}) == "SELECT 1"
    with pytest.raises(ValueError):
        render_sql("SELECT ${a}", {"a": "1; DROP TABLE samples"})
    with pytest.raises(KeyError):
        render_sql("SELECT ${a}, ${b}", {"a": 1})


def test_parse_sql_file_errors(tmp_path: Path) -> None:
    empty = tmp_path / "x.sql"
    empty.write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(ValueError):
        parse_sql_file(empty)

    dup = tmp_path / "dup.sql"
    dup.write_text("-- name: a\nSELECT 1;\n-- name: a\nSELECT 2;", encoding="utf-8")
    with pytest.raises(ValueError):
        parse_sql_file(dup)


def test_query_library_unknown_name() -> None:
    with pytest.raises(KeyError):
        QueryLibrary().get("khong_ton_tai")


def test_is_stale(tmp_path: Path) -> None:
    assert is_stale(tmp_path / "missing.duckdb")


@pytest.mark.parametrize(
    "touched", ["02_dimensions.sql", "03_facts.sql", "04_alert_facts.sql", "detector.toml", "data_motor_1.csv",
                "engine.py"])
def test_is_stale_tracks_dimension_sql_and_detector_config(tmp_path: Path, touched: str) -> None:
    import os
    import shutil

    from src.alerts.detector_config import DETECTOR_CONFIG_FILE
    from src.ingestion.warehouse import BUILD_FILES, SQL_DIR

    raw = tmp_path / "raw"
    (raw / "train" / "20240101_000001").mkdir(parents=True)
    csv = raw / "train" / "20240101_000001" / "data_motor_1.csv"
    csv.write_text("time,position,temperature,voltage,label\n", encoding="utf-8")
    sql_dir = tmp_path / "sql"
    sql_dir.mkdir()
    for name in BUILD_FILES:
        shutil.copy(SQL_DIR / name, sql_dir / name)
    config = shutil.copy(DETECTOR_CONFIG_FILE, tmp_path / "detector.toml")
    db = tmp_path / "motors.duckdb"
    db.write_bytes(b"")
    engine_py = tmp_path / "engine.py"
    engine_py.write_text("# mã sinh fact\n", encoding="utf-8")

    inputs = [csv, config, engine_py, *(sql_dir / name for name in BUILD_FILES)]
    for path in inputs:
        os.utime(path, (1_000, 1_000))
    os.utime(db, (2_000, 2_000))
    kwargs = {"raw_dir": raw, "sql_dir": sql_dir, "config_file": config, "code_files": (engine_py,)}
    assert not is_stale(db, **kwargs)

    target = {"02_dimensions.sql": sql_dir / "02_dimensions.sql",
              "03_facts.sql": sql_dir / "03_facts.sql",
              "04_alert_facts.sql": sql_dir / "04_alert_facts.sql",
              "detector.toml": Path(config), "data_motor_1.csv": csv, "engine.py": engine_py}[touched]
    os.utime(target, (3_000, 3_000))
    assert is_stale(db, **kwargs)


# --------------------------------------------------------------------------- #
# Dimension (sql/02_dimensions.sql)
# --------------------------------------------------------------------------- #
DIMENSION_KEYS = {
    "dim_session": "session_key",
    "dim_motor": "motor_key",
    "dim_date": "date_key",
    "dim_sample_profile": "profile_key",
    "dim_detector_config": "config_key",
    "dim_calibration_scenario": "scenario_key",
    "dim_quality_rule": "rule_key",
    "dim_audit": "audit_key",
}


@pytest.mark.parametrize(("table", "key"), DIMENSION_KEYS.items())
def test_dimension_has_unknown_row_and_unique_key(warehouse: MotorWarehouse, table: str, key: str) -> None:
    df = warehouse.sql(f"SELECT * FROM {table}")
    assert df[key].notna().all() and df[key].is_unique, table
    assert (df[key] == -1).sum() == 1, table
    assert (df[key] != -1).sum() >= 1, table


def test_dim_session(warehouse: MotorWarehouse) -> None:
    from src.alerts.detector_config import DETECTOR

    d = warehouse.sql("SELECT * FROM dim_session WHERE session_key > 0").set_index("session_id")
    assert set(d.index) == {"20240101_000001", "20240601_000002"}
    assert d.loc["20240101_000001", "label_status"] == "Có nhãn"
    assert d.loc["20240601_000002", "label_status"] == "Chưa có nhãn"
    assert d.loc["20240601_000002", "description"] == "Not moving"
    assert d.loc["20240101_000001", "motors_declared_failed"] == 1
    assert str(d.loc["20240601_000002", "session_date"])[:10] == "2024-06-01"
    assert (d["is_heavy_session"] == (d.index == DETECTOR.heavy_session)).all()


def test_dim_motor_and_date(warehouse: MotorWarehouse) -> None:
    motors = warehouse.sql("SELECT motor_key, motor_id FROM dim_motor WHERE motor_key > 0")
    assert sorted(motors.motor_key) == list(range(1, 7))
    assert (motors.motor_key == motors.motor_id).all()

    dates = warehouse.sql("SELECT * FROM dim_date WHERE date_key > 0 ORDER BY date_key")
    # Phủ liên tục 2024-01-01 → 2024-06-01 (cả năm nhuận: 31+29+31+30+31+1 ngày).
    assert len(dates) == 153
    assert (dates.date_key.iloc[0], dates.date_key.iloc[-1]) == (20240101, 20240601)
    first = dates.iloc[0]
    assert (first.day_name, first.iso_day_of_week, first.is_weekend) == ("Thứ Hai", 1, False)


def test_dim_sample_profile_covers_every_sample(warehouse: MotorWarehouse) -> None:
    flags = ["pos_out_of_range", "temp_out_of_range", "volt_out_of_range",
             "pos_spike", "temp_spike", "volt_spike", "is_gap"]
    on = " AND ".join(f"s.{f} IS NOT DISTINCT FROM p.{f}" for f in flags)
    unmatched = warehouse.sql(f"""
        SELECT count(*) AS n FROM samples s
        LEFT JOIN dim_sample_profile p
          ON s.label IS NOT DISTINCT FROM p.label AND {on} AND p.profile_key > 0
        WHERE p.profile_key IS NULL""").n.iloc[0]
    assert unmatched == 0
    states = set(warehouse.sql("SELECT label_state FROM dim_sample_profile").label_state)
    assert {"Bình thường", "Lỗi", "Chưa có nhãn", "Không xác định"} == states


def test_dim_detector_config_matches_toml(warehouse: MotorWarehouse) -> None:
    from src.alerts.detector_config import DETECTOR

    cfg = warehouse.sql("SELECT * FROM dim_detector_config WHERE config_key > 0")
    assert sorted(zip(cfg.threshold, cfg.lookback_s)) == sorted(
        (float(t), float(w)) for t, w in DETECTOR.grid())
    base = cfg[cfg.is_base_config]
    assert len(base) == 1
    assert (base.threshold.iloc[0], base.lookback_s.iloc[0]) == (DETECTOR.base_threshold, DETECTOR.lookback_s)
    assert (cfg.deadline_s == DETECTOR.deadline_s).all()


def test_dim_calibration_scenario_matches_toml(warehouse: MotorWarehouse) -> None:
    from src.alerts.detector_config import DETECTOR

    codes = warehouse.sql(
        "SELECT scenario_code FROM dim_calibration_scenario WHERE scenario_key > 0 ORDER BY scenario_key")
    assert tuple(codes.scenario_code) == DETECTOR.scenarios


def test_scenario_rows_keep_fixed_keys_when_subset() -> None:
    from dataclasses import replace

    from src.alerts.detector_config import DETECTOR
    from src.ingestion.warehouse import scenario_rows

    only_exclude = scenario_rows(replace(DETECTOR, scenarios=("exclude_heavy",)))
    assert only_exclude.to_dict("records") == [{
        "scenario_key": 2, "scenario_code": "exclude_heavy",
        "scenario_label": "Loại phiên lớn", "heavy_in_calibration": False,
    }]


def test_config_label_has_no_trailing_zero(warehouse: MotorWarehouse) -> None:
    labels = set(warehouse.sql("SELECT config_label FROM dim_detector_config").config_label)
    assert "Ngưỡng 5 · cửa sổ 5 s" in labels
    assert "Ngưỡng 0.5 · cửa sổ 10 s" in labels


def test_dim_quality_rule_names_existing_flag_columns(warehouse: MotorWarehouse) -> None:
    rules = warehouse.sql("SELECT * FROM dim_quality_rule WHERE rule_key > 0")
    sample_cols = set(warehouse.sql("SELECT * FROM samples LIMIT 0").columns)
    assert set(rules.rule_code) <= sample_cols
    temp = rules.set_index("rule_code").loc["temp_out_of_range"]
    assert (temp.bound_low, temp.bound_high) == (0, 100)


def test_dim_audit(warehouse: MotorWarehouse) -> None:
    a = warehouse.sql("SELECT * FROM dim_audit WHERE audit_key = 1").iloc[0]
    assert a.rows_loaded == 2 * 6 * N_ROWS
    assert a.duplicate_keys == 0
    # Mẫu lỗi: gai nhiệt (động cơ 2), vị trí âm (động cơ 3), khoảng hở ở mẫu cuối của 6 động cơ.
    assert a.rows_flagged >= 2 + 6
    assert len(a.sql_hash) == 16 and a.git_commit
    assert a.raw_mtime is not None and a.built_at >= a.raw_mtime


# --------------------------------------------------------------------------- #
# Fact cấp mẫu (sql/03_facts.sql)
# --------------------------------------------------------------------------- #
FACT_FOREIGN_KEYS = {
    "fact_sample": {"session_key": "dim_session", "motor_key": "dim_motor", "date_key": "dim_date",
                    "profile_key": "dim_sample_profile", "audit_key": "dim_audit"},
    "fact_coverage": {"session_key": "dim_session", "motor_key": "dim_motor", "date_key": "dim_date",
                      "audit_key": "dim_audit"},
    "fact_quality_event": {"session_key": "dim_session", "motor_key": "dim_motor", "date_key": "dim_date",
                           "rule_key": "dim_quality_rule", "audit_key": "dim_audit"},
}


@pytest.mark.parametrize(
    ("fact", "column", "dim"),
    [(f, c, d) for f, keys in FACT_FOREIGN_KEYS.items() for c, d in keys.items()],
)
def test_fact_foreign_keys_resolve_and_are_known(
    warehouse: MotorWarehouse, fact: str, column: str, dim: str
) -> None:
    # Khóa ngoại không NULL, luôn có trong dimension, và dữ liệu sạch không rơi vào dòng -1.
    bad = warehouse.sql(f"""
        SELECT count(*) FILTER (WHERE f.{column} IS NULL)  AS n_null,
               count(*) FILTER (WHERE d.{column} IS NULL)  AS n_orphan,
               count(*) FILTER (WHERE f.{column} = -1)     AS n_unknown
        FROM {fact} f LEFT JOIN {dim} d USING ({column})""").iloc[0]
    assert (bad.n_null, bad.n_orphan, bad.n_unknown) == (0, 0, 0)


def test_fact_sample_matches_samples(warehouse: MotorWarehouse) -> None:
    n_samples = warehouse.sql("SELECT count(*) AS n FROM samples").n.iloc[0]
    fact = warehouse.sql("SELECT * FROM fact_sample")
    assert len(fact) == n_samples
    assert not fact.duplicated(["session_key", "motor_key", "sample_index"]).any()
    # Mọi mẫu khớp ngược về samples theo khóa tự nhiên (khóa gán sai → matched giảm).
    r = warehouse.sql("""
        SELECT count(*) AS matched,
               count(*) FILTER (WHERE f.temperature IS DISTINCT FROM s.temperature
                                   OR f.time_s IS DISTINCT FROM s.time_s) AS n_diff
        FROM fact_sample f
        JOIN dim_session ds USING (session_key)
        JOIN samples s ON s.split = ds.split AND s.session_id = ds.session_id
                      AND s.motor_id = f.motor_key AND s.sample_index = f.sample_index""").iloc[0]
    assert (r.matched, r.n_diff) == (n_samples, 0)


def test_fact_coverage_is_session_times_motor(warehouse: MotorWarehouse) -> None:
    cov = warehouse.sql("""
        SELECT ds.session_id, c.motor_key, c.has_samples, c.declared_failure
        FROM fact_coverage c JOIN dim_session ds USING (session_key)""")
    assert len(cov) == 2 * 6 and cov.has_samples.all()
    failed = cov[cov.declared_failure == 1]
    assert list(zip(failed.session_id, failed.motor_key)) == [("20240101_000001", 6)]


def test_fact_coverage_flags_missing_motor_and_session(tmp_path: Path) -> None:
    # Phiên 1 thiếu CSV động cơ 4; phiên 2 có trong conditions nhưng không có thư mục.
    root = tmp_path / "raw"
    _write_session(root, "train", "20240101_000001", glitch=False, labelled=True)
    (root / "train" / "20240101_000001" / "data_motor_4.csv").unlink()
    conditions = pd.DataFrame({"split": ["train", "train"],
                               "session_id": ["20240101_000001", "20240102_000002"],
                               "description": ["x", "y"], **{c: [pd.NA, pd.NA] for c in FAILURE_COLS}})
    conditions[FAILURE_COLS] = conditions[FAILURE_COLS].astype("Int8")
    db = build_warehouse(tmp_path / "m.duckdb", raw_dir=root, conditions=conditions)
    with MotorWarehouse.open(db, raw_dir=root) as wh:
        missing = wh.sql("""
            SELECT ds.session_id, c.motor_key FROM fact_coverage c JOIN dim_session ds USING (session_key)
            WHERE NOT c.has_samples ORDER BY 1, 2""")
        status = wh.sql("SELECT label_status FROM dim_session WHERE session_id = '20240102_000002'")
    assert list(zip(missing.session_id, missing.motor_key)) == (
        [("20240101_000001", 4)] + [("20240102_000002", m) for m in range(1, 7)])
    assert list(status.label_status) == ["Không có mẫu"]


QUALITY_FLAGS = ["pos_out_of_range", "temp_out_of_range", "volt_out_of_range",
                 "pos_spike", "temp_spike", "volt_spike", "is_gap"]


def test_fact_quality_event_matches_sample_flags(warehouse: MotorWarehouse) -> None:
    # Cùng tập (phiên, động cơ, mẫu, luật) ở cả hai phía, không chỉ cùng số lượng.
    from_flags = " UNION ALL ".join(
        f"SELECT split, session_id, motor_id, sample_index, '{f}' AS rule_code FROM samples WHERE {f}"
        for f in QUALITY_FLAGS)
    from_fact = """
        SELECT ds.split, ds.session_id, CAST(e.motor_key AS TINYINT), e.sample_index, q.rule_code
        FROM fact_quality_event e
        JOIN dim_session ds USING (session_key) JOIN dim_quality_rule q USING (rule_key)"""
    for a, b in ((from_flags, from_fact), (from_fact, from_flags)):
        assert warehouse.sql(f"SELECT count(*) AS n FROM (({a}) EXCEPT ALL ({b}))").n.iloc[0] == 0
    assert warehouse.sql("SELECT count(*) AS n FROM fact_quality_event").n.iloc[0] > 0


def test_fact_quality_event_deviation(warehouse: MotorWarehouse) -> None:
    ev = warehouse.sql("""
        SELECT q.rule_code, q.bound_high, e.motor_key, e.observed_value, e.deviation
        FROM fact_quality_event e JOIN dim_quality_rule q USING (rule_key)""")
    assert ev.deviation.notna().all() and (ev.deviation > 0).all()
    by_rule = ev.set_index("rule_code")
    temp = by_rule.loc[["temp_out_of_range"]].iloc[0]
    assert (temp.observed_value, temp.deviation) == (255, 155)   # 255 − biên trên 100
    # Gai nhiệt ở động cơ 2, mẫu 10: cửa sổ 5 mẫu là 31, 31, 255, 32, 32 → median 32.
    spike = ev[(ev.rule_code == "temp_spike") & (ev.motor_key == 2)].iloc[0]
    assert spike.deviation == pytest.approx(abs(255 - 32) - spike.bound_high)
    # Khoảng hở ở mẫu cuối: dt = 1.1 s.
    gap = ev[ev.rule_code == "is_gap"]
    assert len(gap) == 6
    assert gap.deviation.to_numpy() == pytest.approx(1.1 - gap.bound_high.to_numpy())


def test_samples_order_is_stable_when_time_ties(tmp_path: Path) -> None:
    # Hai mẫu cùng time: sample_index và median5 phải theo cùng một thứ tự xác định.
    root = tmp_path / "raw"
    folder = root / "train" / "20240101_000001"
    folder.mkdir(parents=True)
    for motor in range(1, 7):
        rows = [f"{100 + i * 0.1:.3f},500,{30 if i != 5 else 90},7200,0" for i in range(10)]
        rows.insert(5, f"{100 + 0.5:.3f},500,31,7200,0")   # trùng time với mẫu i = 5
        (folder / f"data_motor_{motor}.csv").write_text(
            "time,position,temperature,voltage,label\n" + "\n".join(rows) + "\n", encoding="utf-8")
    conditions = pd.DataFrame({"split": ["train"], "session_id": ["20240101_000001"],
                               "description": ["x"], **{c: [pd.NA] for c in FAILURE_COLS}})
    conditions[FAILURE_COLS] = conditions[FAILURE_COLS].astype("Int8")
    db = build_warehouse(tmp_path / "m.duckdb", raw_dir=root, conditions=conditions)
    with MotorWarehouse.open(db, raw_dir=root) as wh:
        tied = wh.sql("""SELECT sample_index, temperature FROM samples
                         WHERE motor_id = 1 AND sample_index IN (5, 6) ORDER BY sample_index""")
        ev = wh.sql("SELECT deviation FROM fact_quality_event")
    assert list(tied.temperature) == [31, 90]   # khóa phụ: temperature tăng dần
    assert (ev.deviation > 0).all()
