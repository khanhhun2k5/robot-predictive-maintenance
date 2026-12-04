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
        if lib.source_of(name) in ("00_settings.sql", "01_build_tables.sql"):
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
